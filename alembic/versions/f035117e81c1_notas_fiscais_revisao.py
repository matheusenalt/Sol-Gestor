from alembic import op
import sqlalchemy as sa

revision = 'f035117e81c1'
down_revision = 'd0ee21cc490b'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('notas_emitidas') as batch:
        batch.add_column(sa.Column('chave_acesso', sa.String(80), nullable=True))
        batch.add_column(sa.Column('competencia', sa.String(7), nullable=True))
        batch.add_column(sa.Column('valor_centavos', sa.Integer(), nullable=False, server_default='0'))
        batch.add_column(sa.Column('xml_path', sa.Text(), nullable=True))
        batch.add_column(sa.Column('idempotency_key', sa.String(100), nullable=True))
        batch.add_column(sa.Column('origem', sa.String(20), nullable=False, server_default='emissao'))
        batch.add_column(sa.Column('revisao_status', sa.String(16), nullable=False, server_default='pendente'))
        batch.add_column(sa.Column('competencia_confirmada', sa.String(7), nullable=True))
        batch.create_unique_constraint('uq_nota_chave_tenant', ['contador_id', 'cliente_mei_id', 'chave_acesso'])
        batch.create_unique_constraint('uq_nota_idempotencia_tenant', ['contador_id', 'cliente_mei_id', 'idempotency_key'])
        batch.create_check_constraint('ck_nota_valor_positivo', 'valor_centavos >= 0')
        batch.create_check_constraint('ck_nota_origem', "origem IN ('adn','emissao','xml')")


def downgrade():
    with op.batch_alter_table('notas_emitidas') as batch:
        batch.drop_constraint('ck_nota_origem', type_='check')
        batch.drop_constraint('ck_nota_valor_positivo', type_='check')
        batch.drop_constraint('uq_nota_idempotencia_tenant', type_='unique')
        batch.drop_constraint('uq_nota_chave_tenant', type_='unique')
        for column in ('competencia_confirmada', 'revisao_status', 'origem', 'idempotency_key', 'xml_path', 'valor_centavos', 'competencia', 'chave_acesso'):
            batch.drop_column(column)
