import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization.pkcs12 import load_key_and_certificates
from cryptography.exceptions import InvalidTag
from app.core.config import get_settings
from app.core.storage import relative_storage_path, resolve_storage_path

MAGIC = b'SOL-A1-V1\0'


def encrypt_blob(blob: bytes, contador_id: int, cliente_id: int, certificado_id: int, key: bytes | None = None):
    key = key or get_settings().key_bytes()
    nonce = secrets.token_bytes(12)
    aad = f'{contador_id}:{cliente_id}:{certificado_id}'.encode()
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, blob, aad)


def decrypt_blob(blob: bytes, contador_id: int, cliente_id: int, certificado_id: int, key: bytes | None = None):
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 28:
        raise ValueError('Arquivo criptografado inválido')
    key = key or get_settings().key_bytes()
    nonce = blob[len(MAGIC):len(MAGIC)+12]
    aad = f'{contador_id}:{cliente_id}:{certificado_id}'.encode()
    return AESGCM(key).decrypt(nonce, blob[len(MAGIC)+12:], aad)


def certificate_expiration(pfx: bytes, password: str):
    try:
        private_key, cert, _ = load_key_and_certificates(pfx, password.encode() if password else None)
    except (ValueError, TypeError) as exc:
        raise ValueError('PFX ou senha inválidos') from exc
    if cert is None or private_key is None:
        raise ValueError('PFX deve conter certificado e chave privada')
    expiry = cert.not_valid_after_utc
    if expiry < datetime.now(timezone.utc):
        raise ValueError('Certificado já expirado')
    return expiry.replace(tzinfo=None)


def save_pfx(pfx: bytes, contador_id: int, cliente_id: int, certificado_id: int):
    root = get_settings().storage_dir / 'a1' / str(contador_id) / str(cliente_id)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = secrets.token_hex(24) + '.aesgcm'
    destination = root / name
    encrypted = encrypt_blob(pfx, contador_id, cliente_id, certificado_id)
    with open(destination, 'xb') as f:
        os.chmod(destination, 0o600)
        f.write(encrypted)
        f.flush()
        os.fsync(f.fileno())
    return relative_storage_path(destination.resolve())


def load_pfx(storage_path: str, contador_id: int, cliente_id: int, certificado_id: int):
    root = (get_settings().storage_dir / 'a1' / str(contador_id) / str(cliente_id)).resolve()
    path = resolve_storage_path(storage_path)
    if not path.is_relative_to(root):
        raise ValueError('Caminho de cofre não autorizado')
    return decrypt_blob(path.read_bytes(), contador_id, cliente_id, certificado_id)


def certificate_document(pfx: bytes, password: str) -> str:
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    import re
    key, cert, _ = load_key_and_certificates(pfx, password.encode() if password else None)
    if key is None or cert is None:
        raise ValueError('Certificado A1 inválido')
    candidates = [v.value for v in cert.subject.get_attributes_for_oid(NameOID.SERIAL_NUMBER)]
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        for item in san:
            if isinstance(item, x509.OtherName) and item.type_id.dotted_string in {'2.16.76.1.3.3', '2.16.76.1.3.1'}:
                candidates.append(item.value.decode('latin1', errors='ignore'))
    except x509.ExtensionNotFound:
        pass
    for value in candidates:
        digits = re.sub(r'\D', '', value)
        for length in (14, 11):
            if len(digits) == length:
                return digits
    raise ValueError('Não foi possível identificar CPF/CNPJ do titular no certificado')


def _office_crypt(pfx: bytes, contador_id: int, certificado_id: int, *, decrypt: bool = False) -> bytes:
    aad = f'office:{contador_id}:{certificado_id}'.encode()
    key = get_settings().key_bytes()
    if decrypt:
        if not pfx.startswith(MAGIC) or len(pfx) < len(MAGIC) + 28:
            raise ValueError('Arquivo criptografado inválido')
        nonce = pfx[len(MAGIC):len(MAGIC) + 12]
        return AESGCM(key).decrypt(nonce, pfx[len(MAGIC) + 12:], aad)
    nonce = secrets.token_bytes(12)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, pfx, aad)


def save_office_pfx(pfx: bytes, contador_id: int, certificado_id: int) -> str:
    root = get_settings().storage_dir / 'a1' / str(contador_id) / 'escritorio'
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = root / (secrets.token_hex(24) + '.aesgcm')
    with target.open('xb') as output:
        os.chmod(target, 0o600)
        output.write(_office_crypt(pfx, contador_id, certificado_id))
        output.flush()
        os.fsync(output.fileno())
    return relative_storage_path(target.resolve())


def load_office_pfx(storage_path: str, contador_id: int, certificado_id: int) -> bytes:
    root = (get_settings().storage_dir / 'a1' / str(contador_id) / 'escritorio').resolve()
    target = resolve_storage_path(storage_path)
    if not target.is_relative_to(root):
        raise ValueError('Certificado fora do cofre do escritório')
    return _office_crypt(target.read_bytes(), contador_id, certificado_id, decrypt=True)
