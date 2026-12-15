from datetime import timedelta, timezone
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, Form, HTTPException, Request, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.core.planos import planos
from app.services.mei_limite import avaliar_teto
from app.core.rate_limit import auth_rate_limit
from app.core.audit import audit, actor_fingerprint
from app.core.security import current_contador, issue_token, session_cookies
from app.core.money import reais
from app.core.time_br import hoje_br
from app.models.database import get_db
from app.models.entities import Contador, ClienteMEI, Competencia, CertificadoA1, CertificadoEscritorio, utcnow
from app.routers.admin import summary
from app.routers.auth import authenticate, register
from app.core.mfa import issue_mfa_token
from app.schemas.api import CadastroIn

router = APIRouter(tags=['Páginas web'])
templates = Jinja2Templates(directory=str(__import__('pathlib').Path(__file__).resolve().parent.parent / 'templates'))
templates.env.filters['reais'] = reais

def data_hora_br_local(value):
    return value.replace(tzinfo=timezone.utc).astimezone(ZoneInfo('America/Sao_Paulo')).strftime('%Y-%m-%dT%H:%M')

templates.env.filters['datetime_br'] = data_hora_br_local


def context(request, **kwargs):
    return {'request': request, 'whatsapp': get_settings().whatsapp_comercial, 'planos': planos(),
            'alpine_ready': (__import__('pathlib').Path(__file__).resolve().parent.parent / 'static/vendor/alpine-csp.min.js').is_file(), **kwargs}


@router.get('/', response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse(request, 'index.html', context(request))


@router.get('/privacidade', response_class=HTMLResponse)
async def privacy_notice(request: Request):
    return templates.TemplateResponse(request, 'privacidade.html', context(request))


@router.get('/login', response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse(request, 'login.html', context(request))


@router.post('/login', dependencies=[Depends(auth_rate_limit)])
async def login_form(request: Request, email: str = Form(...), senha: str = Form(...), db: Session = Depends(get_db)):
    origin = request.headers.get('origin')
    if origin and origin.rstrip('/') != get_settings().public_base_url.rstrip('/'):
        raise HTTPException(403, 'Origem não autorizada')
    try:
        account = authenticate(db, email, senha)
    except HTTPException as exc:
        audit(db, 'login_falhou', 'autenticacao', request=request, actor=actor_fingerprint(email))
        db.commit()
        return templates.TemplateResponse(request, 'login.html', context(request, erro=exc.detail), status_code=exc.status_code)
    audit(db, 'login_sucesso', 'autenticacao', account.id, request)
    db.commit()
    if account.mfa_enabled or (get_settings().require_mfa_superadmin and account.is_superadmin):
        setup = not account.mfa_enabled
        challenge = issue_mfa_token(account.id, account.token_version, setup=setup)
        return templates.TemplateResponse(request, 'mfa-login.html', context(request,
                  mfa_token=challenge, setup=setup))
    token, csrf = issue_token(account.id, account.token_version)
    response = RedirectResponse('/painel-admin' if account.is_superadmin else '/dashboard', status_code=303)
    session_cookies(response, token, csrf)
    return response


@router.get('/cadastro', response_class=HTMLResponse)
async def signup_page(request: Request):
    return templates.TemplateResponse(request, 'cadastro.html', context(request, selected=request.query_params.get('plano', 'Starter 20')))


@router.post('/cadastro', dependencies=[Depends(auth_rate_limit)])
async def signup_form(request: Request, nome_escritorio: str = Form(...), responsavel: str = Form(...),
                      documento: str = Form(...), email: str = Form(...), senha: str = Form(...),
                      plano_nome: str = Form('Starter 20'), consentimento_privacidade: bool = Form(False),
                      db: Session = Depends(get_db)):
    origin = request.headers.get('origin')
    if origin and origin.rstrip('/') != get_settings().public_base_url.rstrip('/'):
        raise HTTPException(403, 'Origem não autorizada')
    try:
        data = CadastroIn.model_validate({'nome_escritorio': nome_escritorio, 'responsavel': responsavel,
            'documento': documento, 'email': email, 'senha': senha, 'plano_nome': plano_nome,
            'consentimento_privacidade': consentimento_privacidade})
        result = register(db, data)
        return templates.TemplateResponse(request, 'cadastro.html', context(request, sucesso=result['aviso']))
    except (ValidationError, HTTPException, ValueError) as exc:
        return templates.TemplateResponse(request, 'cadastro.html', context(request, erro=str(getattr(exc, 'detail', exc))), status_code=422)


@router.get('/dashboard', response_class=HTMLResponse)
async def dashboard(request: Request, pagina: int = Query(1,ge=1), busca: str = Query('',max_length=120),
                    c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    if c.is_superadmin:
        return RedirectResponse('/painel-admin', status_code=303)
    filters = [ClienteMEI.contador_id == c.id]
    if busca:
        filters.append(ClienteMEI.nome.ilike(f'%{busca}%'))
    total_clients = db.scalar(select(func.count(ClienteMEI.id)).where(*filters)) or 0
    clients = db.scalars(select(ClienteMEI).where(*filters).order_by(ClienteMEI.nome, ClienteMEI.id).offset((pagina-1)*25).limit(25)).all()
    today = hoje_br()
    year = today.year
    rows = db.execute(select(ClienteMEI.id, ClienteMEI.nome, ClienteMEI.abertura_em, func.sum(Competencia.faturamento_centavos + Competencia.faturamento_importado_centavos)).join(
        Competencia, (Competencia.contador_id == ClienteMEI.contador_id) & (Competencia.cliente_mei_id == ClienteMEI.id)).where(
        ClienteMEI.contador_id == c.id, Competencia.competencia.like(f'{year}-%'), ClienteMEI.tipo_pessoa == 'CNPJ').group_by(ClienteMEI.id, ClienteMEI.nome, ClienteMEI.abertura_em)).all()
    alerts = []
    for cid, name, abertura, total in rows:
        from types import SimpleNamespace
        estado = avaliar_teto(SimpleNamespace(tipo_pessoa='CNPJ', abertura_em=abertura), total, year)
        if estado['faixa'] in {'atencao_80', 'acima_100', 'excesso', 'sem_parametro'}:
            alerts.append({'id': cid, 'nome': name, 'faturamento': total,
                           'limite': estado['limite_referencia_centavos'],
                           'percent': estado['percent'], 'faixa': estado['faixa'],
                           'aviso': estado['aviso']})
    certs = db.scalars(select(CertificadoA1).where(CertificadoA1.contador_id == c.id,
                      CertificadoA1.expira_em <= utcnow() + timedelta(days=30))).all()
    cert_count = len(certs) + (db.scalar(select(func.count(CertificadoEscritorio.id)).where(
        CertificadoEscritorio.contador_id == c.id, CertificadoEscritorio.expira_em <= utcnow() + timedelta(days=30))) or 0)
    used_meis = db.scalar(select(func.count(ClienteMEI.id)).where(ClienteMEI.contador_id == c.id, ClienteMEI.tipo_pessoa == 'CNPJ')) or 0
    from app.models.entities import Obrigacao
    upcoming = db.scalars(select(Obrigacao).where(Obrigacao.contador_id == c.id, Obrigacao.vence_em >= today).order_by(Obrigacao.vence_em).limit(10)).all()
    return templates.TemplateResponse(request, 'dashboard.html', context(request, c=c, clients=clients, used=used_meis, total_clients=total_clients, pagina=pagina, busca=busca,
         has_next=pagina*25<total_clients, has_previous=pagina>1, upcoming=upcoming,
         usage=int(100*used_meis/c.limite_meis) if c.limite_meis else 100, alerts=alerts, certs=certs, cert_count=cert_count,
         competencia=f'{year}-{today.month:02d}', csrf=request.cookies.get('csrf_token', '')))


@router.get('/painel-admin', response_class=HTMLResponse)
async def admin_panel(request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    if not c.is_superadmin:
        raise HTTPException(403, 'Acesso restrito')
    counters = db.scalars(select(Contador).where(Contador.is_superadmin.is_(False)).order_by(Contador.id.desc())).all()
    return templates.TemplateResponse(request, 'admin.html', context(request, metrics=summary(db), counters=counters,
                                                              csrf=request.cookies.get('csrf_token', '')))


@router.get('/recuperar-senha', response_class=HTMLResponse)
async def reset_page(request: Request):
    return templates.TemplateResponse(request, 'recuperar-senha.html', context(request, token=request.query_params.get('token','')))


@router.post('/login/mfa', response_class=HTMLResponse, dependencies=[Depends(auth_rate_limit)])
async def mfa_login_form(request: Request, token: str = Form(...), codigo: str = Form(...), db: Session = Depends(get_db)):
    from app.core.mfa import read_mfa_token, verify_mfa
    from app.core.db_lock import lock_contador
    from app.core.rate_limit import email_login_limiter
    id_, version = read_mfa_token(token)
    account = lock_contador(db, id_)
    if not account or account.token_version != version or not account.mfa_enabled:
        db.rollback()
        raise HTTPException(401, 'Desafio MFA inválido')
    key = actor_fingerprint(account.email)
    email_login_limiter.check(key)
    if not verify_mfa(db, account, codigo):
        email_login_limiter.fail(key)
        db.rollback()
        return templates.TemplateResponse(request, 'mfa-login.html', context(request, mfa_token=token, setup=False, erro='Código inválido'), status_code=401)
    db.commit()
    email_login_limiter.success(key)
    access, csrf = issue_token(account.id, account.token_version)
    response = RedirectResponse('/painel-admin' if account.is_superadmin else '/dashboard', status_code=303)
    session_cookies(response, access, csrf)
    return response
