"""initial multi-tenant schema

Revision ID: 0c12a2749dc1
Revises:
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0c12a2749dc1'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    op.create_table('contadores',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('nome_escritorio', sa.String(length=180), nullable=False),
    sa.Column('responsavel', sa.String(length=180), nullable=False),
    sa.Column('documento', sa.String(length=14), nullable=False),
    sa.Column('email', sa.String(length=254), nullable=False),
    sa.Column('senha_hash', sa.String(length=250), nullable=False),
    sa.Column('plano_nome', sa.String(length=80), nullable=False),
    sa.Column('limite_meis', sa.Integer(), nullable=False),
    sa.Column('valor_mensal_centavos', sa.Integer(), nullable=False),
    sa.Column('assinatura_expira_em', sa.DateTime(), nullable=False),
    sa.Column('ativo', sa.Boolean(), nullable=False),
    sa.Column('is_superadmin', sa.Boolean(), nullable=False),
    sa.Column('criado_em', sa.DateTime(), nullable=False),
    sa.CheckConstraint('limite_meis >= 0'),
    sa.CheckConstraint('valor_mensal_centavos >= 0'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('contadores', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_contadores_email'), ['email'], unique=True)

    op.create_table('clientes_mei',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('contador_id', sa.Integer(), nullable=False),
    sa.Column('nome', sa.String(length=180), nullable=False),
    sa.Column('tipo_pessoa', sa.String(length=4), nullable=False),
    sa.Column('documento', sa.String(length=14), nullable=False),
    sa.Column('razao_social', sa.String(length=200), nullable=False),
    sa.Column('fantasia', sa.String(length=200), nullable=False),
    sa.Column('telefone', sa.String(length=30), nullable=False),
    sa.Column('email', sa.String(length=254), nullable=False),
    sa.Column('honorarios_centavos', sa.Integer(), nullable=False),
    sa.Column('abertura_em', sa.Date(), nullable=True),
    sa.Column('criado_em', sa.DateTime(), nullable=False),
    sa.CheckConstraint("tipo_pessoa IN ('CNPJ', 'CPF')"),
    sa.CheckConstraint('honorarios_centavos >= 0'),
    sa.ForeignKeyConstraint(['contador_id'], ['contadores.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('contador_id', 'documento'),
    sa.UniqueConstraint('contador_id', 'id')
    )
    with op.batch_alter_table('clientes_mei', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_clientes_mei_contador_id'), ['contador_id'], unique=False)

    op.create_table('certificados_a1',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('contador_id', sa.Integer(), nullable=False),
    sa.Column('cliente_mei_id', sa.Integer(), nullable=False),
    sa.Column('storage_path', sa.String(length=300), nullable=False),
    sa.Column('nome_arquivo', sa.String(length=180), nullable=False),
    sa.Column('expira_em', sa.DateTime(), nullable=False),
    sa.Column('criado_em', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['contador_id', 'cliente_mei_id'], ['clientes_mei.contador_id', 'clientes_mei.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['contador_id'], ['contadores.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('competencias',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('contador_id', sa.Integer(), nullable=False),
    sa.Column('cliente_mei_id', sa.Integer(), nullable=False),
    sa.Column('competencia', sa.String(length=7), nullable=False),
    sa.Column('faturamento_centavos', sa.Integer(), nullable=False),
    sa.Column('das_enviado', sa.Boolean(), nullable=False),
    sa.Column('das_pago', sa.Boolean(), nullable=False),
    sa.Column('honorarios_pagos', sa.Boolean(), nullable=False),
    sa.Column('extratos_recebidos', sa.Boolean(), nullable=False),
    sa.Column('comprovante_path', sa.String(length=260), nullable=False),
    sa.Column('observacoes', sa.Text(), nullable=False),
    sa.CheckConstraint('faturamento_centavos >= 0'),
    sa.ForeignKeyConstraint(['contador_id', 'cliente_mei_id'], ['clientes_mei.contador_id', 'clientes_mei.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['contador_id'], ['contadores.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('contador_id', 'cliente_mei_id', 'competencia')
    )
    with op.batch_alter_table('competencias', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_competencias_contador_id'), ['contador_id'], unique=False)

    op.create_table('documentos',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('contador_id', sa.Integer(), nullable=False),
    sa.Column('cliente_mei_id', sa.Integer(), nullable=False),
    sa.Column('tipo', sa.String(length=30), nullable=False),
    sa.Column('nome_arquivo', sa.String(length=180), nullable=False),
    sa.Column('storage_path', sa.String(length=300), nullable=False),
    sa.Column('criado_em', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['contador_id', 'cliente_mei_id'], ['clientes_mei.contador_id', 'clientes_mei.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['contador_id'], ['contadores.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('notas_emitidas',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('contador_id', sa.Integer(), nullable=False),
    sa.Column('cliente_mei_id', sa.Integer(), nullable=False),
    sa.Column('provedor', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('identificador_externo', sa.String(length=150), nullable=False),
    sa.Column('criado_em', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['contador_id', 'cliente_mei_id'], ['clientes_mei.contador_id', 'clientes_mei.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['contador_id'], ['contadores.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('obrigacoes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('contador_id', sa.Integer(), nullable=False),
    sa.Column('cliente_mei_id', sa.Integer(), nullable=False),
    sa.Column('titulo', sa.String(length=180), nullable=False),
    sa.Column('vence_em', sa.Date(), nullable=False),
    sa.ForeignKeyConstraint(['contador_id', 'cliente_mei_id'], ['clientes_mei.contador_id', 'clientes_mei.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['contador_id'], ['contadores.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('transacoes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('contador_id', sa.Integer(), nullable=False),
    sa.Column('cliente_mei_id', sa.Integer(), nullable=False),
    sa.Column('data', sa.String(length=10), nullable=False),
    sa.Column('descricao', sa.String(length=500), nullable=False),
    sa.Column('valor_centavos', sa.Integer(), nullable=False),
    sa.Column('origem', sa.String(length=10), nullable=False),
    sa.Column('hash_linha', sa.String(length=64), nullable=False),
    sa.ForeignKeyConstraint(['contador_id', 'cliente_mei_id'], ['clientes_mei.contador_id', 'clientes_mei.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['contador_id'], ['contadores.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('contador_id', 'cliente_mei_id', 'hash_linha')
    )


def downgrade():
    op.drop_table('transacoes')
    op.drop_table('obrigacoes')
    op.drop_table('notas_emitidas')
    op.drop_table('documentos')
    with op.batch_alter_table('competencias', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_competencias_contador_id'))

    op.drop_table('competencias')
    op.drop_table('certificados_a1')
    with op.batch_alter_table('clientes_mei', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_clientes_mei_contador_id'))

    op.drop_table('clientes_mei')
    with op.batch_alter_table('contadores', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_contadores_email'))

    op.drop_table('contadores')
