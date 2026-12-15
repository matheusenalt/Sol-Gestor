from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from io import BytesIO
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.core.money import to_centavos
from app.core.audit import audit
from app.core.security import current_contador, tenant_cliente
from app.models.database import get_db
from app.models.entities import Contador, Servico, Tarefa, Agendamento, ModeloDocumento
from app.schemas.api import ServicoIn, TarefaIn, AgendamentoIn, ModeloDocumentoIn

router = APIRouter(prefix='/api/v1/gestao', tags=['Gestão operacional'])


@router.get('/servicos')
async def list_servicos(c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    return [{'id': s.id, 'cliente_mei_id': s.cliente_mei_id, 'descricao': s.descricao, 'data_servico': s.data_servico,
             'cobrado_centavos': s.cobrado_centavos, 'recebido_centavos': s.recebido_centavos}
            for s in db.scalars(select(Servico).where(Servico.contador_id == c.id))]


@router.post('/servicos', status_code=201)
async def create_servico(payload: ServicoIn, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    tenant_cliente(db, c.id, payload.cliente_mei_id)
    cobrado, recebido = to_centavos(payload.cobrado), to_centavos(payload.recebido)
    if cobrado < 0 or not 0 <= recebido <= cobrado:
        raise HTTPException(422, 'Valor cobrado ou recebido inválido')
    s = Servico(contador_id=c.id, cliente_mei_id=payload.cliente_mei_id, descricao=payload.descricao,
                data_servico=payload.data_servico, cobrado_centavos=cobrado, recebido_centavos=recebido)
    db.add(s)
    audit(db, 'gestao_create_servico', 'gestao', c.id, request)
    db.commit()
    return {'id': s.id}


@router.get('/tarefas')
async def list_tarefas(c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    return [{'id': x.id, 'cliente_mei_id': x.cliente_mei_id, 'titulo': x.titulo, 'descricao': x.descricao, 'status': x.status, 'prazo': x.prazo}
            for x in db.scalars(select(Tarefa).where(Tarefa.contador_id == c.id))]


@router.post('/tarefas', status_code=201)
async def create_tarefa(payload: TarefaIn, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    if payload.cliente_mei_id is not None:
        tenant_cliente(db, c.id, payload.cliente_mei_id)
    obj = Tarefa(contador_id=c.id, **payload.model_dump())
    db.add(obj)
    audit(db, 'gestao_create_tarefa', 'gestao', c.id, request)
    db.commit()
    return {'id': obj.id}


@router.get('/agendamentos')
async def list_agendamentos(c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    return [{'id': x.id, 'cliente_mei_id': x.cliente_mei_id, 'titulo': x.titulo, 'data': x.data, 'notas': x.notas}
            for x in db.scalars(select(Agendamento).where(Agendamento.contador_id == c.id))]


@router.post('/agendamentos', status_code=201)
async def create_agendamento(payload: AgendamentoIn, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    if payload.cliente_mei_id is not None:
        tenant_cliente(db, c.id, payload.cliente_mei_id)
    obj = Agendamento(contador_id=c.id, **payload.model_dump())
    db.add(obj)
    audit(db, 'gestao_create_agendamento', 'gestao', c.id, request)
    db.commit()
    return {'id': obj.id}


@router.get('/modelos-documento')
async def list_modelos(c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    return [{'id': x.id, 'nome': x.nome, 'texto': x.texto} for x in db.scalars(select(ModeloDocumento).where(ModeloDocumento.contador_id == c.id))]


@router.post('/modelos-documento', status_code=201)
async def create_modelo(payload: ModeloDocumentoIn, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    obj = ModeloDocumento(contador_id=c.id, **payload.model_dump())
    db.add(obj)
    try:
        audit(db, 'gestao_create_modelo', 'gestao', c.id, request)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, 'Modelo já existe neste escritório') from exc
    return {'id': obj.id}


@router.get('/modelos-documento/{modelo_id}/pdf')
async def render_documento(modelo_id: int, cliente_mei_id: int, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    modelo = db.scalar(select(ModeloDocumento).where(ModeloDocumento.id == modelo_id, ModeloDocumento.contador_id == c.id))
    if not modelo:
        raise HTTPException(404, 'Modelo não encontrado')
    cliente = tenant_cliente(db, c.id, cliente_mei_id)
    from app.services.reports_pdf import document_pdf
    contents = document_pdf(c.nome_escritorio, modelo.texto,
        {'nome': cliente.nome, 'razao_social': cliente.razao_social, 'fantasia': cliente.fantasia,
         'documento': cliente.documento, 'tipo_pessoa': cliente.tipo_pessoa})
    return StreamingResponse(BytesIO(contents), media_type='application/pdf', headers={
        'Content-Disposition': 'attachment; filename="documento.pdf"'})


def _owned(db: Session, model, contador_id: int, item_id: int):
    obj = db.scalar(select(model).where(model.contador_id == contador_id, model.id == item_id))
    if obj is None:
        raise HTTPException(404, 'Registro não encontrado neste escritório')
    return obj


def _service_values(payload: ServicoIn):
    cobrado, recebido = to_centavos(payload.cobrado), to_centavos(payload.recebido)
    if cobrado < 0 or not 0 <= recebido <= cobrado:
        raise HTTPException(422, 'Valor cobrado ou recebido inválido')
    return cobrado, recebido


@router.put('/servicos/{item_id}')
async def edit_servico(item_id: int, payload: ServicoIn, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    obj = _owned(db, Servico, c.id, item_id)
    tenant_cliente(db, c.id, payload.cliente_mei_id)
    obj.cobrado_centavos, obj.recebido_centavos = _service_values(payload)
    obj.cliente_mei_id = payload.cliente_mei_id
    obj.descricao = payload.descricao
    obj.data_servico = payload.data_servico
    audit(db, 'gestao_edit_servico', 'gestao', c.id, request)
    db.commit()
    return {'id': obj.id}


@router.delete('/servicos/{item_id}', status_code=204)
async def delete_servico(item_id: int, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    db.delete(_owned(db, Servico, c.id, item_id))
    audit(db, 'gestao_delete_servico', 'gestao', c.id, request)
    db.commit()


@router.put('/tarefas/{item_id}')
async def edit_tarefa(item_id: int, payload: TarefaIn, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    obj = _owned(db, Tarefa, c.id, item_id)
    if payload.cliente_mei_id is not None:
        tenant_cliente(db, c.id, payload.cliente_mei_id)
    for key, value in payload.model_dump().items():
        setattr(obj, key, value)
    audit(db, 'gestao_edit_tarefa', 'gestao', c.id, request)
    db.commit()
    return {'id': obj.id}


@router.delete('/tarefas/{item_id}', status_code=204)
async def delete_tarefa(item_id: int, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    db.delete(_owned(db, Tarefa, c.id, item_id))
    audit(db, 'gestao_delete_tarefa', 'gestao', c.id, request)
    db.commit()


@router.put('/agendamentos/{item_id}')
async def edit_agendamento(item_id: int, payload: AgendamentoIn, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    obj = _owned(db, Agendamento, c.id, item_id)
    if payload.cliente_mei_id is not None:
        tenant_cliente(db, c.id, payload.cliente_mei_id)
    for key, value in payload.model_dump().items():
        setattr(obj, key, value)
    audit(db, 'gestao_edit_agendamento', 'gestao', c.id, request)
    db.commit()
    return {'id': obj.id}


@router.delete('/agendamentos/{item_id}', status_code=204)
async def delete_agendamento(item_id: int, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    db.delete(_owned(db, Agendamento, c.id, item_id))
    audit(db, 'gestao_delete_agendamento', 'gestao', c.id, request)
    db.commit()


@router.put('/modelos-documento/{item_id}')
async def edit_modelo(item_id: int, payload: ModeloDocumentoIn, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    obj = _owned(db, ModeloDocumento, c.id, item_id)
    obj.nome, obj.texto = payload.nome, payload.texto
    try:
        audit(db, 'gestao_edit_modelo', 'gestao', c.id, request)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, 'Nome do modelo já cadastrado neste escritório') from exc
    return {'id': obj.id}


@router.delete('/modelos-documento/{item_id}', status_code=204)
async def delete_modelo(item_id: int, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    db.delete(_owned(db, ModeloDocumento, c.id, item_id))
    audit(db, 'gestao_delete_modelo', 'gestao', c.id, request)
    db.commit()
