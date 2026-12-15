import argparse
import os
import sqlite3
import tempfile
from pathlib import Path
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from app.core.config import get_settings
from app.models.database import engine
from scripts.backup_db import MAGIC


def restore(source: Path, *, confirm: bool = False):
    if not confirm:
        raise ValueError('Restauração requer --confirmar, e o servidor deve estar desligado')
    if engine.dialect.name != 'sqlite' or engine.url.database in (None, ':memory:'):
        raise ValueError('Restauração disponível somente para SQLite em arquivo')
    target = Path(engine.url.database).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    source = source.resolve()
    if not source.is_file():
        raise ValueError('Backup não encontrado')
    if target.exists():
        raise ValueError('Destino já existe. Mova o banco atual antes de restaurar')
    if source.stat().st_size < len(MAGIC)+12+16:
        raise ValueError('Backup inválido')
    fd, temporary = tempfile.mkstemp(prefix='solmei-restore-', suffix='.db', dir=target.parent)
    os.fchmod(fd, 0o600)
    try:
        with source.open('rb') as backup, os.fdopen(fd, 'wb') as clear:
            header = backup.read(len(MAGIC)+12)
            if not header.startswith(MAGIC):
                raise ValueError('Backup não reconhecido')
            backup.seek(-16, 2)
            tag = backup.read(16)
            backup.seek(len(MAGIC)+12)
            remaining = source.stat().st_size - len(MAGIC) - 12 - 16
            decryptor = Cipher(algorithms.AES(get_settings().key_bytes()), modes.GCM(header[-12:], tag)).decryptor()
            decryptor.authenticate_additional_data(MAGIC)
            while remaining > 0:
                block = backup.read(min(512*1024, remaining))
                remaining -= len(block)
                clear.write(decryptor.update(block))
            clear.write(decryptor.finalize())
            clear.flush()
            os.fsync(clear.fileno())
        with sqlite3.connect(temporary) as con:
            if con.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Backup restaurado não passou em integrity_check')
            if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'").fetchone():
                raise ValueError('Backup não contém esquema Sol MEI')
        try:
            os.link(temporary, target)
        except FileExistsError as exc:
            raise ValueError('Destino já existe. Mova o banco atual antes de restaurar') from exc
        return target
    finally:
        Path(temporary).unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser(description='Restauração de backup autenticado; servidor deve estar desligado')
    parser.add_argument('--origem', required=True)
    parser.add_argument('--confirmar', action='store_true')
    args=parser.parse_args()
    print(restore(Path(args.origem), confirm=args.confirmar))


if __name__=='__main__':
    main()
