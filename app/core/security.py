import secrets
from datetime import datetime, timedelta, timezone
import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.models.database import get_db
from app.models.entities import Contador, utcnow

try:
    import bcrypt
except ImportError:
    bcrypt = None


# Hash fictício preparado uma vez na inicialização para mascarar contas inexistentes.
if bcrypt:
    DUMMY_PASSWORD_HASH = bcrypt.hashpw(b'login-dummy-secret', bcrypt.gensalt(rounds=12)).decode()
else:
    from argon2 import PasswordHasher
    DUMMY_PASSWORD_HASH = PasswordHasher().hash('login-dummy-secret')


def hash_password(password: str) -> str:
    if len(password) < 12 or len(password.encode()) > 72:
        raise ValueError('A senha deve ter de 12 a 72 bytes')
    if bcrypt:
        return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()
    from argon2 import PasswordHasher
    return PasswordHasher().hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        if hashed.startswith('$2') and bcrypt:
            return bcrypt.checkpw(password.encode(), hashed.encode())
        if hashed.startswith('$argon2'):
            from argon2 import PasswordHasher
            return PasswordHasher().verify(hashed, password)
    except Exception:
        pass
    return False


def issue_token(contador_id: int, token_version: int = 0):
    now = datetime.now(timezone.utc)
    csrf = secrets.token_urlsafe(32)
    data = {'sub': str(contador_id), 'typ': 'access', 'csrf': csrf, 'jti': secrets.token_hex(16),
            'iat': now, 'ver': token_version, 'exp': now + timedelta(hours=get_settings().session_hours)}
    token = jwt.encode(data, get_settings().jwt_secret.get_secret_value(), algorithm='HS256')
    return token, csrf


def session_cookies(response, token: str, csrf: str):
    opts = {'secure': get_settings().cookie_secure, 'samesite': 'lax', 'path': '/'}
    max_age = get_settings().session_hours * 3600
    response.set_cookie('access_token', token, httponly=True, max_age=max_age, **opts)
    response.set_cookie('csrf_token', csrf, httponly=False, max_age=max_age, **opts)


def decode_session(token: str):
    try:
        result = jwt.decode(token, get_settings().jwt_secret.get_secret_value(), algorithms=['HS256'],
                            options={'require': ['sub', 'exp', 'iat', 'jti', 'csrf', 'ver']})
        if result.get('typ') != 'access':
            raise ValueError()
        return result
    except (jwt.PyJWTError, ValueError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, 'Sessão inválida ou expirada') from exc


async def current_contador(request: Request, db: Session = Depends(get_db)) -> Contador:
    bearer = request.headers.get('authorization', '')
    token_from_header = bearer.lower().startswith('bearer ')
    token = bearer[7:] if token_from_header else request.cookies.get('access_token')
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, 'Faça login')
    claims = decode_session(token)
    if not str(claims['sub']).isdigit():
        raise HTTPException(401, 'Sessão inválida')
    contador = db.get(Contador, int(claims['sub']))
    if not contador or contador.token_version != claims['ver']:
        raise HTTPException(401, 'Sessão revogada ou conta não encontrada')
    if not contador.is_superadmin:
        if not contador.ativo:
            raise HTTPException(403, 'Conta aguardando ativação ou desativada')
        if contador.assinatura_expira_em <= utcnow():
            raise HTTPException(403, 'Assinatura expirada')
    if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'} and not token_from_header:
        provided = request.headers.get('x-csrf-token', '')
        if not provided and 'application/x-www-form-urlencoded' in request.headers.get('content-type', ''):
            provided = (await request.form()).get('csrf_token', '')
        if not provided or not secrets.compare_digest(provided, claims['csrf']) or not secrets.compare_digest(request.cookies.get('csrf_token', ''), claims['csrf']):
            raise HTTPException(403, 'Token CSRF obrigatório')
    return contador


async def superadmin(contador: Contador = Depends(current_contador)) -> Contador:
    if not contador.is_superadmin:
        raise HTTPException(403, 'Acesso exclusivo do Super Admin')
    return contador


def tenant_cliente(db: Session, contador_id: int, cliente_id: int):
    from app.models.entities import ClienteMEI
    obj = db.query(ClienteMEI).filter_by(contador_id=contador_id, id=cliente_id).first()
    if not obj:
        raise HTTPException(404, 'Cliente não encontrado')
    return obj
