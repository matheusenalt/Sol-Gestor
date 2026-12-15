import argparse
import os
import shutil
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from app.core.config import get_settings
from scripts.backup_storage import MAGIC


def restore_storage(source: Path, destination: Path | None = None, *, confirm=False):
    if not confirm:
        raise ValueError('Restauração requer --confirmar e servidor desligado')
    source = source.resolve()
    destination = (destination or get_settings().storage_dir).resolve()
    if destination.exists():
        raise ValueError('STORAGE_DIR destino já existe; preserve os arquivos antes de restaurar')
    if not source.is_file():
        raise ValueError('Backup não encontrado')
    size = source.stat().st_size
    if size < len(MAGIC) + 12 + 16:
        raise ValueError('Backup inválido')
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    stage = Path(tempfile.mkdtemp(prefix='.sol-storage-restore-', dir=destination.parent))
    fd, decrypted = tempfile.mkstemp(prefix='.sol-storage-content-', dir=destination.parent)
    os.fchmod(fd, 0o600)
    try:
        with source.open('rb') as encrypted, os.fdopen(fd, 'wb') as clear:
            header = encrypted.read(len(MAGIC) + 12)
            if not header.startswith(MAGIC):
                raise ValueError('Formato de backup não reconhecido')
            encrypted.seek(-16, 2)
            tag = encrypted.read(16)
            encrypted.seek(len(MAGIC) + 12)
            remaining = size - len(MAGIC) - 12 - 16
            decryptor = Cipher(algorithms.AES(get_settings().key_bytes()), modes.GCM(header[-12:], tag)).decryptor()
            decryptor.authenticate_additional_data(MAGIC)
            while remaining:
                data = encrypted.read(min(512 * 1024, remaining))
                if not data:
                    raise ValueError('Backup truncado')
                remaining -= len(data)
                clear.write(decryptor.update(data))
            clear.write(decryptor.finalize())
            clear.flush()
            os.fsync(clear.fileno())
        with tarfile.open(decrypted, mode='r:') as archive:
            for member in archive.getmembers():
                name = PurePosixPath(member.name)
                if member.name.startswith('/') or not name.parts or '..' in name.parts or not (member.isfile() or member.isdir()):
                    raise ValueError('Conteúdo inválido ou inseguro no backup')
                target = stage.joinpath(*name.parts)
                if not target.resolve().is_relative_to(stage):
                    raise ValueError('Caminho inválido no backup')
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True, mode=0o700)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with archive.extractfile(member) as src, target.open('xb') as dst:
                    os.chmod(target, 0o600)
                    shutil.copyfileobj(src, dst, 512 * 1024)
        stage.rename(destination)
        return destination
    finally:
        Path(decrypted).unlink(missing_ok=True)
        if stage.exists():
            shutil.rmtree(stage)


def main():
    parser = argparse.ArgumentParser(description='Restauração de arquivos cifrados (servidor desligado)')
    parser.add_argument('--origem', required=True)
    parser.add_argument('--confirmar', action='store_true')
    args = parser.parse_args()
    print(restore_storage(Path(args.origem), confirm=args.confirmar))


if __name__ == '__main__':
    main()
