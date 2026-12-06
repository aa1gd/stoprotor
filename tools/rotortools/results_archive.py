"""Verify or restore the complete archived local evaluation outputs, without running SST.

Use through scripts/dev.sh or scripts/dev.ps1:
    python3 -m rotortools.results_archive verify results/stoprotor/evaluation-20261206/archive/manifest.json
    python3 -m rotortools.results_archive restore <manifest> --destination /work/recovered-results
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import tarfile

CHUNK=1024*1024


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


class JoinedReader(io.RawIOBase):
    def __init__(self, paths):
        super().__init__()
        self.paths=iter(paths)
        self.stream=None

    def readable(self):
        return True

    def readinto(self, target):
        while True:
            if self.stream is None:
                path=next(self.paths,None)
                if path is None:
                    return 0
                self.stream=path.open('rb')
            n=self.stream.readinto(target)
            if n:
                return n
            self.stream.close()
            self.stream=None

    def close(self):
        if self.stream:
            self.stream.close()
        super().close()


def validate_name(name):
    path=PurePosixPath(name)
    if '\\' in name or path.is_absolute() or '..' in path.parts or path.parts[0]!='local-runs':
        raise ValueError(f'Unsafe archive member: {name}')
    return path


def process(manifest_path: Path, destination: Path | None = None) -> dict:
    manifest=json.loads(manifest_path.read_text())
    if manifest['schema']!=1:
        raise ValueError('Unsupported results archive schema')
    expected=manifest['files']
    for name in expected:
        validate_name(name)
    whole=hashlib.sha256();paths=[]
    for part in manifest['parts']:
        if Path(part['name']).name!=part['name']:
            raise ValueError('Unsafe archive part name')
        path=manifest_path.parent/part['name']
        if path.stat().st_size!=part['bytes'] or digest(path)!=part['sha256']:
            raise ValueError(f'Archive part hash mismatch: {path}')
        with path.open('rb') as stream:
            while block:=stream.read(CHUNK):
                whole.update(block)
        paths.append(path)
    if whole.hexdigest()!=manifest['archive_sha256']:
        raise ValueError('Whole archive hash mismatch')
    root=destination.resolve() if destination else None
    seen=set();restored=0
    with io.BufferedReader(JoinedReader(paths)) as joined:
        with tarfile.open(fileobj=joined,mode='r|gz') as archive:
            for member in archive:
                name=member.name
                validate_name(name)
                if not member.isfile() or name in seen or name not in expected:
                    raise ValueError(f'Unexpected, duplicate, or non-file member: {name}')
                target=(root/Path(*PurePosixPath(name).parts)).resolve() if root else None
                if target and not target.is_relative_to(root):
                    raise ValueError(f'Restore target escapes destination: {name}')
                info=expected[name]
                if member.size!=info['bytes']:
                    raise ValueError(f'Member size mismatch: {name}')
                if target and target.exists() and (not target.is_file() or digest(target)!=info['sha256']):
                    raise FileExistsError(f'Refusing to overwrite different existing content: {target}')
                new=bool(target and not target.exists())
                if new:
                    target.parent.mkdir(parents=True,exist_ok=True)
                writer=target.open('xb') if new else None
                sha=hashlib.sha256();size=0
                try:
                    with archive.extractfile(member) as stream:
                        while block:=stream.read(CHUNK):
                            sha.update(block);size+=len(block)
                            if writer:
                                writer.write(block)
                finally:
                    if writer:
                        writer.close()
                if sha.hexdigest()!=info['sha256'] or size!=info['bytes']:
                    raise ValueError(f'Raw result hash mismatch: {name}')
                seen.add(name);restored+=int(new)
    if seen!=set(expected):
        raise ValueError('Archive member set does not match manifest')
    return dict(files_verified=len(seen),files_restored=restored,
                raw_bytes=sum(f['bytes'] for f in expected.values()),archive_sha256=whole.hexdigest())


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['verify','restore'])
    parser.add_argument('manifest',type=Path)
    parser.add_argument('--destination',type=Path)
    args=parser.parse_args()
    if (args.action=='restore')!=(args.destination is not None):
        parser.error('Supply --destination for restore only')
    print(json.dumps(process(args.manifest,args.destination),indent=2))


if __name__=='__main__':
    main()
