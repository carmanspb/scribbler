#!/usr/bin/env python3
"""Actual historical diagnostic AIC registration on disposable GPT eMMC."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import time
import urllib.request
import zipfile
import zlib

import check

HERE = Path(__file__).resolve().parent
FIXTURE = HERE.parents[1] / 'qemu/hw/arm/fixtures/confirmed/f012-c10-aic8800dc-artifacts.json'
PANEL = 'st7701_9bit_mipi_tjc_480_800'
MACHINE = ('creality-t113,screen=480x800,panel=dsi,'
           'wifi=aic8800dc-c18d,backlight=5:PF0:low')
ROOT_SIZE = 300 * 1024 * 1024
STOCK_SECTOR = 159744
TRIAL_SECTOR = 774144
WINDOW = 512 * 1024
PAGE = 4096
RECORD = 136 * 1024
LIMIT = 132 * 1024
BASE = TRIAL_SECTOR * 512 + ROOT_SIZE - WINDOW
PRIMARY = 'sdio:c07vC8A1dC08D'
SECONDARY = 'sdio:c07vC8A1dC18D'
MODEL_NAMES = {'k2': 'Creality K2', 'k2-pro': 'Creality K2 Pro',
               'k2-plus': 'Creality K2 Plus'}


def verify(data, digest):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('frozen artifact digest mismatch')
    return data


def download(url, digest, limit):
    with urllib.request.urlopen(url, timeout=120) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError('download exceeds size limit')
    return verify(data, digest)


def member(archive, name, digest):
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        if z.getinfo(name).file_size > 32 * 1024 * 1024:
            raise ValueError('archive member exceeds size limit')
        return verify(z.read(name), digest)


def fetch(dest, fixture=None):
    if fixture is None:
        fixture = json.loads(FIXTURE.read_text())
    dest.mkdir(parents=True, exist_ok=False)
    stock = fixture['stock']
    ota = download(stock['url'], stock['archive_sha256'], 256 * 1024 * 1024)
    root = subprocess.run(['cpio', '-i', '--to-stdout', 'rootfs'], input=ota,
                          stdout=subprocess.PIPE, check=True).stdout
    (dest / 'stock.squashfs').write_bytes(verify(root, stock['rootfs_sha256']))
    for version, item in fixture['trials'].items():
        bundle = download(item['url'], item['archive_sha256'], 32 * 1024 * 1024)
        if 'inner_sha256' in item:
            bundle = member(bundle, 'kernel-test.zip', item['inner_sha256'])
        filename = f'6.18.66-k2unlocked-{version}.img'
        image = member(bundle, filename, item['image_sha256'])
        rootfs = member(bundle, 'rootfs.squashfs', item['rootfs_sha256'])
        (dest / (version + '.img')).write_bytes(image)
        (dest / (version + '.squashfs')).write_bytes(rootfs)


def disk(row, stock, trial, nonce):
    if len(stock) > ROOT_SIZE or len(trial) > ROOT_SIZE - WINDOW:
        raise ValueError('root filesystem exceeds reserved partition')
    path = row / 'disk'
    with path.open('wb') as f:
        f.truncate(1024**3)
    lines = ['label: gpt', 'unit: sectors']
    for i in range(5):
        lines.append(f'start={(i+1)*2048},size=2048,name="dummy{i+1}"')
    lines.extend([f'start={STOCK_SECTOR},size=614400,name="rootfsA"',
                  f'start={TRIAL_SECTOR},size=614400,name="rootfsB"'])
    subprocess.run(['sfdisk', '--quiet', '--no-reread', str(path)],
                   input=('\n'.join(lines)+'\n').encode(), check=True)
    with path.open('r+b') as f:
        for sector, data in [(STOCK_SECTOR, stock), (TRIAL_SECTOR, trial)]:
            f.seek(sector*512)
            f.write(data)
        f.seek(BASE)
        f.write(struct.pack('<12sB3x16s', b'K2ROOTLOGv1', 7, nonce).ljust(WINDOW,b'\0'))
    return path


def record(path, nonce, historical):
    with path.open('rb') as f:
        for i in (2,1,0):
            offset = BASE + PAGE + i*RECORD
            f.seek(offset)
            magic, got, length, crc = struct.unpack('<16s16sII', f.read(40))
            if magic.rstrip(b'\0') != b'K2ROOTRECv1' or got != nonce or not 0 < length <= LIMIT:
                continue
            f.seek(offset+PAGE)
            payload = f.read(length)
            if len(payload) != length or zlib.crc32(payload) != crc:
                continue
            if b'wifi-check=' in payload or (
                    historical and b'checkpoint=device-tree' in payload):
                return payload
    return None


def check_payloads(path, stock, trial):
    with path.open('rb') as f:
        for sector, expected in ((STOCK_SECTOR, stock), (TRIAL_SECTOR, trial)):
            f.seek(sector*512)
            if f.read(len(expected)) != expected:
                raise RuntimeError('guest changed a frozen root filesystem payload')


def run(qemu, row, image, stock, trial, expect, version, *,
        panel=PANEL, machine=MACHINE, model='k2-pro',
        primary=PRIMARY, secondary=SECONDARY):
    if model not in MODEL_NAMES:
        raise ValueError("unsupported AIC fixture model")
    row.mkdir(parents=True, exist_ok=False)
    nonce = os.urandom(16)
    path = disk(row,stock,trial,nonce)
    (row/'z').write_bytes(check.payload(image))
    cmd = ('console=ttyS0,115200 earlycon=uart8250,mmio32,0x02500000 loglevel=8 '
           'maxcpus=1 root=/dev/mmcblk0p7 rootwait ro rootfstype=squashfs '
           'init=/sbin/init rdinit=/init k2_compatibility=1 k2_compat_model='+model+' lcm_id=' + panel)
    dts = '/dts-v1/; / { chosen { bootargs = "'+cmd+'"; }; };'
    (row/'args').write_bytes(subprocess.run(['dtc','-I','dts','-O','dtb'],
        input=dts.encode(), stdout=subprocess.PIPE,check=True).stdout)
    subprocess.run(['arm-linux-gnueabihf-as',HERE/'entry.S','-o','entry.o'],cwd=row,check=True)
    subprocess.run(['arm-linux-gnueabihf-objcopy','-O','binary','entry.o','stub'],cwd=row,check=True)
    command = [str(qemu),'-M',machine,'-nodefaults','-display','none','-serial','stdio',
               '-nic','none','-no-reboot','-drive','if=sd,file=disk,format=raw']
    for ent in ('z,addr=0x44000000','args,addr=0x40000100','stub,addr=0x4b000000,cpu-num=0'):
        command.extend(['-device','loader,file='+ent+',force-raw=on'])
    payload = None
    with (row/'serial.log').open('wb') as out, subprocess.Popen(
            command,cwd=row,stdout=out,stderr=subprocess.STDOUT) as proc:
        try:
            deadline=time.monotonic()+100
            while time.monotonic()<deadline and proc.poll() is None:
                payload=record(path,nonce,expect=='unbound')
                if payload:
                    break
                time.sleep(.25)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)
    if not payload:
        raise RuntimeError('no fresh checksum-valid diagnostic evidence')
    check_payloads(path,stock,trial)
    (row/'evidence.log').write_bytes(payload)
    text=payload.decode()
    name = MODEL_NAMES[model]
    serial = (row/'serial.log').read_text(errors='replace')
    if (f'kernel=6.18.66-k2unlocked-{version}' not in text.splitlines()
            or f'model={model}' not in text.splitlines()
            or re.findall(r'Machine model: ([^\r\n]+)', serial) != [name]):
        raise RuntimeError('incorrect diagnostic kernel/model')
    for i, alias in enumerate((primary,secondary),1):
        if not re.search(r'4021000\.mmc/[^\n]+:'+str(i)+r' driver=unbound modalias='+alias+r'\s',text):
            raise RuntimeError('physical SDIO identity missing from initial device inventory')
    verdicts = re.findall(r'^wifi-check=(\S+)$', text, re.MULTILINE)
    actual = verdicts[0] if len(verdicts) == 1 else 'unbound' if not verdicts else 'ambiguous'
    if actual != expect:
        raise RuntimeError('diagnostic registration verdict differs')
    if expect != 'unbound' and not all(re.search(
            r'^wifi-'+key+'='+alias+'$', text, re.MULTILINE)
            for key,alias in (('primary',primary),('secondary',secondary))):
        raise RuntimeError('wireless registration identity differs')
    path.unlink()  # task-owned disposable fixture, evidence remains
    result={'kernel':version,'expected':expect,'actual':actual,
            'image_sha256':hashlib.sha256(image).hexdigest(),
            'diagnostic_rootfs_sha256':hashlib.sha256(trial).hexdigest(),
            'stock_rootfs_sha256':hashlib.sha256(stock).hexdigest(),
            'fresh_record_crc_verified':True,'root_filesystems_unchanged':True,
            'association_tested':False,'model':model}
    (row/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(result,flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu',type=Path)
    parser.add_argument('artifacts',type=Path)
    parser.add_argument('logs',type=Path)
    parser.add_argument('--fetch',action='store_true')
    parser.add_argument('--candidate-image',type=Path)
    parser.add_argument('--candidate-rootfs',type=Path)
    parser.add_argument('--candidate-version',help='exact candidate kernel release suffix')
    parser.add_argument('--candidate-only',action='store_true')
    args=parser.parse_args()
    candidate = (args.candidate_image, args.candidate_rootfs, args.candidate_version)
    if any(candidate) and not all(candidate):
        parser.error('candidate-image, candidate-rootfs and candidate-version are required together')
    if args.candidate_only and not all(candidate):
        parser.error('candidate-only requires exact candidate inputs')
    if args.fetch:
        fetch(args.artifacts)
    fixture=json.loads(FIXTURE.read_text())
    args.logs.mkdir(parents=True,exist_ok=False)
    stock=verify((args.artifacts/'stock.squashfs').read_bytes(),fixture['stock']['rootfs_sha256'])
    empty=args.logs/'empty-stock'
    (empty/'lib/firmware').mkdir(parents=True)
    blank=args.logs/'no-firmware.squashfs'
    subprocess.run(['mksquashfs',str(empty),str(blank),'-noappend','-processors','2','-quiet'],check=True)
    for version,item in (() if args.candidate_only else fixture['trials'].items()):
        image=verify((args.artifacts/(version+'.img')).read_bytes(),item['image_sha256'])
        trial=verify((args.artifacts/(version+'.squashfs')).read_bytes(),item['rootfs_sha256'])
        run(args.qemu.resolve(),args.logs/version,image,stock,trial,
            'unbound' if version=='2.0.0' else 'registered-down',version)
        if version=='2.0.1':
            run(args.qemu.resolve(),args.logs/'no-firmware',image,blank.read_bytes(),
                trial,'firmware-unavailable',version)
    if all(candidate):
        run(args.qemu.resolve(), args.logs/'candidate', args.candidate_image.read_bytes(),
            stock, args.candidate_rootfs.read_bytes(), 'registered-down', args.candidate_version)

if __name__=='__main__':
    main()
