from pathlib import Path
from types import SimpleNamespace
import pytest
from cryptography.exceptions import InvalidTag
from scripts.backup_db import create_backup, MAGIC
from scripts.restaurar_db import restore


def test_backup_is_encrypted_and_refuses_overwrite(tmp_path,accounts,monkeypatch):
    out = tmp_path/'valid.sgbackup'
    path = create_backup(out)
    assert path.is_file() and path.read_bytes().startswith(MAGIC)
    assert b'SQLite format 3' not in path.read_bytes()
    with pytest.raises(ValueError,match='Destino já existe'):
        restore(out, confirm=True)
    tampered = tmp_path/'bad.sgbackup'
    payload = bytearray(out.read_bytes())
    payload[-30] ^= 1
    tampered.write_bytes(payload)
    from scripts import restaurar_db
    monkeypatch.setattr(restaurar_db,'engine',SimpleNamespace(dialect=SimpleNamespace(name='sqlite'),url=SimpleNamespace(database=str(tmp_path/'restored.db'))))
    with pytest.raises(InvalidTag):
        restore(tampered, confirm=True)
