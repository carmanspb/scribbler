#!/usr/bin/env python3
"""Fetch only the exact released historical USB policy negative reference."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import urllib.request
import zipfile

FIXTURE = Path(__file__).resolve().parents[2] / 'qemu/hw/arm/fixtures/confirmed/c13-chamber-usb.json'
LIMIT = 32 * 1024 * 1024


def checked(data, digest, label):
    if len(data) > LIMIT or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f'{label}: frozen SHA256 mismatch or size limit')
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    prior = json.loads(FIXTURE.read_text())['physical_evidence']['prior']
    with urllib.request.urlopen(prior['archive_url'], timeout=60) as stream:
        archive = checked(stream.read(LIMIT + 1), prior['archive_sha256'], 'archive')
    with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
        info = zipped.getinfo(prior['image_name'])
        if info.file_size > LIMIT:
            raise ValueError('kernel image too large')
        image = checked(zipped.read(info), prior['image_sha256'], 'kernel')
    with args.destination.open('xb') as out:
        out.write(image)
    print(prior['image_sha256'], flush=True)


if __name__ == '__main__':
    main()
