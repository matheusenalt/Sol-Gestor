import sqlite3
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from app.core.config import get_settings
from app.core.rate_limit import email_login_limiter
from app.models.database import SessionLocal
from app.models.entities import Auditoria, Contador, PasswordReset, utcnow
from app.main import app


def test_security_headers_and_csp(client):
    for endpoint in ('/','/login','/dashboard'):
        response=client.get(endpoint)
        assert 'unsafe-inline' not in response.headers['content-security-policy']
        assert response.headers['x-content-type-options']=='nosniff'
        assert response.headers['x-frame-options']=='DENY'
        assert response.headers['referrer-policy']=='strict-origin-when-cross-origin'
    assert client.get('/docs').status_code == 404
    assert client.get('/openapi.json').status_code == 404
    for page in ['/', '/dashboard','/painel-admin']:
        # HTML templates contain external scripts only; no inline handlers
        content=(Path(__file__).resolve().parents[1]/('app/templates/index.html' if page=='/' else 'app/templates/dashboard.html' if page=='/dashboard' else 'app/templates/admin.html')).read_text()
        assert '<script>' not in content and ' onclick=' not in content and ' style=' not in content


def test_cross_origin_cookie_json_blocked(client,login,payload):
    headers={**login('a'), 'Origin':'https://malicioso.example'}
    response=client.post('/api/v1/clientes',json=payload,headers=headers)
    assert response.status_code==403


def test_progressive_email_login_block(client):
    for _ in range(5):
        assert client.post('/auth/login',json={'email':'ataque@exemplo.com','senha':'SenhaErrada1234'}).status_code==401
    response=client.post('/auth/login',json={'email':'ataque@exemplo.com','senha':'SenhaErrada1234'})
    assert response.status_code==429
    assert 'Retry-After' in response.headers


def test_token_revoked_after_logout(client,login):
    headers=login('a')
    assert client.get('/auth/me',headers=headers).status_code==200
    assert client.post('/auth/logout',headers=headers).status_code==204
    assert client.get('/auth/me',headers=headers).status_code==401


def test_change_password_revokes_existing_token(client,login):
    headers=login('a')
    result=client.post('/auth/alterar-senha',json={'senha_atual':'SegredoForte123!', 'nova_senha':'NovaSenhaForte123!'},headers=headers)
    assert result.status_code==204,result.text
    assert client.get('/auth/me',headers=headers).status_code==401
    assert client.post('/auth/login',json={'email':'a@exemplo.com','senha':'NovaSenhaForte123!'}).status_code==200


def test_password_reset_one_time_and_audit(client,accounts):
    links=[]
    config=get_settings()
    with patch.object(config,'smtp_host','smtp.example.com'), patch.object(config,'smtp_sender','naoresponda@example.com'),\
         patch('app.routers.auth.send_password_reset',side_effect=lambda email,url:links.append(url)):
        response=client.post('/auth/recuperar-senha',json={'email':'a@exemplo.com'})
        assert response.status_code==202
        no_email=client.post('/auth/recuperar-senha',json={'email':'desconhecido@example.com'})
        assert response.json()==no_email.json()
    token=parse_qs(urlsplit(links[0]).query)['token'][0]
    with SessionLocal() as db:
        record=db.query(PasswordReset).one()
        assert token not in record.token_hash
        account=db.get(Contador,accounts['a'])
        old_version=account.token_version
    result=client.post('/auth/redefinir-senha',json={'token':token,'nova_senha':'AlteradaForte123!'})
    assert result.status_code==200,result.text
    assert client.post('/auth/redefinir-senha',json={'token':token,'nova_senha':'AlteradaForte123!'}).status_code==422
    with SessionLocal() as db:
        assert db.get(Contador,accounts['a']).token_version==old_version+1
        assert db.query(Auditoria).filter_by(acao='senha_redefinida').count()==1


def test_expired_reset_rejected(client,accounts):
    from app.models.entities import PasswordReset
    import hashlib
    token='t'*42
    with SessionLocal() as db:
        db.add(PasswordReset(contador_id=accounts['a'],token_hash=hashlib.sha256(token.encode()).hexdigest(),
                 expira_em=utcnow()-timedelta(minutes=1)))
        db.commit()
    assert client.post('/auth/redefinir-senha',json={'token':token,'nova_senha':'SenhaNovaForte123!'}).status_code==422


def test_client_and_admin_audit(client,login,payload,accounts):
    ha=login('a');admin=login('admin')
    id=client.post('/api/v1/clientes',json=payload,headers=ha).json()['id']
    assert client.put(f'/api/v1/clientes/{id}',json=payload,headers=ha).status_code==200
    assert client.patch(f"/admin/contadores/{accounts['a']}/acesso?ativo=true",headers=admin).status_code==200
    assert client.delete(f'/api/v1/clientes/{id}',headers=ha).status_code==204
    with SessionLocal() as db:
        actions={x.acao for x in db.query(Auditoria).all()}
    assert {'cliente_criado','cliente_editado','cliente_excluido','acesso_alterado','login_sucesso'} <= actions


def test_mfa_flag_blocks_login_until_verified(client,accounts):
    with SessionLocal() as db:
        account=db.get(Contador,accounts['a'])
        account.mfa_enabled=True
        db.commit()
    assert client.post('/auth/login',json={'email':'a@exemplo.com','senha':'SegredoForte123!'}).status_code == 403


def test_pdf_extraction_uses_pypdf():
    import io
    from reportlab.pdfgen import canvas
    from app.services.parsers import parse_statement
    stream=io.BytesIO()
    pdf=canvas.Canvas(stream)
    pdf.drawString(40,760,'15/11/2026 TRANSFERENCIA RECEBIDA 1.234,56 C')
    pdf.save()
    result=parse_statement(stream.getvalue(),'pdf')
    assert result == [{'data':'2026-11-15','descricao':'TRANSFERENCIA RECEBIDA','valor_centavos':123456}]


def test_strict_host_and_hsts(client):
    assert client.get('/',headers={'Host':'site-desconhecido.example'}).status_code==400
    config=get_settings()
    with patch.object(config,'cookie_secure', True):
        assert 'max-age=' in client.get('/').headers['strict-transport-security']


def test_recovery_web_page(client):
    assert 'Recuperar acesso' in client.get('/recuperar-senha').text
    assert '/static/reset.js' in client.get('/recuperar-senha?token=demo').text


def test_audit_for_uploads(client,login,payload):
    h=login('a')
    cid=client.post('/api/v1/clientes',json=payload,headers=h).json()['id']
    data=b'<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe><infNFe><ide><nNF>5</nNF></ide><emit><xNome>Empresa</xNome><CNPJ>99011001999970</CNPJ></emit><total><ICMSTot><vNF>123.45</vNF></ICMSTot></total></infNFe></NFe></nfeProc>'
    result=client.post(f'/api/v1/clientes/{cid}/importar-xml',files={'arquivo':('nota.xml',data,'application/xml')},headers=h)
    assert result.status_code==200,result.text
    statement=client.post(f'/api/v1/clientes/{cid}/importar-extrato',files={'arquivo':('extrato.csv',b'data;descricao;valor\n15/11/2026;TRANSFERENCIA;12,50\n','text/csv')},headers=h)
    assert statement.status_code==200,statement.text
    with SessionLocal() as db:
        actions={a.acao for a in db.query(Auditoria).all()}
    assert {'xml_importado','extrato_importado'}<=actions
