import base64
import binascii
import hashlib
import re
import secrets
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from urllib.parse import quote
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile, Request
from fastapi.responses import StreamingResponse, FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.core.money import to_centavos
from app.core.storage import relative_storage_path, resolve_storage_path
from app.core.audit import audit
from app.core.db_lock import lock_contador
from app.core.security import current_contador, tenant_cliente
from app.models.database import get_db
from app.models.entities import Contador, ClienteMEI, Competencia, Transacao, Documento, CertificadoA1, CertificadoEscritorio, ProcuracaoEletronica, Obrigacao, NotaEmitida, utcnow
from app.schemas.api import CompetenciaIn, EmitirNotaIn, RevisaoTransacaoIn
from app.services.parsers import parse_statement, parse_nfe_xml, transaction_hash
from app.services.reports_pdf import monthly_pdf
from app.services.calendar_ics import build_calendar
from app.services.vault import certificate_expiration, save_pfx, load_pfx, load_office_pfx
from app.services.fiscal_api import emitir_nota
from app.services.mei_limite import avaliar_teto

router = APIRouter(prefix='/api/v1', tags=['Operação'])


def _save_file(data: bytes, contador_id: int, cliente_id: int, ext: str):
    root = get_settings().storage_dir / 'arquivos' / str(contador_id) / str(cliente_id)
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    path = root / (secrets.token_hex(24) + ext)
    with open(path, 'xb') as f:
        path.chmod(0o600)
        f.write(data)
    return relative_storage_path(path.resolve())


async def _read_file(file: UploadFile):
    data = await file.read(get_settings().max_upload_bytes + 1)
    if not data or len(data) > get_settings().max_upload_bytes:
        raise HTTPException(413, 'Arquivo vazio ou acima do limite')
    return data


@router.put('/clientes/{id}/competencias')
async def monthly(id: int, data: CompetenciaIn, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    tenant_cliente(db, c.id, id)
    amount = to_centavos(data.faturamento)
    if amount < 0:
        raise HTTPException(422, 'Faturamento não pode ser negativo')
    item = db.scalar(select(Competencia).where(Competencia.contador_id == c.id, Competencia.cliente_mei_id == id, Competencia.competencia == data.competencia))
    if not item:
        item = Competencia(contador_id=c.id, cliente_mei_id=id, competencia=data.competencia)
        db.add(item)
    if data.das_pago and not item.comprovante_path:
        raise HTTPException(422, 'Anexe um comprovante antes de marcar DAS pago')
    for key, value in data.model_dump(exclude={'faturamento'}).items():
        setattr(item, key, value)
    item.faturamento_centavos = amount
    audit(db, 'competencia_atualizada', f'cliente:{id}', c.id, request)
    db.commit()
    year = int(data.competencia[:4])
    total = db.scalar(select(func.coalesce(func.sum(Competencia.faturamento_centavos + Competencia.faturamento_importado_centavos), 0)).where(
        Competencia.contador_id == c.id, Competencia.cliente_mei_id == id, Competencia.competencia.like(f'{year}-%')))
    client = tenant_cliente(db, c.id, id)
    return {'id': item.id, **avaliar_teto(client, total, year),
            'nota': 'Faturamento informado; a avaliação fiscal cabe ao contador.'}


@router.get('/clientes/{id}/competencias')
async def monthly_list(id: int, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    tenant_cliente(db, c.id, id)
    return [{'competencia': x.competencia, 'faturamento_centavos': x.faturamento_centavos, 'faturamento_importado_centavos': x.faturamento_importado_centavos,
             'das_enviado': x.das_enviado, 'das_vencimento': x.das_vencimento, 'das_pago': x.das_pago, 'honorarios_pagos': x.honorarios_pagos,
             'comprovante_anexado': bool(x.comprovante_path),
             'comprovante_url': f'/api/v1/clientes/{id}/competencias/{x.competencia}/comprovante' if x.comprovante_path else None,
             'observacoes': x.observacoes} for x in db.scalars(select(Competencia).where(
                 Competencia.contador_id == c.id, Competencia.cliente_mei_id == id).order_by(Competencia.competencia.desc()))]


@router.post('/clientes/{id}/competencias/{periodo}/comprovante')
async def receipt(id: int, periodo: str, arquivo: UploadFile = File(...), c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    tenant_cliente(db, c.id, id)
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', periodo):
        raise HTTPException(422, 'Competência inválida')
    item = db.scalar(select(Competencia).where(Competencia.contador_id == c.id, Competencia.cliente_mei_id == id, Competencia.competencia == periodo))
    if not item:
        raise HTTPException(404, 'Competência não encontrada')
    data = await _read_file(arquivo)
    ext = Path(arquivo.filename or '').suffix.lower()
    if ext == '.pdf' and not data.startswith(b'%PDF'):
        raise HTTPException(422, 'PDF inválido')
    if ext not in {'.pdf', '.jpg', '.jpeg', '.png'}:
        raise HTTPException(422, 'Tipo permitido: PDF/JPG/PNG')
    if ext == '.png' and not data.startswith(b'\x89PNG\r\n\x1a\n'):
        raise HTTPException(422, 'PNG inválido')
    if ext in {'.jpg', '.jpeg'} and not data.startswith(b'\xff\xd8\xff'):
        raise HTTPException(422, 'JPG inválido')
    path = _save_file(data, c.id, id, ext)
    old = item.comprovante_path
    item.comprovante_path = path
    db.commit()
    if old:
        resolve_storage_path(old).unlink(missing_ok=True)
    return {'ok': True, 'arquivo': arquivo.filename, 'id_competencia': item.id}


@router.get('/inadimplencia')
async def overdue(competencia: str, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', competencia):
        raise HTTPException(422, 'Competência inválida')
    items = db.execute(select(ClienteMEI, Competencia).join(
        Competencia, (Competencia.cliente_mei_id == ClienteMEI.id) & (Competencia.contador_id == ClienteMEI.contador_id)).where(
        ClienteMEI.contador_id == c.id, Competencia.competencia == competencia, Competencia.honorarios_pagos.is_(False))).all()
    return {'competencia': competencia, 'total_pendente_centavos': sum(cli.honorarios_centavos for cli, _ in items),
            'clientes': [{'id': cli.id, 'nome': cli.nome, 'honorarios_centavos': cli.honorarios_centavos,
                          'cobranca_whatsapp': ('https://wa.me/' + re.sub(r'\D', '', cli.telefone) + '?text=' +
                                                quote('Olá! Sua mensalidade de assessoria referente a '+competencia+' está pendente.'))
                          if re.fullmatch(r'\d{10,13}', re.sub(r'\D', '', cli.telefone)) else None} for cli, _ in items]}


@router.post('/clientes/{id}/importar-xml')
async def import_xml(id: int, request: Request, arquivo: UploadFile = File(...), c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    tenant_cliente(db, c.id, id)
    data = await _read_file(arquivo)
    if not (arquivo.filename or '').lower().endswith('.xml'):
        raise HTTPException(422, 'Informe arquivo XML')
    try:
        doc = parse_nfe_xml(data)
    except Exception as exc:
        raise HTTPException(422, 'XML de nota fiscal inválido') from exc
    path = _save_file(data, c.id, id, '.xml')
    db.add(Documento(contador_id=c.id, cliente_mei_id=id, tipo='nfe_xml',
                     nome_arquivo=Path(arquivo.filename or '').name[:180], storage_path=path))
    audit(db, 'xml_importado', f'cliente:{id}', c.id, request)
    db.commit()
    return doc


@router.post('/clientes/{id}/importar-extrato')
async def import_statement(id: int, request: Request, arquivo: UploadFile = File(...), c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    tenant_cliente(db, c.id, id)
    data = await _read_file(arquivo)
    ext = Path(arquivo.filename or '').suffix.lower().lstrip('.')
    try:
        parsed = parse_statement(data, ext)
    except Exception as exc:
        raise HTTPException(422, f'Não foi possível interpretar o extrato: {str(exc)[:200]}') from exc
    existing = set(db.scalars(select(Transacao.hash_linha).where(Transacao.contador_id == c.id, Transacao.cliente_mei_id == id)))
    imported = 0
    for row in parsed:
        sha = transaction_hash(row)
        if sha in existing:
            continue
        db.add(Transacao(contador_id=c.id, cliente_mei_id=id, data=row['data'], descricao=row['descricao'],
                         valor_centavos=row['valor_centavos'], origem=ext, hash_linha=sha))
        existing.add(sha)
        imported += 1
    audit(db, 'extrato_importado', f'cliente:{id}', c.id, request)
    db.commit()
    return {'importados': imported, 'duplicados': len(parsed)-imported,
            'aviso': 'Movimentações importadas para conferência; não são receita fiscal automaticamente.'}


@router.get('/relatorios/mensal.pdf')
async def monthly_report(competencia: str, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', competencia):
        raise HTTPException(422, 'Competência inválida')
    rows = db.execute(select(ClienteMEI, Competencia).join(Competencia, (
        Competencia.cliente_mei_id == ClienteMEI.id) & (Competencia.contador_id == ClienteMEI.contador_id)).where(
        ClienteMEI.contador_id == c.id, Competencia.competencia == competencia)).all()
    data = monthly_pdf(c.nome_escritorio, competencia, [{
        'nome': cli.nome, 'documento': cli.documento, 'faturamento_centavos': m.faturamento_centavos + m.faturamento_importado_centavos,
        'das_enviado': m.das_enviado, 'das_pago': m.das_pago, 'honorarios_pagos': m.honorarios_pagos} for cli, m in rows])
    return StreamingResponse(BytesIO(data), media_type='application/pdf', headers={
        'Content-Disposition': f'attachment; filename="relatorio-{competencia}.pdf"'})


@router.get('/calendario.ics')
async def calendar(c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    items = db.scalars(select(Obrigacao).where(Obrigacao.contador_id == c.id)).all()
    cals = [{'id': 'ob-' + str(x.id), 'titulo': x.titulo, 'vence_em': x.vence_em} for x in items]
    das = db.execute(select(Competencia, ClienteMEI).join(ClienteMEI, (Competencia.contador_id == ClienteMEI.contador_id) & (Competencia.cliente_mei_id == ClienteMEI.id)).where(Competencia.contador_id == c.id, Competencia.das_vencimento.is_not(None))).all()
    cals.extend({'id': 'das-' + str(m.id), 'titulo': 'DAS ' + cli.nome + ' (' + m.competencia + ')', 'vence_em': m.das_vencimento} for m, cli in das)
    contents = build_calendar(c.id, cals)
    return StreamingResponse(BytesIO(contents), media_type='text/calendar; charset=utf-8', headers={
        'Content-Disposition': 'attachment; filename="obrigacoes.ics"'})


@router.post('/obrigacoes', status_code=201)
async def add_obligation(cliente_mei_id: int, titulo: str, vence_em: date, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    tenant_cliente(db, c.id, cliente_mei_id)
    if not titulo.strip() or len(titulo) > 180:
        raise HTTPException(422, 'Título inválido')
    x = Obrigacao(contador_id=c.id, cliente_mei_id=cliente_mei_id, titulo=titulo, vence_em=vence_em)
    db.add(x)
    audit(db, 'obrigacao_criada', f'cliente:{cliente_mei_id}', c.id, request)
    db.commit()
    return {'id': x.id}


@router.post('/clientes/{id}/certificado-a1')
async def store_a1(id: int, request: Request, arquivo: UploadFile = File(...), senha_pfx: str = Form(...),
                   c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    tenant_cliente(db, c.id, id)
    if not (arquivo.filename or '').lower().endswith(('.pfx','.p12')):
        raise HTTPException(422, 'Envie arquivo .pfx ou .p12')
    data = await _read_file(arquivo)
    try:
        expires = certificate_expiration(data, senha_pfx)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    obj = CertificadoA1(contador_id=c.id, cliente_mei_id=id, nome_arquivo=Path(arquivo.filename or '').name[:180],
                        storage_path='', expira_em=expires)
    db.add(obj)
    db.flush()
    path = save_pfx(data, c.id, id, obj.id)
    obj.storage_path = path
    audit(db, 'certificado_a1_guardado', f'cliente:{id}', c.id, request)
    db.commit()
    return {'id': obj.id, 'expira_em': expires, 'alerta_30_dias': expires <= utcnow() + timedelta(days=30)}


@router.get('/certificados-a1/alertas')
async def a1_alerts(c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    max_date = utcnow() + timedelta(days=30)
    rows = db.execute(select(CertificadoA1, ClienteMEI).join(ClienteMEI, (CertificadoA1.cliente_mei_id == ClienteMEI.id) & (
        CertificadoA1.contador_id == ClienteMEI.contador_id)).where(CertificadoA1.contador_id == c.id, CertificadoA1.expira_em <= max_date)).all()
    alerts = [{'id': cert.id, 'cliente': cli.nome, 'tipo': 'cliente', 'expira_em': cert.expira_em} for cert, cli in rows]
    alerts.extend({'id': cert.id, 'cliente': c.nome_escritorio, 'tipo': 'escritorio', 'expira_em': cert.expira_em}
                  for cert in db.scalars(select(CertificadoEscritorio).where(
                      CertificadoEscritorio.contador_id == c.id, CertificadoEscritorio.expira_em <= max_date)))
    return alerts


@router.post('/notas/emitir')
async def issue_invoice(payload: EmitirNotaIn, request: Request, idempotency_key: str | None = Header(None),
                        c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    cliente = tenant_cliente(db, c.id, payload.cliente_mei_id)
    if cliente.tipo_pessoa != 'CNPJ':
        raise HTTPException(422, 'Emissão requer cliente com CNPJ')
    amount = payload.servico.get('valor_centavos')
    if type(amount) is not int or amount <= 0:
        raise HTTPException(422, 'Serviço requer valor_centavos inteiro positivo')
    settings = get_settings()
    if payload.tipo == 'NFS-e' and not settings.nfse_emissao_habilitada:
        raise HTTPException(503, 'NFS-e Nacional não homologada: emissão desabilitada')
    if payload.tipo == 'NF-e' and not settings.nfe_habilitada:
        raise HTTPException(503, 'NF-e não homologada: emissão desabilitada')
    extra_fiscal = {}
    if payload.tipo == 'NFS-e':
        if not settings.nfse_dps_request_field or not settings.nfse_xsd_path:
            raise HTTPException(503, 'XSD e contrato JSON NFS-e ainda não homologados')
        if not payload.senha_pfx or not payload.dps_xml_base64:
            raise HTTPException(422, 'NFS-e requer DPS XML e senha do A1 para a operação')
        try:
            xml = base64.b64decode(payload.dps_xml_base64, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise HTTPException(422, 'XML DPS em base64 inválido') from exc
        if len(xml) > settings.max_upload_bytes or not xml.lstrip().startswith(b'<'):
            raise HTTPException(422, 'Tamanho ou conteúdo XML inválido')
        if payload.certificado_escritorio_id:
            if not settings.nfse_representacao_homologada:
                raise HTTPException(503, 'Procuração oficial e representação devem ser homologadas')
            declaracao = db.scalar(select(ProcuracaoEletronica).where(ProcuracaoEletronica.contador_id == c.id,
                ProcuracaoEletronica.cliente_mei_id == cliente.id, ProcuracaoEletronica.status == 'declarada'))
            if not declaracao:
                raise HTTPException(403, 'Não existe declaração de procuração para este cliente')
            certificado = db.scalar(select(CertificadoEscritorio).where(CertificadoEscritorio.contador_id == c.id,
                CertificadoEscritorio.id == payload.certificado_escritorio_id))
            if not certificado:
                raise HTTPException(404, 'Certificado do escritório não encontrado')
            pfx = load_office_pfx(certificado.storage_path, c.id, certificado.id)
        elif payload.certificado_cliente_id:
            certificado = db.scalar(select(CertificadoA1).where(CertificadoA1.contador_id == c.id,
                CertificadoA1.cliente_mei_id == cliente.id, CertificadoA1.id == payload.certificado_cliente_id))
            if not certificado:
                raise HTTPException(404, 'Certificado do cliente não encontrado')
            pfx = load_pfx(certificado.storage_path, c.id, cliente.id, certificado.id)
        else:
            raise HTTPException(422, 'Selecione certificado A1 do cliente ou do escritório')
        try:
            certificate_expiration(pfx, payload.senha_pfx)
        except ValueError as exc:
            raise HTTPException(422, 'Certificado A1 ou senha inválidos') from exc
        extra_fiscal = {'pfx': pfx, 'senha_pfx': payload.senha_pfx, 'dps_xml': xml}
    if idempotency_key and not re.fullmatch(r'[a-zA-Z0-9_-]{8,100}', idempotency_key):
        raise HTTPException(422, 'Idempotency-Key inválida')
    key = idempotency_key or secrets.token_urlsafe(32)
    lock_contador(db, c.id)
    previous = db.scalar(select(NotaEmitida).where(NotaEmitida.contador_id == c.id,
        NotaEmitida.cliente_mei_id == cliente.id, NotaEmitida.idempotency_key == key))
    if previous:
        db.rollback()
        return {'id': previous.id, 'status': previous.status, 'id_externo': previous.identificador_externo,
                'repetida': True, 'aviso': 'Reenvio bloqueado. Consulte a emissão antes de tentar novamente.'}
    row = NotaEmitida(contador_id=c.id, cliente_mei_id=cliente.id, provedor='nfse_nacional' if payload.tipo == 'NFS-e' else 'focus',
                      status='aguardando_resposta', idempotency_key=key, competencia=payload.referencia,
                      valor_centavos=amount, origem='emissao', revisao_status='pendente')
    db.add(row)
    db.commit()
    db.refresh(row)
    provider_payload = {'emitente_cnpj': cliente.documento, **payload.model_dump(
        exclude={'certificado_cliente_id', 'certificado_escritorio_id', 'senha_pfx', 'dps_xml_base64'}), **extra_fiscal}
    try:
        response = await emitir_nota(provider_payload, key)
    except HTTPException:
        row.status = 'resultado_indeterminado'
        audit(db, 'nota_emissao_sem_confirmacao', f'nota:{row.id}', c.id, request)
        db.commit()
        raise
    row.provedor = response['provedor']
    row.status = response['status']
    row.identificador_externo = response['id_externo']
    row.chave_acesso = response.get('chave_acesso')
    if response.get('xml'):
        row.xml_path = _save_file(response['xml'], c.id, cliente.id, '.xml')
    audit(db, 'nota_emitida', f'nota:{row.id}', c.id, request)
    db.commit()
    return {'id': row.id, 'provedor': row.provedor, 'status': row.status,
            'id_externo': row.identificador_externo, 'chave_acesso': row.chave_acesso,
            'aviso': 'Nota registrada para revisão, sem alterar faturamento automaticamente.'}


@router.get('/clientes/{id}/notas')
async def listar_notas(id: int, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    tenant_cliente(db, c.id, id)
    rows = db.scalars(select(NotaEmitida).where(NotaEmitida.contador_id == c.id,
        NotaEmitida.cliente_mei_id == id).order_by(NotaEmitida.id.desc()).limit(200)).all()
    return [{'id': x.id, 'status': x.status, 'origem': x.origem,
             'chave_acesso': x.chave_acesso, 'valor_centavos': x.valor_centavos,
             'competencia': x.competencia, 'revisao_status': x.revisao_status,
             'competencia_confirmada': x.competencia_confirmada} for x in rows]


@router.post('/clientes/{id}/notas/{nota_id}/revisar')
async def revisar_nota(id: int, nota_id: int, payload: RevisaoTransacaoIn, request: Request,
                      c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    lock_contador(db, c.id)
    tenant_cliente(db, c.id, id)
    nota = db.scalar(select(NotaEmitida).where(NotaEmitida.contador_id == c.id,
        NotaEmitida.cliente_mei_id == id, NotaEmitida.id == nota_id))
    if not nota:
        db.rollback()
        raise HTTPException(404, 'Nota não encontrada')
    if payload.decisao == 'receita' and (not payload.confirmar_faturamento or not payload.competencia or nota.valor_centavos <= 0):
        db.rollback()
        raise HTTPException(422, 'Confirme a receita explicitamente e indique a competência')
    if nota.status not in {'autorizado', 'emitida', 'importada_confirmada'} and payload.decisao == 'receita':
        db.rollback()
        raise HTTPException(409, 'Nota sem autorização confirmada não pode alimentar o faturamento')
    if nota.revisao_status == 'receita' and nota.competencia_confirmada:
        old = db.scalar(select(Competencia).where(Competencia.contador_id == c.id,
            Competencia.cliente_mei_id == id, Competencia.competencia == nota.competencia_confirmada))
        if old:
            old.faturamento_importado_centavos -= nota.valor_centavos
            if old.faturamento_importado_centavos < 0:
                db.rollback()
                raise HTTPException(409, 'Inconsistência na competência; revisão manual necessária')
    if payload.decisao == 'receita':
        m = db.scalar(select(Competencia).where(Competencia.contador_id == c.id,
            Competencia.cliente_mei_id == id, Competencia.competencia == payload.competencia))
        if not m:
            m = Competencia(contador_id=c.id, cliente_mei_id=id, competencia=payload.competencia,
                            faturamento_centavos=0, faturamento_importado_centavos=0)
            db.add(m)
        m.faturamento_importado_centavos += nota.valor_centavos
        nota.competencia_confirmada = payload.competencia
    else:
        nota.competencia_confirmada = None
    nota.revisao_status = payload.decisao
    audit(db, 'nota_revisada', f'nota:{nota_id}', c.id, request)
    db.commit()
    return {'id': nota.id, 'revisao_status': nota.revisao_status,
            'competencia_confirmada': nota.competencia_confirmada}


@router.get('/clientes/{id}/transacoes')
async def list_transactions(id: int, pagina: int = 1, tamanho: int = 50, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    tenant_cliente(db, c.id, id)
    if pagina < 1 or not 1 <= tamanho <= 100:
        raise HTTPException(422, 'Paginação inválida')
    items = db.scalars(select(Transacao).where(Transacao.contador_id == c.id, Transacao.cliente_mei_id == id)
        .order_by(Transacao.data.desc(), Transacao.id.desc()).offset((pagina-1)*tamanho).limit(tamanho)).all()
    return [{'id':x.id,'data':x.data,'descricao':x.descricao,'valor_centavos':x.valor_centavos,
             'origem':x.origem,'revisao_status':x.revisao_status,'competencia_confirmada':x.competencia_confirmada} for x in items]


@router.post('/clientes/{id}/transacoes/{txid}/revisar')
async def review_transaction(id: int, txid: int, payload: RevisaoTransacaoIn, request: Request,
                             c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    lock_contador(db, c.id)
    tenant_cliente(db, c.id, id)
    tx = db.scalar(select(Transacao).where(Transacao.contador_id == c.id, Transacao.cliente_mei_id == id, Transacao.id == txid))
    if tx is None:
        db.rollback()
        raise HTTPException(404, 'Transação não encontrada')
    if payload.decisao == 'receita' and (not payload.confirmar_faturamento or not payload.competencia or tx.valor_centavos <= 0):
        db.rollback()
        raise HTTPException(422, 'Confirme explicitamente a receita positiva e informe a competência')
    if tx.revisao_status == 'receita' and tx.competencia_confirmada:
        old = db.scalar(select(Competencia).where(Competencia.contador_id == c.id,
            Competencia.cliente_mei_id == id, Competencia.competencia == tx.competencia_confirmada))
        if old:
            old.faturamento_importado_centavos -= tx.valor_centavos
            if old.faturamento_importado_centavos < 0:
                db.rollback()
                raise HTTPException(409, 'Inconsistência de valores na competência; revise manualmente')
    if payload.decisao == 'receita':
        new = db.scalar(select(Competencia).where(Competencia.contador_id == c.id,
            Competencia.cliente_mei_id == id, Competencia.competencia == payload.competencia))
        if not new:
            new = Competencia(contador_id=c.id, cliente_mei_id=id, competencia=payload.competencia,
                              faturamento_centavos=0, faturamento_importado_centavos=0)
            db.add(new)
        new.faturamento_importado_centavos += tx.valor_centavos
        tx.competencia_confirmada = payload.competencia
    else:
        tx.competencia_confirmada = None
    tx.revisao_status = payload.decisao
    audit(db, 'transacao_revisada', f'transacao:{txid}', c.id, request)
    db.commit()
    return {'id':txid,'revisao_status':tx.revisao_status,'competencia_confirmada':tx.competencia_confirmada}


@router.get('/clientes/{id}/documentos')
async def list_documents(id: int, pagina: int = 1, tamanho: int = 50,
                         c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    tenant_cliente(db, c.id, id)
    if pagina < 1 or not 1 <= tamanho <= 100:
        raise HTTPException(422, 'Paginação inválida')
    rows = db.scalars(select(Documento).where(Documento.contador_id == c.id, Documento.cliente_mei_id == id)
        .order_by(Documento.id.desc()).offset((pagina-1)*tamanho).limit(tamanho)).all()
    return [{'id':x.id,'tipo':x.tipo,'nome_arquivo':x.nome_arquivo,'criado_em':x.criado_em,
             'download_url': f'/api/v1/clientes/{id}/documentos/{x.id}/download'} for x in rows]


@router.get('/clientes/{id}/documentos/{docid}/download')
async def download_document(id: int, docid: int, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    tenant_cliente(db, c.id, id)
    row = db.scalar(select(Documento).where(Documento.contador_id == c.id, Documento.cliente_mei_id == id, Documento.id == docid))
    if row is None:
        raise HTTPException(404, 'Documento não encontrado')
    try:
        path = resolve_storage_path(row.storage_path)
    except ValueError as exc:
        raise HTTPException(404, 'Arquivo indisponível') from exc
    if not path.is_file():
        raise HTTPException(404, 'Arquivo não encontrado')
    return FileResponse(path, filename=Path(row.nome_arquivo).name, media_type='application/octet-stream')


@router.get('/clientes/{id}/competencias/{periodo}/comprovante')
async def download_receipt(id: int, periodo: str, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    tenant_cliente(db, c.id, id)
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', periodo):
        raise HTTPException(422, 'Competência inválida')
    row = db.scalar(select(Competencia).where(Competencia.contador_id == c.id,
        Competencia.cliente_mei_id == id, Competencia.competencia == periodo))
    if not row or not row.comprovante_path:
        raise HTTPException(404, 'Comprovante não encontrado')
    try:
        path = resolve_storage_path(row.comprovante_path)
    except ValueError as exc:
        raise HTTPException(404, 'Arquivo indisponível') from exc
    if not path.is_file():
        raise HTTPException(404, 'Arquivo não encontrado')
    return FileResponse(path, filename='comprovante-'+periodo+path.suffix, media_type='application/octet-stream')


@router.get('/obrigacoes')
async def list_obligations(c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    rows = db.scalars(select(Obrigacao).where(Obrigacao.contador_id == c.id)
        .order_by(Obrigacao.vence_em, Obrigacao.id).limit(200)).all()
    return [{'id':x.id,'cliente_mei_id':x.cliente_mei_id,'titulo':x.titulo,'vence_em':x.vence_em} for x in rows]


@router.delete('/obrigacoes/{oid}',status_code=204)
async def delete_obligation(oid: int, request: Request, c: Contador = Depends(current_contador), db: Session = Depends(get_db)):
    row = db.scalar(select(Obrigacao).where(Obrigacao.contador_id == c.id, Obrigacao.id == oid))
    if row is None:
        raise HTTPException(404, 'Obrigação não encontrada')
    db.delete(row)
    audit(db, 'obrigacao_excluida', f'obrigacao:{oid}', c.id, request)
    db.commit()
