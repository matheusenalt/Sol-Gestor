from io import BytesIO
from PIL import Image

def test_home_and_styles_load(client):
    homepage = client.get('/')
    assert homepage.status_code == 200
    assert 'Ferramentas gratuitas' in homepage.text
    assert 'theme.css' in homepage.text
    style = client.get('/static/theme.css')
    assert style.status_code == 200 and '#f1a502' in style.text


def test_account_web_dashboard_renders(client):
    response = client.post('/login', data={'email': 'a@exemplo.com', 'senha': 'SegredoForte123!'}, follow_redirects=True)
    assert response.status_code == 200
    assert 'Gestão mensal e documentos' in response.text
    assert 'Clientes e importação' in response.text


def test_public_signup_form_has_actual_plan_choices(client):
    response = client.get('/cadastro?plano=Pro%20100')
    assert response.status_code == 200
    assert 'Pro 100' in response.text
    assert 'Solicitar acesso' in response.text


def test_brand_uses_local_demo_icon(client):
    page = client.get('/')
    assert '/static/sol-logo-demo.png' in page.text
    icon = client.get('/static/sol-logo-demo.png')
    assert icon.status_code == 200
    assert icon.headers['content-type'] == 'image/png'
    with Image.open(BytesIO(icon.content)) as image:
        assert image.format == "PNG" and image.size == (192, 192)


def test_nfse_integration_is_disabled_until_homologation():
    import asyncio
    import pytest
    from fastapi import HTTPException
    from app.services.fiscal_api import emitir_nota

    for tipo in ('NFS-e', 'NF-e'):
        with pytest.raises(HTTPException) as error:
            asyncio.run(emitir_nota({'tipo': tipo}, 'test-idempotency'))
        assert error.value.status_code == 503
