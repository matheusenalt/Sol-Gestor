import sqlite3
from datetime import date, timedelta
from pathlib import Path
import pytest
from sqlalchemy.exc import IntegrityError
from app.models.database import SessionLocal
from app.models.entities import ClienteMEI, Competencia, Contador
from app.services.vault import load_pfx
from app.core.storage import resolve_storage_path
from scripts.importar_sqlite_legado import migrate


def test_offline_legacy_migration_with_backup(tmp_path,accounts):
    old = tmp_path / 'legacy.db'
    with sqlite3.connect(old) as db:
        db.executescript('''
        CREATE TABLE clients (id INTEGER PRIMARY KEY, pessoa TEXT, empresa TEXT, fantasia TEXT,
           cnpj TEXT, contato TEXT, email TEXT, honorarios TEXT, tipo TEXT, cpf TEXT, abertura TEXT);
        CREATE TABLE monthly_controls (id INTEGER PRIMARY KEY, client_id INTEGER, competencia TEXT, receita TEXT,
            das_enviado INTEGER, das_pago INTEGER, mensalidade_paga INTEGER, extratos_recebidos INTEGER, anotacoes TEXT);
        CREATE TABLE services (id INTEGER PRIMARY KEY,client_id INTEGER,descricao TEXT,data_servico TEXT,cobrado TEXT,recebido TEXT);
        ''')
        db.execute("INSERT INTO clients VALUES (1,'Maria','Maria MEI','','99011001999970','','','R$ 150,00','MEI','','2026-02-10')")
        db.execute("INSERT INTO monthly_controls VALUES (1,1,'2026-11','1.234,56',1,0,1,1,'teste')")
        db.execute("INSERT INTO services VALUES (1,1,'Serviço prestado','2026-11-01','100,50','80,20')")
        db.commit()
    preview=migrate(old,accounts['a'],confirm=False)
    assert preview['clientes_novos']==1 and preview['confirmado'] is False
    result=migrate(old,accounts['a'],confirm=True)
    assert Path(result['backup_destino']).is_file()
    assert result['importados']['competencias']==1
    with SessionLocal() as db:
        client=db.query(ClienteMEI).filter_by(contador_id=accounts['a']).one()
        assert client.honorarios_centavos==15000
        monthly=db.query(Competencia).filter_by(contador_id=accounts['a']).one()
        assert monthly.faturamento_centavos==123456
    with pytest.raises(ValueError,match='já foi importado'):
        migrate(old,accounts['a'],confirm=True)


def test_registration_requires_admin_activation(client):
    response=client.post('/auth/cadastro',json={
        'nome_escritorio':'Escritório Demo','responsavel':'Ana Silva','documento':'99011001999970',
        'email':'nova@exemplo.com','senha':'SenhaMuitoForte123!', 'plano_nome':'Pro 100', 'aceite_tratamento_dados':True,
        'ativo':True,'is_superadmin':True,'limite_meis':1000000})
    assert response.status_code==202,response.text
    assert response.json()['status']=='pendente_de_ativacao'
    with SessionLocal() as db:
        user=db.query(Contador).filter_by(email='nova@exemplo.com').one()
        assert not user.ativo and not user.is_superadmin and user.limite_meis==100
    assert client.post('/auth/login',json={'email':'nova@exemplo.com','senha':'SenhaMuitoForte123!'}).status_code==403


def test_calendar_das_dates(client,login,payload):
    headers=login('a')
    id=client.post('/api/v1/clientes',json=payload,headers=headers).json()['id']
    result=client.put(f'/api/v1/clientes/{id}/competencias',json={
        'competencia':'2026-11','faturamento':'100,00','das_vencimento':'2026-12-20'},headers=headers)
    assert result.status_code==200,result.text
    calendar=client.get('/api/v1/calendario.ics',headers=headers)
    assert calendar.status_code==200 and b'20261220' in calendar.content
    assert b'DAS Maria Silva' in calendar.content
    assert client.put(f'/api/v1/clientes/{id}/competencias',json={
        'competencia':'2026-11','faturamento':'100,00','das_pago':True},headers=headers).status_code==422


def test_composite_foreign_key_prevents_cross_tenant(accounts):
    with SessionLocal() as db:
        a=ClienteMEI(contador_id=accounts['a'],nome='Teste',tipo_pessoa='CNPJ',documento='99011001999970')
        db.add(a);db.commit()
        x=Competencia(contador_id=accounts['b'],cliente_mei_id=a.id,competencia='2026-11',faturamento_centavos=100)
        db.add(x)
        with pytest.raises(IntegrityError):db.commit()
        db.rollback()


def test_rate_limit_shared_between_paths(client):
    from app.core.rate_limit import public_limiter
    for index in range(public_limiter.limit):
        if index % 2:
            url='/api/public/ncm/A'
        else:
            url='/api/public/cnpj/X'
        assert client.get(url).status_code==422
    assert client.get('/api/public/ncm/123').status_code==429


def test_certificate_upload_and_30_day_alert(client,login,payload):
    from datetime import datetime, timezone
    from cryptography import x509
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.serialization import BestAvailableEncryption
    from cryptography.hazmat.primitives.serialization.pkcs12 import serialize_key_and_certificates
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537,key_size=2048)
    subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'MEI Certificado Teste')])
    cert=x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key()).serial_number(
        x509.random_serial_number()).not_valid_before(datetime.now(timezone.utc)-timedelta(days=1)).not_valid_after(
        datetime.now(timezone.utc)+timedelta(days=20)).sign(key,SHA256())
    pfx=serialize_key_and_certificates(b'cert',key,cert,None,BestAvailableEncryption(b'senha-forte'))
    headers=login('a')
    id=client.post('/api/v1/clientes',json=payload,headers=headers).json()['id']
    result=client.post(f'/api/v1/clientes/{id}/certificado-a1',files={'arquivo':('teste.pfx',pfx)},
                    data={'senha_pfx':'senha-forte'},headers=headers)
    assert result.status_code==200,result.text
    assert result.json()['alerta_30_dias'] is True
    from app.models.entities import CertificadoA1
    with SessionLocal() as db:
        row=db.query(CertificadoA1).filter_by(contador_id=1).one()
        encrypted=resolve_storage_path(row.storage_path).read_bytes()
        assert pfx not in encrypted
        assert load_pfx(row.storage_path,row.contador_id,row.cliente_mei_id,row.id)==pfx
    alerts=client.get('/api/v1/certificados-a1/alertas',headers=headers)
    assert len(alerts.json())==1


def test_web_login_and_admin_page(client):
    res=client.post('/login',data={'email':'admin@exemplo.com','senha':'SegredoForte123!'},follow_redirects=True)
    assert res.status_code==200 and 'Painel Super Admin' in res.text
