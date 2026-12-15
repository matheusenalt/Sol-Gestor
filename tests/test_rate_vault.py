import os
import pytest
from cryptography.exceptions import InvalidTag
from app.services.vault import encrypt_blob, decrypt_blob
from app.core.rate_limit import MemoryRateLimiter, public_limiter
from fastapi import HTTPException


def test_vault_round_trip_and_tenant_binding():
    plain=os.urandom(400)
    encoded=encrypt_blob(plain,1,2,3)
    assert plain not in encoded
    assert decrypt_blob(encoded,1,2,3)==plain
    with pytest.raises(InvalidTag):decrypt_blob(encoded,9,2,3)
    with pytest.raises(InvalidTag):decrypt_blob(encoded[:-1]+bytes([encoded[-1]^1]),1,2,3)


def test_public_rate_limit(client):
    from app.routers import public
    for _ in range(public_limiter.limit):
        assert client.get('/api/public/cnpj/abc').status_code==422
    response=client.get('/api/public/cnpj/abc')
    assert response.status_code==429


def test_cookie_csrf_required(client,accounts):
    login=client.post('/auth/login',json={'email':'a@exemplo.com','senha':'SegredoForte123!'})
    assert login.status_code==200
    forbidden=client.post('/api/v1/clientes',json={'nome':'Fulana','tipo_pessoa':'CPF','documento':'90011900300'})
    assert forbidden.status_code==403
    ok=client.post('/api/v1/clientes',json={'nome':'Fulana','tipo_pessoa':'CPF','documento':'90011900300'},headers={'X-CSRF-Token':client.cookies['csrf_token']})
    assert ok.status_code==201,ok.text


def test_web_pages(client):
    for page in ('/','/login','/cadastro'):
        resp=client.get(page)
        assert resp.status_code==200 and '<html' in resp.text
