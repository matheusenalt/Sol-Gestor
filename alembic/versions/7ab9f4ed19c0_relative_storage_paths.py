"""Store file references relative to STORAGE_DIR.

Revision ID: 7ab9f4ed19c0
Revises: 69b3560b3e77
"""
from pathlib import Path
from shutil import copy2
from alembic import op
import sqlalchemy as sa

revision = '7ab9f4ed19c0'
down_revision = '69b3560b3e77'
branch_labels = None
depends_on = None


def upgrade():
    from app.core.config import get_settings
    root = get_settings().storage_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    conn = op.get_bind()
    for table, col in [('competencias', 'comprovante_path'), ('documentos', 'storage_path'), ('certificados_a1', 'storage_path')]:
        rows = conn.execute(sa.text(f'SELECT id, {col} FROM {table} WHERE {col} IS NOT NULL AND {col} != :empty'), {'empty': ''}).all()
        for item_id, raw in rows:
            source = Path(raw)
            if source.is_absolute():
                path = source.resolve()
                if not path.is_relative_to(root):
                    if not path.is_file():
                        raise RuntimeError(f'Arquivo legado não encontrado: {table} id={item_id}. Restaurar antes de migrar.')
                    destination = root / 'migrados' / table / str(item_id) / path.name
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    if destination.exists():
                        raise RuntimeError(f'Destino já existe: {destination}')
                    copy2(path, destination)
                    destination.chmod(0o600)
                    path = destination.resolve()
                value = path.relative_to(root).as_posix()
            else:
                path = (root / source).resolve()
                if not path.is_relative_to(root):
                    raise RuntimeError(f'Caminho inválido: {table} id={item_id}')
                value = path.relative_to(root).as_posix()
            conn.execute(sa.text(f'UPDATE {table} SET {col} = :path WHERE id = :id'), {'path': value, 'id': item_id})
    with op.batch_alter_table('competencias') as batch:
        batch.alter_column('comprovante_path', existing_type=sa.String(260), type_=sa.Text(), existing_nullable=False)
    for table in ('documentos','certificados_a1'):
        with op.batch_alter_table(table) as batch:
            batch.alter_column('storage_path', existing_type=sa.String(300), type_=sa.Text(), existing_nullable=False)


def downgrade():
    raise RuntimeError('Reversão de caminhos requer restauração de backup e revisão manual')
