from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select, Integer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.core.security import superadmin, hash_password
from app.core.audit import audit
from app.models.database import get_db
from app.models.entities import Contador, ClienteMEI, utcnow
from app.schemas.api import AdminCreate, PlanoIn, AdminEditProfile
from app.services.validacao import normalize_doc, cpf_valid, cnpj_valid

router = APIRouter(prefix='/admin', tags=['Super Admin'], dependencies=[Depends(superadmin)])


def summary(db: Session):
    today = utcnow()
    counts = db.execute(select(
        func.coalesce(func.sum(func.cast(Contador.ativo.is_(True) & (Contador.assinatura_expira_em > today), Integer)), 0),
        func.coalesce(func.sum(func.cast(Contador.ativo.is_(False), Integer)), 0),
        func.coalesce(func.sum(func.cast(Contador.ativo.is_(True) & (Contador.assinatura_expira_em <= today), Integer)), 0),
    ).where(Contador.is_superadmin.is_(False))).one()
    meis = db.scalar(select(func.count(ClienteMEI.id)).where(ClienteMEI.tipo_pessoa == 'CNPJ')) or 0
    return {'contadores_ativos': counts[0], 'contadores_inativos': counts[1],
            'contadores_vencidos': counts[2], 'total_meis': meis}


@router.get('/metricas')
def metrics(db: Session = Depends(get_db)):
    return summary(db)


@router.get('/contadores')
def list_contadores(db: Session = Depends(get_db)):
    counts = select(ClienteMEI.contador_id, func.count(ClienteMEI.id).label('total')).group_by(ClienteMEI.contador_id).subquery()
    rows = db.execute(select(Contador, func.coalesce(counts.c.total, 0)).outerjoin(
        counts, counts.c.contador_id == Contador.id).where(Contador.is_superadmin.is_(False))
        .order_by(Contador.id.desc())).all()
    return [{'id': c.id, 'escritorio': c.nome_escritorio, 'responsavel': c.responsavel,
             'documento': c.documento, 'email': c.email, 'plano_nome': c.plano_nome,
             'limite_meis': c.limite_meis, 'valor_mensal_centavos': c.valor_mensal_centavos,
             'ativo': c.ativo, 'assinatura_expira_em': c.assinatura_expira_em,
             'total_clientes': count} for c, count in rows]


@router.post('/contadores', status_code=201)
def create_contador(data: AdminCreate, request: Request, admin: Contador = Depends(superadmin), db: Session = Depends(get_db)):
    doc = normalize_doc(data.documento)
    if not (cpf_valid(doc) or cnpj_valid(doc)):
        raise HTTPException(422, 'CPF/CNPJ inválido')
    c = Contador(nome_escritorio=data.nome_escritorio, responsavel=data.responsavel,
                documento=doc, email=str(data.email).lower(), senha_hash=hash_password(data.senha),
                plano_nome=data.plano.plano_nome, limite_meis=data.plano.limite_meis,
                valor_mensal_centavos=data.plano.valor_mensal_centavos,
                assinatura_expira_em=data.plano.assinatura_expira_em, ativo=data.plano.ativo)
    db.add(c)
    audit(db, 'contador_criado', 'contador', admin.id, request)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, 'Conta já cadastrada') from exc
    return {'id': c.id}


@router.patch('/contadores/{id}/plano')
def update_plan(id: int, data: PlanoIn, request: Request, admin: Contador = Depends(superadmin), db: Session = Depends(get_db)):
    c = db.get(Contador, id)
    if not c or c.is_superadmin:
        raise HTTPException(404, 'Contador não encontrado')
    for field, value in data.model_dump().items():
        setattr(c, field, value)
    audit(db, 'plano_editado', f'contador:{id}', admin.id, request)
    db.commit()
    return {'ok': True, 'id': c.id, 'ativo': c.ativo, 'plano_nome': c.plano_nome}


@router.patch('/contadores/{id}/acesso')
def toggle_access(id: int, ativo: bool, request: Request, admin: Contador = Depends(superadmin), db: Session = Depends(get_db)):
    c = db.get(Contador, id)
    if not c or c.is_superadmin:
        raise HTTPException(404, 'Contador não encontrado')
    c.ativo = ativo
    audit(db, 'acesso_alterado', f'contador:{id}', admin.id, request)
    db.commit()
    return {'id': id, 'ativo': ativo}


@router.patch('/contadores/{id}/perfil')
def edit_profile(id: int, data: AdminEditProfile, request: Request, admin: Contador = Depends(superadmin), db: Session = Depends(get_db)):
    c = db.get(Contador, id)
    if not c or c.is_superadmin:
        raise HTTPException(404, 'Contador não encontrado')
    doc = normalize_doc(data.documento)
    if not (cpf_valid(doc) or cnpj_valid(doc)):
        raise HTTPException(422, 'CPF/CNPJ inválido')
    c.nome_escritorio = data.nome_escritorio
    c.responsavel = data.responsavel
    c.documento = doc
    c.email = str(data.email).lower()
    audit(db, 'contador_perfil_editado', f'contador:{id}', admin.id, request)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, 'E-mail já cadastrado') from exc
    return {'id': c.id, 'ok': True}
