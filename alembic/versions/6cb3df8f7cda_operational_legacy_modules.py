"""operational legacy modules

Revision ID: 6cb3df8f7cda
Revises: 0c12a2749dc1
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '6cb3df8f7cda'
down_revision: Union[str, None] = '0c12a2749dc1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    op.create_table('modelos_documento',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('contador_id', sa.Integer(), nullable=False),
    sa.Column('nome', sa.String(length=180), nullable=False),
    sa.Column('texto', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['contador_id'], ['contadores.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('contador_id', 'nome')
    )
    op.create_table('agendamentos',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('contador_id', sa.Integer(), nullable=False),
    sa.Column('cliente_mei_id', sa.Integer(), nullable=True),
    sa.Column('data', sa.Date(), nullable=False),
    sa.Column('titulo', sa.String(length=180), nullable=False),
    sa.Column('notas', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['contador_id', 'cliente_mei_id'], ['clientes_mei.contador_id', 'clientes_mei.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['contador_id'], ['contadores.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('servicos',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('contador_id', sa.Integer(), nullable=False),
    sa.Column('cliente_mei_id', sa.Integer(), nullable=False),
    sa.Column('descricao', sa.String(length=500), nullable=False),
    sa.Column('data_servico', sa.Date(), nullable=True),
    sa.Column('cobrado_centavos', sa.Integer(), nullable=False),
    sa.Column('recebido_centavos', sa.Integer(), nullable=False),
    sa.CheckConstraint('cobrado_centavos >= 0'),
    sa.CheckConstraint('recebido_centavos <= cobrado_centavos'),
    sa.CheckConstraint('recebido_centavos >= 0'),
    sa.ForeignKeyConstraint(['contador_id', 'cliente_mei_id'], ['clientes_mei.contador_id', 'clientes_mei.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['contador_id'], ['contadores.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('tarefas',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('contador_id', sa.Integer(), nullable=False),
    sa.Column('cliente_mei_id', sa.Integer(), nullable=True),
    sa.Column('titulo', sa.String(length=180), nullable=False),
    sa.Column('descricao', sa.Text(), nullable=False),
    sa.Column('prazo', sa.Date(), nullable=True),
    sa.Column('status', sa.String(length=40), nullable=False),
    sa.ForeignKeyConstraint(['contador_id', 'cliente_mei_id'], ['clientes_mei.contador_id', 'clientes_mei.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['contador_id'], ['contadores.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )


def downgrade():
    op.drop_table('tarefas')
    op.drop_table('servicos')
    op.drop_table('agendamentos')
    op.drop_table('modelos_documento')
