from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
from app.core.money import reais


def monthly_pdf(office: str, period: str, rows: list[dict]):
    out = BytesIO()
    doc = SimpleDocTemplate(out, pagesize=landscape(A4), topMargin=30, bottomMargin=30)
    style = ParagraphStyle('body', fontSize=9, leading=13)
    cell = ParagraphStyle('cell', fontSize=8, leading=10)
    def p(value):
        return Paragraph(escape(str(value)), cell)
    total = sum(row['faturamento_centavos'] for row in rows)
    table = [[p(x) for x in ('Cliente', 'Documento', 'Faturamento', 'DAS enviado', 'DAS pago', 'Honorários pagos')]]
    for row in rows:
        table.append([p(row['nome']), p(row['documento']), p(reais(row['faturamento_centavos'])),
                      p('Sim' if row['das_enviado'] else 'Não'), p('Sim' if row['das_pago'] else 'Não'),
                      p('Sim' if row['honorarios_pagos'] else 'Não')])
    t = Table(table, colWidths=[170,130,120,100,100,120], repeatRows=1)
    t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.lightgrey),('GRID',(0,0),(-1,-1),0.3,colors.grey),
                           ('VALIGN',(0,0),(-1,-1),'TOP'),('BOTTOMPADDING',(0,0),(-1,-1),8)]))
    doc.build([Paragraph(escape(office + ' — Controle ' + period), style), Spacer(1,12),
               Paragraph(f'{len(rows)} registros | Faturamento informado: {escape(reais(total))}',style), Spacer(1,10), t,
               Spacer(1,12), Paragraph('Conferência interna: não substitui obrigações fiscais.',style)])
    return out.getvalue()


def document_pdf(office: str, template: str, client: dict):
    import re
    values = {'pessoa': client['nome'], 'empresa': client['razao_social'],
              'fantasia': client['fantasia'], 'cnpj': client['documento'] if client['tipo_pessoa'] == 'CNPJ' else '',
              'cpf': client['documento'] if client['tipo_pessoa'] == 'CPF' else '', 'escritorio': office}
    body = re.sub(r'\{\{\s*(\w+)\s*\}\}', lambda match: str(values.get(match.group(1), '')), template)
    pdf = BytesIO()
    doc = SimpleDocTemplate(pdf, pagesize=A4, topMargin=40, bottomMargin=40)
    style = ParagraphStyle('document-body', fontSize=10, leading=14, spaceAfter=8)
    paragraphs = [Paragraph(escape(line or ' '), style) for line in body.splitlines()[:1000]]
    doc.build(paragraphs or [Paragraph(' ', style)])
    return pdf.getvalue()
