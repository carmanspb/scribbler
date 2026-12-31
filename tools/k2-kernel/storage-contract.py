#!/usr/bin/env python3
"""Actual T113 eMMC geometry and original diagnostic read-only UDISK check."""
import argparse
import errno
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import struct
import subprocess
import time
import zlib

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parents[1] / 'qemu/hw/arm/fixtures/confirmed'
ARTIFACTS = FIXTURES/'f008-dv4032-storage-artifacts.json'
GEOMETRY = FIXTURES/'f008-dv4032-storage-geometry.json'
_spec = importlib.util.spec_from_file_location(
    'registration',HERE/'aic-registration-contract.py')
_common = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_common)
SECTOR=512
CHUNK=1024*1024
PANEL='gc9503cv_ue_480_800'
# Storage is independent: omit the touch chip from the expected TWI3 bus so
# the original 2.0.0 diagnostic can skip taps. No optical claim is made.
MACHINE=('creality-t113,screen=480x800,panel=rgb,touch-twi=2,'
         'wifi=none,backlight=5:PF0:low')
SENTINEL=b'K2 synthetic user data: do not change.\n'


def fetch(dest, reuse_stock=None):
    items=json.loads(ARTIFACTS.read_text())
    dest.mkdir(parents=True,exist_ok=False)
    stock=items['stock']
    if reuse_stock is not None:
        root=reuse_stock.read_bytes()
    else:
        ota=_common.download(stock['url'],stock['archive_sha256'],256*1024*1024)
        root=subprocess.run(['cpio','-i','--to-stdout','rootfs'],input=ota,
                           stdout=subprocess.PIPE,check=True).stdout
    (dest/'stock.squashfs').write_bytes(_common.verify(root,stock['rootfs_sha256']))
    trial=items['trial']
    bundle=_common.download(trial['url'],trial['archive_sha256'],32*1024*1024)
    filename='6.18.66-k2unlocked-'+trial['version']+'.img'
    (dest/'released.img').write_bytes(_common.member(bundle,filename,trial['image_sha256']))
    (dest/'released.squashfs').write_bytes(
        _common.member(bundle,'rootfs.squashfs',trial['rootfs_sha256']))


def extents(fd,start,end):
    """Enumerate allocated bytes. A sparse hole reads as zero by definition."""
    at=start
    while at<end:
        try:
            data=os.lseek(fd,at,os.SEEK_DATA)
        except OSError as exc:
            if exc.errno==errno.ENXIO:
                break
            raise
        if data>=end:
            break
        hole=min(os.lseek(fd,data,os.SEEK_HOLE),end)
        if hole<=data:
            raise RuntimeError('invalid host sparse extent')
        yield data,hole
        at=hole


def signature(path,start,end):
    digest=hashlib.sha256()
    covered=0
    count=0
    with path.open('rb') as f:
        fd=f.fileno()
        digest.update(struct.pack('<QQ',start,end))
        for lo,hi in extents(fd,start,end):
            digest.update(struct.pack('<QQ',lo-start,hi-lo))
            count+=1
            covered+=hi-lo
            for off in range(lo,hi,CHUNK):
                block=os.pread(fd,min(CHUNK,hi-off),off)
                if len(block)!=min(CHUNK,hi-off):
                    raise RuntimeError('short sparse extent read')
                digest.update(block)
    return {'sha256':digest.hexdigest(),'extent_count':count,
            'allocated_bytes_hashed':covered,'range_bytes':end-start}


def sparse_copy(src,dest,src_start,src_end,dest_start):
    with src.open('rb') as source,dest.open('r+b') as target:
        for lo,hi in extents(source.fileno(),src_start,src_end):
            for off in range(lo,hi,CHUNK):
                block=os.pread(source.fileno(),min(CHUNK,hi-off),off)
                if len(block)!=min(CHUNK,hi-off):
                    raise RuntimeError('short sparse copy')
                if os.pwrite(target.fileno(),block,dest_start+off-src_start)!=len(block):
                    raise RuntimeError('short sparse write')


def geom(case):
    layout=json.loads(GEOMETRY.read_text())
    if case=='duplicate-label':
        layout['partitions'][12]['label']='UDISK'
    return layout


def setup(row,layout,stock,trial,case,nonce):
    path=row/'disk'
    size=layout['sectors']*SECTOR
    with path.open('wb') as f:
        f.truncate(size)
    lines=['label: gpt','unit: sectors']
    for part in layout['partitions']:
        lines.append(f'start={part["start"]},size={part["sectors"]},name="{part["label"]}"')
    subprocess.run(['sfdisk','--quiet','--no-reread',str(path)],
        input=('\n'.join(lines)+'\n').encode(),check=True)
    partitions=layout['partitions']
    stockp,trialp=partitions[5],partitions[6]
    off=trialp['start']*SECTOR
    evidence=off+trialp['sectors']*SECTOR-_common.WINDOW
    if len(stock)>stockp['sectors']*SECTOR or len(trial)>evidence-off:
        raise ValueError('slot payload overflow')
    with path.open('r+b') as f:
        for item,data in ((stockp,stock),(trialp,trial)):
            f.seek(item['start']*SECTOR)
            f.write(data)
        # Every other protected partition contains synthetic sentinels at both
        # ends, not actual owner data. This makes accidental writes visible.
        for item in partitions[:-1]:
            if item['partition'] in (6,7):
                continue
            tag=(f'K2 fixture {item["partition"]} {item["label"]}\n'.encode()*256)[:4096]
            for at in (item['start']*SECTOR,(item['start']+item['sectors'])*SECTOR-len(tag)):
                f.seek(at)
                f.write(tag)
        f.seek(evidence)
        f.write(struct.pack('<12sB3x16s',b'K2ROOTLOGv1',7,nonce).ljust(_common.WINDOW,b'\0'))
    udisk=partitions[-1]
    udisk_start=udisk['start']*SECTOR
    udisk_size=udisk['sectors']*SECTOR
    fs=row/'udisk.ext4'
    with fs.open('wb') as f:
        f.truncate(udisk_size)
    items=row/'files'
    items.mkdir()
    (items/'fixture-sentinel.txt').write_bytes(SENTINEL)
    subprocess.run(['mkfs.ext4','-q','-F','-T','largefile','-L','UDISK',
        '-E','lazy_itable_init=1,lazy_journal_init=1','-d',str(items),str(fs)],check=True)
    actual=subprocess.run(['debugfs','-R','cat /fixture-sentinel.txt',str(fs)],
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True).stdout
    if actual!=SENTINEL:
        raise RuntimeError('UDISK fixture sentinel not present')
    if case=='bad-ext4':
        with fs.open('r+b') as f:
            f.seek(1024+56)
            f.write(b'\0\0')
    sparse_copy(fs,path,0,udisk_size,udisk_start)
    fs.unlink()
    return path,evidence,udisk_start,udisk_size


def prepare(row,image,initramfs,*,model="k2-plus",panel=PANEL,partition_count=14,report_devices=False):
    (row/'z').write_bytes(_common.check.payload(image))
    args=('console=ttyS0,115200 earlycon=uart8250,mmio32,0x02500000 loglevel=8 '
          'maxcpus=1 root=/dev/mmcblk0p7 rootwait ro rootfstype=squashfs '
          'init=/sbin/init rdinit=/init k2_compatibility=1 k2_compat_model='+model+' lcm_id='+panel)
    dts='/dts-v1/; / { chosen { bootargs = "'+args+'"; }; };'
    (row/'args').write_bytes(subprocess.run(['dtc','-I','dts','-O','dtb'],
        input=dts.encode(),stdout=subprocess.PIPE,check=True).stdout)
    subprocess.run(['arm-linux-gnueabihf-as',HERE/'entry.S','-o','entry.o'],cwd=row,check=True)
    subprocess.run(['arm-linux-gnueabihf-objcopy','-O','binary','entry.o','stub'],cwd=row,check=True)
    if initramfs:
        folder=row/'geometry-initramfs'
        folder.mkdir()
        (folder/'sys').mkdir()
        (folder/'dev').mkdir()
        subprocess.run(['arm-linux-gnueabihf-gcc','-Os','-static','-Wall','-Wextra','-Werror',
                        f'-DK2_STORAGE_PARTITIONS={partition_count}',
                        *(['-DK2_STORAGE_REPORT_DEVICES=1'] if report_devices else []),
                        HERE/'storage-geometry-guest.c','-o',folder/'init'],check=True)
        with (row/'init.cpio').open('wb') as out:
            subprocess.run(['cpio','--quiet','-o','-H','newc','--owner=0:0'],
                cwd=folder,input=b'sys\ndev\ninit\n',stdout=out,check=True)
        for suffix,off in [('start',0),('end',(row/'init.cpio').stat().st_size)]:
            subprocess.run(['fdtput','-t','x',row/'args','/chosen','linux,initrd-'+suffix,
                            hex(0x49000000+off)],check=True)


def run_guest(qemu,row,path,name,initramfs,predicate,*,machine=MACHINE):
    command=[str(qemu),'-M',machine,'-nodefaults','-display','none','-serial','stdio',
             '-nic','none','-no-reboot','-drive','if=sd,file=disk,format=raw']
    entries=['z,addr=0x44000000','args,addr=0x40000100','stub,addr=0x4b000000,cpu-num=0']
    if initramfs:
        entries.append('init.cpio,addr=0x49000000')
    for ent in entries:
        command.extend(['-device','loader,file='+ent+',force-raw=on'])
    log=row/name
    result=None
    with log.open('wb') as out,subprocess.Popen(command,cwd=row,stdout=out,stderr=subprocess.STDOUT) as proc:
        try:
            deadline=time.monotonic()+100
            while time.monotonic()<deadline:
                result=predicate(log)
                if result is not None or proc.poll() is not None:
                    break
                time.sleep(.25)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)
    if result is None:
        raise RuntimeError('actual storage guest did not report its verdict')
    return result


def geometry_verdict(log):
    text=log.read_text(errors='replace')
    if 'K2_STORAGE failure' in text:
        raise RuntimeError('guest could not enumerate actual storage geometry')
    if 'K2_STORAGE complete' not in text:
        return None
    capacity=re.findall(r'K2_STORAGE capacity=(\d+)',text)
    parts=re.findall(r'K2_STORAGE partition=(\d+) start=(\d+) sectors=(\d+) label=(\S+)',text)
    return {'sectors':int(capacity[0]),'partitions':[
        {'partition':int(i),'start':int(start),'sectors':int(sectors),'label':label}
        for i,start,sectors,label in parts]}


def actual_record(path,nonce,evidence):
    with path.open('rb') as f:
        for i in (2,1,0):
            at=evidence+_common.PAGE+i*_common.RECORD
            f.seek(at)
            magic,n,length,crc=struct.unpack('<16s16sII',f.read(40))
            if magic.rstrip(b'\0')!=b'K2ROOTRECv1' or n!=nonce or not 0<length<=_common.LIMIT:
                continue
            f.seek(at+_common.PAGE)
            data=f.read(length)
            if len(data)==length and zlib.crc32(data)==crc and b'udisk=' in data:
                return data
    return None


def snapshots(path,evidence,udisk_start,udisk_size):
    # Cover all boot slots, root filesystems and remaining protected ranges;
    # only the deliberate diagnostic record reservation is excluded.
    return {'protected_prefix':signature(path,0,evidence),
            'protected_between':signature(path,evidence+_common.WINDOW,udisk_start),
            'udisk':signature(path,udisk_start,udisk_start+udisk_size),
            'gpt_backup':signature(path,udisk_start+udisk_size,path.stat().st_size)}


def run(qemu,row,image,stock,trial,version,case):
    row.mkdir(parents=True,exist_ok=False)
    layout=geom(case)
    nonce=secrets.token_bytes(16)
    path,evidence,udisk_start,udisk_size=setup(row,layout,stock,trial,case,nonce)
    before=snapshots(path,evidence,udisk_start,udisk_size)
    prepare(row,image,True)
    actual=run_guest(qemu,row,path,'geometry.log',True,geometry_verdict)
    expected={'sectors':layout['sectors'],'partitions':layout['partitions']}
    if actual!=expected:
        raise RuntimeError(f'actual kernel partition map differs: {actual}')
    if snapshots(path,evidence,udisk_start,udisk_size)!=before:
        raise RuntimeError('geometry-only boot changed protected storage')
    prepare(row,image,False)
    data=run_guest(qemu,row,path,'diagnostic.log',False,
                  lambda _:actual_record(path,nonce,evidence))
    text=data.decode(errors='replace')
    (row/'evidence.log').write_bytes(data)
    expected_status='mounted-read-only' if case=='clean' else 'read-only-mount-failed'
    statuses=re.findall(r'^udisk=(\S+)$',text,re.MULTILINE)
    if statuses!=[expected_status] or 'model=k2-plus' not in text or (
            f'kernel=6.18.66-k2unlocked-{version}' not in text):
        raise RuntimeError('unexpected exact original diagnostic storage verdict')
    reasons=re.findall(r'^udisk-probe-reason=(\S+)$',text,re.MULTILINE)
    if version!='2.0.0' and case!='clean' and reasons!=[
            'partition-missing-or-ambiguous' if case=='duplicate-label' else 'mount-failed']:
        raise RuntimeError('unexpected diagnostic rejection reason')
    after=snapshots(path,evidence,udisk_start,udisk_size)
    if before!=after:
        raise RuntimeError('a protected range or UDISK extent/data changed')
    if case!='bad-ext4':
        copied=row/'sentinel-check.ext4'
        with copied.open('wb') as f:
            f.truncate(udisk_size)
        sparse_copy(path,copied,udisk_start,udisk_start+udisk_size,0)
        actual_sentinel=subprocess.run(['debugfs','-R','cat /fixture-sentinel.txt',str(copied)],
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True).stdout
        if actual_sentinel!=SENTINEL:
            raise RuntimeError('UDISK sentinel changed')
        copied.unlink()
    result={'image_sha256':hashlib.sha256(image).hexdigest(),
            'diagnostic_rootfs_sha256':hashlib.sha256(trial).hexdigest(),
            'stock_rootfs_sha256':hashlib.sha256(stock).hexdigest(),
            'case':case,'udisk':statuses[0],'udisk_probe_reason':reasons[0] if reasons else None,
            'actual_geometry':actual,'emmc_cid_emulated':False,
            'read_only_ranges_unchanged':True,'before':before,'after':after,
            'evidence_crc_verified':True,'stock_restore_tested':False}
    (row/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    path.unlink()
    print(case,statuses[0],'geometry and protected extents unchanged',flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('qemu',type=Path)
    p.add_argument('artifacts',type=Path)
    p.add_argument('logs',type=Path)
    p.add_argument('--fetch',action='store_true')
    p.add_argument('--reuse-stock',type=Path,help='reuse the exact verified stock rootfs')
    p.add_argument('--candidate-image',type=Path)
    p.add_argument('--candidate-rootfs',type=Path)
    p.add_argument('--candidate-version')
    p.add_argument('--case',choices=('clean','duplicate-label','bad-ext4'),action='append')
    args=p.parse_args()
    if args.reuse_stock and not args.fetch:
        p.error('reuse-stock requires fetch')
    if args.fetch:
        fetch(args.artifacts,args.reuse_stock)
    items=json.loads(ARTIFACTS.read_text())
    stock=_common.verify((args.artifacts/'stock.squashfs').read_bytes(),items['stock']['rootfs_sha256'])
    candidate=(args.candidate_image,args.candidate_rootfs,args.candidate_version)
    if any(candidate) and not all(candidate):
        p.error('candidate-image, candidate-rootfs and candidate-version required together')
    if all(candidate):
        image=args.candidate_image.read_bytes()
        trial=args.candidate_rootfs.read_bytes()
        version=args.candidate_version
    else:
        image=_common.verify((args.artifacts/'released.img').read_bytes(),items['trial']['image_sha256'])
        trial=_common.verify((args.artifacts/'released.squashfs').read_bytes(),items['trial']['rootfs_sha256'])
        version=items['trial']['version']
    args.logs.mkdir(parents=True,exist_ok=False)
    for case in args.case or ('clean','duplicate-label','bad-ext4'):
        run(args.qemu.resolve(),args.logs/case,image,stock,trial,version,case)


if __name__=='__main__':
    main()
