import csv
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from app.core.config import get_settings
from app.core.planos import planos
from app.core.mfa import _code, read_mfa_token
from app.models.database import SessionLocal
from app.models.entities import Auditoria, ClienteMEI, Contador, PasswordReset
from app.routers.clientes import create_cliente
from app.schemas.api import ClienteIn
from app.services.mei_limite import avaliar_teto
from app.services.planilha_importer import HEADERS


def cpf(base):
    digits = [int(x) for x in f'{base:09d}']
    for n in (10, 11):
        x = 11 - sum(d * (n-i) for i, d in enumerate(digits)) % 11
        digits.append(0 if x >= 10 else x)
    return ''.join(map(str, digits))


def cnpj(base):
    digits = [int(c) for c in f'{base:012d}']
    for weights in ([5,4,3,2,9,8,7,6,5,4,3,2], [6,5,4,3,2,9,8,7,6,5,4,3,2]):
        check = 11 - sum(d * w for d, w in zip(digits, weights)) % 11
        digits.append(0 if check >= 10 else check)
    return ''.join(map(str, digits))


def payload(kind, number):
    return {'nome': 'Empresa Exemplo', 'tipo_pessoa': kind,
            'documento': cpf(number) if kind == 'CPF' else cnpj(number),
            'honorarios': '10,00'}


def test_types_each_respect_plan_limit_and_switch(client, login, accounts):
    h=login('a')
    c1=client.post('/api/v1/clientes', json=payload('CPF',123456789), headers=h)
    c2=client.post('/api/v1/clientes', json=payload('CPF',987654321), headers=h)
    assert c1.status_code == c2.status_code == 201
    assert client.post('/api/v1/clientes', json=payload('CPF', 456789123), headers=h).status_code == 409
    n1=client.post('/api/v1/clientes', json=payload('CNPJ', 123456780001), headers=h)
    n2=client.post('/api/v1/clientes', json=payload('CNPJ', 123456780002), headers=h)
    assert n1.status_code == n2.status_code == 201
    assert client.put(f'/api/v1/clientes/{c1.json()["id"]}', json=payload('CNPJ',123456780003),headers=h).status_code == 409
    assert client.put(f'/api/v1/clientes/{n1.json()["id"]}', json=payload('CPF',456789125),headers=h).status_code == 409


def test_import_mixed_cpf_over_limit_is_atomic(client, login):
    h = login('a')
    records = [payload('CPF',123456789), payload('CPF',987654321), payload('CPF',456789123), payload('CNPJ',123456780001)]
    buf = io.StringIO()
    w=csv.writer(buf,delimiter=';');w.writerow(HEADERS)
    for item in records:
        w.writerow([item.get(name,'') for name in HEADERS])
    r=client.post('/api/v1/clientes/importar-planilha',files={'arquivo':('import.csv',buf.getvalue().encode(),'text/csv')},headers=h)
    assert r.status_code==200,r.text
    assert r.json()['limite_excedido'] is True
    assert r.json()['importados'] == 0
    assert client.get('/api/v1/clientes',headers=h).json() == []


def test_concurrent_create_cpf_under_sqlite_lock(accounts):
    from app.services.validacao import cpf_valid
    assert all(cpf_valid(cpf(x)) for x in (123456789,987654321,456789123))
    with SessionLocal() as db:
        account=db.get(Contador,accounts['a']);account.limite_meis=1;db.commit()
    def create_one(n):
        with SessionLocal() as db:
            account=db.get(Contador,accounts['a'])
            try:
                create_cliente(db,account,ClienteIn.model_validate(payload('CPF',n)))
                return 201
            except HTTPException as exc:
                return exc.status_code
    with ThreadPoolExecutor(max_workers=2) as ex:
        values=list(ex.map(create_one, (123456789,987654321)))
    assert sorted(values)==[201,409]
    with SessionLocal() as db:
        assert db.scalar(select(func.count(ClienteMEI.id)).where(ClienteMEI.contador_id==accounts['a'])) == 1


def test_strict_hosts_for_secure_cookie():
    from app.main import create_app
    settings=get_settings()
    with patch.object(settings,'cookie_secure',True), patch.object(settings,'public_base_url','https://sol.example'),patch.object(settings,'allowed_hosts','sol.example'):
        app=create_app()
        with TestClient(app,base_url='https://localhost') as client:
            assert client.get('/').status_code==400
        with TestClient(app,base_url='https://sol.example') as client:
            assert client.get('/').status_code==200


def test_mail_background_does_not_run_before_db_commit(client, accounts):
    from app.routers import auth
    settings=get_settings()
    send=[]
    def fake_mail(email, link):
        with SessionLocal() as db:
            assert db.scalar(select(func.count(PasswordReset.id)).where(PasswordReset.contador_id == accounts['a']))==1
        send.append(email)
    with patch.object(settings,'smtp_host','localhost'),patch.object(settings,'smtp_sender','sol@example.com'),patch.object(auth,'send_password_reset',fake_mail):
        assert client.post('/auth/recuperar-senha',json={'email':'a@exemplo.com'}).status_code==202
        assert send == ['a@exemplo.com']
        assert client.post('/auth/recuperar-senha',json={'email':'not-a@exemplo.com'}).status_code==202
        assert send == ['a@exemplo.com']


def test_login_email_shared_limiter_delegates(monkeypatch):
    from app.core.rate_limit import SharedProgressiveEmailLimiter
    from app.core.config import get_settings
    from pydantic import SecretStr
    settings=get_settings()
    calls=[]
    class Redis:
        def eval(self, lua, keys, key, action):
            calls.append((key, action))
            return 0
    with patch.object(settings,'redis_rate_limit_url',SecretStr('redis://unused')):
        monkeypatch.setattr('app.core.rate_limit._redis_client',lambda url: Redis())
        limiter=SharedProgressiveEmailLimiter();limiter.check('email-hmac');limiter.fail('email-hmac');limiter.success('email-hmac')
    assert [item[1] for item in calls] == ['check', 'fail', 'success']
    assert all('email-hmac' not in item[0] for item in calls)


def test_erasing_office_anonymizes_audit(client,login,payload,accounts):
    h=login('a');created=client.post('/api/v1/clientes',json=payload,headers=h)
    assert created.status_code==201
    r=client.post('/api/v1/privacidade/escritorio/excluir',json={'senha':'SegredoForte123!', 'confirmacao':'EXCLUIR ESCRITORIO'},headers=h)
    assert r.status_code==204,r.text
    with SessionLocal() as db:
        rows=db.scalars(select(Auditoria).where(Auditoria.acao=='cliente_criado')).all()
        assert rows and all(x.contador_id is None and x.ator=='removido' and x.ip=='' for x in rows)


def test_plan_prices_are_not_invented():
    result=planos()
    assert result['Starter 20'].preco_centavos == 1100
    assert result['Scale 500'].preco_centavos == 2200
    assert result['Pro 100'].preco_centavos is None


def test_mei_limite_proportional_and_future_unconfigured():
    cliente=SimpleNamespace(tipo_pessoa='CNPJ',abertura_em=date(2026,11,25))
    assert avaliar_teto(cliente, 1_079_999, 2026)['faixa']=='normal'
    assert avaliar_teto(cliente, 1_080_000, 2026)['faixa']=='atencao_80'
    assert avaliar_teto(cliente, 1_350_000, 2026)['faixa']=='acima_100'
    assert avaliar_teto(cliente, 1_700_000, 2026)['faixa']=='excesso'
    assert avaliar_teto(cliente, 1_000_000, 2027)['faixa']=='sem_parametro'
    assert avaliar_teto(cliente, 1_350_000, 2026)['limite_referencia_centavos']==1_350_000


def test_pdfplumber_fixture_from_reportlab():
    from reportlab.pdfgen import canvas
    from app.services.parsers import parse_statement
    output=io.BytesIO();c=canvas.Canvas(output)
    c.drawString(40,730,'10/11/2026 Pagamento Cliente 1.200,00 C')
    c.drawString(40,710,'11/11/2026 Despesa Escritorio 50,00 D')
    c.save()
    result=parse_statement(output.getvalue(),'pdf')
    assert [item['valor_centavos'] for item in result] == [120000,-5000]


def test_mfa_enrollment_and_login_replay_protection(client,login,accounts):
    import time
    h=login('a')
    r=client.post('/auth/mfa/iniciar',json={},headers=h)
    assert r.status_code==200,r.text
    code_secret=parse_qs(urlparse(r.json()['otpauth_uri']).query)['secret'][0]
    now=int(time.time())//30
    confirmed=client.post('/auth/mfa/confirmar',json={'codigo':_code(code_secret,now)},headers=h)
    assert confirmed.status_code==200,confirmed.text
    assert len(confirmed.json()['codigos_recuperacao']) == 8
    assert client.get('/auth/me',headers=h).status_code==401
    step1=client.post('/auth/login',json={'email':'a@exemplo.com','senha':'SegredoForte123!'})
    assert step1.status_code==200 and step1.json()['mfa_required']
    token=step1.json()['mfa_token']
    assert client.get('/auth/me',headers={'Authorization':'Bearer '+token}).status_code==401
    assert client.post('/auth/mfa/validar',json={'token':token,'codigo':_code(code_secret,now)}).status_code==401
    check=client.post('/auth/mfa/validar',json={'token':token,'codigo':_code(code_secret,now+1)})
    assert check.status_code==200,check.text
    assert client.post('/auth/mfa/validar',json={'token':token,'codigo':_code(code_secret,now+1)}).status_code==401
    recover=client.post('/auth/mfa/validar',json={'token':token,'codigo':confirmed.json()['codigos_recuperacao'][0]})
    assert recover.status_code==200,recover.text
    assert client.post('/auth/mfa/validar',json={'token':token,'codigo':confirmed.json()['codigos_recuperacao'][0]}).status_code==401
    auth={'Authorization':'Bearer '+check.json()['access_token']}
    off=client.post('/auth/mfa/desativar',json={'senha':'SegredoForte123!','codigo':confirmed.json()['codigos_recuperacao'][1]},headers=auth)
    assert off.status_code==200,off.text
    assert client.get('/auth/me',headers=auth).status_code==401


def test_concurrent_http_requests_cannot_exceed_limit(client, login, accounts):
    from app.main import app
    with SessionLocal() as db:
        record = db.get(Contador, accounts['a'])
        record.limite_meis=1
        db.commit()
    headers=login('a')
    def create_one(n):
        with TestClient(app) as c:
            return c.post('/api/v1/clientes', json=payload('CNPJ',n), headers=headers).status_code
    with ThreadPoolExecutor(max_workers=2) as ex:
        statuses=list(ex.map(create_one,(123456780010,123456780011)))
    assert sorted(statuses)==[201,409]
    with SessionLocal() as db:
        assert db.scalar(select(func.count(ClienteMEI.id)).where(ClienteMEI.contador_id==accounts['a']))==1


def test_admin_profile_and_monthly_audited(client, login, accounts, payload):
    h=login('a');ad=login('admin')
    profile=client.patch(f'/admin/contadores/{accounts["a"]}/perfil',json={
        'nome_escritorio':'a novo','responsavel':'Responsável','documento':'99011001999970',
        'email':'a@exemplo.com'},headers=ad)
    assert profile.status_code==200,profile.text
    c=client.post('/api/v1/clientes',json=payload,headers=h).json()
    competence=client.put(f'/api/v1/clientes/{c["id"]}/competencias',json={'competencia':'2026-11','faturamento':'200,00'},headers=h)
    assert competence.status_code==200,competence.text
    with SessionLocal() as db:
        names=set(db.scalars(select(Auditoria.acao)).all())
        assert {'contador_perfil_editado','competencia_atualizada'}.issubset(names)


def test_migration_schema_integrity_on_fresh_database(tmp_path):
    import subprocess,sys,os,secrets,base64
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    env=os.environ.copy()
    env['DATABASE_URL']='sqlite:///'+str(tmp_path/'migrated.sqlite3')
    env['JWT_SECRET']=secrets.token_urlsafe(48)
    env['MASTER_KEY']=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    env['COOKIE_SECURE']='false'
    for command in ('upgrade head','check'):
        result=subprocess.run([sys.executable,'-m','alembic',*command.split()],
            cwd=root,env=env,capture_output=True,text=True,timeout=45)
        assert result.returncode==0,(command,result.stdout[-1500:],result.stderr[-1500:])
