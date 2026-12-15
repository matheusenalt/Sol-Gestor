from alembic import op
import sqlalchemy as sa

revision = 'd0ee21cc490b'
down_revision = 'c4d9842a99b0'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('contadores', sa.Column('mfa_last_step', sa.Integer(), nullable=True))
    op.create_table('mfa_recovery_codes',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('contador_id', sa.Integer(), sa.ForeignKey('contadores.id', ondelete='CASCADE'), nullable=False),
        sa.Column('code_hash', sa.String(64), nullable=False, unique=True),
        sa.Column('used_at', sa.DateTime(), nullable=True),
        sa.UniqueConstraint('contador_id', 'code_hash'))
    op.create_index('ix_mfa_recovery_codes_contador_id', 'mfa_recovery_codes', ['contador_id'])


def downgrade():
    op.drop_index('ix_mfa_recovery_codes_contador_id', table_name='mfa_recovery_codes')
    op.drop_table('mfa_recovery_codes')
    op.drop_column('contadores', 'mfa_last_step')
