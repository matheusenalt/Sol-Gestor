import json
import shutil
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, delete, update
from sqlalchemy.inspection import inspect
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.config import get_settings
from app.core.security import current_contador, tenant_cliente, verify_password
from app.core.storage import resolve_storage_path
from app.models.database import get_db
from app.models.entities import utcnow
from datetime import timedelta
from app.models.entities import (
    Agendamento, Auditoria, CertificadoA1, CertificadoEscritorio, ProcuracaoEletronica, ClienteMEI, Competencia, Contador,
    Documento, ImportacaoLegado, ModeloDocumento, NotaEmitida, Obrigacao,
    Servico, Tarefa, Transacao, Consentimento,
)

router = APIRouter(prefix='/api/v1/privacidade', tags=['Privacidade'])
CLIENT_TABLES = (ClienteMEI, Competencia, Transacao, Documento, CertificadoA1,
                 Obrigacao, NotaEmitida, Servico, Tarefa, Agendamento, ProcuracaoEletronica)
OFFICE_TABLES = (*CLIENT_TABLES, CertificadoEscritorio, ModeloDocumento, ImportacaoLegado, Auditoria, Consentimento)


class PasswordConfirmation(BaseModel):
    senha: str = Field(min_length=1)


class DeleteConfirmation(PasswordConfirmation):
    confirmacao: str


def _authorize_password(c: Contador, password: str):
    if not verify_password(password, c.senha_hash):
        raise HTTPException(403, 'Confirmação de identidade inválida')


def _dict(obj):
    keys = [c.key for c in inspect(obj).mapper.column_attrs]
    result = {key: getattr(obj, key) for key in keys}
    if isinstance(obj, Contador):
        for secret in ('senha_hash', 'mfa_totp_secret_encrypted', 'token_version'):
            result.pop(secret, None)
    return result


def _records(db: Session, c: Contador, client_id: int | None = None):
    tables = CLIENT_TABLES if client_id is not None else OFFICE_TABLES
    records = {}
    for model in tables:
        query = select(model).where(model.contador_id == c.id)
        if client_id is not None:
            if model is ClienteMEI:
                query = query.where(ClienteMEI.id == client_id)
            else:
                query = query.where(model.cliente_mei_id == client_id)
        records[model.__tablename__] = [_dict(x) for x in db.scalars(query)]
    if client_id is None:
        records['escritorio'] = _dict(c)
    return records


def _file_paths(records: dict):
    result = set()
    for doc in records.get('documentos', []):
        if doc.get('storage_path'):
            result.add(doc['storage_path'])
    for cert in records.get('certificados_a1', []):
        if cert.get('storage_path'):
            result.add(cert['storage_path'])
    for nota in records.get('notas_emitidas', []):
        if nota.get('xml_path'):
            result.add(nota['xml_path'])
    for cert in records.get('certificados_escritorio', []):
        if cert.get('storage_path'):
            result.add(cert['storage_path'])
    for item in records.get('competencias', []):
        if item.get('comprovante_path'):
            result.add(item['comprovante_path'])
    return result


def _export_zip(records: dict, contador_id: int, max_bytes: int = 200 * 1024 * 1024) -> bytes:
    output = BytesIO()
    total = 0
    root = get_settings().storage_dir.resolve()
    allowed = (root/'arquivos'/str(contador_id), root/'a1'/str(contador_id), root/'migrados')
    with ZipFile(output, mode='w', compression=ZIP_DEFLATED) as archive:
        archive.writestr('dados.json', json.dumps(records, ensure_ascii=False, default=str, indent=2))
        for name in sorted(_file_paths(records)):
            try:
                path = resolve_storage_path(name)
            except ValueError as exc:
                raise HTTPException(409, 'Um caminho inválido impede a exportação completa') from exc
            if not any(path.is_relative_to(item) for item in allowed):
                raise HTTPException(409, 'Um anexo fora do escritório impede a exportação')
            if not path.is_file():
                raise HTTPException(409, 'Um anexo referenciado não está disponível para exportação')
            total += path.stat().st_size
            if total > max_bytes:
                raise HTTPException(413, 'Exportação acima de 200 MB. Utilize o processo administrativo offline.')
            archive.write(path, 'anexos/' + path.relative_to(root).as_posix())
    return output.getvalue()


def _attachment_dirs(contador_id: int, client_id: int | None = None):
    root = get_settings().storage_dir.resolve()
    sub = (str(contador_id),) if client_id is None else (str(contador_id), str(client_id))
    return [root / dirname / Path(*sub) for dirname in ('arquivos', 'a1')]


def _cleanup_files(contador_id: int, client_id: int | None = None, paths=()):
    root = get_settings().storage_dir.resolve()
    for item in paths:
        try:
            path = resolve_storage_path(item)
        except ValueError:
            continue
        if path.is_relative_to(root / 'migrados') and path.is_file():
            path.unlink(missing_ok=True)
    for path in _attachment_dirs(contador_id, client_id):
        if path.is_symlink():
            continue
        if path.is_dir():
            shutil.rmtree(path)


@router.get('/retencao')
async def retention_policy(c: Contador = Depends(current_contador)):
    days = get_settings().retention_days
    return {'dias': days, 'exclusao_automatica_habilitada': False,
            'observacao': 'Retenção e eliminação de backups dependem de política jurídica e operação de produção.'}


@router.post('/clientes/{cliente_id}/exportar')
async def export_client(cliente_id: int, data: PasswordConfirmation, request: Request,
                        c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    _authorize_password(c, data.senha)
    tenant_cliente(db, c.id, cliente_id)
    content = _export_zip(_records(db, c, cliente_id), c.id)
    audit(db, 'lgpd_exportacao_cliente', f'cliente:{cliente_id}', c.id, request)
    db.commit()
    return StreamingResponse(BytesIO(content), media_type='application/zip', headers={
        'Content-Disposition': f'attachment; filename="sol-cliente-{cliente_id}.zip"',
        'Cache-Control': 'no-store'})


@router.post('/escritorio/exportar')
async def export_office(data: PasswordConfirmation, request: Request,
                        c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    _authorize_password(c, data.senha)
    content = _export_zip(_records(db, c), c.id)
    audit(db, 'lgpd_exportacao_escritorio', 'escritorio', c.id, request)
    db.commit()
    return StreamingResponse(BytesIO(content), media_type='application/zip', headers={
        'Content-Disposition': 'attachment; filename="sol-escritorio.zip"', 'Cache-Control': 'no-store'})


@router.post('/clientes/{cliente_id}/excluir', status_code=204)
async def erase_client(cliente_id: int, data: DeleteConfirmation, request: Request,
                       c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    _authorize_password(c, data.senha)
    if data.confirmacao != 'EXCLUIR CLIENTE':
        raise HTTPException(422, 'Confirme exatamente EXCLUIR CLIENTE')
    obj = tenant_cliente(db, c.id, cliente_id)
    paths = _file_paths(_records(db, c, cliente_id))
    db.delete(obj)
    audit(db, 'lgpd_exclusao_cliente', f'cliente:{cliente_id}', c.id, request)
    db.commit()
    _cleanup_files(c.id, cliente_id, paths)
    return Response(status_code=204)


@router.post('/escritorio/excluir', status_code=204)
async def erase_office(data: DeleteConfirmation, request: Request,
                       c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    if c.is_superadmin:
        raise HTTPException(403, 'A conta Super Admin não pode ser excluída por esta rota')
    _authorize_password(c, data.senha)
    if data.confirmacao != 'EXCLUIR ESCRITORIO':
        raise HTTPException(422, 'Confirme exatamente EXCLUIR ESCRITORIO')
    paths = _file_paths(_records(db, c))
    cutoff = utcnow() - timedelta(days=get_settings().audit_retention_days)
    db.execute(delete(Auditoria).where(Auditoria.contador_id == c.id, Auditoria.timestamp < cutoff))
    db.execute(update(Auditoria).where(Auditoria.contador_id == c.id).values(
        contador_id=None, ator='removido', entidade='', ip=''))
    db.delete(c)
    db.commit()
    _cleanup_files(c.id, paths=paths)
    response = Response(status_code=204)
    response.delete_cookie('access_token', path='/')
    response.delete_cookie('csrf_token', path='/')
    return response
