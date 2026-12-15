import base64
import gzip
import hashlib
import ssl
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.primitives.serialization.pkcs12 import serialize_key_and_certificates
from cryptography.x509.oid import NameOID
from lxml import etree
from app.services.fiscal.nfse_nacional import (
    DS, NfseNacional, assinar_dps, decodificar_xml_fiscal, tls_context_from_pfx,
)
from app.models.database import SessionLocal
from app.models.entities import NotaEmitida, Competencia


@pytest.fixture
def pfx():
    key = rsa.generate_private_key(65537, 2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Sol Teste Homologacao')])
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(timezone.utc) - timedelta(days=1))
        .not_valid_after(datetime.now(timezone.utc) + timedelta(days=30))
        .sign(key, hashes.SHA256()))
    result = serialize_key_and_certificates(b'teste', key, cert, [],
        serialization.BestAvailableEncryption(b'senha-teste'))
    return result, cert


def test_mtls_context_is_in_memory_and_authenticated(pfx, tmp_path, monkeypatch):
    if not hasattr(__import__('os'), 'memfd_create'):
        pytest.skip('Linux memfd necessário')
    monkeypatch.chdir(tmp_path)
    with tls_context_from_pfx(pfx[0], 'senha-teste') as context:
        assert isinstance(context, ssl.SSLContext)
        assert context.minimum_version >= ssl.TLSVersion.TLSv1_2
        assert context.get_ca_certs() is not None
        assert list(tmp_path.iterdir()) == []


def test_dps_signature_verifies_sha256(pfx):
    original = b'<DPS xmlns="http://www.sped.fazenda.gov.br/nfse"><infDPS Id="DPS123"><valor>150.00</valor></infDPS></DPS>'
    signed = assinar_dps(original, pfx[0], 'senha-teste')
    root = etree.fromstring(signed)
    info = root[0]
    signature = root.find(f'{{{DS}}}Signature')
    assert signature is not None
    signed_info = signature.find(f'{{{DS}}}SignedInfo')
    from base64 import b64decode
    pfx[1].public_key().verify(
        b64decode(signature.findtext(f'{{{DS}}}SignatureValue')),
        etree.tostring(signed_info, method='c14n', exclusive=False),
        padding.PKCS1v15(), hashes.SHA256())
    assert signature.find(f'{{{DS}}}SignedInfo/{{{DS}}}Reference').get('URI') == '#DPS123'
    expected = base64.b64encode(hashlib.sha256(etree.tostring(info, method='c14n', exclusive=False)).digest()).decode()
    assert signature.findtext(f'{{{DS}}}SignedInfo/{{{DS}}}Reference/{{{DS}}}DigestValue') == expected
    with pytest.raises(ValueError):
        assinar_dps(signed, pfx[0], 'senha-teste')


def test_gzip_adn_xml_is_decoded_and_bounded():
    xml = b'<NFSe><valor>100</valor></NFSe>'
    payload = {'nfseXmlGZipB64': base64.b64encode(gzip.compress(xml)).decode()}
    assert decodificar_xml_fiscal(payload) == xml
    assert decodificar_xml_fiscal({'nfseXmlGZipB64': base64.b64encode(gzip.compress(b'a' * 10_000_001)).decode()}) is None
    assert decodificar_xml_fiscal({'nfseXmlGZipB64': 'malformado!'}) is None


@pytest.mark.asyncio
async def test_nfse_adn_mock_transport_no_real_request(pfx, monkeypatch):
    recorded = []
    async def handler(request):
        recorded.append((request.method, str(request.url)))
        return httpx.Response(200, json={'nfseXmlGZipB64': base64.b64encode(gzip.compress(b'<NFSe/>')).decode()})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mocked:
        service = NfseNacional(client=mocked)
        from app.core.config import get_settings
        monkeypatch.setattr(get_settings(), 'nfse_adn_habilitado', True)
        result = await service.listar_recebidas('1', '99011001999970', pfx=pfx[0], senha_pfx='senha-teste')
        assert len(result) == 1 and result[0].status == 'importada_pendente'
    assert len(recorded) == 1 and '/DFe/1' in recorded[0][1]
    assert 'producaorestrita' in recorded[0][1]


def test_nfse_disabled_returns_503_before_recording(client, accounts, login):
    with SessionLocal() as db:
        from app.models.entities import ClienteMEI
        db.add(ClienteMEI(contador_id=accounts['a'], nome='S', tipo_pessoa='CNPJ', documento='99011001999970'))
        db.commit()
        cliente_id = db.query(ClienteMEI).filter_by(contador_id=accounts['a']).first().id
    res = client.post('/api/v1/notas/emitir', headers=login('a'), json={
        'cliente_mei_id':cliente_id, 'tipo':'NFS-e', 'referencia':'2026-11',
        'tomador':{}, 'servico':{'valor_centavos':10000}})
    assert res.status_code == 503
    with SessionLocal() as db:
        assert db.query(NotaEmitida).count() == 0


def test_fiscal_notes_never_update_revenue_without_review(client, accounts, login):
    from app.models.entities import ClienteMEI
    with SessionLocal() as db:
        db.add(ClienteMEI(contador_id=accounts['a'], nome='S', tipo_pessoa='CNPJ', documento='99011001999970'))
        db.commit()
        cid = db.query(ClienteMEI).filter_by(contador_id=accounts['a']).first().id
        note = NotaEmitida(contador_id=accounts['a'], cliente_mei_id=cid, provedor='nfse_nacional',
                           status='autorizado', valor_centavos=12500, origem='adn', idempotency_key='my-unique-test',
                           chave_acesso='12345678901234567890123456789012345678901234')
        db.add(note)
        db.commit()
        nid = note.id
        assert db.query(Competencia).count() == 0
    headers = login('a')
    url = f'/api/v1/clientes/{cid}/notas/{nid}/revisar'
    assert client.post(url, headers=headers, json={'decisao':'receita','competencia':'2026-11','confirmar_faturamento':False}).status_code == 422
    assert client.post(url, headers=login('b'), json={'decisao':'receita','competencia':'2026-11','confirmar_faturamento':True}).status_code == 404
    ok = client.post(url, headers=headers, json={'decisao':'receita','competencia':'2026-11','confirmar_faturamento':True})
    assert ok.status_code == 200, ok.text
    assert client.post(url, headers=headers, json={'decisao':'receita','competencia':'2026-11','confirmar_faturamento':True}).status_code == 200
    with SessionLocal() as db:
        comp = db.query(Competencia).filter_by(contador_id=accounts['a'], cliente_mei_id=cid).one()
        assert comp.faturamento_centavos == 0 and comp.faturamento_importado_centavos == 12500
    ignored = client.post(url, headers=headers, json={'decisao':'ignorar', 'confirmar_faturamento':False})
    assert ignored.status_code == 200, ignored.text
    with SessionLocal() as db:
        assert db.query(Competencia).one().faturamento_importado_centavos == 0


def test_invoice_keys_unique_per_tenant(accounts):
    from sqlalchemy.exc import IntegrityError
    from app.models.entities import ClienteMEI
    with SessionLocal() as db:
        db.add(ClienteMEI(contador_id=accounts['a'], nome='S', tipo_pessoa='CNPJ', documento='99011001999970'))
        db.commit()
        cid = db.query(ClienteMEI).first().id
        for _ in range(2):
            db.add(NotaEmitida(contador_id=accounts['a'], cliente_mei_id=cid, provedor='test',
                               status='autorizado', origem='xml', idempotency_key='one'))
        with pytest.raises(IntegrityError):
            db.commit()


def test_ingest_idempotent_and_separate_tenants(accounts):
    from app.models.entities import ClienteMEI
    from app.services.fiscal.ingest import registrar_nota
    with SessionLocal() as db:
        db.add_all([ClienteMEI(contador_id=accounts['a'], nome='A', tipo_pessoa='CNPJ', documento='99011001999970'),
                    ClienteMEI(contador_id=accounts['b'], nome='B', tipo_pessoa='CNPJ', documento='99011001999970')])
        db.commit()
        cids = [(x.contador_id,x.id) for x in db.query(ClienteMEI).all()]
        for tid, cid in cids:
            _, created = registrar_nota(db, contador_id=tid, cliente_id=cid,
                chave_acesso='1'*44, competencia='2026-11', valor_centavos=10000, origem='adn', status='importada_pendente')
            assert created
            _, again = registrar_nota(db, contador_id=tid, cliente_id=cid,
                chave_acesso='1'*44, competencia='2026-11', valor_centavos=10000, origem='adn', status='importada_pendente')
            assert not again
        db.commit()
        assert db.query(NotaEmitida).count() == 2
        assert db.query(Competencia).count() == 0
