from alembic import op
import sqlalchemy as sa

revision = 'g04e9a01b2cc'
down_revision = 'f035117e81c1'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('certificados_escritorio',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('contador_id', sa.Integer(), sa.ForeignKey('contadores.id', ondelete='CASCADE'), nullable=False),
        sa.Column('nome_arquivo', sa.String(180), nullable=False),
        sa.Column('storage_path', sa.Text(), nullable=False),
        sa.Column('expira_em', sa.DateTime(), nullable=False),
        sa.Column('titular_documento', sa.String(14), nullable=False),
        sa.Column('criado_em', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_certificados_escritorio_contador_id', 'certificados_escritorio', ['contador_id'])
    op.create_table('procuracoes_eletronicas',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('contador_id', sa.Integer(), sa.ForeignKey('contadores.id', ondelete='CASCADE'), nullable=False),
        sa.Column('cliente_mei_id', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('declarada_em', sa.Date(), nullable=True),
        sa.Column('observacao', sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(['contador_id', 'cliente_mei_id'], ['clientes_mei.contador_id', 'clientes_mei.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('contador_id', 'cliente_mei_id', name='uq_procuracao_tenant_cliente'),
        sa.CheckConstraint("status IN ('declarada','nao_declarada')", name='ck_procuracao_status'),
    )
    op.create_index('ix_procuracoes_eletronicas_contador_id', 'procuracoes_eletronicas', ['contador_id'])


def downgrade():
    op.drop_index('ix_procuracoes_eletronicas_contador_id', 'procuracoes_eletronicas')
    op.drop_table('procuracoes_eletronicas')
    op.drop_index('ix_certificados_escritorio_contador_id', 'certificados_escritorio')
    op.drop_table('certificados_escritorio')
