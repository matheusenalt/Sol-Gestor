from app.core.db_lock import lock_contador
from app.core.config import get_settings
import csv
import io
import zipfile
from datetime import date, datetime
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.core.money import to_centavos
from app.models.entities import ClienteMEI, Contador
from app.schemas.api import ClienteIn

HEADERS = ['nome', 'tipo_pessoa', 'documento', 'razao_social', 'fantasia', 'telefone', 'email', 'honorarios', 'abertura_em']
EXAMPLE = ['Maria Silva', 'CNPJ', '11.222.333/0001-81', 'Maria Silva Serviços', 'MS Serviços', '31999998888', 'maria@exemplo.com', '150,00', '2026-01-01']


def modelo(tipo: str = 'xlsx'):
    if tipo == 'csv':
        text = io.StringIO()
        writer = csv.writer(text, delimiter=';')
        writer.writerows([HEADERS, EXAMPLE])
        return ('\ufeff' + text.getvalue()).encode('utf-8'), 'text/csv; charset=utf-8', 'modelo-clientes.csv'
    if tipo != 'xlsx':
        raise ValueError('Formato suportado: xlsx ou csv')
    wb = Workbook()
    ws = wb.active
    ws.title = 'Clientes MEI'
    ws.append(HEADERS)
    ws.append(EXAMPLE)
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.number_format = '@'
    stream = io.BytesIO()
    wb.save(stream)
    return stream.getvalue(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'modelo-clientes.xlsx'


def _rows(content: bytes, filename: str):
    if filename.lower().endswith('.xlsx'):
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            info = archive.infolist()
            if len(info) > 100 or sum(x.file_size for x in info) > 30_000_000:
                raise ValueError('Planilha contém dados compactados acima do limite seguro')
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        try:
            rows = wb.active.iter_rows(values_only=True)
            for n, values in enumerate(rows, 1):
                if n > 50_001:
                    raise ValueError('Limite de 50 mil linhas por planilha')
                yield n, [str(v.date() if isinstance(v, datetime) else v).strip() if v is not None else '' for v in values]
        finally:
            wb.close()
    elif filename.lower().endswith('.csv'):
        try:
            decoded = content.decode('utf-8-sig')
        except UnicodeDecodeError:
            decoded = content.decode('cp1252')
        for n, row in enumerate(csv.reader(io.StringIO(decoded), delimiter=';'), 1):
            if n > 50_001:
                raise ValueError('Limite de 50 mil linhas por planilha')
            yield n, row
    else:
        raise ValueError('Envie um arquivo .xlsx ou .csv')


def importar(db: Session, contador_id: int, content: bytes, filename: str):
    if not content:
        raise ValueError('Planilha vazia')
    iterator = iter(_rows(content, filename))
    try:
        header_line, headers = next(iterator)
    except StopIteration as exc:
        raise ValueError('Planilha vazia') from exc
    if [h.lower().strip() for h in headers] != HEADERS:
        raise ValueError('Cabeçalhos inválidos; baixe o modelo oficial')
    valid, errors, duplicates = [], [], []
    seen = set()
    for line, fields in iterator:
        if not fields or not any(str(x).strip() for x in fields):
            continue
        if len(fields) != len(HEADERS):
            errors.append({'linha': line, 'motivo': 'Número incorreto de colunas'})
            continue
        try:
            raw = dict(zip(HEADERS, fields))
            if raw['abertura_em'] == '':
                raw['abertura_em'] = None
            item = ClienteIn.model_validate(raw)
            if item.documento in seen:
                duplicates.append({'linha': line, 'documento': item.documento, 'motivo': 'Duplicado na planilha'})
                continue
            seen.add(item.documento)
            valid.append((line, item))
        except Exception as exc:
            errors.append({'linha': line, 'motivo': str(exc).split('For further information', 1)[0][:240]})
    contador = lock_contador(db, contador_id)
    if not contador:
        raise ValueError('Contador não encontrado')
    existing = set(db.scalars(select(ClienteMEI.documento).where(ClienteMEI.contador_id == contador_id)).all())
    quantity_meis = db.scalar(select(func.count(ClienteMEI.id)).where(ClienteMEI.contador_id == contador_id, ClienteMEI.tipo_pessoa == 'CNPJ')) or 0
    quantity_cpf = db.scalar(select(func.count(ClienteMEI.id)).where(ClienteMEI.contador_id == contador_id, ClienteMEI.tipo_pessoa == 'CPF')) or 0
    capacity = contador.limite_meis - quantity_meis
    cpf_capacity = min(contador.limite_meis, get_settings().max_cpf_clients) - quantity_cpf
    new = []
    for line, item in valid:
        if item.documento in existing:
            duplicates.append({'linha': line, 'documento': item.documento, 'motivo': 'Já cadastrado no escritório'})
        else:
            new.append((line, item))
    requested_meis = sum(item.tipo_pessoa == 'CNPJ' for _, item in new)
    requested_cpf = sum(item.tipo_pessoa == 'CPF' for _, item in new)
    if requested_meis > capacity or requested_cpf > cpf_capacity:
        db.rollback()
        return {'importados': 0, 'duplicados': duplicates, 'erros': errors, 'limite_excedido': True,
                'disponiveis': {'CNPJ': max(0, capacity), 'CPF': max(0, cpf_capacity)}, 'solicitados': {'CNPJ': requested_meis, 'CPF': requested_cpf}, 'aviso': 'Nenhuma nova linha importada: capacidade de clientes insuficiente'}
    for _, item in new:
        db.add(ClienteMEI(contador_id=contador_id, nome=item.nome, documento=item.documento,
            tipo_pessoa=item.tipo_pessoa, razao_social=item.razao_social, fantasia=item.fantasia,
            telefone=item.telefone, email=item.email, honorarios_centavos=to_centavos(item.honorarios),
            abertura_em=item.abertura_em))
    db.commit()
    return {'importados': len(new), 'duplicados': duplicates, 'erros': errors, 'limite_excedido': False,
            'disponiveis': {'CNPJ': capacity - requested_meis, 'CPF': cpf_capacity - requested_cpf}, 'solicitados': {'CNPJ': requested_meis, 'CPF': requested_cpf}}
