from datetime import timedelta
from sqlalchemy import select
from app.models.database import SessionLocal
from app.models.entities import Contador, Auditoria, utcnow


def test_admin_apply_access_is_explicit_and_audited(client, accounts, login):
    endpoint = f'/admin/contadores/{accounts["a"]}/acesso'
    admin = login('admin')
    previous_token = login('a')
    denied = client.patch(endpoint + '?ativo=false', headers=login('b'))
    assert denied.status_code == 403
    disabled = client.patch(endpoint + '?ativo=false', headers=admin)
    assert disabled.status_code == 200 and disabled.json()['ativo'] is False
    with SessionLocal() as db:
        assert db.get(Contador, accounts['a']).ativo is False
        assert db.scalar(select(Auditoria).where(
            Auditoria.contador_id == accounts['admin'],
            Auditoria.acao == 'acesso_alterado')) is not None
    assert client.get('/dashboard', headers=previous_token).status_code in (401, 403)
    enabled = client.patch(endpoint + '?ativo=true', headers=admin)
    assert enabled.status_code == 200 and enabled.json()['ativo'] is True
    js = client.get('/static/admin.js').text
    assert "ativo='+a.checked" in js
    assert "ativo='+(!a.checked)" not in js
    assert 'Aplicar acesso' in client.get('/painel-admin', headers=admin).text


def test_expired_account_remains_blocked_even_if_active(client, accounts, login):
    token = login('a')
    with SessionLocal() as db:
        office = db.get(Contador, accounts['a'])
        office.ativo = True
        office.assinatura_expira_em = utcnow() - timedelta(days=1)
        db.commit()
    response = client.get('/dashboard', headers=token)
    assert response.status_code in (401, 403)


def test_public_ncm_is_descriptive_without_auto_cst(client, monkeypatch):
    import app.services.cnpj_tributario as module

    async def fake_query(_path):
        return {'codigo': '01012100', 'descricao': 'Cavalos reprodutores'}

    monkeypatch.setattr(module, '_query', fake_query)
    result = client.get('/api/public/ncm/01012100')
    assert result.status_code == 200
    data = result.json()
    assert data['resultados'][0]['codigo'] == '01012100'
    assert data['cst'] is None
    assert data['cClassTrib'] is None
    assert data['classificacao_automatica'] is False
