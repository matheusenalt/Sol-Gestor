import os
import subprocess
import sys
from pathlib import Path

from app.core.db_lock import lock_contador
from app.models.database import SessionLocal
from app.routers.admin import summary
from app.services import cnpj_tributario


def test_admin_summary_aggregation_and_counts(client,login,payload,accounts):
    ha=login('a'); hb=login('b'); hadmin=login('admin')
    assert client.post('/api/v1/clientes',json=payload,headers=ha).status_code==201
    assert client.post('/api/v1/clientes',json={**payload,'nome':'Maria B'},headers=hb).status_code==201
    data=client.get('/admin/metricas',headers=hadmin).json()
    assert data['total_meis']==2 and data['contadores_ativos']==2
    rows=client.get('/admin/contadores',headers=hadmin).json()
    assert len(rows)==2 and all(x['total_clientes']==1 for x in rows)


def test_migrations_are_current_with_models(tmp_path):
    dbfile=tmp_path/'migration.sqlite3'
    env=os.environ.copy(); env['DATABASE_URL']='sqlite:///'+str(dbfile)
    project_root=Path(__file__).resolve().parents[1]
    for args in ([sys.executable,'-m','alembic','upgrade','head'],
                 [sys.executable,'-m','alembic','check']):
        p=subprocess.run(args,cwd=project_root,env=env,text=True,capture_output=True,timeout=45)
        assert p.returncode==0,(p.stdout,p.stderr)
    import sqlite3
    with sqlite3.connect(dbfile) as db:
        cols={x[1] for x in db.execute('PRAGMA table_info(transacoes)')}
        assert {'revisao_status','competencia_confirmada'} <= cols
        for table in ('transacoes','documentos','servicos','tarefas','agendamentos',
                      'obrigacoes','certificados_a1','notas_emitidas'):
            indexes={x[1] for x in db.execute(f'PRAGMA index_list({table})')}
            assert f'ix_{table}_contador_cliente' in indexes


def test_cache_ttl_and_copy_isolation(monkeypatch):
    from app.core.config import get_settings
    settings=get_settings()
    monkeypatch.setattr(settings,'public_cache_ttl_sec',10)
    cnpj_tributario._cache.clear()
    calls=[]
    class FakeResp:
        status_code=200
        def raise_for_status(self): pass
        def json(self): return {'data':['a']}
    class FakeClient:
        def __init__(self,*args,**kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        async def get(self,*args,**kwargs):
            calls.append(1)
            return FakeResp()
    clock=[100.]
    monkeypatch.setattr(cnpj_tributario,'monotonic',lambda:clock[0])
    monkeypatch.setattr(cnpj_tributario.httpx,'AsyncClient',FakeClient)
    import asyncio
    first=asyncio.run(cnpj_tributario._query('/ncm/v1/12345678'))
    first['data'].append('mutated')
    assert asyncio.run(cnpj_tributario._query('/ncm/v1/12345678'))=={'data':['a']}
    assert len(calls)==1
    clock[0]=111.
    assert asyncio.run(cnpj_tributario._query('/ncm/v1/12345678'))=={'data':['a']}
    assert len(calls)==2
    cnpj_tributario._cache.clear()


def test_sqlite_counter_lock(accounts):
    with SessionLocal() as db:
        item=lock_contador(db,accounts['a'])
        assert item.id == accounts['a']
        db.rollback()


def test_health_checks_database(client,accounts,monkeypatch):
    response=client.get('/health')
    assert response.status_code==200 and response.json()['database']=='ok'
    import app.models.database as database
    class BrokenSession:
        def __enter__(self): raise __import__('sqlalchemy').exc.OperationalError('SELECT 1',{},Exception('unavailable'))
        def __exit__(self,*args): pass
    monkeypatch.setattr(database,'SessionLocal',lambda:BrokenSession())
    bad=client.get('/health')
    assert bad.status_code==503 and bad.json()['detail']=='Banco de dados indisponível'


def test_redis_rate_limit_backend_is_pluggable(monkeypatch):
    from app.core import rate_limit
    from app.core.config import get_settings
    settings=get_settings()
    monkeypatch.setattr(settings,'redis_rate_limit_url',__import__('pydantic').SecretStr('redis://localhost:6379/0'))
    values=[]
    class FakeRedis:
        def eval(self,*args):
            values.append(args)
            return len(values)
    monkeypatch.setattr(rate_limit,'_redis_client',lambda url:FakeRedis())
    limiter=rate_limit.MemoryRateLimiter(limit=1)
    rate_limit._enforce_ip('1.2.3.4:test',limiter)
    from fastapi import HTTPException
    with __import__('pytest').raises(HTTPException) as caught:
        rate_limit._enforce_ip('1.2.3.4:test',limiter)
    assert caught.value.status_code==429
    assert '1.2.3.4' not in values[0][2]
