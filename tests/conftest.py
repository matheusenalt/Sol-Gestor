import base64
import os

# A suíte herdada usa adaptadores de teste. A demonstração inicia em modo local.
os.environ.setdefault("DEMO_MODE", "false")
import secrets
import tempfile
from datetime import timedelta
from pathlib import Path

os.environ['DATABASE_URL'] = 'sqlite:///' + str(Path(tempfile.mkdtemp(prefix='saas-tests-')) / 'test.db')
os.environ['JWT_SECRET'] = secrets.token_urlsafe(48)
os.environ['MASTER_KEY'] = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
os.environ['COOKIE_SECURE'] = 'false'
os.environ['STORAGE_DIR'] = tempfile.mkdtemp(prefix='saas-vault-')

import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.models.database import Base, engine, SessionLocal
from app.models.entities import Contador, utcnow
from app.core.security import hash_password


@pytest.fixture
def accounts():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        ids = {}
        for name, admin in (('a',False),('b',False),('admin',True)):
            acc = Contador(nome_escritorio=name, responsavel='Responsável', documento='99011001999970',
                email=f'{name}@exemplo.com', senha_hash=hash_password('SegredoForte123!'),
                plano_nome='Starter 20', limite_meis=2, valor_mensal_centavos=10000,
                assinatura_expira_em=utcnow()+timedelta(days=5), ativo=True, is_superadmin=admin)
            db.add(acc)
            db.flush()
            ids[name] = acc.id
        db.commit()
    return ids


@pytest.fixture
def client(accounts):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def login(client):
    def _login(name: str):
        with TestClient(app) as session:
            result = session.post('/auth/login', json={'email':f'{name}@exemplo.com','senha':'SegredoForte123!'})
            assert result.status_code == 200, result.text
            token = result.json()['access_token']
            return {'Authorization': f'Bearer {token}'}
    return _login


@pytest.fixture
def payload():
    return {'nome':'Maria Silva','tipo_pessoa':'CNPJ','documento':'99011001999970',
            'razao_social':'Maria Silva Serviços','honorarios':'100,75'}


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    from app.core.rate_limit import public_limiter, auth_limiter, email_login_limiter
    public_limiter._hits.clear()
    auth_limiter._hits.clear()
    email_login_limiter._failures.clear()
