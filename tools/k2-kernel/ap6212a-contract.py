#!/usr/bin/env python3
"""Actual K2 Plus AP6212A driver, link and restricted local payload checks."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import secrets
import subprocess
import time

HERE = Path(__file__).resolve().parent
FIXTURE = HERE.parents[1] / 'qemu/hw/arm/fixtures/provisional/f008-ap6212a-artifacts.json'
PANEL = 'gc9503cv_ue_480_800'
MACHINE = ('creality-t113,screen=480x800,panel=rgb,'
           'wifi=ap6212a,backlight=5:PF0:low')
PROFILE = {'panel': PANEL, 'machine': MACHINE, 'model': 'k2-plus',
           'primary': 'sdio:c00v02D0dA9A6', 'secondary': 'sdio:c00v02D0dA9A6'}
_spec = importlib.util.spec_from_file_location(
    'registration_contract', HERE / 'aic-registration-contract.py')
_common = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_common)


def fetch(dest, fixture):
    dest.mkdir(parents=True, exist_ok=False)
    item = fixture['stock']
    ota = _common.download(item['url'], item['archive_sha256'], 256 * 1024 * 1024)
    root = subprocess.run(['cpio', '-i', '--to-stdout', 'rootfs'], input=ota,
                          stdout=subprocess.PIPE, check=True).stdout
    (dest/'stock.squashfs').write_bytes(_common.verify(root,item['rootfs_sha256']))
    item = fixture['diagnostic_positive']
    bundle = _common.download(item['url'],item['archive_sha256'],32*1024*1024)
    inner = _common.member(bundle,'kernel-test.zip',item['inner_sha256'])
    name = '6.18.66-k2unlocked-'+item['version']+'.img'
    (dest/'image.img').write_bytes(_common.member(inner,name,item['image_sha256']))
    (dest/'trial.squashfs').write_bytes(
        _common.member(inner,'rootfs.squashfs',item['rootfs_sha256']))


def associate(qemu,row,image,stock,trial,stock_path,version):
    row.mkdir(parents=True,exist_ok=False)
    root = row/'association-root'
    source = row/'original-trial.squashfs'
    source.write_bytes(trial)
    subprocess.run(['unsquashfs','-processors','2','-d',str(root),str(source)],check=True)
    # Public stock iw and dynamic dependencies only; do not copy stock Wi-Fi configuration.
    files = ['usr/sbin/iw','usr/lib/libnl-tiny.so','lib/ld-linux-armhf.so.3',
             'lib/ld-2.29.so','lib/libc.so.6','lib/libc-2.29.so',
             'lib/libm.so.6','lib/libm-2.29.so','lib/libpthread.so.0',
             'lib/libpthread-2.29.so','lib/librt.so.1','lib/librt-2.29.so']
    subprocess.run(['unsquashfs','-processors','2','-f','-d',str(root),str(stock_path),*files],check=True)
    script = (HERE/'ap6212a-association-init').read_bytes()
    target = root/'sbin/init'
    target.write_bytes(script)
    target.chmod(0o755)
    subprocess.run(['arm-linux-gnueabihf-gcc','-Os','-static','-Wall','-Wextra','-Werror',
                    HERE/'ap6212a-echo-client.c','-o',root/'bin/echo-client'],check=True)
    derived = row/'association.squashfs'
    subprocess.run(['mksquashfs',str(root),str(derived),'-all-root','-noappend',
                    '-processors','2','-quiet'],check=True)
    trial_data=derived.read_bytes()
    path = _common.disk(row,stock,trial_data,secrets.token_bytes(16))
    (row/'z').write_bytes(_common.check.payload(image))
    cmd = ('console=ttyS0,115200 earlycon=uart8250,mmio32,0x02500000 loglevel=8 '
           'maxcpus=1 root=/dev/mmcblk0p7 rootwait ro rootfstype=squashfs '
           'init=/sbin/init rdinit=/init k2_compatibility=1 k2_compat_model=k2-plus lcm_id=' + PANEL)
    dts='/dts-v1/; / { chosen { bootargs = "'+cmd+'"; }; };'
    (row/'args').write_bytes(subprocess.run(['dtc','-I','dts','-O','dtb'],
        input=dts.encode(),stdout=subprocess.PIPE,check=True).stdout)
    subprocess.run(['arm-linux-gnueabihf-as',HERE/'entry.S','-o','entry.o'],cwd=row,check=True)
    subprocess.run(['arm-linux-gnueabihf-objcopy','-O','binary','entry.o','stub'],cwd=row,check=True)
    command=[str(qemu),'-M',MACHINE,'-nodefaults','-display','none','-serial','stdio',
             '-nic','user,model=t113-wifi,restrict=on,guestfwd=tcp:10.0.2.100:5555-cmd:/bin/cat',
             '-no-reboot','-drive','if=sd,file=disk,format=raw']
    for ent in ('z,addr=0x44000000','args,addr=0x40000100','stub,addr=0x4b000000,cpu-num=0'):
        command.extend(['-device','loader,file='+ent+',force-raw=on'])
    log=row/'serial.log'
    with log.open('wb') as out, subprocess.Popen(command,cwd=row,stdout=out,
            stderr=subprocess.STDOUT) as proc:
        try:
            deadline=time.monotonic()+90
            while time.monotonic()<deadline and proc.poll() is None:
                text=log.read_text(errors='replace')
                if 'AP6212A_ASSOC PASS' in text or 'AP6212A_ASSOC FAIL' in text:
                    break
                time.sleep(.25)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)
    text=log.read_text(errors='replace')
    required=(f'Linux version 6.18.66-k2unlocked-{version}',
              'brcmfmac43430-sdio for chip BCM43430/1',
              'wifi-radio=ap6212a',
              'wifi-primary=sdio:c00v02D0dA9A6',
              'wifi-secondary=sdio:c00v02D0dA9A6',
              'wifi-firmware-source=stock-files-loaded bytes=437926',
              'wifi-check=registered-down','SSID: scribbler-open',
              'AP6212A_ASSOC link=associated',
              'AP6212A_ASSOC payload=bidirectional-match','AP6212A_ASSOC PASS')
    if not all(x in text for x in required) or re.search('AP6212A_ASSOC FAIL|Kernel panic',text):
        raise RuntimeError('actual guest association/payload check failed')
    _common.check_payloads(path,stock,trial_data)
    path.unlink()
    (row/'result.json').write_text(json.dumps({'kernel':version,
        'image_sha256':hashlib.sha256(image).hexdigest(),
        'diagnostic_rootfs_sha256':hashlib.sha256(trial).hexdigest(),
        'association_rootfs_sha256':hashlib.sha256(trial_data).hexdigest(),
        'stock_rootfs_sha256':hashlib.sha256(stock).hexdigest(),
        'association':'synthetic-open-ap','bidirectional_payload':True,
        'root_filesystems_unchanged':True,'external_network':False},
        indent=2)+'\n')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu',type=Path)
    parser.add_argument('artifacts',type=Path)
    parser.add_argument('logs',type=Path)
    parser.add_argument('--fetch',action='store_true')
    parser.add_argument('--candidate-image',type=Path)
    parser.add_argument('--candidate-rootfs',type=Path)
    parser.add_argument('--candidate-version')
    args=parser.parse_args()
    fixture=json.loads(FIXTURE.read_text())
    if args.fetch:
        fetch(args.artifacts,fixture)
    stock_path=args.artifacts/'stock.squashfs'
    stock=_common.verify(stock_path.read_bytes(),fixture['stock']['rootfs_sha256'])
    firmware=subprocess.run(['unsquashfs','-cat',str(stock_path),
         'lib/firmware/fw_bcm43438a1.bin'],stdout=subprocess.PIPE,check=True).stdout
    _common.verify(firmware,fixture['stock']['firmware_sha256'])
    nvram=subprocess.run(['unsquashfs','-cat',str(stock_path),
         'lib/firmware/nvram_ap6212a.txt'],stdout=subprocess.PIPE,check=True).stdout
    _common.verify(nvram,fixture['stock']['nvram_sha256'])
    candidate=(args.candidate_image,args.candidate_rootfs,args.candidate_version)
    if any(candidate) and not all(candidate):
        parser.error('candidate-image, candidate-rootfs and candidate-version required together')
    if all(candidate):
        image=args.candidate_image.read_bytes()
        trial=args.candidate_rootfs.read_bytes()
        version=args.candidate_version
    else:
        item=fixture['diagnostic_positive']
        image=_common.verify((args.artifacts/'image.img').read_bytes(),item['image_sha256'])
        trial=_common.verify((args.artifacts/'trial.squashfs').read_bytes(),item['rootfs_sha256'])
        version=item['version']
    args.logs.mkdir(parents=True,exist_ok=False)
    qemu=args.qemu.resolve()
    _common.run(qemu,args.logs/'registered',image,stock,trial,
                'registered-down',version,**PROFILE)
    registered=args.logs/'registered'
    evidence=(registered/'evidence.log').read_text()
    serial=(registered/'serial.log').read_text()
    if ('wifi-radio=ap6212a\n' not in evidence or
            'wifi-firmware-source=stock-files-loaded bytes=437926\n' not in evidence or
            'brcmfmac43430-sdio for chip BCM43430/1' not in serial):
        raise RuntimeError('AP6212A matched firmware/driver evidence missing')
    empty=args.logs/'empty-stock'
    (empty/'lib/firmware').mkdir(parents=True)
    blank=args.logs/'no-firmware.squashfs'
    subprocess.run(['mksquashfs',str(empty),str(blank),'-noappend','-processors','2','-quiet'],check=True)
    _common.run(qemu,args.logs/'missing-firmware',image,blank.read_bytes(),trial,
                'firmware-unavailable',version,**PROFILE)
    wrong=args.logs/'wrong-family-only'
    (wrong/'lib/firmware').mkdir(parents=True)
    for name in ('fw_bcm43456c5_ag.bin','nvram_ap6256.txt'):
        (wrong/'lib/firmware'/name).write_bytes(subprocess.run(
            ['unsquashfs','-cat',str(stock_path),'lib/firmware/'+name],
            stdout=subprocess.PIPE,check=True).stdout)
    wrong_img=args.logs/'wrong-family.squashfs'
    subprocess.run(['mksquashfs',str(wrong),str(wrong_img),'-noappend','-processors','2','-quiet'],check=True)
    _common.run(qemu,args.logs/'wrong-family',image,wrong_img.read_bytes(),trial,
                'firmware-unavailable',version,**PROFILE)
    associate(qemu,args.logs/'association',image,stock,trial,stock_path,version)

if __name__=='__main__':
    main()
