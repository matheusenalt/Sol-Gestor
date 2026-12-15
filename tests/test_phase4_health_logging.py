import importlib
import json
from unittest.mock import MagicMock
from app.core.logging_safe import safe_path


def test_health_queries_database_and_can_fail_closed(client, monkeypatch):
    result=client.get('/health')
    assert result.status_code==200 and result.json()['database']=='ok'
    from app.models import database
    class BrokenDB:
        def __enter__(self):
            raise __import__('sqlalchemy').exc.OperationalError('SELECT 1', {}, Exception('simulated failure'))
        def __exit__(self,*args):
            return False
    monkeypatch.setattr(database,'SessionLocal',lambda:BrokenDB())
    failed=client.get('/health')
    assert failed.status_code==503
    assert failed.json()['detail']=='Banco de dados indisponível'


def test_safe_access_route_has_no_full_identifier(client, caplog):
    assert safe_path('/api/public/cnpj/99011001999970') == '/api/public/cnpj/:documento'
    assert safe_path('/api/v1/clientes/177/documentos/3') == '/api/v1/clientes/:id/documentos/:id'
    assert '?x=senha' not in safe_path('/api/v1/clientes/177?x=senha')
