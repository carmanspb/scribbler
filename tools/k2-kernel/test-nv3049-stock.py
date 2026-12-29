#!/usr/bin/env python3
"""Replay the genuine stock NV3049 table and controlled negative cases."""
import argparse
import hashlib
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import urllib.request
import zlib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
URL = 'https://file2-cdn.creality.com/file/663530e6957fb76bea859eb92cf051d6/CR0CN200400C10_R_202611231210_ota_img_V1.1.8.91.img'
ARCHIVE = 'cf01578c1909029721fa0ce2b7e2ca0e06b9f9f749e9aa820745643b2cf6a0da'
KERNEL = '4acc9798d5adecd396d70a1179afcb93af2f40f23f0bfa97dec1f17aab1b4346'
TABLE = '66a15e31b1369b94f6b04ad2483e089ddff9a1e252f88dd59ebcefc971faa89b'


def verify(data, digest):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('stock artifact digest mismatch')
    return data


def commands(archive):
    ota = verify(archive, ARCHIVE)
    kernel = verify(subprocess.run(['cpio', '-i', '--to-stdout', 'kernel'], input=ota,
                                   stdout=subprocess.PIPE, check=True).stdout, KERNEL)
    if kernel[:8] != b'ANDROID!':
        raise ValueError('unexpected Android boot header')
    size = struct.unpack_from('<I', kernel, 8)[0]
    page = struct.unpack_from('<I', kernel, 36)[0]
    image = kernel[page:page+size]
    linux = None
    for candidate in re.finditer(b'\x1f\x8b\x08', image):
        try:
            data = zlib.decompressobj(31).decompress(image[candidate.start():], 32 << 20)
        except zlib.error:
            continue
        if len(data) == 12919068:
            linux = data
            break
    if linux is None:
        raise ValueError('expected stock kernel payload not found')
    table = verify(linux[0xc1537c:0xc1537c+165*28], TABLE)
    rows = []
    for index in range(165):
        offset = index * 28
        command, count = struct.unpack_from('<II', table, offset)
        if command == 0xfc and index == 164:
            break
        if command == 0xfe and rows:
            rows[-1][2] = count
        elif command <= 0xff and count == 1:
            rows.append([command, table[offset+8], 0])
        else:
            raise ValueError('unexpected stock command record')
    if len(rows) != 160:
        raise ValueError('unexpected stock DCS write count')
    return ''.join(' '.join(map(str, row))+'\n' for row in rows).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--fetch', action='store_true')
    args = parser.parse_args()
    if args.fetch:
        with urllib.request.urlopen(URL, timeout=120) as source:
            data = source.read((256 << 20)+1)
        if len(data) > 256 << 20:
            raise ValueError('stock archive exceeds size limit')
        with args.archive.open('xb') as out:
            out.write(verify(data, ARCHIVE))
    rows = commands(args.archive.read_bytes())
    modes = {
        'normal': 'ready', 'primary': 'nv3049-primary-reset-incomplete',
        'reset': 'nv3049-secondary-reset-or-stock-settle',
        'vendor': 'nv3049-vendor-sequence-or-display-on',
        'format': 'nv3049-wrong-panel-pixel-format',
        'wake': 'nv3049-sleep-out-settle',
    }
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory)/'stock-replay'
        subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Werror','-I',str(ROOT),
                        str(HERE/'nv3049-stock-replay.c'),'-o',str(binary)],check=True)
        for mode, expect in modes.items():
            output = subprocess.run([str(binary),mode], input=rows,
                                    stdout=subprocess.PIPE,check=True).stdout.decode()
            if (output.split()[0] != expect or
                    ('count=160 digest=4c9147e2 display=1 remaining=50' not in output
                     if mode == 'normal' else 'display=0' not in output)):
                raise RuntimeError(f'{mode}: {output}')
            print(mode, output.strip())


if __name__ == '__main__':
    main()
