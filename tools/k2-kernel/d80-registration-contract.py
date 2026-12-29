#!/usr/bin/env python3
"""Provisional D80 U02 V3 registration using exact real diagnostic guests."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
FIXTURE = HERE.parents[1] / 'qemu/hw/arm/fixtures/provisional/aic8800d80-u02-artifacts.json'
MACHINE = ('creality-t113,screen=480x800,panel=dsi,'
           'wifi=aic8800d80-u02,backlight=5:PF0:low')
PRIMARY = 'sdio:c07vC8A1d0082'
SECONDARY = 'sdio:c07vC8A1d0182'
IDS = {'k2-pro': 'f012-c10-aic8800d80-u02',
       'k2': 'f021-c10-s0-aic8800d80-u02'}
FW_FOLDER = Path('lib/firmware/aic8800D80')
PLAIN = 'fmacfw_8800d80_u02.bin'
WRONG = 'fmacfw_8800d80_h_u02.bin'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_protocol(text, expect):
    accepted = text.count('wifi: D80 U02 start accepted')
    rejected = text.count('wifi: D80 U02 start rejected')
    registered = 'New interface create wlan0' in text
    if any(s in text for s in ('Kernel panic', 'Oops:', 'Internal error:', 'BUG:')):
        raise RuntimeError('kernel error in D80 guest')
    if any(s in text for s in ('D80 V3 header CRC mismatch',
                              'D80 V3 invalid message length',
                              'D80 unmodeled or invalid registration message')):
        raise RuntimeError('D80 invalid or unmodeled V3 request')
    if expect == 'registered-down':
        if accepted != 1 or rejected or not registered:
            raise RuntimeError('missing exact D80 U02 boot / registration evidence')
        for marker in ('USE AIC8800D80', 'request firmware = ' + PLAIN,
                       'rd_version_val=06090101',
                       'config=00170080 patch=00174000 buffer=0017b57c',
                       'Firmware Version: scribbler AIC8800D80 U02'):
            if marker not in text:
                raise RuntimeError('missing actual D80 marker: ' + marker)
        for msg in ('0400', '0402', '040b', '040d', '007b', '0080',
                    '0077', '0069', '0073', '0000', '0004', '1400', '1402'):
            if f'wifi: -> msg {msg},' not in text:
                raise RuntimeError('missing actual D80 message: ' + msg)
    elif expect == 'module-load-failed':
        if not rejected or accepted or registered:
            raise RuntimeError('wrong revision did not fail at modeled boot')
    elif expect == 'firmware-unavailable':
        if rejected or accepted or registered:
            raise RuntimeError('missing firmware unexpectedly entered boot')
    else:
        raise ValueError('invalid expected D80 result')
    return {'boot_accepted': accepted, 'boot_rejected': rejected,
            'wlan_created': registered,
            'rx_interrupt_without_data': text.count('Interrupt but no data')}


def verify_firmware(path, fixture):
    for name, expected in fixture['firmware_sha256'].items():
        data = subprocess.check_output(['unsquashfs', '-cat', path, str(FW_FOLDER/name)])
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError('stock radio file differs: ' + name)


def fetch_base(common, artifacts, fixture):
    base = fixture['base_stock']
    ota = common['download'](base['url'], base['archive_sha256'], 256 * 1024 * 1024)
    root = subprocess.run(['cpio', '-i', '--to-stdout', 'rootfs'], input=ota,
                          stdout=subprocess.PIPE, check=True).stdout
    (artifacts/'base-stock.squashfs').write_bytes(common['verify'](root, base['rootfs_sha256']))


def run(common, qemu, row, image, stock, trial, expect, version, model):
    common['run'](qemu, row, image, stock, trial, expect, version, model=model,
                  machine=MACHINE, primary=PRIMARY, secondary=SECONDARY)
    # Keep the common diagnostic receipt separate until the additional
    # D80 wire evidence has passed; a failing row cannot leave a PASS
    # result.json behind.
    diagnostic = row/'diagnostic-result.json'
    (row/'result.json').replace(diagnostic)
    serial = row/'serial.log'
    evidence = row/'evidence.log'
    if not re.search(r'^model='+re.escape(model)+r'$', evidence.read_text(), re.MULTILINE):
        raise RuntimeError('wrong exact device tree model')
    marks = check_protocol(serial.read_text(errors='replace'), expect)
    result = json.loads(diagnostic.read_text())
    result.update(fixture_id=IDS[model], status='provisional', model=model,
                  serial_sha256=sha(serial), evidence_sha256=sha(evidence),
                  fixture_profile_sha256=sha(FIXTURE.parent /
                      (IDS[model]+'-registration.json')),
                  artifact_manifest_sha256=sha(FIXTURE),
                  protocol=marks)
    (row/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result), flush=True)


def make_negatives(logs, source):
    empty = logs/'empty-stock'
    (empty/'lib/firmware').mkdir(parents=True)
    wrong = logs/'wrong-stock'
    subprocess.run(['unsquashfs', '-no-progress', '-d', wrong, source,
                    str(FW_FOLDER)], check=True)
    # Replace only the selected name with the real H-revision image.
    shutil.copyfile(wrong/FW_FOLDER/WRONG, wrong/FW_FOLDER/PLAIN)
    results = []
    for label, tree in (('missing', empty), ('wrong-revision', wrong)):
        blob = logs/(label+'.squashfs')
        subprocess.run(['mksquashfs', tree, blob, '-noappend', '-all-root',
                        '-processors', '2', '-quiet'], check=True)
        results.append(blob.read_bytes())
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu', type=Path)
    parser.add_argument('artifacts', type=Path)
    parser.add_argument('logs', type=Path)
    fetch = parser.add_mutually_exclusive_group()
    fetch.add_argument('--fetch', action='store_true', help='fetch all pinned inputs')
    fetch.add_argument('--fetch-base', action='store_true',
                       help='reuse existing DC inputs, fetch only Base stock')
    parser.add_argument('--candidate-image', type=Path)
    parser.add_argument('--candidate-rootfs', type=Path)
    parser.add_argument('--candidate-version')
    parser.add_argument('--candidate-only', action='store_true')
    args = parser.parse_args()
    candidate = (args.candidate_image, args.candidate_rootfs, args.candidate_version)
    if any(candidate) and not all(candidate):
        parser.error('all three candidate inputs are required')
    if args.candidate_only and not all(candidate):
        parser.error('candidate-only requires exact candidate inputs')
    common = runpy.run_path(str(HERE/'aic-registration-contract.py'))
    fixture = json.loads(FIXTURE.read_text())
    reference = json.loads((FIXTURE.parent/fixture['reference_artifacts']).read_text())
    if args.fetch:
        common['fetch'](args.artifacts)
    if args.fetch or args.fetch_base:
        fetch_base(common, args.artifacts, fixture)
    pro = args.artifacts/'stock.squashfs'
    base = args.artifacts/'base-stock.squashfs'
    roots = {'k2-pro': common['verify'](pro.read_bytes(), reference['stock']['rootfs_sha256']),
             'k2': common['verify'](base.read_bytes(), fixture['base_stock']['rootfs_sha256'])}
    for source in (pro, base):
        verify_firmware(source, fixture)
    args.logs.mkdir(parents=True, exist_ok=False)
    # Actual command/boot transcript from the modeled SDIO device, not a
    # synthesized result. Real guest registration remains independently checked.
    os.environ['SCRIBBLER_WIFI_DEBUG'] = '1'
    qemu = args.qemu.resolve()
    if not args.candidate_only:
        v = fixture['trial_version']
        ref = reference['trials'][v]
        image = common['verify']((args.artifacts/(v+'.img')).read_bytes(), ref['image_sha256'])
        trial = common['verify']((args.artifacts/(v+'.squashfs')).read_bytes(), ref['rootfs_sha256'])
        for model, stock in roots.items():
            run(common, qemu, args.logs/model, image, stock, trial, 'registered-down', v, model)
        missing, wrong = make_negatives(args.logs, pro)
        run(common, qemu, args.logs/'missing', image, missing, trial,
            'firmware-unavailable', v, 'k2-pro')
        run(common, qemu, args.logs/'wrong-revision', image, wrong, trial,
            'module-load-failed', v, 'k2-pro')
    if all(candidate):
        for model, stock in roots.items():
            run(common, qemu, args.logs/('candidate-'+model), args.candidate_image.read_bytes(),
                stock, args.candidate_rootfs.read_bytes(), 'registered-down',
                args.candidate_version, model)


if __name__ == '__main__':
    main()
