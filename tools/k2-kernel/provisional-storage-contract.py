#!/usr/bin/env python3
"""Pro qualified slots and Base observed storage geometry, with synthetic UDISK contents."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import secrets
import subprocess

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parents[1] / 'qemu/hw/arm/fixtures/provisional'
_spec = importlib.util.spec_from_file_location('storage_contract', HERE/'storage-contract.py')
storage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(storage)
SLOTS = {'bootA': (4, 94208, 32768), 'bootB': (5, 126976, 32768),
         'rootfsA': (6, 159744, 614400), 'rootfsB': (7, 774144, 614400)}
PANEL = 'st7701_9bit_mipi_tjc_480_800'
MACHINE = ('creality-t113,screen=480x800,panel=dsi,touch-twi=2,'
           'wifi=none,backlight=5:PF0:low')
CASES = ('clean', 'wrong-slot', 'duplicate-label')
PROFILES = {'k2-pro': 'f012-dv4032-provisional-storage-profile.json',
            'k2': 'f021-dg4008-provisional-storage-profile.json'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def observed_layout(profile):
    """Use only the measured partition fields, not physical device numbers or contents."""
    observed = profile['observed_geometry']['partitions']
    keys = ('partition', 'start', 'sectors', 'label')
    parts = [{key: p[key] for key in keys} for p in observed]
    if (profile['model'] != 'k2' or profile['sector_bytes'] != 512 or
            [p['partition'] for p in parts] != list(range(1, 15)) or
            len({p['label'] for p in parts}) != 14 or
            len({p['stock_dev'] for p in observed}) != 14 or
            parts[-1]['label'] != 'UDISK' or
            parts[-1]['start'] + parts[-1]['sectors'] != profile['sectors']-33):
        raise ValueError('invalid observed Base storage inventory')
    previous_end = 34
    for part in parts:
        if part['start'] < previous_end or part['sectors'] <= 0:
            raise ValueError('overlapping or invalid observed storage extent')
        previous_end = part['start'] + part['sectors']
    layout = {'sectors': profile['sectors'], 'partitions': parts}
    if not qualified_slots(layout, profile):
        raise ValueError('observed Base map disagrees with qualified boot/rootfs slots')
    return layout


def layout_for(profile, case):
    if 'observed_geometry' in profile:
        layout = observed_layout(profile)
        parts = layout['partitions']
        if case == 'duplicate-label':
            parts[12]['label'] = 'UDISK'
        elif case == 'wrong-slot':
            # The observed map is contiguous around bootA. Shorten and shift
            # that extent so the deliberately wrong GPT remains non-overlapping.
            parts[3]['start'] += 2048
            parts[3]['sectors'] -= 2048
        return layout
    sectors = profile['sectors']
    parts = [{'partition': i, 'start': i*2048, 'sectors': 2048,
              'label': f'fixture-reserved-{i}'} for i in (1, 2, 3)]
    parts += [{'partition': number, 'start': start, 'sectors': size, 'label': label}
              for label, (number, start, size) in SLOTS.items()]
    # Pro still has deliberately synthetic remainder, not factory UDISK geometry.
    start = SLOTS['rootfsB'][1] + SLOTS['rootfsB'][2]
    parts.append({'partition': 8, 'start': start, 'sectors': sectors-33-start,
                  'label': 'UDISK'})
    if case == 'duplicate-label':
        parts[2]['label'] = 'UDISK'
    elif case == 'wrong-slot':
        parts[3]['start'] -= 2048
    return {'sectors': sectors, 'partitions': parts}


def qualified_slots(actual, profile):
    if actual['sectors'] != profile['sectors']:
        return False
    for label, expected in SLOTS.items():
        matches = [(p['partition'], p['start'], p['sectors'])
                   for p in actual['partitions'] if p['label'] == label]
        if matches != [expected]:
            return False
    return True


def guest_device_evidence(log, profile):
    text = log.read_text(errors='replace')
    disks = re.findall(r'^K2_STORAGE disk-dev=(\d+:\d+) logical=(\d+)$', text, re.M)
    devices = re.findall(r'^K2_STORAGE dev partition=(\d+) value=(\d+:\d+)$', text, re.M)
    if (len(disks) != 1 or int(disks[0][1]) != profile['sector_bytes'] or
            [int(n) for n, _ in devices] != list(range(1, 15)) or
            len({dev for _, dev in devices}) != 14):
        raise RuntimeError('missing or inconsistent real guest device numbering')
    observed = profile['observed_geometry']
    stock = {str(p['partition']): p['stock_dev'] for p in observed['partitions']}
    guest = dict(devices)
    return {'stock_disk_dev': observed['stock_disk_dev'], 'guest_disk_dev': disks[0][0],
            'guest_logical_block_size': int(disks[0][1]),
            'stock_partition_dev': stock, 'guest_partition_dev': guest,
            'device_numbers_match_stock': disks[0][0] == observed['stock_disk_dev'] and guest == stock}


def run(qemu, row, image, stock, trial, version, model, profile, case):
    row.mkdir(parents=True, exist_ok=False)
    layout = layout_for(profile, case)
    nonce = secrets.token_bytes(16)
    disk, evidence, udisk_start, udisk_size = storage.setup(row, layout, stock, trial, case, nonce)
    before = storage.snapshots(disk, evidence, udisk_start, udisk_size)
    observed = 'observed_geometry' in profile
    storage.prepare(row, image, True, model=model, panel=PANEL,
                    partition_count=len(layout['partitions']), report_devices=observed)
    actual = storage.run_guest(qemu, row, disk, 'geometry.log', True,
                                storage.geometry_verdict, machine=MACHINE)
    if actual != layout:
        raise RuntimeError('real kernel did not enumerate the intended fixture geometry')
    accepted = qualified_slots(actual, profile)
    if accepted != (case != 'wrong-slot'):
        raise RuntimeError('unexpected independently qualified factory slot geometry')
    if storage.snapshots(disk, evidence, udisk_start, udisk_size) != before:
        raise RuntimeError('sysfs read changed storage')
    result = {'status': 'provisional', 'fixture_id': profile['fixture_id'], 'model': model,
              'case': case, 'image_sha256': digest(image), 'diagnostic_rootfs_sha256': digest(trial),
              'stock_rootfs_sha256': digest(stock), 'profile_sha256': digest((FIXTURES/PROFILES[model]).read_bytes()),
              'geometry_log_sha256': digest((row/'geometry.log').read_bytes()),
              'real_guest_fixture_geometry': actual, 'qualified_slots': accepted,
              'remaining_geometry': 'synthetic', 'emmc_cid_emulated': False,
              'stock_restore_tested': False}
    if observed:
        exact = actual == observed_layout(profile)
        if exact != (case == 'clean'):
            raise RuntimeError('unexpected Base observed-map match')
        result.update(remaining_geometry='observed-stock-partition-map/synthetic-contents',
                      observed_stock_geometry_match=exact,
                      device_number_evidence=guest_device_evidence(row/'geometry.log', profile))
    if case != 'wrong-slot':
        storage.prepare(row, image, False, model=model, panel=PANEL)
        data = storage.run_guest(qemu, row, disk, 'diagnostic.log', False,
            lambda _: storage.actual_record(disk, nonce, evidence), machine=MACHINE)
        (row/'evidence.log').write_bytes(data)
        text = data.decode(errors='replace')
        expected = 'mounted-read-only' if case == 'clean' else 'read-only-mount-failed'
        if re.findall(r'^udisk=(\S+)$', text, re.M) != [expected] or (
                f'model={model}\n' not in text or f'kernel=6.18.66-k2unlocked-{version}\n' not in text):
            raise RuntimeError('wrong original diagnostic result')
        reasons = re.findall(r'^udisk-probe-reason=(\S+)$', text, re.M)
        if version != '2.0.0' and case == 'duplicate-label' and reasons != ['partition-missing-or-ambiguous']:
            raise RuntimeError('unexpected duplicate UDISK rejection')
        copied = row/'sentinel.ext4'
        with copied.open('wb') as f:
            f.truncate(udisk_size)
        storage.sparse_copy(disk, copied, udisk_start, udisk_start+udisk_size, 0)
        value = subprocess.run(['debugfs', '-R', 'cat /fixture-sentinel.txt', str(copied)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout
        if value != storage.SENTINEL:
            raise RuntimeError('UDISK fixture sentinel changed')
        copied.unlink()
        result.update(udisk=expected, udisk_probe_reason=reasons[0] if reasons else None,
                      evidence_crc_verified=True, diagnostic_log_sha256=digest((row/'diagnostic.log').read_bytes()),
                      evidence_sha256=digest(data))
    else:
        result.update(udisk='not-run-invalid-slot-geometry', evidence_crc_verified=False)
    after = storage.snapshots(disk, evidence, udisk_start, udisk_size)
    if before != after:
        raise RuntimeError('protected slot, GPT or UDISK changed')
    result.update(read_only_ranges_unchanged=True, before=before, after=after)
    (row/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    disk.unlink()
    print(model, case, result['udisk'], 'protected ranges unchanged', flush=True)
    return result


def fetch_base(inputs):
    base = json.loads((FIXTURES/PROFILES['k2']).read_text())
    target = inputs/base['stock_file']
    if not target.exists():
        ota = storage._common.download(base['stock_url'], base['stock_archive_sha256'], 256*1024*1024)
        root = subprocess.run(['cpio', '-i', '--to-stdout', 'rootfs'], input=ota,
                              stdout=subprocess.PIPE, check=True).stdout
        target.write_bytes(storage._common.verify(root, base['stock_sha256']))


def fetch_inputs(inputs):
    if not inputs.exists():
        storage._common.fetch(inputs)
    fetch_base(inputs)


def run_profile(qemu, inputs, logs, profile, candidate=None, cases=CASES):
    model = profile['model']
    stock = storage._common.verify((inputs/profile['stock_file']).read_bytes(), profile['stock_sha256'])
    if candidate is not None:
        image, trial, version = candidate
        image, trial = image.read_bytes(), trial.read_bytes()
    else:
        version = profile['trial']['version']
        image = storage._common.verify((inputs/(version+'.img')).read_bytes(), profile['trial']['image_sha256'])
        trial = storage._common.verify((inputs/(version+'.squashfs')).read_bytes(), profile['trial']['rootfs_sha256'])
    return [run(qemu, logs/(model+'-'+case), image, stock, trial, version, model, profile, case)
            for case in cases]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('qemu', type=Path)
    p.add_argument('inputs', type=Path, help='existing exact AIC artifacts directory')
    p.add_argument('logs', type=Path)
    p.add_argument('--fetch-base', action='store_true', help='fetch exact Base stock if not cached')
    p.add_argument('--model', choices=tuple(PROFILES), action='append')
    p.add_argument('--case', choices=('clean','wrong-slot','duplicate-label'), action='append')
    p.add_argument('--candidate-image', type=Path)
    p.add_argument('--candidate-rootfs', type=Path)
    p.add_argument('--candidate-version')
    args = p.parse_args()
    candidate = (args.candidate_image, args.candidate_rootfs, args.candidate_version)
    if any(candidate) and not all(candidate):
        p.error('all three candidate inputs required')
    if args.fetch_base:
        fetch_base(args.inputs)
    args.logs.mkdir(parents=True, exist_ok=False)
    for model in args.model or PROFILES:
        profile = json.loads((FIXTURES/PROFILES[model]).read_text())
        run_profile(args.qemu.resolve(), args.inputs, args.logs, profile,
                    candidate if all(candidate) else None, args.case or CASES)


if __name__ == '__main__':
    main()
