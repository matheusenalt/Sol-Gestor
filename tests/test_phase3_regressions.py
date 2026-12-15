from pathlib import Path

from app.models.database import SessionLocal
from app.models.entities import Documento
from app.core.storage import relative_storage_path


def create_client(client, login, payload):
    headers = login('a')
    response = client.post('/api/v1/clientes', json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return headers, response.json()['id']


def test_monthly_notes_and_receipt_download_are_tenant_isolated(client, login, payload):
    h, client_id = create_client(client, login, payload)
    other = login('b')
    endpoint = f'/api/v1/clientes/{client_id}/competencias'
    data = {'competencia': '2026-11', 'faturamento': '1.234,56',
            'observacoes': 'Pendência: comprovar o pagamento do DAS', 'das_enviado': True}
    assert client.put(endpoint, json=data, headers=h).status_code == 200
    row = client.get(endpoint, headers=h).json()[0]
    assert row['observacoes'] == data['observacoes']
    assert row['faturamento_centavos'] == 123456
    assert row['comprovante_url'] is None
    url = f'{endpoint}/2026-11/comprovante'
    assert client.get(url, headers=h).status_code == 404
    uploaded = client.post(url, files={'arquivo': ('das.pdf', b'%PDF-1.4\nexemplo\n', 'application/pdf')}, headers=h)
    assert uploaded.status_code == 200, uploaded.text
    row = client.get(endpoint, headers=h).json()[0]
    assert row['comprovante_anexado'] is True
    assert row['comprovante_url'] == url
    download = client.get(url, headers=h)
    assert download.status_code == 200 and download.content.startswith(b'%PDF-1.4')
    assert client.get(url, headers=other).status_code == 404
    assert client.get(endpoint, headers=other).status_code == 404


def test_document_download_requires_matching_tenant_and_client(client, login, payload, tmp_path):
    h, client_id = create_client(client, login, payload)
    h_other = login('b')
    path = tmp_path / 'teste.xml'
    path.write_bytes(b'<documento>segredo do cliente</documento>')
    # Storage must remain within STORAGE_DIR, not in arbitrary external paths.
    from app.core.config import get_settings
    storage_path = get_settings().storage_dir / 'arquivos' / '1' / str(client_id) / 'doc-test.xml'
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    storage_path.write_bytes(path.read_bytes())
    with SessionLocal() as db:
        db.add(Documento(contador_id=1, cliente_mei_id=client_id,
                         tipo='nfe_xml', nome_arquivo='teste.xml',
                         storage_path=relative_storage_path(storage_path.resolve())))
        db.commit()
    docs = client.get(f'/api/v1/clientes/{client_id}/documentos', headers=h)
    assert docs.status_code == 200 and len(docs.json()) == 1
    download_url = docs.json()[0]['download_url']
    assert client.get(download_url, headers=h).content == path.read_bytes()
    assert client.get(download_url, headers=h_other).status_code == 404
    assert client.get(f'/api/v1/clientes/{client_id}/documentos', headers=h_other).status_code == 404


def test_dashboard_includes_functional_history_and_tools(client, login, payload):
    h, _ = create_client(client, login, payload)
    page = client.get('/dashboard', headers=h)
    assert page.status_code == 200
    assert 'historicoCompetencias' in page.text
    assert 'Observações' in page.text
    assert 'listaDocumentos' in page.text
    assert 'listaTransacoes' in page.text
    assert 'gestao-modelos-documento' in page.text
    from pathlib import Path
    static = Path(__file__).resolve().parents[1] / 'app' / 'static'
    js = (static / 'dashboard.js').read_text()
    assert "if(id==='receipt')await loadHistory()" in js
    assert "if(id==='extrato')await loadTransactions()" in js
    assert 'confirmar_faturamento:true' in js
    assert "observacoes:obs.value" in js
    assert 'form.dataset.linkedClientId' in (static / 'gestao.js').read_text()
