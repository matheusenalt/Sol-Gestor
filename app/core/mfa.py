import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode

import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException
from sqlalchemy import select

from app.core.config import get_settings
from app.models.entities import MfaRecoveryCode, utcnow


def secret_new() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')


def uri(secret: str, email: str) -> str:
    try:
        import pyotp
        return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name='Sol Gestor MEI')
    except ImportError:
        label = quote('Sol Gestor MEI:' + email, safe='')
        return f'otpauth://totp/{label}?' + urlencode({'secret': secret, 'issuer': 'Sol Gestor MEI', 'digits': 6, 'period': 30})


def protect_secret(secret: str, contador_id: int) -> str:
    nonce = secrets.token_bytes(12)
    ct = AESGCM(get_settings().key_bytes()).encrypt(nonce, secret.encode(), f'mfa:{contador_id}'.encode())
    return base64.urlsafe_b64encode(nonce + ct).decode()


def reveal_secret(encrypted: str, contador_id: int) -> str:
    raw = base64.urlsafe_b64decode(encrypted)
    return AESGCM(get_settings().key_bytes()).decrypt(raw[:12], raw[12:], f'mfa:{contador_id}'.encode()).decode()


def _code(secret: str, step: int) -> str:
    # RFC 6238 HMAC-SHA1 (mesmo algoritmo padrão de pyotp).
    pad = '=' * ((-len(secret)) % 8)
    key = base64.b32decode(secret + pad, casefold=True)
    digest = hmac.new(key, struct.pack('>Q', step), hashlib.sha1).digest()
    offset = digest[-1] & 15
    number = struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7fffffff
    return f'{number % 1000000:06d}'


def verify_totp(secret: str, code: str, last_step: int | None, now: int | None = None) -> int | None:
    if len(code) != 6 or not code.isascii() or not code.isdecimal():
        return None
    step = int(time.time() if now is None else now) // 30
    for candidate in (step - 1, step, step + 1):
        if (last_step is None or candidate > last_step) and candidate >= 0:
            try:
                import pyotp
                expected = pyotp.TOTP(secret).at(candidate * 30)
            except ImportError:
                expected = _code(secret, candidate)
            if hmac.compare_digest(expected, code):
                return candidate
    return None


def recovery_hash(code: str) -> str:
    return hmac.new(get_settings().jwt_secret.get_secret_value().encode(), code.encode(), hashlib.sha256).hexdigest()


def verify_mfa(db, account, code: str) -> bool:
    if not account.mfa_enabled or not account.mfa_totp_secret_encrypted:
        return False
    secret = reveal_secret(account.mfa_totp_secret_encrypted, account.id)
    step = verify_totp(secret, code, account.mfa_last_step)
    if step is not None:
        account.mfa_last_step = step
        return True
    if len(code) > 6:
        record = db.scalar(select(MfaRecoveryCode).where(
            MfaRecoveryCode.contador_id == account.id,
            MfaRecoveryCode.code_hash == recovery_hash(code), MfaRecoveryCode.used_at.is_(None)))
        if record is not None:
            record.used_at = utcnow()
            return True
    return False


def issue_mfa_token(contador_id: int, version: int, setup: bool = False) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({'sub': str(contador_id), 'ver': version, 'typ': 'mfa_setup' if setup else 'mfa',
                       'iat': now, 'exp': now + timedelta(minutes=5), 'jti': secrets.token_hex(16)},
                      get_settings().jwt_secret.get_secret_value(), algorithm='HS256')


def read_mfa_token(raw: str, expected: str = 'mfa') -> tuple[int, int]:
    try:
        data = jwt.decode(raw, get_settings().jwt_secret.get_secret_value(), algorithms=['HS256'],
                          options={'require': ['sub', 'ver', 'typ', 'exp', 'iat', 'jti']})
        if data['typ'] != expected or not str(data['sub']).isdigit():
            raise ValueError()
        return int(data['sub']), int(data['ver'])
    except (jwt.PyJWTError, ValueError) as exc:
        raise HTTPException(401, 'Desafio MFA inválido ou expirado') from exc
