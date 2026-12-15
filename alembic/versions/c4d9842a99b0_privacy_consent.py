"""Privacy notice acceptance tracking.

Revision ID: c4d9842a99b0
Revises: b3c18d4e5700
"""
from alembic import op
import sqlalchemy as sa

revision = 'c4d9842a99b0'
down_revision = 'b3c18d4e5700'
branch_labels = None
depends_on = None

def upgrade():
    op.create_table('consentimentos',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('contador_id', sa.Integer(), sa.ForeignKey('contadores.id', ondelete='CASCADE'), nullable=False),
        sa.Column('proposito', sa.String(120), nullable=False),
        sa.Column('versao_politica', sa.String(32), nullable=False),
        sa.Column('registrado_em', sa.DateTime(), nullable=False))
    op.create_index('ix_consentimentos_contador_id', 'consentimentos', ['contador_id'])

def downgrade():
    op.drop_index('ix_consentimentos_contador_id', table_name='consentimentos')
    op.drop_table('consentimentos')
