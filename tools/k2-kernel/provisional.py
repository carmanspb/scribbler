#!/usr/bin/env python3
"""Run explicit provisional ARM kernel cases; no physical qualification."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import runpy
import subprocess
import tempfile

import check
import hardware

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parents[1] / 'qemu/hw/arm/fixtures/provisional'
STORAGE_RUNNER = 'tools/k2-kernel/provisional-storage-contract.py'


def is_storage(doc):
    return doc.get('contract', {}).get('guest_test') == STORAGE_RUNNER


def storage_runner():
    return runpy.run_path(str(HERE/'provisional-storage-contract.py'))


def profiles():
    seen = set()
    for path in sorted(FIXTURES.glob('*-profile.json')):
        doc = json.loads(path.read_text())
        identity = doc['fixture_id']
        if (doc['schema'] != 1 or doc['status'] != 'provisional'
                or path.stem != identity + '-profile'
                or not re.fullmatch('[a-z0-9-]+', identity) or identity in seen):
            raise ValueError(f'invalid provisional profile {path.name}')
        seen.add(identity)
        if not doc['capabilities'] or not doc['not_qualified_by_this_fixture']:
            raise ValueError(f'missing capability scope {identity}')
        guest = doc.get('guest')
        if is_storage(doc):
            if guest or doc.get('model') not in ('k2-pro', 'k2'):
                raise ValueError(f'invalid storage contract {identity}')
        elif guest and guest.get('contract') == 'st7701-rgb':
            variant = guest['variant']
            if (variant not in ('dc', 'tjc', 'lc', 'lc6')
                    or identity != f'f008-st7701-spi-{variant}'
                    or doc['printer']['factory_model'] != 'F008'
                    or guest['panel'] != doc['panel_selector']
                    or guest['panel'] != check.PLUS[('dc', 'tjc', 'lc', 'lc6').index(variant) + 1]
                    or guest['base_kernel'] is not False):
                raise ValueError(f'invalid strict RGB guest {identity}')
        elif guest:
            if 'contract' in guest:
                raise ValueError(f'unknown guest contract {identity}')
            board, panel, radio = (guest[key] for key in ('board', 'panel', 'radio'))
            if board not in (*hardware.PLUS, hardware.PRO, *hardware.BASE):
                raise ValueError(f'unknown board {identity}')
            if panel not in (check.PLUS if board in hardware.PLUS else check.PRO):
                raise ValueError(f'wrong panel path {identity}')
            if radio not in hardware.RADIOS:
                raise ValueError(f'unknown radio {identity}')
            if guest['base_kernel'] != (board in hardware.BASE):
                raise ValueError(f'wrong kernel tree for {identity}')
        yield doc


def storage_case(qemu, logs, doc, inputs, candidate):
    identity = doc['fixture_id']
    out = logs/identity
    out.mkdir()
    try:
        rows = storage_runner()['run_profile'](qemu, inputs, out, doc, candidate)
        expected = {'clean': 'mounted-read-only', 'wrong-slot': 'not-run-invalid-slot-geometry',
                    'duplicate-label': 'read-only-mount-failed'}
        if (len(rows) != len(expected) or {r['case']: r['udisk'] for r in rows} != expected
                or not all(r['read_only_ranges_unchanged'] for r in rows)):
            raise RuntimeError('incomplete or invalid actual storage case results')
        result = dict(fixture_id=identity, status='PASS (emulated)',
                      selected_model=[doc['model']], storage_subcases=rows,
                      storage_image_sha256=rows[0]['image_sha256'],
                      physical_scope='qualified slots; remainder synthetic',
                      log=identity)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        result = dict(fixture_id=identity, status='FAIL', error=str(exc), log=identity)
    print(identity, result['status'], flush=True)
    return result


def test_case(root, qemu, logs, doc, *, image=None, storage_inputs=None, storage_candidate=None):
    if is_storage(doc):
        return storage_case(qemu, logs, doc, storage_inputs, storage_candidate)
    identity = doc['fixture_id']
    guest = doc.get('guest')
    if not guest:
        return dict(fixture_id=identity, status='NOT TESTED',
                    reason=doc['contract']['required_candidate_gate'])
    if guest.get('contract') == 'st7701-rgb':
        spec = importlib.util.spec_from_file_location('st7701_rgb_contract', HERE / 'st7701-rgb-contract.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        out = logs / identity
        try:
            passed = module.run(qemu, image, out, guest['variant'])
            result = json.loads((out / 'result.json').read_text())
            row = dict(fixture_id=identity, status='PASS (emulated)' if passed else 'FAIL',
                       selected_model=result['boot_model'], panel=guest['panel'],
                       visible_targets=result['visible_targets'], goodix_events=result['goodix_events'],
                       panel_states=result['panel_states'], kernel_errors=result['kernel_errors'],
                       errors=[] if passed else ['strict optical contract failed; see receipt'],
                       log=f'{identity}/serial.log', receipt=f'{identity}/result.json')
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            row = dict(fixture_id=identity, status='FAIL', errors=[str(exc)])
        print(identity, row['status'], row['errors'], flush=True)
        return row
    board, panel, radio = (guest[key] for key in ('board', 'panel', 'radio'))
    parts = hardware.devices(board, guest['motor'], guest['rfid'], guest['cfs'])
    options = dict(base_kernel=guest['base_kernel'], cameras=guest['cameras'])
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        work = Path(tmp)
        (work / 'boards').write_text(hardware.fixture(parts))
        try:
            log = hardware.run(qemu, root, work, board, panel, radio, **options)
        except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
            log = f'Probe failed: {exc}'
        errors = hardware.assess(log, panel, radio, parts, *(
            (work / port).read_bytes() if (work / port).exists() else b''
            for port in ('main', 'nozzle')), **options)
        (logs / (identity + '.log')).write_text(log)
    result = dict(fixture_id=identity, status='FAIL' if errors else 'PASS (emulated)',
                  selected_model=re.findall(r'Machine model: ([^\r\n]+)', log),
                  panel=panel, radio=radio, cameras=guest['cameras'], errors=errors,
                  log=identity + '.log')
    print(identity, result['status'], errors, flush=True)
    return result


def shared_base_optical(qemu, image, logs):
    # Reuse the F012 electrical state machine strictly as an assumed shared
    # wiring model. This does not test F021-specific power or optics.
    spec = importlib.util.spec_from_file_location('panel_contract', HERE / 'panel-contract.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    out = logs / 'base-shared-tjc-modeled-optical'
    out.mkdir()
    try:
        result = module.run(qemu, image, out, base=True)
        passed = (result['boot_model'] == ['Creality K2'] and result['panel_driver_enabled']
                  and not result['kernel_errors'] and result['visible_targets'] == 5
                  and result['goodix_events'] == 5)
        result['status'] = 'PASS (modeled shared wiring)' if passed else 'FAIL'
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        result = dict(status='FAIL', error=str(exc))
    (out / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print('Base shared TJC', result['status'], flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu', type=Path)
    parser.add_argument('image', type=Path)
    parser.add_argument('logs', type=Path)
    parser.add_argument('--jobs', type=int, default=2)
    parser.add_argument('--fixture', action='append')
    parser.add_argument('--base-shared-optical', action='store_true')
    parser.add_argument('--storage-inputs', type=Path,
                        help='pinned Pro/Base stock and historical diagnostic artifacts')
    parser.add_argument('--fetch-storage-inputs', action='store_true',
                        help='fetch pinned inputs into a new directory, or add missing Base stock')
    parser.add_argument('--storage-candidate-rootfs', type=Path,
                        help='instead of pinned historical storage images, use image and this diagnostic rootfs')
    parser.add_argument('--storage-candidate-version',
                        help='exact candidate kernel version, required with --storage-candidate-rootfs')
    args = parser.parse_args()
    docs = list(profiles())
    if args.fixture:
        if set(args.fixture) - {p['fixture_id'] for p in docs}:
            parser.error('unknown fixture')
        docs = [p for p in docs if p['fixture_id'] in args.fixture]
    storage_selected = any(is_storage(doc) for doc in docs)
    if storage_selected and args.storage_inputs is None:
        parser.error('storage fixtures require --storage-inputs (and --fetch-storage-inputs for fresh inputs)')
    if bool(args.storage_candidate_rootfs) != bool(args.storage_candidate_version):
        parser.error('both storage candidate options are required together')
    if args.fetch_storage_inputs and args.storage_inputs is None:
        parser.error('--fetch-storage-inputs requires --storage-inputs')
    if storage_selected and args.fetch_storage_inputs:
        storage_runner()['fetch_inputs'](args.storage_inputs)
    candidate = (args.image, args.storage_candidate_rootfs, args.storage_candidate_version)
    if not all(candidate):
        candidate = None
    args.logs.mkdir(parents=True)
    for board in hardware.BASE:
        if any((p.get('guest') or {}).get('board') == board for p in docs):
            (args.logs / (board + '-machine-description.json')).write_text(
                json.dumps(hardware.base_profile(board), indent=2) + '\n')
    digest = hashlib.sha256(args.image.read_bytes()).hexdigest()
    qemu_digest = hashlib.sha256(args.qemu.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        if any(doc.get('guest') for doc in docs):
            hardware.initramfs(root)
            (root / 'z').write_bytes(check.payload(args.image.read_bytes()))
        with ThreadPoolExecutor(args.jobs) as pool:
            rows = list(pool.map(lambda doc: test_case(root, args.qemu.resolve(),
                                                        args.logs.resolve(), doc, image=args.image.resolve(),
                                                        storage_inputs=args.storage_inputs,
                                                        storage_candidate=candidate), docs))
    optical = shared_base_optical(args.qemu.resolve(), args.image.resolve(), args.logs.resolve()) if args.base_shared_optical else None
    result = dict(image_sha256=digest, qemu_sha256=qemu_digest, cases=rows,
                  base_shared_optical=optical)
    (args.logs / 'provisional.json').write_text(json.dumps(result, indent=2) + '\n')
    lines = ['# Provisional ARM guest results', '', f'Shared guest image SHA-256: `{digest}`', '',
             'No result establishes physical compatibility. Board labels distinguish evidence, not emulated PCB detection.', '',
             '| Fixture | Selected kernel model | Result |', '|---|---|---|']
    for row in rows:
        lines.append(f"| {row['fixture_id']} | {', '.join(row.get('selected_model', [])) or '—'} | {row['status']} |")
    for row in rows:
        if 'storage_subcases' in row:
            lines.append(f"\nStorage {row['fixture_id']} diagnostic image: `{row['storage_image_sha256']}`.")
            lines.extend(f"- {case['case']}: {case['udisk']}; protected ranges unchanged."
                         for case in row['storage_subcases'])
    if optical:
        lines.append(f"\nShared F012 TJC model on actual Base K2 DT: {optical['status']}. Structures share the DT; no Z switch, heater, or physical panel is tested.")
    (args.logs / 'provisional.md').write_text('\n'.join(lines) + '\n')
    return int(any(r['status'] == 'FAIL' for r in rows) or bool(optical and optical['status'] == 'FAIL'))


if __name__ == '__main__':
    raise SystemExit(main())
