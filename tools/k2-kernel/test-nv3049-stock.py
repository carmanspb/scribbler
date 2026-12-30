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
UBOOT = '7c1cec624861d655b96aa28ff70880a2d54966d11a20a738322c406019ebc0e6'
NV3049_DTB = 'e21507c0579dde4640bcce6d1ce45bc9aedc8f4c8a83439646e5aa0199e3315b'


def verify(data, digest):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('stock artifact digest mismatch')
    return data


def stock_display(ota):
    boot = verify(subprocess.run(['cpio', '-i', '--to-stdout', 'uboot'], input=ota,
                                 stdout=subprocess.PIPE, check=True).stdout, UBOOT)
    offset = 0xd91b0
    magic, size = struct.unpack_from('>II', boot, offset)
    if magic != 0xd00dfeed or size != 18949:
        raise ValueError('unexpected stock U-Boot NV3049 DTB')
    dtb = verify(boot[offset:offset+size], NV3049_DTB)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'stock-nv3049.dtb'
        path.write_bytes(dtb)
        node = '/soc/lcd0_1@5464000'
        def get(prop, kind):
            return subprocess.check_output(['fdtget','-t',kind,str(path),node,prop], text=True).strip()
        if (get('lcd_driver_name','s') != 'nv3049_mipi_tjc39_480_800' or
                get('lcd_ic','s') != 'nv3049_mipi_tjc_3.97'):
            raise ValueError('incorrect stock NV3049 node')
        expected = {'lcd_x':480, 'lcd_y':800, 'lcd_ht':510, 'lcd_vt':844,
                    'lcd_dclk_freq':25, 'lcd_hbp':20, 'lcd_hspw':10,
                    'lcd_vbp':24, 'lcd_vspw':4, 'lcd_dsi_if':0,
                    'lcd_dsi_lane':2, 'lcd_dsi_format':0, 'lcd_frm':1,
                    'lcd_id_1':0x54, 'lcd_id_2':0x0a, 'lcd_id_3':0x02,
                    'lcd_pwm_ch':5, 'lcd_pwm_freq':10000, 'lcd_pwm_pol':1}
        observed = {key:int(get(key,'x'),16) for key in expected}
        if observed != expected:
            raise ValueError('unexpected stock NV3049 timing or transport')
        for pin, gpio in (('lcd_gpio_0', [4, 13]), ('lcd_gpio_1', [3, 19]),
                          ('lcd_bl_en', [5, 0])):
            if [int(v,16) for v in get(pin,'x').split()][1:3] != gpio:
                raise ValueError('unexpected stock NV3049 reset/backlight GPIO')
        pinctrl = '/soc/pinctrl@0300b000/dsi2lane@0'
        def read_pin(prop, kind):
            return subprocess.check_output(['fdtget','-t',kind,str(path),pinctrl,prop], text=True).strip()
        if (read_pin('pins','s').split() != [f'PD{i}' for i in range(6)] or
                read_pin('allwinner,muxsel','x') != '4' or
                read_pin('phandle','x') != get('pinctrl-0','x')):
            raise ValueError('unexpected stock NV3049 DSI pinmux')
        print('stock NV3049 DSI', observed)


def commands(archive):
    ota = verify(archive, ARCHIVE)
    stock_display(ota)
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
