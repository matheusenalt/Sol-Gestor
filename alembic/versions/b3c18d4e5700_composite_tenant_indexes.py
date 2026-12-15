"""Composite indexes for tenant client lookups.

Revision ID: b3c18d4e5700
Revises: aa2e70de038a
"""
from alembic import op

revision = 'b3c18d4e5700'
down_revision = 'aa2e70de038a'
branch_labels = None
depends_on = None

TABLES = ('transacoes', 'documentos', 'certificados_a1', 'obrigacoes',
          'notas_emitidas', 'servicos', 'tarefas', 'agendamentos')

def upgrade():
    for table in TABLES:
        op.create_index(f'ix_{table}_contador_cliente', table, ['contador_id', 'cliente_mei_id'])

def downgrade():
    for table in reversed(TABLES):
        op.drop_index(f'ix_{table}_contador_cliente', table_name=table)
