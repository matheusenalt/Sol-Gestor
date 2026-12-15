from pathlib import Path
from io import BytesIO
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.core.money import to_centavos
from app.core.storage import resolve_storage_path
from app.core.audit import audit
from app.core.db_lock import lock_contador
from app.core.security import current_contador, tenant_cliente
from app.models.database import get_db
from app.models.entities import Contador, ClienteMEI, Competencia, CertificadoA1, Documento
from app.schemas.api import ClienteIn, ClienteOut
from app.services.planilha_importer import modelo, importar

router = APIRouter(prefix='/api/v1/clientes', tags=['Clientes MEI'])


def enforce_client_capacity(db: Session, contador_id: int, tipo: str, contador: Contador):
    qty = db.scalar(select(func.count(ClienteMEI.id)).where(
        ClienteMEI.contador_id == contador_id, ClienteMEI.tipo_pessoa == tipo)) or 0
    limit = min(contador.limite_meis, get_settings().max_cpf_clients) if tipo == "CPF" else contador.limite_meis
    if qty >= limit:
        db.rollback()
        raise HTTPException(409, f'Limite de clientes {tipo} do plano atingido')



def create_cliente(db: Session, contador: Contador, payload: ClienteIn, request: Request | None = None):
    current = lock_contador(db, contador.id)
    enforce_client_capacity(db, contador.id, payload.tipo_pessoa, current)
    obj = ClienteMEI(contador_id=contador.id, **payload.model_dump(exclude={'honorarios'}),
                     honorarios_centavos=to_centavos(payload.honorarios))
    db.add(obj)
    audit(db, 'cliente_criado', 'cliente', contador.id, request)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, 'Documento já cadastrado neste escritório') from exc
    db.refresh(obj)
    return obj


@router.get('', response_model=list[ClienteOut])
async def list_clients(response: Response, pagina: int = Query(1,ge=1), tamanho: int = Query(50,ge=1,le=100),
                       ordenar: str = Query('nome',pattern='^(nome|documento|criado_em|nome_desc)$'),
                       busca: str = Query('',max_length=120), contador: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    filters = [ClienteMEI.contador_id == contador.id]
    if busca:
        filters.append(or_(ClienteMEI.nome.ilike(f'%{busca}%'), ClienteMEI.documento.ilike(f'%{busca}%')))
    order = {'nome': ClienteMEI.nome.asc(), 'nome_desc': ClienteMEI.nome.desc(),
             'documento': ClienteMEI.documento.asc(), 'criado_em': ClienteMEI.criado_em.desc()}[ordenar]
    total = db.scalar(select(func.count(ClienteMEI.id)).where(*filters)) or 0
    response.headers['X-Total-Count'] = str(total)
    return db.scalars(select(ClienteMEI).where(*filters).order_by(order, ClienteMEI.id)
                      .offset((pagina-1)*tamanho).limit(tamanho)).all()


@router.post('', status_code=201, response_model=ClienteOut)
async def create(payload: ClienteIn, request: Request, contador: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    return create_cliente(db, contador, payload, request)


@router.get('/modelo-planilha')
async def download_modelo(formato: str = Query('xlsx', pattern='^(xlsx|csv)$'), contador: Contador = Depends(current_contador)):
    data, mime, name = modelo(formato)
    return StreamingResponse(BytesIO(data), media_type=mime, headers={'Content-Disposition': f'attachment; filename="{name}"'})


@router.post('/importar-planilha')
async def import_sheet(request: Request, arquivo: UploadFile = File(...), contador: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    content = await arquivo.read(get_settings().max_upload_bytes + 1)
    if len(content) > get_settings().max_upload_bytes:
        raise HTTPException(413, 'Arquivo acima do limite')
    try:
        result = importar(db, contador.id, content, arquivo.filename or '')
        audit(db, 'clientes_importados', 'planilha', contador.id, request)
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc


@router.get('/{cliente_id}', response_model=ClienteOut)
async def detail(cliente_id: int, contador: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    return tenant_cliente(db, contador.id, cliente_id)


@router.put('/{cliente_id}', response_model=ClienteOut)
async def edit(cliente_id: int, payload: ClienteIn, request: Request, contador: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    current = lock_contador(db, contador.id)
    obj = tenant_cliente(db, contador.id, cliente_id)
    if obj.tipo_pessoa != payload.tipo_pessoa:
        enforce_client_capacity(db, contador.id, payload.tipo_pessoa, current)
    for key, value in payload.model_dump(exclude={'honorarios'}).items():
        setattr(obj, key, value)
    obj.honorarios_centavos = to_centavos(payload.honorarios)
    audit(db, 'cliente_editado', f'cliente:{cliente_id}', contador.id, request)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, 'Documento já utilizado') from exc
    return obj


@router.delete('/{cliente_id}', status_code=204)
async def delete(cliente_id: int, request: Request, contador: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    obj = tenant_cliente(db, contador.id, cliente_id)
    paths = list(db.scalars(select(CertificadoA1.storage_path).where(
        CertificadoA1.contador_id == contador.id, CertificadoA1.cliente_mei_id == cliente_id)))
    paths.extend(db.scalars(select(Documento.storage_path).where(
        Documento.contador_id == contador.id, Documento.cliente_mei_id == cliente_id)))
    paths.extend(db.scalars(select(Competencia.comprovante_path).where(
        Competencia.contador_id == contador.id, Competencia.cliente_mei_id == cliente_id)))
    db.delete(obj)
    audit(db, 'cliente_excluido', f'cliente:{cliente_id}', contador.id, request)
    db.commit()
    for item in paths:
        if item:
            try:
                resolve_storage_path(item).unlink(missing_ok=True)
            except ValueError:
                pass
