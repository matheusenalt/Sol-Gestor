"""Session revocation, MFA-ready fields, audit and password reset.

Revision ID: 9e4a131a1ac1
Revises: 7ab9f4ed19c0
"""
from alembic import op
import sqlalchemy as sa

revision = '9e4a131a1ac1'
down_revision = '7ab9f4ed19c0'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('contadores', sa.Column('token_version', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('contadores', sa.Column('mfa_enabled', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('contadores', sa.Column('mfa_totp_secret_encrypted', sa.Text(), nullable=True))
    op.create_table('auditoria', sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('contador_id', sa.Integer(), sa.ForeignKey('contadores.id', ondelete='SET NULL')),
        sa.Column('ator', sa.String(150), nullable=False), sa.Column('acao', sa.String(100), nullable=False),
        sa.Column('entidade', sa.String(100), nullable=False), sa.Column('ip', sa.String(64), nullable=False),
        sa.Column('timestamp', sa.DateTime(), nullable=False))
    op.create_index('ix_auditoria_contador_id', 'auditoria', ['contador_id'])
    op.create_table('password_resets', sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('contador_id', sa.Integer(), sa.ForeignKey('contadores.id', ondelete='CASCADE'), nullable=False),
        sa.Column('token_hash', sa.String(64), nullable=False), sa.Column('expira_em', sa.DateTime(), nullable=False),
        sa.Column('usado_em', sa.DateTime(), nullable=True))
    op.create_index('ix_password_resets_contador_id','password_resets',['contador_id'])
    op.create_index('ix_password_resets_token_hash','password_resets',['token_hash'],unique=True)


def downgrade():
    op.drop_table('password_resets')
    op.drop_table('auditoria')
    with op.batch_alter_table('contadores') as batch:
        batch.drop_column('mfa_totp_secret_encrypted')
        batch.drop_column('mfa_enabled')
        batch.drop_column('token_version')
