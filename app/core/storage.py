from pathlib import Path
from app.core.config import get_settings


def relative_storage_path(path: str | Path) -> str:
    root = get_settings().storage_dir.resolve()
    candidate = Path(path)
    absolute = candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()
    if not absolute.is_relative_to(root) or absolute == root:
        raise ValueError('Arquivo fora do diretório de armazenamento')
    return absolute.relative_to(root).as_posix()


def resolve_storage_path(path: str | Path) -> Path:
    return (get_settings().storage_dir.resolve() / relative_storage_path(path)).resolve()
