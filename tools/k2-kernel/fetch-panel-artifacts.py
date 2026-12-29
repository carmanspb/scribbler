#!/usr/bin/env python3
"""Fetch the original public developer bundle pair, never regenerate fixtures."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import urllib.request
import zipfile

FIXTURE = Path(__file__).resolve().parents[2] / 'qemu/hw/arm/fixtures/confirmed/f012-tjc-artifacts.json'
LIMIT = 32 * 1024 * 1024


def checked(data, digest, label):
    if len(data) > LIMIT or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f'{label}: frozen SHA256 mismatch or size limit')
    return data


def member(archive, name):
    with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
        info = zipped.getinfo(name)
        if info.file_size > LIMIT:
            raise ValueError(f'{name}: file too large')
        return zipped.read(info)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    args.destination.mkdir(parents=True, exist_ok=False)
    for kind, item in json.loads(FIXTURE.read_text()).items():
        with urllib.request.urlopen(item['outer_url'], timeout=60) as stream:
            outer = stream.read(LIMIT + 1)
        if len(outer) > LIMIT:
            raise ValueError('outer archive too large')
        inner = checked(member(outer, 'kernel-test.zip'), item['inner_sha256'], kind)
        image = checked(member(inner, item['image']), item['image_sha256'], kind)
        manifest = json.loads(member(inner, 'release.json'))
        if manifest['kernel']['sha256'] != item['image_sha256'] or manifest['kernel']['filename'] != item['image']:
            raise ValueError('original bundle manifest does not match fixture')
        (args.destination / f'{kind}.img').write_bytes(image)
        print(kind, item['image_sha256'], flush=True)


if __name__ == '__main__':
    main()
