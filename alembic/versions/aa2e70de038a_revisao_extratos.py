"""Separate explicitly confirmed bank receipts from manually entered revenue.

Revision ID: aa2e70de038a
Revises: 9e4a131a1ac1
"""
from alembic import op
import sqlalchemy as sa

revision = 'aa2e70de038a'
down_revision = '9e4a131a1ac1'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('competencias', sa.Column('faturamento_importado_centavos', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('transacoes', sa.Column('revisao_status', sa.String(16), nullable=False, server_default='pendente'))
    op.add_column('transacoes', sa.Column('competencia_confirmada', sa.String(7), nullable=True))


def downgrade():
    with op.batch_alter_table('transacoes') as batch:
        batch.drop_column('competencia_confirmada')
        batch.drop_column('revisao_status')
    with op.batch_alter_table('competencias') as batch:
        batch.drop_column('faturamento_importado_centavos')
