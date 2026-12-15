from base64 import urlsafe_b64encode

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings


def settings(**kwargs):
    return Settings(_env_file=None, demo_mode=True, jwt_secret="t" * 32,
                    master_key=urlsafe_b64encode(bytes(32)).decode(), **kwargs)


@pytest.mark.parametrize("options", [
    {"smtp_host": "example.invalid"},
    {"nfe_habilitada": True},
    {"public_base_url": "https://example.invalid"},
    {"database_url": "postgresql://example.invalid/teste"},
])
def test_demo_recusa_integracoes(options):
    with pytest.raises(ValidationError):
        settings(**options)


@pytest.mark.asyncio
async def test_consultas_externas_desativadas(monkeypatch):
    from app.main import create_app
    monkeypatch.setattr("app.main.get_settings", lambda: settings())
    monkeypatch.setattr("app.routers.public.get_settings", lambda: settings())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://localhost:8000") as client:
        for url in ("/api/public/cnpj/00000000000000", "/api/public/ncm/00000000"):
            response = await client.get(url)
            assert response.status_code == 503
