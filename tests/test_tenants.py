from datetime import timedelta
from app.models.database import SessionLocal
from app.models.entities import Contador, utcnow


def test_tenant_isolation(client,login,payload):
    a=login('a'); b=login('b')
    create=client.post('/api/v1/clientes',json=payload,headers=a)
    assert create.status_code==201,create.text
    cid=create.json()['id']
    assert len(client.get('/api/v1/clientes',headers=a).json())==1
    assert client.get('/api/v1/clientes',headers=b).json()==[]
    assert client.get(f'/api/v1/clientes/{cid}',headers=b).status_code==404
    assert client.put(f'/api/v1/clientes/{cid}',json=payload,headers=b).status_code==404
    assert client.delete(f'/api/v1/clientes/{cid}',headers=b).status_code==404
    assert client.put(f'/api/v1/clientes/{cid}/competencias',json={'competencia':'2026-11','faturamento':'10,00'},headers=b).status_code==404


def test_account_inactive_and_expired(client,login,accounts):
    ha=login('a')
    with SessionLocal() as db:
        user=db.get(Contador,accounts['a']);user.ativo=False;db.commit()
    assert client.get('/api/v1/clientes',headers=ha).status_code==403
    with SessionLocal() as db:
        user=db.get(Contador,accounts['a']);user.ativo=True;user.assinatura_expira_em=utcnow()-timedelta(seconds=3);db.commit()
    assert client.get('/api/v1/clientes',headers=ha).status_code==403
    assert client.post('/auth/login',json={'email':'a@exemplo.com','senha':'SegredoForte123!'}).status_code==403


def test_plan_limit_and_duplicate(client,login,payload):
    h=login('a')
    r=client.post('/api/v1/clientes',json=payload,headers=h)
    assert r.status_code==201,r.text
    assert client.post('/api/v1/clientes',json=payload,headers=h).status_code==409
    other={**payload,'documento':'99011002999914','nome':'Outro Cliente'}
    assert client.post('/api/v1/clientes',json=other,headers=h).status_code==201
    third={**payload,'tipo_pessoa':'CPF','documento':'90011900300','nome':'Pessoa Física'}
    assert client.post('/api/v1/clientes',json=third,headers=h).status_code==201
    fourth={**payload,'documento':'99011004999903','nome':'Mais um MEI'}
    assert client.post('/api/v1/clientes',json=fourth,headers=h).status_code==409


def test_admin_only_and_metrics(client,login,accounts,payload):
    assert client.get('/admin/metricas',headers=login('a')).status_code==403
    admin=login('admin')
    assert client.get('/admin/metricas',headers=admin).status_code==200
    created=client.post('/api/v1/clientes',json=payload,headers=login('a'))
    assert created.status_code==201
    assert client.get('/admin/metricas',headers=admin).json()['total_meis']==1
    result=client.patch(f"/admin/contadores/{accounts['a']}/acesso?ativo=false",headers=admin)
    assert result.status_code==200
    assert client.get('/api/v1/clientes',headers=login('admin')).status_code==200


def test_monthly_alert_and_pdf(client,login,payload):
    h=login('a')
    id=client.post('/api/v1/clientes',json=payload,headers=h).json()['id']
    response=client.put(f'/api/v1/clientes/{id}/competencias',json={'competencia':'2026-11','faturamento':'65.000,00','das_enviado':True},headers=h)
    assert response.status_code==200,response.text
    assert response.json()['alerta_80_por_cento'] is True
    result=client.get('/api/v1/relatorios/mensal.pdf?competencia=2026-11',headers=h)
    assert result.status_code==200 and result.content.startswith(b'%PDF')
