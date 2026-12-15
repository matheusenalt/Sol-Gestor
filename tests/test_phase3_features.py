from app.models.database import SessionLocal
from app.models.entities import Transacao, ClienteMEI, Competencia


def _client(client, login, payload, tenant='a'):
    headers=login(tenant)
    result=client.post('/api/v1/clientes',json=payload,headers=headers)
    assert result.status_code==201,result.text
    return headers,result.json()['id']


def test_gestao_crud_and_cross_tenant(client,login,payload):
    ha,cid=_client(client,login,payload)
    hb=login('b')
    cases=[
      ('servicos',{'cliente_mei_id':cid,'descricao':'Assessoria mensal','cobrado':'100,00','recebido':'0,00'},
       {'cliente_mei_id':cid,'descricao':'Assessoria revisada','cobrado':'150,00','recebido':'25,00'}),
      ('tarefas',{'cliente_mei_id':cid,'titulo':'Enviar DAS'},
       {'cliente_mei_id':cid,'titulo':'Conferir DAS','status':'Concluído'}),
      ('agendamentos',{'cliente_mei_id':cid,'titulo':'Reunião','data':'2026-11-28'},
       {'cliente_mei_id':cid,'titulo':'Reunião ajustada','data':'2026-11-29'}),
      ('modelos-documento',{'nome':'Modelo original','texto':'Olá {{nome}}'},
       {'nome':'Modelo revisado','texto':'Cliente {{nome}}'}),
    ]
    for kind,original,modified in cases:
        base='/api/v1/gestao/'+kind
        created=client.post(base,json=original,headers=ha)
        assert created.status_code==201,(kind,created.text)
        row_id=created.json()['id']
        assert client.put(f'{base}/{row_id}',json=modified,headers=hb).status_code==404
        assert client.delete(f'{base}/{row_id}',headers=hb).status_code==404
        updated=client.put(f'{base}/{row_id}',json=modified,headers=ha)
        assert updated.status_code==200,(kind,updated.text)
        own=client.get(base,headers=ha)
        assert own.status_code==200 and len(own.json())==1
        assert client.get(base,headers=hb).json()==[]
        if kind=='modelos-documento':
            pdf=client.get(f'{base}/{row_id}/pdf?cliente_mei_id={cid}',headers=ha)
            assert pdf.status_code==200 and pdf.content.startswith(b'%PDF')
            assert client.get(f'{base}/{row_id}/pdf?cliente_mei_id={cid}',headers=hb).status_code==404
        assert client.delete(f'{base}/{row_id}',headers=ha).status_code==204
        assert client.get(base,headers=ha).json()==[]


def test_transaction_requires_explicit_confirmation_and_is_idempotent(client,login,payload):
    ha,cid=_client(client,login,payload)
    hb=login('b')
    with SessionLocal() as db:
        tx=Transacao(contador_id=1,cliente_mei_id=cid,data='2026-11-10',descricao='PIX recebido',
                     valor_centavos=15500,origem='csv',hash_linha='phase3-unique-hash')
        db.add(tx);db.commit();txid=tx.id
    base=f'/api/v1/clientes/{cid}/transacoes/{txid}/revisar'
    assert client.post(base,json={'decisao':'receita','competencia':'2026-11'},headers=ha).status_code==422
    assert client.post(base,json={'decisao':'receita','competencia':'2026-11','confirmar_faturamento':True},headers=hb).status_code==404
    assert client.get(f'/api/v1/clientes/{cid}/transacoes',headers=hb).status_code==404
    assert client.get(f'/api/v1/clientes/{cid}/transacoes',headers=ha).json()[0]['revisao_status']=='pendente'
    confirmed={'decisao':'receita','competencia':'2026-11','confirmar_faturamento':True}
    for _ in range(2):
        result=client.post(base,json=confirmed,headers=ha)
        assert result.status_code==200,result.text
    history=client.get(f'/api/v1/clientes/{cid}/competencias',headers=ha).json()
    assert len(history)==1 and history[0]['faturamento_importado_centavos']==15500
    assert client.post(base,json={'decisao':'ignorar'},headers=ha).status_code==200
    history=client.get(f'/api/v1/clientes/{cid}/competencias',headers=ha).json()
    assert history[0]['faturamento_importado_centavos']==0


def test_obligations_and_document_listing_access(client,login,payload):
    ha,cid=_client(client,login,payload)
    hb=login('b')
    uri=f'/api/v1/obrigacoes?cliente_mei_id={cid}&titulo=Conferir%20DAS&vence_em=2026-12-10'
    created=client.post(uri,headers=ha)
    assert created.status_code==201,created.text
    oid=created.json()['id']
    assert len(client.get('/api/v1/obrigacoes',headers=ha).json())==1
    assert client.get('/api/v1/obrigacoes',headers=hb).json()==[]
    assert client.delete(f'/api/v1/obrigacoes/{oid}',headers=hb).status_code==404
    assert client.delete(f'/api/v1/obrigacoes/{oid}',headers=ha).status_code==204
    assert client.get('/api/v1/obrigacoes',headers=ha).json()==[]
    assert client.get(f'/api/v1/clientes/{cid}/documentos',headers=ha).json()==[]
    assert client.get(f'/api/v1/clientes/{cid}/documentos',headers=hb).status_code==404


def test_client_server_pagination_and_ui(client,login,payload):
    ha,cid=_client(client,login,payload)
    p={**payload,'documento':'99011002999914','nome':'Zezinho'}
    assert client.post('/api/v1/clientes',json=p,headers=ha).status_code==201
    one=client.get('/api/v1/clientes?tamanho=1&pagina=1&ordenar=nome_desc',headers=ha)
    two=client.get('/api/v1/clientes?tamanho=1&pagina=2&ordenar=nome_desc',headers=ha)
    assert one.status_code==200 and two.status_code==200
    assert one.headers['X-Total-Count']=='2' and two.headers['X-Total-Count']=='2'
    assert one.json()[0]['nome']=='Zezinho' and two.json()[0]['nome']=='Maria Silva'
    assert client.get('/api/v1/clientes?tamanho=101',headers=ha).status_code==422
    resp=client.get('/dashboard',headers=ha)
    assert resp.status_code==200,resp.text[:1000]
    assert 'aria-selected' in resp.text
    assert 'gestao' in resp.text.lower()
    assert 'Protótipo de interface para validação' not in resp.text
