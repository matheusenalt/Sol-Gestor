import csv
import hashlib
import io
import re
from datetime import datetime
from defusedxml import ElementTree
from app.core.money import to_centavos

PDF_LINE = re.compile(r'^\s*(?P<date>\d{2}[/\-]\d{2}[/\-]\d{4})\s+(?P<description>.+?)\s+(?P<amount>[-+]?\s*(?:R\$\s*)?(?:\d{1,3}(?:\.\d{3})*|\d+),\d{2})\s*(?P<type>[CD])?\s*$', re.I)


def _date(value: str):
    value = str(value).strip()[:10]
    for fmt in ('%d/%m/%Y', '%d-%m-%Y', '%Y-%m-%d', '%Y%m%d'):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError('Data não reconhecida')


def _parsed_row(date: str, description: str, money: str):
    d = _date(date)
    desc = description.strip()[:500]
    if not desc:
        raise ValueError('Descrição vazia')
    return {'data': d, 'descricao': desc, 'valor_centavos': to_centavos(money)}


def parse_statement(content: bytes, ext: str):
    ext = ext.lower().lstrip('.')
    if ext == 'pdf':
        return _pdf(content)
    try:
        text = content.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = content.decode('cp1252')
    if ext == 'ofx':
        result = []
        for match in re.finditer(r'<STMTTRN>(.*?)(?:</STMTTRN>|(?=<STMTTRN>)|$)', text, re.I | re.S):
            block = match.group(1)
            def part(name):
                m = re.search(r'<' + name + r'>\s*([^<\r\n]+)', block, re.I)
                return m.group(1).strip() if m else ''
            if not part('TRNAMT'):
                continue
            result.append(_parsed_row(part('DTPOSTED')[:8], part('MEMO') or part('NAME') or 'Movimentação', part('TRNAMT').replace('.', ',')))
        if not result:
            raise ValueError('OFX sem movimentos reconhecíveis')
        return result
    if ext == 'csv':
        delimiter = ';' if text[:4000].count(';') >= text[:4000].count(',') else ','
        rows = csv.DictReader(io.StringIO(text), delimiter=delimiter)
        if not rows.fieldnames:
            raise ValueError('CSV sem cabeçalhos')
        keys = {re.sub(r'[^a-z]', '', key.lower()): key for key in rows.fieldnames}
        def field(row, *names):
            for name in names:
                key = keys.get(name)
                if key and row.get(key):
                    return row[key]
            return ''
        if not field(dict.fromkeys(rows.fieldnames, 'teste'), 'data', 'date'):
            raise ValueError('CSV deve ter coluna Data')
        result = []
        for row in rows:
            try:
                date = field(row, 'data', 'date')
                desc = field(row, 'descricao', 'historico', 'description', 'memo') or 'Movimentação'
                money = field(row, 'valor', 'amount')
                if money:
                    result.append(_parsed_row(date, desc, money))
                else:
                    credit = to_centavos(field(row, 'credito') or '0')
                    debit = to_centavos(field(row, 'debito') or '0')
                    result.append({'data': _date(date), 'descricao': desc[:500], 'valor_centavos': credit - debit})
            except ValueError:
                continue
        if not result:
            raise ValueError('CSV sem movimentações válidas')
        return result
    raise ValueError('Extrato deve ser PDF, CSV ou OFX')


def _pdf(content: bytes):
    from pypdf import PdfReader
    if len(content) > 10_000_000:
        raise ValueError('PDF excede limite permitido')
    pdf = PdfReader(io.BytesIO(content), strict=False)
    if pdf.is_encrypted or len(pdf.pages) > 100:
        raise ValueError('PDF protegido ou muito extenso')
    lines = []
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(content)) as document:
            for page in document.pages:
                lines.extend((page.extract_text(layout=False) or '').splitlines())
                for table in page.extract_tables() or []:
                    for row in table:
                        lines.append(' '.join(str(col or '').replace('\n', ' ') for col in row))
    except (ImportError, ValueError):
        pass
    if not lines:
        for page in pdf.pages:
            lines.extend((page.extract_text() or '').splitlines())
    result, seen = [], set()
    for line in lines:
        match = PDF_LINE.match(line.strip())
        if not match:
            continue
        desc = match.group('description')
        if re.search(r'\b(saldo anterior|saldo atual|saldo disponível|total do dia)\b', desc, re.I):
            continue
        amount = match.group('amount').replace('R$', '').replace(' ', '')
        cents = to_centavos(amount)
        if match.group('type'):
            cents = abs(cents) * (1 if match.group('type').upper() == 'C' else -1)
        row = {'data': _date(match.group('date')), 'descricao': desc[:500], 'valor_centavos': cents}
        fingerprint = (row['data'], row['descricao'], row['valor_centavos'])
        if fingerprint not in seen:
            result.append(row)
            seen.add(fingerprint)
    if not result:
        raise ValueError('Sem lançamentos PDF reconhecíveis. Confirme o layout ou use CSV/OFX')
    return result


def parse_nfe_xml(content: bytes):
    if b'<!DOCTYPE' in content.upper():
        raise ValueError('XML com DTD não permitido')
    root = ElementTree.fromstring(content)
    inf = root.find('.//{*}infNFe')
    if inf is None:
        raise ValueError('XML sem NF-e reconhecível')
    def find(element, key):
        node = element.find('.//{*}' + key) if element is not None else None
        return (node.text or '').strip() if node is not None else ''
    emit = inf.find('./{*}emit')
    dest = inf.find('./{*}dest')
    ide = inf.find('./{*}ide')
    total = inf.find('./{*}total')
    return {'numero': find(ide, 'nNF'), 'emissao': find(ide, 'dhEmi') or find(ide, 'dEmi'),
            'emitente': find(emit, 'xNome'), 'cnpj_emitente': find(emit, 'CNPJ'),
            'destinatario': find(dest, 'xNome'), 'cnpj_destinatario': find(dest, 'CNPJ'),
            'valor_centavos': to_centavos(find(total, 'vNF')), 'itens': len(inf.findall('./{*}det'))}


def transaction_hash(item):
    raw = f"{item['data']}|{item['descricao']}|{item['valor_centavos']}"
    return hashlib.sha256(raw.encode('utf8')).hexdigest()
