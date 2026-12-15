import base64
import gzip
import hashlib
import os
import re
import ssl
from contextlib import contextmanager
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.serialization.pkcs12 import load_key_and_certificates
from lxml import etree
import httpx
from app.core.config import get_settings
from app.services.fiscal.base import ProvedorIndisponivel, RejeicaoFiscal, ResultadoFiscal

# Fontes oficiais: https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual
# https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/apis-prod-restrita-e-producao
# Sem XSD oficial, campo JSON homologado e autorização verificada, a emissão permanece bloqueada.

BASES = {
    'producao_restrita': ('https://sefin.producaorestrita.nfse.gov.br', 'https://adn.producaorestrita.nfse.gov.br'),
    'producao': ('https://sefin.nfse.gov.br', 'https://adn.nfse.gov.br'),
}
DS = 'http://www.w3.org/2000/09/xmldsig#'
C14N = 'http://www.w3.org/TR/2001/REC-xml-c14n-20010315'
DIGEST = DS + 'sha256'
SIG = 'http://www.w3.org/2001/04/xmldsig-more#rsa-sha256'


def _valid_pfx(pfx: bytes, password: str):
    key, cert, _ = load_key_and_certificates(pfx, password.encode() if password else None)
    if key is None or cert is None:
        raise ValueError('Certificado digital A1 inválido')
    return key, cert


@contextmanager
def tls_context_from_pfx(pfx: bytes, password: str):
    """Linux-only: key/certificate stay on RAM-only anonymous file descriptors."""
    if not hasattr(os, 'memfd_create') or not Path('/proc/self/fd').exists():
        raise ProvedorIndisponivel('mTLS A1 sem disco exige Linux com memfd')
    key, cert = _valid_pfx(pfx, password)
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    fd_cert = os.memfd_create('sol-mtls-cert', flags=0)
    fd_key = os.memfd_create('sol-mtls-key', flags=0)
    try:
        os.write(fd_cert, cert_pem)
        os.write(fd_key, key_pem)
        os.lseek(fd_cert, 0, 0)
        os.lseek(fd_key, 0, 0)
        context = ssl.create_default_context(purpose=ssl.Purpose.SERVER_AUTH)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(f'/proc/self/fd/{fd_cert}', f'/proc/self/fd/{fd_key}')
        yield context
    finally:
        os.close(fd_cert)
        os.close(fd_key)


def validar_dps(xml: bytes, xsd_path: Path):
    if not xsd_path.is_file():
        raise ProvedorIndisponivel('XSD oficial de DPS não configurado')
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, load_dtd=False)
    root = etree.fromstring(xml, parser=parser)
    if etree.QName(root).localname != 'DPS':
        raise ValueError('Documento deve conter raiz DPS')
    schema = etree.XMLSchema(etree.parse(str(xsd_path), parser=parser))
    if not schema.validate(root):
        raise ValueError('XML DPS não atende o esquema XSD configurado')
    return root


def assinar_dps(xml: bytes, pfx: bytes, password: str) -> bytes:
    """XMLDSig enveloped/c14n RSA-SHA256. Validar assinatura e schema no ambiente oficial antes de usar."""
    key, cert = _valid_pfx(pfx, password)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, load_dtd=False)
    root = etree.fromstring(xml, parser=parser)
    if etree.QName(root).localname != 'DPS':
        raise ValueError('Raiz DPS obrigatória')
    info = next((e for e in root if etree.QName(e).localname == 'infDPS'), None)
    if info is None or not info.get('Id') or not re.fullmatch(r'[A-Za-z0-9_\-]{1,100}', info.get('Id')):
        raise ValueError('DPS requer infDPS com Id')
    if any(etree.QName(e).localname == 'Signature' for e in root):
        raise ValueError('XML DPS já assinado')
    signature = etree.Element(f'{{{DS}}}Signature', nsmap={'ds': DS})
    root.append(signature)
    signed_info = etree.SubElement(signature, f'{{{DS}}}SignedInfo')
    etree.SubElement(signed_info, f'{{{DS}}}CanonicalizationMethod', Algorithm=C14N)
    etree.SubElement(signed_info, f'{{{DS}}}SignatureMethod', Algorithm=SIG)
    reference = etree.SubElement(signed_info, f'{{{DS}}}Reference', URI=f"#{info.get('Id')}")
    transforms = etree.SubElement(reference, f'{{{DS}}}Transforms')
    etree.SubElement(transforms, f'{{{DS}}}Transform', Algorithm=DS + 'enveloped-signature')
    etree.SubElement(transforms, f'{{{DS}}}Transform', Algorithm=C14N)
    etree.SubElement(reference, f'{{{DS}}}DigestMethod', Algorithm=DIGEST)
    digest = hashes.Hash(hashes.SHA256())
    digest.update(etree.tostring(info, method='c14n', exclusive=False))
    etree.SubElement(reference, f'{{{DS}}}DigestValue').text = base64.b64encode(digest.finalize()).decode()
    sig_bytes = key.sign(etree.tostring(signed_info, method='c14n', exclusive=False), padding.PKCS1v15(), hashes.SHA256())
    etree.SubElement(signature, f'{{{DS}}}SignatureValue').text = base64.b64encode(sig_bytes).decode()
    key_info = etree.SubElement(signature, f'{{{DS}}}KeyInfo')
    x509_data = etree.SubElement(key_info, f'{{{DS}}}X509Data')
    etree.SubElement(x509_data, f'{{{DS}}}X509Certificate').text = base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode()
    return etree.tostring(root, encoding='UTF-8', xml_declaration=True)


def decodificar_xml_fiscal(body: dict) -> bytes | None:
    """Decodifica XML compactado apenas quando o retorno contém o campo conhecido."""
    item = body.get('nfseXmlGZipB64') or body.get('xmlGZipB64')
    if not isinstance(item, str) or len(item) > 25_000_000:
        return None
    try:
        packed = base64.b64decode(item, validate=True)
        with gzip.GzipFile(fileobj=__import__('io').BytesIO(packed)) as zipfile:
            data = zipfile.read(10_000_001)
        if len(data) > 10_000_000 or not data.lstrip().startswith(b'<'):
            return None
        return data
    except (OSError, ValueError):
        return None


class NfseNacional:
    def __init__(self, *, client: httpx.AsyncClient | None = None, ambiente: str | None = None):
        settings = get_settings()
        self.settings = settings
        self.ambiente = ambiente or settings.nfse_ambiente
        if self.ambiente not in BASES:
            raise ValueError('Ambiente NFS-e inválido')
        self.client = client
        self.sefin, self.adn = BASES[self.ambiente]

    async def _request(self, method: str, url: str, pfx: bytes, password: str, **kwargs):
        if self.client is not None:
            response = await self.client.request(method, url, **kwargs)
        else:
            with tls_context_from_pfx(pfx, password) as context:
                async with httpx.AsyncClient(verify=context, timeout=20, follow_redirects=False) as client:
                    response = await client.request(method, url, **kwargs)
        if response.status_code >= 500:
            raise ProvedorIndisponivel('Serviço fiscal temporariamente indisponível')
        if response.status_code >= 400:
            raise RejeicaoFiscal(f'Requisição fiscal rejeitada (HTTP {response.status_code})')
        try:
            return response.json()
        except ValueError as exc:
            raise ProvedorIndisponivel('Resposta fiscal em formato inesperado') from exc

    async def emitir(self, payload: dict, idempotency_key: str) -> ResultadoFiscal:
        if not self.settings.nfse_emissao_habilitada:
            raise ProvedorIndisponivel('Emissão NFS-e desabilitada até homologação')
        if not self.settings.nfse_dps_request_field or not self.settings.nfse_xsd_path:
            raise ProvedorIndisponivel('Contrato JSON/XSD oficial NFS-e não configurado')
        xml = payload.get('dps_xml')
        if not isinstance(xml, bytes) or not payload.get('pfx') or not isinstance(payload.get('senha_pfx'), str):
            raise ProvedorIndisponivel('DPS, certificado e senha de operação obrigatórios')
        validar_dps(xml, Path(self.settings.nfse_xsd_path))
        signed = assinar_dps(xml, payload['pfx'], payload['senha_pfx'])
        # O nome do campo é configurável: consulte o Swagger vigente antes da homologação.
        b64 = base64.b64encode(gzip.compress(signed)).decode()
        body = {self.settings.nfse_dps_request_field: b64}
        result = await self._request('POST', self.sefin + '/SefinNacional/nfse', payload['pfx'], payload['senha_pfx'], json=body,
                                     headers={'X-Request-ID': idempotency_key})
        chave = result.get('chaveAcesso') if isinstance(result, dict) else None
        return ResultadoFiscal(provedor='nfse_nacional', status='enviado', chave_acesso=chave,
                               id_externo=str(chave or idempotency_key), xml=decodificar_xml_fiscal(result), dados=result)

    async def consultar(self, identificador: str, *, pfx: bytes, senha_pfx: str) -> ResultadoFiscal:
        if not re.fullmatch(r'\d{44,60}', identificador):
            raise ValueError('Chave fiscal inválida')
        data = await self._request('GET', self.sefin + f'/SefinNacional/nfse/{identificador}', pfx, senha_pfx)
        return ResultadoFiscal('nfse_nacional', 'consultada', chave_acesso=identificador, dados=data)

    async def cancelar(self, identificador: str, payload: dict) -> ResultadoFiscal:
        raise ProvedorIndisponivel('Evento de cancelamento exige XML e código homologados')

    async def listar_recebidas(self, nsu: str, cnpj: str, *, pfx: bytes, senha_pfx: str) -> list[ResultadoFiscal]:
        if not re.fullmatch(r'\d{1,30}', nsu) or not re.fullmatch(r'\d{14}', cnpj):
            raise ValueError('NSU ou CNPJ inválido')
        if not self.settings.nfse_adn_habilitado:
            raise ProvedorIndisponivel('Distribuição ADN desabilitada até validação do perfil/procuração')
        data = await self._request('GET', self.adn + f'/contribuintes/DFe/{nsu}', pfx, senha_pfx)
        # O contrato de retorno da versão instalada deve ser homologado; não inventar valores.
        return [ResultadoFiscal('adn', 'importada_pendente', dados=data)] if isinstance(data, dict) else []
