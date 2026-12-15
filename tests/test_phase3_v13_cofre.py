import io
from datetime import datetime, timedelta, timezone
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization.pkcs12 import serialize_key_and_certificates
from cryptography.x509.oid import NameOID
import pytest
from sqlalchemy.exc import IntegrityError
from app.core.config import get_settings
from app.models.database import SessionLocal
from app.models.entities import CertificadoEscritorio, ClienteMEI
from app.services.vault import load_office_pfx, save_office_pfx, load_pfx, save_pfx


@pytest.fixture
def pfxoffice():
    key = rsa.generate_private_key(65537, 2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Empresa demonstracao'),
                         x509.NameAttribute(NameOID.SERIAL_NUMBER, '99011001999970')])
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(timezone.utc)-timedelta(days=1))
        .not_valid_after(datetime.now(timezone.utc)+timedelta(days=28))
        .sign(key, hashes.SHA256()))
    return serialize_key_and_certificates(b'empresa', key, cert, [],
        serialization.BestAvailableEncryption(b'senha-segura'))


def test_office_vault_aad_isolated_and_old_read_compatible(accounts, pfxoffice):
    folder = get_settings().storage_dir
    path = save_office_pfx(pfxoffice, accounts['a'], 901)
    raw = (folder/path).read_bytes()
    assert pfxoffice not in raw and b'empresa' not in raw
    assert load_office_pfx(path, accounts['a'], 901) == pfxoffice
    with pytest.raises(Exception):
        load_office_pfx(path, accounts['b'], 901)
    with pytest.raises(Exception):
        load_office_pfx(path, accounts['a'], 902)
    old = save_pfx(pfxoffice, accounts['a'], 4, 5)
    assert load_pfx(old, accounts['a'], 4, 5) == pfxoffice


def test_office_api_upload_isolation_and_expiring_alerts(client, accounts, login, pfxoffice):
    headers = login('a')
    result = client.post('/api/v1/escritorio/certificado-a1', headers=headers,
        data={'senha_pfx':'senha-segura'}, files={'arquivo':('escritorio.p12', io.BytesIO(pfxoffice), 'application/octet-stream')})
    assert result.status_code == 201, result.text
    assert result.json()['titular_documento'] == '99011001999970'
    certid = result.json()['id']
    assert len(client.get('/api/v1/escritorio/certificado-a1', headers=headers).json()) == 1
    assert client.get('/api/v1/escritorio/certificado-a1', headers=login('b')).json() == []
    alerts = client.get('/api/v1/certificados-a1/alertas', headers=headers).json()
    assert any(x['tipo']=='escritorio' and x['id']==certid for x in alerts)
    assert client.delete(f'/api/v1/escritorio/certificado-a1/{certid}', headers=login('b')).status_code == 404
    with SessionLocal() as db:
        obj = db.get(CertificadoEscritorio, certid)
        file_path = get_settings().storage_dir/obj.storage_path
        assert file_path.is_file()
    assert client.delete(f'/api/v1/escritorio/certificado-a1/{certid}', headers=headers).status_code == 204
    assert not file_path.exists()


def test_procuracao_is_only_declaratory_and_tenant_scoped(client, accounts, login):
    with SessionLocal() as db:
        a = ClienteMEI(contador_id=accounts['a'], nome='Servico', tipo_pessoa='CNPJ', documento='99011001999970')
        db.add(a)
        db.commit()
        cid = a.id
    res = client.put(f'/api/v1/clientes/{cid}/procuracao', headers=login('a'), json={
        'status':'declarada','declarada_em':'2026-11-14','observacao':'Registo manual sem consulta oficial'})
    assert res.status_code == 200, res.text
    check = client.get(f'/api/v1/clientes/{cid}/procuracao', headers=login('a'))
    assert check.status_code == 200 and check.json()['status'] == 'declarada'
    assert 'não comprova autorização oficial' in check.json()['aviso']
    assert client.get(f'/api/v1/clientes/{cid}/procuracao', headers=login('b')).status_code == 404


def test_office_cert_present_in_lgpd_export_and_backup_restore(client, accounts, login, pfxoffice, tmp_path):
    from scripts.backup_storage import create_storage_backup, restore_storage_backup
    h = login('a')
    r = client.post('/api/v1/escritorio/certificado-a1', headers=h, data={'senha_pfx':'senha-segura'},
                    files={'arquivo':('empresa.pfx', pfxoffice)})
    assert r.status_code == 201
    result = client.post('/api/v1/privacidade/escritorio/exportar', headers=h, json={'senha':'SegredoForte123!'})
    assert result.status_code == 200, result.text
    from zipfile import ZipFile
    from io import BytesIO
    with ZipFile(BytesIO(result.content)) as zipfile:
        files = zipfile.namelist()
        assert any('/escritorio/' in x and x.endswith('.aesgcm') for x in files)
    backup = create_storage_backup(tmp_path/'private.backup', storage_dir=get_settings().storage_dir)
    output = restore_storage_backup(backup, tmp_path/'restored', confirm=True)
    assert any(p.name.endswith('.aesgcm') for p in output.rglob('*'))


def test_office_upload_rolls_back_encrypted_file_if_audit_fails(client, login, pfxoffice, monkeypatch):
    import app.routers.escritorio as modulo
    from app.models.database import SessionLocal
    from app.models.entities import CertificadoEscritorio

    root = get_settings().storage_dir / 'a1'
    before = set(root.rglob('*.aesgcm')) if root.exists() else set()

    def broken_audit(*args, **kwargs):
        raise RuntimeError('falha de auditoria simulada')

    monkeypatch.setattr(modulo, 'audit', broken_audit)
    with pytest.raises(RuntimeError, match='auditoria simulada'):
        client.post('/api/v1/escritorio/certificado-a1', headers=login('a'),
            data={'senha_pfx': 'senha-segura'}, files={'arquivo': ('empresa.pfx', pfxoffice)})
    after = set(root.rglob('*.aesgcm')) if root.exists() else set()
    assert before == after
    with SessionLocal() as db:
        assert db.query(CertificadoEscritorio).count() == 0


def test_procuracao_nao_declarada_clears_date(client, accounts, login):
    with SessionLocal() as db:
        item = ClienteMEI(contador_id=accounts['a'], nome='Exemplo', tipo_pessoa='CNPJ', documento='99011001999970')
        db.add(item)
        db.commit()
        cid = item.id
    url = f'/api/v1/clientes/{cid}/procuracao'
    headers = login('a')
    assert client.put(url, headers=headers, json={'status':'declarada','declarada_em':'2026-11-14'}).status_code == 200
    assert client.put(url, headers=headers, json={'status':'nao_declarada', 'declarada_em':'2026-11-14'}).status_code == 200
    response = client.get(url, headers=headers)
    assert response.json()['declarada_em'] is None
    assert response.json()['status'] == 'nao_declarada'
