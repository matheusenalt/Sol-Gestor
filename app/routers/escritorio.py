from datetime import date, timedelta
from pathlib import Path
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.audit import audit
from app.core.security import current_contador, tenant_cliente
from app.core.storage import resolve_storage_path
from app.models.database import get_db
from app.models.entities import CertificadoEscritorio, Contador, ProcuracaoEletronica, utcnow
from app.services.vault import certificate_document, certificate_expiration, save_office_pfx
from app.core.config import get_settings

router = APIRouter(prefix='/api/v1', tags=['Escritório'])


@router.post('/escritorio/certificado-a1', status_code=201)
async def office_certificate(request: Request, arquivo: UploadFile = File(...), senha_pfx: str = Form(...),
                             c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    if not (arquivo.filename or '').lower().endswith(('.pfx', '.p12')):
        raise HTTPException(422, 'Informe um arquivo .pfx ou .p12')
    body = await arquivo.read(get_settings().max_upload_bytes + 1)
    if not body or len(body) > get_settings().max_upload_bytes:
        raise HTTPException(413, 'Tamanho inválido')
    try:
        expira = certificate_expiration(body, senha_pfx)
        titular = certificate_document(body, senha_pfx)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    cert = CertificadoEscritorio(contador_id=c.id, nome_arquivo=Path(arquivo.filename or 'escritorio.pfx').name[:180],
                                titular_documento=titular, storage_path='', expira_em=expira)
    db.add(cert)
    db.flush()
    saved_path = None
    try:
        saved_path = save_office_pfx(body, c.id, cert.id)
        cert.storage_path = saved_path
        audit(db, 'certificado_escritorio_enviado', f'certificado_escritorio:{cert.id}', c.id, request)
        db.commit()
    except Exception:
        db.rollback()
        if saved_path is not None:
            resolve_storage_path(saved_path).unlink(missing_ok=True)
        raise
    return {'id': cert.id, 'titular_documento': titular, 'expira_em': expira}


@router.get('/escritorio/certificado-a1')
async def list_office_certificates(c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    rows = db.scalars(select(CertificadoEscritorio).where(CertificadoEscritorio.contador_id == c.id).order_by(CertificadoEscritorio.id.desc())).all()
    return [{'id': x.id, 'nome_arquivo': x.nome_arquivo, 'titular_documento': x.titular_documento,
             'expira_em': x.expira_em, 'alerta_30_dias': x.expira_em <= utcnow()+timedelta(days=30)} for x in rows]


@router.delete('/escritorio/certificado-a1/{id}', status_code=204)
async def delete_office_certificate(id: int, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    item = db.scalar(select(CertificadoEscritorio).where(CertificadoEscritorio.id == id, CertificadoEscritorio.contador_id == c.id))
    if not item:
        raise HTTPException(404, 'Certificado não encontrado')
    path = item.storage_path
    db.delete(item)
    audit(db, 'certificado_escritorio_excluido', f'certificado_escritorio:{id}', c.id, request)
    db.commit()
    resolve_storage_path(path).unlink(missing_ok=True)


class ProcuracaoIn(BaseModel):
    status: str = Field(pattern='^(declarada|nao_declarada)$')
    declarada_em: date | None = None
    observacao: str = Field(default='', max_length=2000)


@router.get('/clientes/{id}/procuracao')
async def get_procuracao(id: int, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    tenant_cliente(db, c.id, id)
    item = db.scalar(select(ProcuracaoEletronica).where(ProcuracaoEletronica.contador_id == c.id, ProcuracaoEletronica.cliente_mei_id == id))
    return {'cliente_mei_id': id, 'status': item.status if item else 'nao_declarada',
            'declarada_em': item.declarada_em if item else None,
            'observacao': item.observacao if item else '',
            'aviso': 'Registro declaratório: não comprova autorização oficial.'}


@router.put('/clientes/{id}/procuracao')
async def update_procuracao(id: int, payload: ProcuracaoIn, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    tenant_cliente(db, c.id, id)
    item = db.scalar(select(ProcuracaoEletronica).where(ProcuracaoEletronica.contador_id == c.id, ProcuracaoEletronica.cliente_mei_id == id))
    if item is None:
        item = ProcuracaoEletronica(contador_id=c.id, cliente_mei_id=id)
        db.add(item)
    item.status = payload.status
    item.declarada_em = payload.declarada_em if payload.status == 'declarada' else None
    item.observacao = payload.observacao
    audit(db, 'procuracao_declarada', f'cliente:{id}', c.id, request)
    db.commit()
    return {'status': item.status, 'aviso': 'Somente declaração interna; sem consulta oficial de procuração.'}
