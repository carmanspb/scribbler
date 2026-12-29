#!/usr/bin/env python3
"""Fetch released, exact positive F008 image, independently validate manifest."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import urllib.request
import zipfile

FIXTURE = Path(__file__).resolve().parents[2] / 'qemu/hw/arm/fixtures/confirmed/f008-c13-gc9503-artifact.json'
LIMIT = 32 * 1024 * 1024


def checked(data, sha):
    if len(data) > LIMIT or hashlib.sha256(data).hexdigest() != sha:
        raise ValueError('artifact checksum or size mismatch')
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    item = json.loads(FIXTURE.read_text())
    with urllib.request.urlopen(item['url'], timeout=60) as stream:
        raw = checked(stream.read(LIMIT + 1), item['archive_sha256'])
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if any(archive.getinfo(n).file_size > LIMIT for n in ('release.json', item['image'])):
            raise ValueError('archive member exceeds size limit')
        manifest = json.loads(archive.read('release.json'))
        if (manifest['kernel']['filename'] != item['image'] or
                manifest['kernel']['sha256'] != item['image_sha256']):
            raise ValueError('published release manifest differs from frozen identity')
        image = checked(archive.read(item['image']), item['image_sha256'])
    args.destination.write_bytes(image)


if __name__ == '__main__':
    main()
