from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / 'app' / 'templates'
STATIC = ROOT / 'app' / 'static'


def test_templates_obey_strict_csp_without_inline_code():
    for template in TEMPLATES.glob('*.html'):
        content = template.read_text(encoding='utf-8')
        assert not re.search(r'\bon[a-z]{3,}\s*=', content, flags=re.I), template.name
        assert not re.search(r'\bstyle\s*=', content, flags=re.I), template.name
        for match in re.finditer(r'<script\b([^>]*)>(.*?)</script\s*>', content, flags=re.I | re.S):
            assert re.search(r'\bsrc=["\']/static/[\w./-]+["\']', match.group(1)), template.name
            assert not match.group(2).strip(), template.name
        for tag in re.findall(r'<link\b[^>]*>', content, flags=re.I):
            if re.search(r'rel=["\']stylesheet["\']', tag, re.I):
                assert '/static/' in tag, (template.name, tag)


def test_static_theme_assets_are_self_hosted_and_served(client):
    for asset in ('tailwind.css','theme.css','app.js','vendor/lucide-sprite.svg'):
        response = client.get('/static/' + asset)
        assert response.status_code == 200, asset
        assert response.content, asset
    assert 'tailwindcss v4.1.10' in (STATIC/'tailwind.css').read_text(encoding='utf8')
    assert 'bg-zinc-950' in (STATIC/'tailwind.css').read_text(encoding='utf8')
    assert '<svg' in (STATIC/'vendor/lucide-sprite.svg').read_text(encoding='utf8')


def test_dashboard_has_office_a1_procuracao_and_note_review(client, login):
    response = client.get('/dashboard', headers=login('a'))
    assert response.status_code == 200
    for marker in ('id="office-a1"', 'id="officeCertList"', 'id="procuracao"',
                   'id="listaNotas"', 'id="mobileSideToggle"', 'aria-controls="sideNav"',
                   'role="tablist"', 'aria-selected="true"'):
        assert marker in response.text
    assert 'Não valida procuração oficialmente' in response.text or 'NÃO valida procuração oficialmente' in response.text


def test_dialogs_keyboard_and_money_review_without_native_confirm():
    app_js=(STATIC/'app.js').read_text(encoding='utf8')
    dashboard_js=(STATIC/'dashboard.js').read_text(encoding='utf8')
    management_js=(STATIC/'gestao.js').read_text(encoding='utf8')
    assert 'dlg.showModal()' in app_js and 'dlg.addEventListener(\'close\',finish' in app_js
    assert 'aria-expanded' in app_js and 'ArrowRight' in app_js
    assert 'solConfirm(' in dashboard_js and 'solConfirm(' in management_js
    for text in (app_js, dashboard_js, management_js):
        assert not re.search(r'\b(?:window\.)?confirm\(',text)
        assert not re.search(r'\b(?:window\.)?prompt\(',text)
    assert 'confirmar_faturamento:true' in dashboard_js


def test_home_public_tools_render_fields_instead_of_raw_json(client):
    page=client.get('/')
    assert page.status_code==200
    assert 'id="resultado"' in page.text and '<pre id="resultado"' not in page.text
    js=client.get('/static/home.js')
    assert js.status_code==200
    assert 'Razão social' in js.text and 'CNAE principal' in js.text
    assert 'result.orientacao' in js.text and 'textContent' in js.text
    assert 'innerHTML' not in js.text
