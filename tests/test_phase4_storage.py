import pytest
from cryptography.exceptions import InvalidTag
from scripts.backup_storage import create_storage_backup, MAGIC
from scripts.restaurar_storage import restore_storage


def test_storage_backup_roundtrip_and_tampering(tmp_path):
    root=tmp_path/'original-storage'
    (root/'arquivos'/'7'/'8').mkdir(parents=True)
    (root/'cofre'/'7').mkdir(parents=True)
    (root/'arquivos'/'7'/'8'/'doc.xml').write_bytes(b'<nota>exemplo</nota>')
    (root/'cofre'/'7'/'cert.pfx').write_bytes(b'conteudo-cifrado-no-cofre')
    archive=create_storage_backup(tmp_path/'backup.sgfiles', root)
    assert archive.read_bytes().startswith(MAGIC)
    assert b'<nota>exemplo</nota>' not in archive.read_bytes()
    target=tmp_path/'restored'
    with pytest.raises(ValueError):
        restore_storage(archive,target)
    assert restore_storage(archive,target,confirm=True)==target
    assert (target/'arquivos'/'7'/'8'/'doc.xml').read_bytes()==b'<nota>exemplo</nota>'
    assert (target/'cofre'/'7'/'cert.pfx').read_bytes()==b'conteudo-cifrado-no-cofre'
    with pytest.raises(ValueError,match='destino já existe'):
        restore_storage(archive,target,confirm=True)
    damaged=bytearray(archive.read_bytes()); damaged[-29]^=1
    corrupted=tmp_path/'corrupted.sgfiles'; corrupted.write_bytes(damaged)
    with pytest.raises(InvalidTag):
        restore_storage(corrupted,tmp_path/'no-output',confirm=True)
    assert not (tmp_path/'no-output').exists()


def test_storage_backup_does_not_follow_symlinks(tmp_path):
    root=tmp_path/'source';root.mkdir()
    (root/'shortcut').symlink_to(tmp_path)
    with pytest.raises(ValueError,match='simbólico'):
        create_storage_backup(tmp_path/'invalid.sgfiles',root)
