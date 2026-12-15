from datetime import datetime, timezone
from app.schemas.api import PlanoIn
from app.core.money import to_centavos
from app.core.planos import planos


def test_plan_values_and_naive_brasilia_time_conversion():
    assert planos()['Starter 20'].preco_centavos == 1100
    assert planos()['Scale 500'].preco_centavos == 2200
    assert planos()['Pro 100'].preco_centavos is None
    obj=PlanoIn.model_validate({'plano_nome':'Starter 20', 'limite_meis':20,
        'valor_mensal_reais':'R$ 11,00', 'assinatura_expira_em':'2027-01-01T10:00:00', 'ativo':True})
    assert obj.valor_mensal_centavos == 1100
    assert obj.assinatura_expira_em.isoformat() == '2027-01-01T13:00:00'


def test_admin_plan_rejects_unlisted_plan():
    from pydantic import ValidationError
    import pytest
    with pytest.raises(ValidationError):
        PlanoIn.model_validate({'plano_nome':'Outros','limite_meis':200,'valor_mensal_centavos':15000,
                                'assinatura_expira_em':'2027-01-01T10:00:00Z','ativo':True})


def test_home_prices_link_to_registration_and_ncm_official(client):
    page=client.get('/')
    assert page.status_code==200
    assert 'R$ 11,00' in page.text and 'R$ 22,00' in page.text
    assert 'Contratar' in page.text
    assert '/cadastro?plano=Starter%2020' in page.text
    assert 'https://dfe-portal.svrs.rs.gov.br/CFF/ClassificacaoTributaria' in page.text


def test_admin_form_uses_currency_and_brasilia_label(client, login):
    admin=client.get('/painel-admin',headers=login('admin'))
    assert admin.status_code==200
    assert 'Mensalidade (R$)' in admin.text
    assert 'Validade (Brasília)' in admin.text
    assert 'id="novo"' in admin.text
    js=client.get('/static/admin.js')
    assert js.status_code==200 and 'valor_mensal_reais' in js.text


def test_import_sheet_renders_row_report_html(client, login):
    dash=client.get('/dashboard',headers=login('a'))
    js=client.get('/static/dashboard.js')
    assert 'id="relatorioImportacao"' in dash.text
    assert 'Linha' in js.text and 'Duplicado' in js.text and 'item.motivo' in js.text
