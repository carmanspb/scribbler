#!/usr/bin/env python3
"""Re-extract the frozen F008 records from the exact official stock artifacts.

Supply the already extracted Android kernel image and Allwinner U-Boot package.
Requires arm-linux-gnueabihf-objdump; no firmware downloads or execution.
"""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile
import zlib

HERE = Path(__file__).resolve().parent
REFERENCE = HERE.parents[1] / 'qemu/hw/arm/fixtures/provisional/f008-st7701-stock.h'
KERNEL_SHA = 'bc62814ddf59512bcf6494c02c9c20b686231fe82b7afaf4c621dd1927332ca9'
RAW_SHA = '94b58226665d98a61070f3fe14855b91e52b8b7a92becff743423cf28ac49ecd'
UBOOT_SHA = '65cf545d410d68d3af9990e7d61015801602cd97ede89c82a5e6fc589d964f47'
CALLS = {
    'tjc': (False, 0xc03f707c, 0xc03f7824, 0xc03f6f50, 0xc03f6ed4),
    'lc6': (False, 0xc03f7be8, 0xc03f82e0, 0xc03f7ab4, 0xc03f7b44),
    'dc': (False, 0xc03f8680, 0xc03f8f0c, 0xc03f85e8, 0xc03f8670),
    'lc': (True, 0x43026c36, 0x4302730c, 0x43029c72, 0x43026354),
}


def verified(data, expected):
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('stock artifact SHA256 mismatch')
    return data


def records(path, thumb, start, end, word, delay):
    args = ['arm-linux-gnueabihf-objdump', '-D', '-b', 'binary', '-m', 'arm',
            f'--adjust-vma={0x43000000 if thumb else 0xc0008000:#x}',
            f'--start-address={start:#x}', f'--stop-address={end:#x}']
    if thumb:
        args.extend(['-M', 'force-thumb'])
    text = subprocess.check_output([*args, path], text=True)
    prev = None
    out = []
    for line in text.splitlines():
        match = re.match(r'^([0-9a-f]+):\s+[0-9a-f ]+\s+(\S+)\s+(.*)', line)
        if not match:
            continue
        imm = re.match(r'r0, #(\d+)', match[3])
        if match[2] in ('mov', 'movw', 'movs', 'mov.w') and imm:
            prev = int(imm[1])
        elif match[2] == 'bl' and match[3] in (f'{word:#x}', f'{delay:#x}'):
            if prev is None:
                raise ValueError('unresolved immediate in stock sequence: ' + line)
            if match[3] == f'{word:#x}':
                if prev < 256:
                    out.append([0, [prev]])
                elif prev < 512 and out:
                    out[-1][1].append(prev & 255)
                else:
                    raise ValueError('invalid nine-bit word')
            elif out:
                out[-1][0] += prev
            prev = None
        else:
            prev = None
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernel', type=Path)
    parser.add_argument('uboot', type=Path)
    args = parser.parse_args()
    boot = verified(args.kernel.read_bytes(), KERNEL_SHA)
    uboot = verified(args.uboot.read_bytes(), UBOOT_SHA)
    raw = verified(zlib.decompress(boot[boot.index(b'\x1f\x8b\x08'):], 31), RAW_SHA)
    frozen = REFERENCE.read_text()
    with tempfile.TemporaryDirectory(prefix='f008-stock-audit-') as tmp:
        kernel_path = Path(tmp) / 'kernel'
        uboot_path = Path(tmp) / 'uboot'
        kernel_path.write_bytes(raw)
        uboot_path.write_bytes(uboot[0x800:0xe0800])
        for name, (thumb, *addresses) in CALLS.items():
            actual = records(uboot_path if thumb else kernel_path, thumb, *addresses)
            content = re.search(r'f008_st7701_' + name +
                                r'\[\] = \{(.*?)\n\};', frozen, re.S)[1]
            expected = []
            for count, delay, values in re.findall(
                    r'\{\s*(\d+),\s*(\d+),\s*\{([^}]+)\}', content):
                words = [int(v, 16) for v in re.findall(r'0x[0-9a-f]+', values)]
                if len(words) != int(count):
                    raise ValueError('bad frozen record length')
                expected.append([int(delay), words])
            if actual != expected:
                raise ValueError(f'{name}: frozen sequence differs from stock')
            print(f'{name}: {len(actual)} records / '
                  f'{sum(len(row[1]) for row in actual)} words match official stock')


if __name__ == '__main__':
    main()
