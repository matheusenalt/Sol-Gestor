from html.parser import HTMLParser
from pathlib import Path
from app.models.database import SessionLocal
from app.models.entities import CertificadoEscritorio, utcnow
from datetime import timedelta

ROOT = Path(__file__).resolve().parents[1]


class CspScanner(HTMLParser):
    def __init__(self):
        super().__init__()
        self.violations = []

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        if tag.lower() == 'script' and 'src' not in props:
            self.violations.append('script inline')
        if tag.lower() == 'style':
            self.violations.append('style inline')
        for name, value in attrs:
            if name == 'style' or (name.startswith('on') and name not in ('once',)):
                self.violations.append(f'atributo {name}')
        if tag.lower() in {'script', 'img', 'link'}:
            url = props.get('src') or props.get('href') or ''
            if url.startswith(('http://', 'https://', '//')):
                self.violations.append('recurso externo')


def test_all_templates_are_csp_safe_and_self_hosted():
    for file in (ROOT / 'app' / 'templates').glob('*.html'):
        parser = CspScanner()
        parser.feed(file.read_text(encoding='utf-8'))
        assert parser.violations == [], (file.name, parser.violations)


def test_compiled_local_css_and_mobile_accessibility(client, login):
    page = client.get('/dashboard', headers=login('a'))
    assert page.status_code == 200
    assert '/static/tailwind.css' in page.text
    assert '/static/theme.css' in page.text
    assert 'aria-controls="sideNav"' in page.text
    assert 'id="mobileSideToggle"' in page.text
    assert 'Pular para o conteúdo' in page.text
    css = client.get('/static/tailwind.css')
    assert css.status_code == 200
    assert '.bg-zinc-50' in css.text
    assert '.border-zinc-200' in css.text
    js = client.get('/static/app.js')
    assert js.status_code == 200
    assert 'aria-expanded' in js.text
    assert "event.key==='Escape'" in js.text


def test_dashboard_includes_office_a1_and_upcoming_obligation(client, accounts, login):
    from app.models.entities import Obrigacao, ClienteMEI
    from app.core.time_br import hoje_br
    with SessionLocal() as db:
        db.add(CertificadoEscritorio(contador_id=accounts['a'], nome_arquivo='escritorio.pfx',
            titular_documento='99011001999970', storage_path='a1/mock.aesgcm',
            expira_em=utcnow() + timedelta(days=12)))
        cl = ClienteMEI(contador_id=accounts['a'], nome='Cliente de teste', tipo_pessoa='CNPJ', documento='99011001999970')
        db.add(cl)
        db.flush()
        db.add(Obrigacao(contador_id=accounts['a'], cliente_mei_id=cl.id, titulo='Entregar documentos de exemplo', vence_em=hoje_br()+timedelta(days=3)))
        db.commit()
    page = client.get('/dashboard', headers=login('a'))
    assert page.status_code == 200
    assert 'Entregar documentos de exemplo' in page.text
    assert 'Certificados A1 em atenção' in page.text
    assert 'cert_count' not in page.text
    assert '<strong>1</strong>' in page.text
