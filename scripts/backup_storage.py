import argparse
import os
import secrets
import shutil
import tarfile
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from app.core.config import get_settings

MAGIC = b'SOL-FILES-BACKUP-1\0'


def create_storage_backup(destination: Path, storage_dir: Path | None = None) -> Path:
    root = (storage_dir or get_settings().storage_dir).resolve()
    if not root.is_dir():
        raise ValueError('Diretório de arquivos ainda não existe')
    target = destination.resolve()
    if target.is_relative_to(root):
        raise ValueError('Guarde o backup fora do STORAGE_DIR')
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if target.exists():
        raise ValueError('Backup de arquivos já existe')
    fd, snapshot = tempfile.mkstemp(prefix='sol-files-', suffix='.tar', dir=target.parent)
    os.fchmod(fd, 0o600)
    try:
        with os.fdopen(fd, 'wb') as clear:
            with tarfile.open(fileobj=clear, mode='w') as tar:
                for path in sorted(root.rglob('*')):
                    if path.is_symlink():
                        raise ValueError('Links simbólicos não são aceitos no backup')
                    if not path.is_file():
                        continue
                    rel = path.relative_to(root).as_posix()
                    info = tarfile.TarInfo(rel)
                    info.size = path.stat().st_size
                    info.mode = 0o600
                    info.mtime = 0
                    with path.open('rb') as input_file:
                        tar.addfile(info, input_file)
        nonce = secrets.token_bytes(12)
        cipher = Cipher(algorithms.AES(get_settings().key_bytes()), modes.GCM(nonce)).encryptor()
        cipher.authenticate_additional_data(MAGIC)
        try:
            with open(snapshot, 'rb') as src, target.open('xb') as encrypted:
                os.chmod(target, 0o600)
                encrypted.write(MAGIC + nonce)
                while data := src.read(512 * 1024):
                    encrypted.write(cipher.update(data))
                encrypted.write(cipher.finalize() + cipher.tag)
                encrypted.flush()
                os.fsync(encrypted.fileno())
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return target
    finally:
        Path(snapshot).unlink(missing_ok=True)


def restore_storage_backup(source: Path, destination: Path | None = None, *, confirm: bool = False,
                           max_total_bytes: int = 10 * 1024**3) -> Path:
    if not confirm:
        raise ValueError('Restauração dos arquivos exige --confirmar')
    source = source.resolve()
    target = (destination or get_settings().storage_dir).resolve()
    if target.exists():
        raise ValueError('Destino já existe; preserve o diretório atual antes de restaurar')
    if not source.is_file() or source.stat().st_size < len(MAGIC) + 28:
        raise ValueError('Backup de arquivos inválido')
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, clearpath = tempfile.mkstemp(prefix='sol-restore-', suffix='.tar', dir=target.parent)
    os.fchmod(fd, 0o600)
    staging = Path(tempfile.mkdtemp(prefix='sol-storage-', dir=target.parent))
    try:
        with source.open('rb') as encrypted, os.fdopen(fd, 'wb') as clear:
            header = encrypted.read(len(MAGIC) + 12)
            if not header.startswith(MAGIC):
                raise ValueError('Formato de backup não reconhecido')
            encrypted.seek(-16, 2)
            tag = encrypted.read(16)
            encrypted.seek(len(MAGIC) + 12)
            remaining = source.stat().st_size - len(MAGIC) - 12 - 16
            if remaining > max_total_bytes:
                raise ValueError('Backup excede o limite de tamanho de restauração')
            cipher = Cipher(algorithms.AES(get_settings().key_bytes()), modes.GCM(header[-12:], tag)).decryptor()
            cipher.authenticate_additional_data(MAGIC)
            while remaining:
                chunk = encrypted.read(min(512 * 1024, remaining))
                if not chunk:
                    raise ValueError('Backup truncado')
                remaining -= len(chunk)
                clear.write(cipher.update(chunk))
            clear.write(cipher.finalize())
        extracted = 0
        with tarfile.open(clearpath, mode='r:') as tar:
            for member in tar:
                if not member.isfile() or member.issym() or member.islnk():
                    raise ValueError('Tipo de entrada de backup não permitido')
                rel = Path(member.name)
                if rel.is_absolute() or '..' in rel.parts or not rel.parts:
                    raise ValueError('Caminho inválido no backup')
                extracted += member.size
                if extracted > max_total_bytes:
                    raise ValueError('Backup excede limite de extração')
                output = staging.joinpath(*rel.parts)
                output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                src = tar.extractfile(member)
                if src is None:
                    raise ValueError('Entrada de backup sem conteúdo')
                with output.open('xb') as dst:
                    os.chmod(output, 0o600)
                    shutil.copyfileobj(src, dst)
        staging.rename(target)
        return target
    finally:
        Path(clearpath).unlink(missing_ok=True)
        if staging.exists():
            shutil.rmtree(staging)


def main():
    parser = argparse.ArgumentParser(description='Backup cifrado do STORAGE_DIR, incluindo cofre A1')
    parser.add_argument('--saida', type=Path)
    parser.add_argument('--restaurar', type=Path)
    parser.add_argument('--destino', type=Path)
    parser.add_argument('--confirmar', action='store_true')
    args = parser.parse_args()
    if bool(args.saida) == bool(args.restaurar):
        parser.error('Informe --saida para backup ou --restaurar para recuperação')
    if args.saida:
        print(create_storage_backup(args.saida))
    else:
        print(restore_storage_backup(args.restaurar, args.destino, confirm=args.confirmar))


if __name__ == '__main__':
    main()
