import argparse
import json
import hashlib
import shutil
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from sqlalchemy import select, func
from app.core.money import to_centavos
from app.models.database import SessionLocal, engine
from app.core.db_lock import lock_contador
from app.core.config import get_settings
from app.models.entities import Contador, ClienteMEI, Competencia, Transacao, Servico, Tarefa, Agendamento, ModeloDocumento, ImportacaoLegado
from app.services.validacao import normalize_doc, cnpj_valid, cpf_valid
from app.services.parsers import transaction_hash


def _as_date(value):
    try:
        return date.fromisoformat(str(value).strip()) if value else None
    except ValueError:
        return None


def read_table(conn, table):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        return []
    return [dict(x) for x in conn.execute('SELECT * FROM '+table)]


def migrate(source: Path, tenant_id: int, confirm: bool):
    if not source.is_file() or source.suffix.lower() != '.db':
        raise ValueError('Informe um banco SQLite legado .db extraído/decriptografado no ambiente original')
    if engine.dialect.name != 'sqlite':
        raise ValueError('Script de importação legado suporta destino SQLite')
    db_path = engine.url.database
    if not db_path or str(source.resolve()) == str(Path(db_path).resolve()):
        raise ValueError('Fonte e destino devem ser bancos diferentes')
    with sqlite3.connect(str(source), uri=False) as legacy:
        legacy.row_factory = sqlite3.Row
        if legacy.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('Banco legado falhou no integrity_check')
        data = {t: read_table(legacy, t) for t in ('clients', 'monthly_controls', 'transactions', 'services', 'tasks', 'appointments', 'templates')}
    issues = []
    with source.open('rb') as stream:
        source_hash = hashlib.file_digest(stream, 'sha256').hexdigest()
    with SessionLocal() as db:
        if db.scalar(select(ImportacaoLegado.id).where(ImportacaoLegado.contador_id == tenant_id, ImportacaoLegado.arquivo_sha256 == source_hash)):
            raise ValueError('Este arquivo legado já foi importado; nenhuma alteração realizada')
        tenant = lock_contador(db, tenant_id)
        if not tenant or tenant.is_superadmin:
            raise ValueError('Contador de destino não encontrado')
        previous = {x.documento: x.id for x in db.scalars(select(ClienteMEI).where(ClienteMEI.contador_id == tenant_id))}
        client_id_map = {}
        new_clients = []
        for c in data['clients']:
            doc = normalize_doc(c.get('cnpj') if c.get('tipo') != 'IRPF' else c.get('cpf'))
            kind = 'CPF' if c.get('tipo') == 'IRPF' else 'CNPJ'
            if not (cpf_valid(doc) if kind == 'CPF' else cnpj_valid(doc)):
                issues.append({'tabela': 'clients', 'id': c['id'], 'motivo': 'Documento inválido; ignorado'})
                continue
            try:
                cents = to_centavos(c.get('honorarios') or '0')
            except ValueError:
                issues.append({'tabela': 'clients', 'id': c['id'], 'motivo': 'Honorários inválidos; ignorado'})
                continue
            if cents < 0:
                issues.append({'tabela': 'clients', 'id': c['id'], 'motivo': 'Honorários negativos; ignorado'})
                continue
            client_id_map[c['id']] = previous.get(doc)
            if doc not in previous:
                new_clients.append((c, doc, kind, cents))
                previous[doc] = None
        for tipo in ('CPF', 'CNPJ'):
            existing_count = db.scalar(select(func.count(ClienteMEI.id)).where(
                ClienteMEI.contador_id == tenant_id, ClienteMEI.tipo_pessoa == tipo)) or 0
            ceiling = min(tenant.limite_meis, get_settings().max_cpf_clients) if tipo == 'CPF' else tenant.limite_meis
            if existing_count + sum(kind == tipo for _, _, kind, _ in new_clients) > ceiling:
                raise ValueError(f'Importação ultrapassaria limite de {tenant.limite_meis} clientes {tipo}; ajuste plano antes')
        report = {'tenant_id': tenant_id, 'clientes_novos': len(new_clients), 'registros_legados': {k: len(v) for k, v in data.items()},
                  'avisos': issues, 'confirmado': confirm,
                  'nota': 'Arquivos protegidos .sgdoc/.sgvault e backups criptografados exigem exportação no Windows original; não são copiados.'}
        if not confirm:
            return report
        backup = Path(str(db_path) + '.bak-' + datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
        with sqlite3.connect(str(db_path)) as src, sqlite3.connect(str(backup)) as dst:
            src.backup(dst)
        report['backup_destino'] = str(backup)
        for c, doc, kind, cents in new_clients:
            obj = ClienteMEI(contador_id=tenant_id, nome=c.get('pessoa') or 'Sem nome', tipo_pessoa=kind,
                documento=doc, razao_social=c.get('empresa') or '', fantasia=c.get('fantasia') or '',
                telefone=c.get('contato') or '', email=c.get('email') or '', honorarios_centavos=cents,
                abertura_em=_as_date(c.get('abertura')))
            db.add(obj)
            db.flush()
            client_id_map[c['id']] = obj.id
        for c in data['clients']:
            if c['id'] in client_id_map and client_id_map[c['id']] is None:
                client_id_map[c['id']] = db.scalar(select(ClienteMEI.id).where(ClienteMEI.contador_id == tenant_id,
                                                                        ClienteMEI.documento == normalize_doc(c.get('cnpj') if c.get('tipo') != 'IRPF' else c.get('cpf'))))
        counts = {}
        def insert(table, name, fn):
            num = 0
            for row in data[table]:
                if row.get('client_id') is not None and not client_id_map.get(row['client_id']):
                    continue
                try:
                    obj = fn(row)
                    if obj is None:
                        continue
                    db.add(obj)
                    num += 1
                except (ValueError, TypeError, KeyError) as exc:
                    issues.append({'tabela': table, 'id': row.get('id'), 'motivo': str(exc)[:180]})
            counts[name] = num
        existing_month = {(c.cliente_mei_id, c.competencia) for c in db.scalars(select(Competencia).where(Competencia.contador_id == tenant_id))}
        def monthly(r):
            key = (client_id_map[r['client_id']],r['competencia'])
            if key in existing_month:return None
            if to_centavos(r['receita']) < 0:raise ValueError('Receita negativa')
            existing_month.add(key)
            return Competencia(contador_id=tenant_id, cliente_mei_id=key[0], competencia=key[1],
                    faturamento_centavos=to_centavos(r['receita']), das_enviado=bool(r.get('das_enviado')),
                    das_pago=bool(r.get('das_pago')), honorarios_pagos=bool(r.get('mensalidade_paga')),
                    extratos_recebidos=bool(r.get('extratos_recebidos')), observacoes=r.get('anotacoes') or '')
        insert('monthly_controls','competencias',monthly)
        hashes = set(db.scalars(select(Transacao.hash_linha).where(Transacao.contador_id == tenant_id)))
        def transaction(r):
            row = {'data':r['data'],'descricao':r['descricao'],'valor_centavos':to_centavos(r['valor'])}
            digest = transaction_hash(row)
            if digest in hashes:return None
            hashes.add(digest)
            return Transacao(contador_id=tenant_id, cliente_mei_id=client_id_map[r['client_id']],
                            data=row['data'], descricao=row['descricao'], valor_centavos=row['valor_centavos'],
                            origem='legado', hash_linha=digest)
        insert('transactions','transacoes',transaction)
        def service(r):
            charged, received = to_centavos(r['cobrado']), to_centavos(r['recebido'])
            if not 0 <= received <= charged:raise ValueError('Cobrança ou recebimento inválido')
            return Servico(contador_id=tenant_id, cliente_mei_id=client_id_map[r['client_id']],
                          descricao=r['descricao'], data_servico=_as_date(r.get('data_servico')),
                          cobrado_centavos=charged, recebido_centavos=received)
        insert('services','servicos',service)
        insert('tasks','tarefas',lambda r:Tarefa(contador_id=tenant_id, cliente_mei_id=client_id_map.get(r['client_id']),
                 titulo=r['titulo'],descricao=r.get('descricao') or '',prazo=_as_date(r.get('prazo')),status=r.get('status') or 'Pendente'))
        insert('appointments','agendamentos',lambda r:Agendamento(contador_id=tenant_id,
                cliente_mei_id=client_id_map.get(r['client_id']), data=_as_date(r['data']) or date.today(),
                titulo=r['titulo'], notas=r.get('notas') or ''))
        existing_models = set(db.scalars(select(ModeloDocumento.nome).where(ModeloDocumento.contador_id == tenant_id)))
        def template(r):
            if r['nome'] in existing_models:return None
            existing_models.add(r['nome'])
            return ModeloDocumento(contador_id=tenant_id,nome=r['nome'],texto=r['texto'])
        insert('templates','modelos_documento',template)
        db.add(ImportacaoLegado(contador_id=tenant_id, arquivo_sha256=source_hash))
        db.commit()
        report['importados'] = counts
        return report


def main():
    parser = argparse.ArgumentParser(description='Importação offline com backup e conversão estrita de centavos')
    parser.add_argument('--origem', required=True)
    parser.add_argument('--contador-id', type=int, required=True)
    parser.add_argument('--confirmar', action='store_true')
    args = parser.parse_args()
    print(json.dumps(migrate(Path(args.origem), args.contador_id, args.confirmar), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
