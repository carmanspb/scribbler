#!/usr/bin/env python3
"""Provisional F021 AIC8800DC registration, not physical qualification."""
import argparse
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
FIXTURE = HERE.parents[1] / 'qemu/hw/arm/fixtures/provisional/f021-c10-s0-aic8800dc-registration-artifacts.json'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu', type=Path)
    parser.add_argument('artifacts', type=Path)
    parser.add_argument('logs', type=Path)
    parser.add_argument('--fetch', action='store_true')
    parser.add_argument('--candidate-image', type=Path)
    parser.add_argument('--candidate-rootfs', type=Path)
    parser.add_argument('--candidate-version')
    args = parser.parse_args()
    candidate = (args.candidate_image, args.candidate_rootfs, args.candidate_version)
    if any(candidate) and not all(candidate):
        parser.error('candidate-image, candidate-rootfs and candidate-version are required together')
    shared = runpy.run_path(str(HERE / 'aic-registration-contract.py'))
    fixture = json.loads(FIXTURE.read_text())
    frozen = json.loads((FIXTURE.parent / fixture['trial_artifacts']).read_text())
    fixture['trials'] = {v: frozen['trials'][v] for v in fixture['trial_versions']}
    if args.fetch:
        shared['fetch'](args.artifacts, fixture)
    stock = shared['verify']((args.artifacts / 'stock.squashfs').read_bytes(),
                             fixture['stock']['rootfs_sha256'])
    args.logs.mkdir(parents=True, exist_ok=False)
    empty = args.logs / 'empty-stock'
    (empty / 'lib/firmware').mkdir(parents=True)
    blank = args.logs / 'no-firmware.squashfs'
    subprocess.run(['mksquashfs', str(empty), str(blank), '-noappend', '-processors', '2', '-quiet'], check=True)
    for version, item in fixture['trials'].items():
        image = shared['verify']((args.artifacts / (version + '.img')).read_bytes(), item['image_sha256'])
        trial = shared['verify']((args.artifacts / (version + '.squashfs')).read_bytes(), item['rootfs_sha256'])
        shared['run'](args.qemu.resolve(), args.logs / version, image, stock, trial,
                      'unbound' if version == '2.0.0' else 'registered-down', version, model='k2')
        if version == '2.0.3':
            shared['run'](args.qemu.resolve(), args.logs / 'no-firmware', image, blank.read_bytes(), trial,
                          'firmware-unavailable', version, model='k2')
    if all(candidate):
        shared['run'](args.qemu.resolve(), args.logs / 'candidate', args.candidate_image.read_bytes(),
                      stock, args.candidate_rootfs.read_bytes(), 'registered-down', args.candidate_version, model='k2')


if __name__ == '__main__':
    main()
