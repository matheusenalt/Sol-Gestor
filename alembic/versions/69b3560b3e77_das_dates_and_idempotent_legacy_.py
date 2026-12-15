"""das dates and idempotent legacy migration

Revision ID: 69b3560b3e77
Revises: 6cb3df8f7cda
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '69b3560b3e77'
down_revision: Union[str, None] = '6cb3df8f7cda'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    op.create_table('importacoes_legado',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('contador_id', sa.Integer(), nullable=False),
    sa.Column('arquivo_sha256', sa.String(length=64), nullable=False),
    sa.Column('criado_em', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['contador_id'], ['contadores.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('contador_id', 'arquivo_sha256')
    )
    with op.batch_alter_table('competencias', schema=None) as batch_op:
        batch_op.add_column(sa.Column('das_vencimento', sa.Date(), nullable=True))



def downgrade():
    with op.batch_alter_table('competencias', schema=None) as batch_op:
        batch_op.drop_column('das_vencimento')

    op.drop_table('importacoes_legado')
