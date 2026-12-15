from datetime import timedelta
import secrets
import hashlib
from urllib.parse import urlencode
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.core.rate_limit import auth_rate_limit, email_reset_limiter, email_login_limiter
from app.core.audit import audit, actor_fingerprint
from app.core.mailer import send_password_reset
from app.core.config import get_settings
from app.core.db_lock import lock_contador
from app.core.mfa import (secret_new, uri, protect_secret, reveal_secret, verify_totp,
                          recovery_hash, verify_mfa, issue_mfa_token, read_mfa_token)
from app.core.security import hash_password, verify_password, issue_token, session_cookies, current_contador, DUMMY_PASSWORD_HASH
from app.models.database import get_db
from app.models.entities import Contador, PasswordReset, Consentimento, MfaRecoveryCode, utcnow
from app.schemas.api import CadastroIn, LoginIn, ChangePasswordIn, ResetRequestIn, ResetPasswordIn
from app.services.validacao import normalize_doc, cpf_valid, cnpj_valid

router = APIRouter(prefix='/auth', tags=['Autenticação'])
from app.core.planos import planos
PLANS = {name: plan.limite_meis for name, plan in planos().items()}


def register(db: Session, data: CadastroIn):
    doc = normalize_doc(data.documento)
    if not (cpf_valid(doc) or cnpj_valid(doc)):
        raise HTTPException(422, 'CPF/CNPJ do escritório inválido')
    email = str(data.email).strip().lower()
    account = Contador(nome_escritorio=data.nome_escritorio, responsavel=data.responsavel,
                       documento=doc, email=email, senha_hash=hash_password(data.senha),
                       plano_nome=data.plano_nome, limite_meis=PLANS[data.plano_nome],
                       valor_mensal_centavos=planos()[data.plano_nome].preco_centavos or 0, assinatura_expira_em=utcnow() + timedelta(days=30),
                       ativo=False, is_superadmin=False)
    db.add(account)
    try:
        db.flush()
        if data.consentimento_privacidade:
            db.add(Consentimento(contador_id=account.id, proposito='cadastro_e_comunicacoes_de_servico',
                                versao_politica='aviso-v1-2026-11'))
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        return {'status': 'pendente_de_ativacao', 'aviso': 'Se o cadastro for elegível, será analisado pela equipe.'}
    return {'status': 'pendente_de_ativacao', 'aviso': 'Se o cadastro for elegível, será analisado pela equipe.'}


def authenticate(db: Session, email: str, password: str):
    from app.core.rate_limit import email_login_limiter
    email_key = actor_fingerprint(email)
    email_login_limiter.check(email_key)
    account = db.query(Contador).filter_by(email=email.strip().lower()).first()
    valid = verify_password(password, account.senha_hash if account else DUMMY_PASSWORD_HASH)
    if not account or not valid:
        email_login_limiter.fail(email_key)
        raise HTTPException(401, 'Credenciais inválidas')
    email_login_limiter.success(email_key)
    if account.mfa_enabled and not account.mfa_totp_secret_encrypted:
        raise HTTPException(403, 'MFA indisponível: configuração incompleta')
    if not account.is_superadmin and (not account.ativo or account.assinatura_expira_em <= utcnow()):
        raise HTTPException(403, 'Conta inativa, pendente de ativação ou com assinatura vencida')
    return account


@router.post('/cadastro', dependencies=[Depends(auth_rate_limit)], status_code=202)
def api_cadastro(data: CadastroIn, db: Session = Depends(get_db)):
    return register(db, data)


@router.post('/login', dependencies=[Depends(auth_rate_limit)])
def api_login(data: LoginIn, response: Response, request: Request, db: Session = Depends(get_db)):
    email_key = actor_fingerprint(str(data.email))
    try:
        account = authenticate(db, str(data.email), data.senha)
    except HTTPException:
        audit(db, 'login_falhou', 'autenticacao', request=request, actor=email_key)
        db.commit()
        raise
    audit(db, 'login_sucesso', 'autenticacao', contador_id=account.id, request=request)
    db.commit()
    if account.mfa_enabled or (get_settings().require_mfa_superadmin and account.is_superadmin):
        setup = not account.mfa_enabled
        return {'mfa_required': True, 'mfa_setup': setup,
                'mfa_token': issue_mfa_token(account.id, account.token_version, setup)}
    token, csrf = issue_token(account.id, account.token_version)
    session_cookies(response, token, csrf)
    return {'access_token': token, 'token_type': 'bearer', 'is_superadmin': account.is_superadmin}


@router.post('/logout')
async def logout(request: Request, contador: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    contador.token_version += 1
    audit(db, 'logout', 'sessao', contador.id, request)
    db.commit()
    response = Response(status_code=204)
    response.delete_cookie('access_token', path='/')
    response.delete_cookie('csrf_token', path='/')
    return response


@router.get('/me')
async def me(contador: Contador = Depends(current_contador)):
    return {'id': contador.id, 'escritorio': contador.nome_escritorio, 'email': contador.email,
            'plano': contador.plano_nome, 'limite_meis': contador.limite_meis,
            'assinatura_expira_em': contador.assinatura_expira_em, 'is_superadmin': contador.is_superadmin}


@router.post('/alterar-senha')
async def change_password(data: ChangePasswordIn, request: Request, contador: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    if not verify_password(data.senha_atual, contador.senha_hash):
        raise HTTPException(401, 'Senha atual incorreta')
    contador.senha_hash = hash_password(data.nova_senha)
    contador.token_version += 1
    audit(db, 'senha_alterada', 'contador', contador.id, request)
    db.commit()
    response = Response(status_code=204)
    response.delete_cookie('access_token', path='/')
    response.delete_cookie('csrf_token', path='/')
    return response


@router.post('/recuperar-senha', dependencies=[Depends(auth_rate_limit)], status_code=202)
async def request_password_reset(data: ResetRequestIn, request: Request, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    key = actor_fingerprint(str(data.email))
    email_reset_limiter.check(key)
    email_reset_limiter.fail(key)
    account = db.scalar(select(Contador).where(Contador.email == str(data.email).lower()))
    if account and get_settings().smtp_host and get_settings().smtp_sender:
        raw = secrets.token_urlsafe(40)
        entry = PasswordReset(contador_id=account.id, token_hash=hashlib.sha256(raw.encode()).hexdigest(),
            expira_em=utcnow() + timedelta(minutes=get_settings().password_reset_minutes))
        db.add(entry)
        link = get_settings().public_base_url + '/recuperar-senha?' + urlencode({'token': raw})
        audit(db, 'recuperacao_solicitada', 'conta', account.id, request)
        db.commit()
        background_tasks.add_task(send_password_reset, account.email, link)
    return {'aviso': 'Se o e-mail estiver cadastrado, enviaremos instruções.'}


@router.post('/redefinir-senha', dependencies=[Depends(auth_rate_limit)])
async def reset_password(data: ResetPasswordIn, request: Request, db: Session = Depends(get_db)):
    if db.get_bind().dialect.name == 'sqlite':
        db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    digest = hashlib.sha256(data.token.encode()).hexdigest()
    email_reset_limiter.check(digest)
    email_reset_limiter.fail(digest)
    query = select(PasswordReset).where(PasswordReset.token_hash == digest)
    if db.get_bind().dialect.name != 'sqlite':
        query = query.with_for_update()
    record = db.scalar(query)
    if not record or record.usado_em or record.expira_em <= utcnow():
        db.rollback()
        raise HTTPException(422, 'Token inválido ou expirado')
    account = db.get(Contador, record.contador_id)
    if not account:
        db.rollback()
        raise HTTPException(422, 'Token inválido ou expirado')
    account.senha_hash = hash_password(data.nova_senha)
    account.token_version += 1
    record.usado_em = utcnow()
    audit(db, 'senha_redefinida', 'contador', account.id, request)
    db.commit()
    email_reset_limiter.success(digest)
    return {'ok':True}


class MfaInitIn(BaseModel):
    token: str = ''


class MfaConfirmIn(MfaInitIn):
    codigo: str = Field(min_length=6, max_length=16)


class MfaVerifyIn(BaseModel):
    token: str
    codigo: str = Field(min_length=6, max_length=32)


class MfaDisableIn(BaseModel):
    senha: str
    codigo: str = Field(min_length=6, max_length=32)


async def _mfa_enrollment_user(data: MfaInitIn, request: Request, db: Session) -> Contador:
    if data.token:
        account_id, version = read_mfa_token(data.token, 'mfa_setup')
        account = lock_contador(db, account_id)
        if not account or account.token_version != version or account.mfa_enabled:
            db.rollback()
            raise HTTPException(401, 'Desafio MFA inválido')
        return account
    account = await current_contador(request, db)
    return lock_contador(db, account.id)


@router.post('/mfa/iniciar', dependencies=[Depends(auth_rate_limit)])
async def mfa_start(data: MfaInitIn, request: Request, db: Session = Depends(get_db)):
    account = await _mfa_enrollment_user(data, request, db)
    if account.mfa_enabled:
        db.rollback()
        raise HTTPException(409, 'MFA já está habilitado')
    secret = secret_new()
    account.mfa_totp_secret_encrypted = protect_secret(secret, account.id)
    audit(db, 'mfa_iniciado', 'autenticacao', account.id, request)
    db.commit()
    return {'otpauth_uri': uri(secret, account.email), 'aviso': 'Confirme um código válido para ativar MFA.'}


@router.post('/mfa/confirmar', dependencies=[Depends(auth_rate_limit)])
async def mfa_confirm(data: MfaConfirmIn, request: Request, db: Session = Depends(get_db)):
    account = await _mfa_enrollment_user(data, request, db)
    if account.mfa_enabled or not account.mfa_totp_secret_encrypted:
        db.rollback()
        raise HTTPException(409, 'Configuração MFA não iniciada')
    step = verify_totp(reveal_secret(account.mfa_totp_secret_encrypted, account.id), data.codigo, None)
    if step is None:
        db.rollback()
        raise HTTPException(401, 'Código de autenticação inválido')
    account.mfa_enabled = True
    account.mfa_last_step = step
    account.token_version += 1
    codes = [secrets.token_urlsafe(16) for _ in range(8)]
    for code in codes:
        db.add(MfaRecoveryCode(contador_id=account.id, code_hash=recovery_hash(code)))
    audit(db, 'mfa_ativado', 'autenticacao', account.id, request)
    db.commit()
    return {'ok': True, 'codigos_recuperacao': codes,
            'aviso': 'Guarde os códigos em local seguro; são exibidos somente uma vez. Faça login novamente.'}


@router.post('/mfa/validar', dependencies=[Depends(auth_rate_limit)])
async def mfa_verify_login(data: MfaVerifyIn, request: Request, response: Response, db: Session = Depends(get_db)):
    account_id, version = read_mfa_token(data.token)
    account = lock_contador(db, account_id)
    if not account or account.token_version != version or not account.mfa_enabled:
        db.rollback()
        raise HTTPException(401, 'Desafio MFA inválido')
    fingerprint = actor_fingerprint(account.email)
    email_login_limiter.check(fingerprint)
    if not verify_mfa(db, account, data.codigo):
        email_login_limiter.fail(fingerprint)
        audit(db, 'mfa_falhou', 'autenticacao', account.id, request)
        db.commit()
        raise HTTPException(401, 'Código de autenticação inválido')
    if not account.is_superadmin and (not account.ativo or account.assinatura_expira_em <= utcnow()):
        db.rollback()
        raise HTTPException(403, 'Conta inativa ou vencida')
    email_login_limiter.success(fingerprint)
    audit(db, 'mfa_login_sucesso', 'autenticacao', account.id, request)
    db.commit()
    token, csrf = issue_token(account.id, account.token_version)
    session_cookies(response, token, csrf)
    return {'access_token': token, 'token_type': 'bearer', 'is_superadmin': account.is_superadmin}


@router.post('/mfa/desativar', dependencies=[Depends(auth_rate_limit)])
async def mfa_disable(data: MfaDisableIn, request: Request,
                      account: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    account = lock_contador(db, account.id)
    if not account.mfa_enabled or (get_settings().require_mfa_superadmin and account.is_superadmin):
        db.rollback()
        raise HTTPException(403, 'MFA não pode ser desativado para esta conta')
    if not verify_password(data.senha, account.senha_hash) or not verify_mfa(db, account, data.codigo):
        db.rollback()
        raise HTTPException(401, 'Credenciais inválidas')
    for item in db.scalars(select(MfaRecoveryCode).where(MfaRecoveryCode.contador_id == account.id)):
        db.delete(item)
    account.mfa_enabled = False
    account.mfa_totp_secret_encrypted = None
    account.mfa_last_step = None
    account.token_version += 1
    audit(db, 'mfa_desativado', 'autenticacao', account.id, request)
    db.commit()
    return {'ok': True, 'aviso': 'MFA desativado; todas as sessões anteriores foram revogadas.'}
