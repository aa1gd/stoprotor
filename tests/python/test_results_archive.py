"""Archive restoration must preserve exact bytes and never overwrite local results."""
import hashlib
import io
import json
import tarfile

import pytest
from rotortools.results_archive import process


def bundle(tmp_path, name='local-runs/example/raw/data.csv', payload=b'a,b\n1,2\n'):
    stream=io.BytesIO()
    with tarfile.open(fileobj=stream,mode='w:gz') as archive:
        member=tarfile.TarInfo(name);member.size=len(payload)
        archive.addfile(member,io.BytesIO(payload))
    data=stream.getvalue();parts=[]
    for i,block in enumerate((data[:37],data[37:])):
        path=tmp_path/f'archive.part{i}';path.write_bytes(block)
        parts.append(dict(name=path.name,bytes=len(block),sha256=hashlib.sha256(block).hexdigest()))
    manifest=tmp_path/'manifest.json'
    manifest.write_text(json.dumps(dict(schema=1,parts=parts,archive_sha256=hashlib.sha256(data).hexdigest(),
        files={name:dict(bytes=len(payload),sha256=hashlib.sha256(payload).hexdigest())})))
    return manifest


def test_split_restore_and_idempotent_existing_data(tmp_path):
    manifest=bundle(tmp_path);root=tmp_path/'restored'
    assert process(manifest)['files_verified']==1
    assert not root.exists()
    assert process(manifest,root)['files_restored']==1
    assert (root/'local-runs/example/raw/data.csv').read_bytes()==b'a,b\n1,2\n'
    assert process(manifest,root)['files_restored']==0


def test_refuses_different_existing_results(tmp_path):
    manifest=bundle(tmp_path);root=tmp_path/'restored'
    file=root/'local-runs/example/raw/data.csv';file.parent.mkdir(parents=True);file.write_bytes(b'keep me')
    with pytest.raises(FileExistsError):process(manifest,root)
    assert file.read_bytes()==b'keep me'


@pytest.mark.parametrize('name',['../outside','/absolute','local-runs/../../outside','local-runs\\outside'])
def test_rejects_unsafe_paths(tmp_path,name):
    manifest=bundle(tmp_path,name)
    with pytest.raises(ValueError,match='Unsafe archive member'):process(manifest,tmp_path/'restore')


def test_corrupt_part_rejected_before_restore(tmp_path):
    manifest=bundle(tmp_path);root=tmp_path/'restore'
    (tmp_path/'archive.part1').write_bytes(b'bad')
    with pytest.raises(ValueError,match='part hash mismatch'):process(manifest,root)
    assert not root.exists()
