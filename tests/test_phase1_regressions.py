import os
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.core.config import get_settings
from app.core.storage import relative_storage_path, resolve_storage_path
from app.core.time_br import hoje_br
from app.models.database import SessionLocal
from app.models.entities import ClienteMEI, Contador, Competencia, Documento, CertificadoA1
from app.routers.auth import authenticate
from app.schemas.api import AdminCreate, CadastroIn


def test_cpf_to_cnpj_update_respects_limit(client, login, payload):
    h = login('a')
    ids = []
    for name, doc in [('MEI 1', '99011001999970'), ('MEI 2', '99011002999914')]:
        response = client.post('/api/v1/clientes', json={**payload, 'nome': name, 'documento': doc}, headers=h)
        assert response.status_code == 201
        ids.append(response.json()['id'])
    cpf = client.post('/api/v1/clientes', json={**payload, 'nome':'PF', 'tipo_pessoa':'CPF', 'documento':'90011900300'}, headers=h).json()['id']
    response = client.put(f'/api/v1/clientes/{cpf}', json={**payload,'nome':'Convertido','documento':'99011004999903'}, headers=h)
    assert response.status_code == 409
    current = client.get(f'/api/v1/clientes/{cpf}', headers=h).json()
    assert current['tipo_pessoa'] == 'CPF' and current['documento'] == '90011900300'
    assert len(client.get('/api/v1/clientes', headers=h).json()) == 3


def test_cpf_limit_applies_to_creation_and_edit(client, login, payload):
    h = login('a')
    from app.core.config import get_settings
    settings = get_settings()
    with patch.object(settings, 'max_cpf_clients', 1):
        cpf1 = client.post('/api/v1/clientes', json={**payload,'tipo_pessoa':'CPF','documento':'90011900300'}, headers=h)
        assert cpf1.status_code == 201
        cpf2 = client.post('/api/v1/clientes', json={**payload,'tipo_pessoa':'CPF','documento':'90011900571'}, headers=h)
        assert cpf2.status_code == 409
        cnpj = client.post('/api/v1/clientes', json=payload,headers=h).json()['id']
        assert client.put(f'/api/v1/clientes/{cnpj}',json={**payload,'tipo_pessoa':'CPF','documento':'90011900571'},headers=h).status_code == 409


@pytest.mark.parametrize('password', ['á'*37,'😀'*19])
def test_utf8_password_rejected_with_422(client, login, password):
    registration = {'nome_escritorio':'Escritório Teste', 'responsavel':'Ana Teste',
                    'documento':'99011001999970','email':'utf8@exemplo.com','senha':password}
    result = client.post('/auth/cadastro',json=registration)
    assert result.status_code == 422
    with SessionLocal() as db:
        assert db.query(Contador).filter_by(email='utf8@exemplo.com').count() == 0
    admin_payload = {**registration,'plano':{'plano_nome':'Starter 20','limite_meis':20,
                'valor_mensal_centavos':0,'assinatura_expira_em':'2027-01-01T00:00:00','ativo':True}}
    result = client.post('/admin/contadores',json=admin_payload,headers=login('admin'))
    assert result.status_code == 422


def test_nonexistent_account_still_verifies_hash(accounts):
    from app.routers import auth
    original = auth.verify_password
    seen = []
    def spy(password, value):
        seen.append((password, value))
        return original(password, value)
    with SessionLocal() as db, patch.object(auth,'verify_password', side_effect=spy):
        with pytest.raises(HTTPException) as err:
            authenticate(db,'inexistente@exemplo.com','SenhaErrada123!')
        assert err.value.status_code == 401
    assert len(seen) == 1 and seen[0][1] == auth.DUMMY_PASSWORD_HASH


def test_duplicate_registration_is_neutral(client):
    registration = {'nome_escritorio':'Escritório Teste', 'responsavel':'Ana Teste',
                    'documento':'99011001999970','email':'repetido@exemplo.com','senha':'MinhaSenhaForte123!'}
    first = client.post('/auth/cadastro',json=registration)
    second = client.post('/auth/cadastro',json=registration)
    assert first.status_code == second.status_code == 202
    assert first.json() == second.json()


def test_hoje_br_at_utc_new_year():
    from app.core import time_br
    class FakeDateTime:
        @staticmethod
        def now(tz):
            assert str(tz) == 'America/Sao_Paulo'
            return datetime(2026,12,31,23,30, tzinfo=tz)
    with patch.object(time_br,'datetime', FakeDateTime):
        assert hoje_br() == date(2026,12,31)


def test_storage_rejects_traversal(tmp_path):
    root = get_settings().storage_dir.resolve()
    test_file = root / 'arquivos' / '1' / '1' / 'sample.pdf'
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_bytes(b'%PDF')
    rel = relative_storage_path(test_file)
    assert not Path(rel).is_absolute()
    assert resolve_storage_path(rel) == test_file
    with pytest.raises(ValueError):
        resolve_storage_path('../outside.txt')
    with pytest.raises(ValueError):
        resolve_storage_path(tmp_path / 'outside.txt')


def test_uploaded_xml_path_is_relative(client,login,payload):
    h=login('a')
    cid=client.post('/api/v1/clientes',json=payload,headers=h).json()['id']
    from app.routers.operacional import _save_file
    stored=_save_file(b'test',1,cid,'.xml')
    assert not Path(stored).is_absolute()
    assert resolve_storage_path(stored).read_bytes()==b'test'


def test_migration_updates_absolute_paths(tmp_path):
    root = tmp_path / 'storage'
    database = tmp_path / 'migration.db'
    env = os.environ.copy()
    env['DATABASE_URL'] = 'sqlite:///' + str(database)
    env['STORAGE_DIR'] = str(root)
    cwd = Path(__file__).resolve().parents[1]
    def run(*args):
        result=subprocess.run([sys.executable,'-m','alembic',*args],cwd=cwd,env=env,capture_output=True,text=True)
        assert result.returncode==0, result.stdout+'\n'+result.stderr
    run('upgrade','69b3560b3e77')
    import sqlite3
    old = tmp_path / 'unmanaged.pdf'
    old.write_bytes(b'%PDF-1.4')
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO contadores (id,nome_escritorio,responsavel,documento,email,senha_hash,plano_nome,limite_meis,valor_mensal_centavos,assinatura_expira_em,ativo,is_superadmin,criado_em) VALUES (1,'Teste','Tester','99011001999970','test@example.com','hash','Starter',20,0,'2030-01-01',1,0,'2026-01-01')")
        db.execute("INSERT INTO clientes_mei (id,contador_id,nome,tipo_pessoa,documento,razao_social,fantasia,telefone,email,honorarios_centavos,criado_em) VALUES (1,1,'Cliente','CNPJ','99011001999970','','','','',0,'2026-01-01')")
        db.execute("INSERT INTO documentos (id,contador_id,cliente_mei_id,tipo,nome_arquivo,storage_path,criado_em) VALUES (1,1,1,'nfe_xml','extrato.pdf',?,'2026-01-01')",(str(old),))
        db.commit()
    run('upgrade','head')
    with sqlite3.connect(database) as db:
        path=db.execute('SELECT storage_path FROM documentos WHERE id=1').fetchone()[0]
        assert path.startswith('migrados/documentos/1/') and not Path(path).is_absolute()
        assert (root/path).read_bytes()==old.read_bytes()
        col_type=db.execute('PRAGMA table_info(documentos)').fetchall()
        assert next(col[2] for col in col_type if col[1]=='storage_path') == 'TEXT'


def test_relative_storage_root(tmp_path):
    settings = get_settings()
    with patch.object(settings, 'storage_dir', Path('data/private')):
        expected = Path('data/private/arquivos/77/88/abc.pdf').resolve()
        assert relative_storage_path(expected) == 'arquivos/77/88/abc.pdf'
        assert resolve_storage_path('arquivos/77/88/abc.pdf') == expected
