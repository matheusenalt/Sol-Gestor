from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag
from scripts.backup_storage import create_storage_backup, restore_storage_backup


def test_storage_backup_restore_and_confidentiality(tmp_path):
    source = tmp_path/'private'
    (source/'cofre'/'1'/'2').mkdir(parents=True)
    (source/'cofre'/'1'/'2'/'a1.enc').write_bytes(b'certificado-cifrado')
    (source/'arquivos').mkdir()
    (source/'arquivos'/'comp.pdf').write_bytes(b'%PDF-1.4\nconfidencial')
    archive = create_storage_backup(tmp_path/'storage.sgfiles', source)
    assert b'confidencial' not in archive.read_bytes()
    restored = restore_storage_backup(archive, tmp_path/'restored', confirm=True)
    assert (restored/'arquivos'/'comp.pdf').read_bytes() == b'%PDF-1.4\nconfidencial'
    assert (restored/'cofre'/'1'/'2'/'a1.enc').read_bytes() == b'certificado-cifrado'
    with pytest.raises(ValueError, match='Destino já existe'):
        restore_storage_backup(archive, restored, confirm=True)
    with pytest.raises(ValueError, match='--confirmar'):
        restore_storage_backup(archive, tmp_path/'other')


def test_storage_backup_tamper_detection_and_no_residual_files(tmp_path):
    root = tmp_path/'data'
    root.mkdir()
    (root/'test.bin').write_bytes(b'not-for-publication')
    archive = create_storage_backup(tmp_path/'archive.sgfiles', root)
    tampered = tmp_path/'tampered.sgfiles'
    content = bytearray(archive.read_bytes())
    content[-29] ^= 1
    tampered.write_bytes(content)
    restored = tmp_path/'restored'
    with pytest.raises(InvalidTag):
        restore_storage_backup(tampered, restored, confirm=True)
    assert not restored.exists()
    with pytest.raises(ValueError, match='Links simbólicos'):
        (root/'link').symlink_to(root/'test.bin')
        create_storage_backup(tmp_path/'unsafe.sgfiles', root)


def test_storage_backup_must_live_outside_storage_dir(tmp_path):
    root=tmp_path/'private'
    root.mkdir()
    (root/'info.txt').write_text('não publicar')
    with pytest.raises(ValueError, match='fora do STORAGE_DIR'):
        create_storage_backup(root/'inside.sgfiles', root)
