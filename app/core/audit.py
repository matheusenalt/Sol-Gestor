import hashlib
import hmac
from app.core.config import get_settings
from fastapi import Request
from sqlalchemy.orm import Session
from app.models.entities import Auditoria


def actor_fingerprint(email: str):
    return 'email_hmac:' + hmac.new(get_settings().jwt_secret.get_secret_value().encode(), email.strip().lower().encode(), hashlib.sha256).hexdigest()[:24]


def audit(db: Session, action: str, entity: str = '', contador_id: int | None = None,
          request: Request | None = None, actor: str | None = None):
    user = actor or (f'contador:{contador_id}' if contador_id is not None else 'desconhecido')
    db.add(Auditoria(contador_id=contador_id, ator=user, acao=action, entidade=entity,
                     ip=(request.client.host if request and request.client else '')[:64]))
