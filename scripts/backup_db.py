import argparse
import os
import secrets
import sqlite3
import tempfile
from pathlib import Path
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from app.core.config import get_settings
from app.models.database import engine

MAGIC = b'SOL-SQLITE-BACKUP-1\0'


def create_backup(destination: Path):
    if engine.dialect.name != 'sqlite' or engine.url.database in (None, ':memory:'):
        raise ValueError('Backup disponível somente para SQLite em arquivo')
    source = Path(engine.url.database)
    if not source.is_file():
        raise ValueError('Banco SQLite ainda não foi criado')
    destination = destination.resolve()
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, snapshot = tempfile.mkstemp(prefix='solmei-snapshot-', suffix='.db', dir=destination.parent)
    os.chmod(snapshot, 0o600)
    try:
        os.close(fd)
        with sqlite3.connect(str(source)) as db, sqlite3.connect(snapshot) as copied:
            db.backup(copied)
            if copied.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Backup SQLite não passou em integrity_check')
        nonce = secrets.token_bytes(12)
        encryptor = Cipher(algorithms.AES(get_settings().key_bytes()), modes.GCM(nonce)).encryptor()
        encryptor.authenticate_additional_data(MAGIC)
        with open(snapshot, 'rb') as src, open(destination, 'xb') as dst:
            os.chmod(destination, 0o600)
            dst.write(MAGIC + nonce)
            while chunk := src.read(512*1024):
                dst.write(encryptor.update(chunk))
            dst.write(encryptor.finalize())
            dst.write(encryptor.tag)
            dst.flush()
            os.fsync(dst.fileno())
        return destination
    finally:
        Path(snapshot).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description='Snapshot SQLite cifrado AES-256-GCM')
    parser.add_argument('--saida', required=True, help='Arquivo .sgbackup novo; nunca sobrescreve')
    args = parser.parse_args()
    print(create_backup(Path(args.saida)))


if __name__ == '__main__':
    main()
