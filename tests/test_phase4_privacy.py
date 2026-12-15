from io import BytesIO
from zipfile import ZipFile
import json

from app.models.database import SessionLocal
from app.models.entities import Contador


PASSWORD='SegredoForte123!'


def create_one(client, login, payload, who='a'):
    h=login(who)
    result=client.post('/api/v1/clientes',json=payload,headers=h)
    assert result.status_code==201,result.text
    return h,result.json()['id']


def test_private_export_requires_password_and_is_tenant_scoped(client,login,payload):
    a,id_a=create_one(client,login,payload)
    b,id_b=create_one(client,login,{**payload,'nome':'Cliente B'},'b')
    url=f'/api/v1/privacidade/clientes/{id_a}/exportar'
    assert client.post(url,json={'senha':'incorreta'},headers=a).status_code==403
    assert client.post(url,json={'senha':PASSWORD},headers=b).status_code==404
    result=client.post(url,json={'senha':PASSWORD},headers=a)
    assert result.status_code==200 and result.headers['cache-control']=='no-store'
    with ZipFile(BytesIO(result.content)) as archive:
        data=json.loads(archive.read('dados.json'))
        assert len(data['clientes_mei'])==1
        assert data['clientes_mei'][0]['id']==id_a
        assert data['clientes_mei'][0]['nome']=='Maria Silva'
    office=client.post('/api/v1/privacidade/escritorio/exportar',json={'senha':PASSWORD},headers=a)
    with ZipFile(BytesIO(office.content)) as archive:
        data=json.loads(archive.read('dados.json'))
        assert data['escritorio']['nome_escritorio']=='a'
        assert 'senha_hash' not in data['escritorio']
        assert all(row['contador_id']==1 for row in data['clientes_mei'])


def test_delete_client_requires_phrase_and_never_deletes_other_tenant(client,login,payload):
    a,id_a=create_one(client,login,payload)
    b=login('b')
    url=f'/api/v1/privacidade/clientes/{id_a}/excluir'
    body={'senha':PASSWORD,'confirmacao':'EXCLUIR CLIENTE'}
    assert client.post(url,json=body,headers=b).status_code==404
    assert client.post(url,json={'senha':PASSWORD,'confirmacao':'quero excluir'},headers=a).status_code==422
    assert client.post(url,json=body,headers=a).status_code==204
    assert client.get(f'/api/v1/clientes/{id_a}',headers=a).status_code==404


def test_delete_office_revokes_login_and_cascades_data(client,login,payload):
    a,id_a=create_one(client,login,payload)
    bad={'senha':PASSWORD,'confirmacao':'EXCLUIR ESCRITORIO'}
    admin=login('admin')
    assert client.post('/api/v1/privacidade/escritorio/excluir',json=bad,headers=admin).status_code==403
    assert client.post('/api/v1/privacidade/escritorio/excluir',json=bad,headers=a).status_code==204
    assert client.get('/auth/me',headers=a).status_code==401
    with SessionLocal() as db:
        assert db.get(Contador,1) is None
    response=client.post('/auth/login',json={'email':'a@exemplo.com','senha':PASSWORD})
    assert response.status_code==401


def test_retention_is_disabled_by_default(client, login):
    h=login('a')
    result=client.get('/api/v1/privacidade/retencao',headers=h)
    assert result.status_code==200
    assert result.json()['exclusao_automatica_habilitada'] is False


def test_export_and_erase_migrated_attachment(client,login,payload):
    from app.core.config import get_settings
    from app.models.entities import Documento
    from app.core.storage import relative_storage_path
    h,cid=create_one(client,login,payload)
    root=get_settings().storage_dir.resolve()
    migrated=root/'migrados'/'documentos'/f'phase4-{cid}.xml'
    migrated.parent.mkdir(parents=True,exist_ok=True)
    migrated.write_bytes(b'<nfedocumento>arquivo legado</nfedocumento>')
    with SessionLocal() as db:
        db.add(Documento(contador_id=1,cliente_mei_id=cid,nome_arquivo='legado.xml',tipo='nfe_xml',
                        storage_path=relative_storage_path(migrated)))
        db.commit()
    response=client.post(f'/api/v1/privacidade/clientes/{cid}/exportar',
                         json={'senha':PASSWORD},headers=h)
    assert response.status_code==200,response.text
    with ZipFile(BytesIO(response.content)) as archive:
        assert any(name.startswith('anexos/migrados/') for name in archive.namelist())
        assert b'arquivo legado' in b''.join(archive.read(name) for name in archive.namelist() if name.endswith('.xml'))
    erased=client.post(f'/api/v1/privacidade/clientes/{cid}/excluir',
                       json={'senha':PASSWORD,'confirmacao':'EXCLUIR CLIENTE'},headers=h)
    assert erased.status_code==204,erased.text
    assert not migrated.exists()
