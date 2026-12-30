#!/usr/bin/env python3
"""Save a live ARM panel guest and resume it in a fresh emulator process."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
PANEL = runpy.run_path(str(HERE / 'panel-contract.py'))
RGB = runpy.run_path(str(HERE / 'st7701-rgb-contract.py'))
PLUS = runpy.run_path(str(HERE / 'plus-panel-contract.py'))
NV = runpy.run_path(str(HERE / 'nv3049-contract.py'))


def config(profile):
    if profile == 'gc9503':
        return PLUS['PANEL'], PLUS['MACHINE'], ()
    if profile == 'tjc-dsi':
        return PANEL['PANEL'], PANEL['MACHINE'], ()
    if profile == 'nv3049':
        return NV['PANEL'], NV['MACHINE'], ()
    fixture = RGB['profile'](profile)
    return (fixture['panel_selector'],
            f'creality-t113,screen=480x800,panel=rgb,panel-contract={fixture["fixture_id"]},'
            'backlight=5:PF0:low,wifi=none', ('-icount','shift=1,align=on,sleep=on'))


def target(proc, serial, index):
    m = PANEL['until'](proc, lambda: re.search(
        rf'PANEL_GUEST target {index} (\d+) (\d+)', serial.read_text(errors='replace')),
        f'target {index}')
    return tuple(map(int, m.groups()))


def observe(qmp, logs, name, xy, expected):
    time.sleep(.25)
    ppm = logs / (name + '.ppm')
    qmp.call('screendump', filename=str(ppm))
    x, y = xy
    rgb = PANEL['pixel'](ppm, x, y)
    outside = PANEL['pixel'](ppm, x + 25, y)
    state = qmp.status()
    visible = rgb[1] > 20 and rgb[1] > 2 * max(rgb[0], rgb[2]) and max(outside) < 10
    if state != expected or (not visible if expected == 'ready' else
                             rgb != (0, 0, 0) or outside != (0, 0, 0)):
        raise RuntimeError(f'{name}: state={state}, pixels={rgb}/{outside}, expected={expected}')
    return dict(state=state, pixel=rgb, outside=outside)


def run(qemu, image, logs, profile, expected, *, restore_profile=None, source_qemu=None, reject_legacy=False):
    panel, machine, timing = config(profile)
    logs.mkdir(parents=True)
    result = dict(profile=profile, expected=expected, image_sha256=hashlib.sha256(image.read_bytes()).hexdigest(),
                  qemu_sha256=hashlib.sha256(qemu.read_bytes()).hexdigest(), targets=[])
    with tempfile.TemporaryDirectory(prefix='panel-migrate-') as tmp:
        root = Path(tmp)
        PANEL['prepare'](root, image.read_bytes(), panel)
        common = [str(qemu), '-nodefaults', '-serial', 'stdio', '-display', 'none',
                  '-nic', 'none', '-no-reboot', *timing]
        for name, addr in [('z','0x44000000'),('args','0x40000100'),
                           ('init.cpio','0x49000000'),('stub','0x4b000000,cpu-num=0')]:
            common += ['-device', f'loader,file={name},addr={addr},force-raw=on']
        source = logs / 'source.log'
        source_command = [str(source_qemu or qemu), *common[1:]]
        with source.open('wb') as out, subprocess.Popen(source_command + ['-M', machine, '-qmp',
                'unix:source-qmp,server=on,wait=off'], cwd=root, stdout=out, stderr=subprocess.STDOUT) as proc:
            qmp = None
            try:
                PANEL['until'](proc, (root/'source-qmp').exists, 'source QMP')
                qmp = PANEL['QMP'](root/'source-qmp')
                xy = target(proc, source, 1)
                result['before'] = observe(qmp, logs, 'before', xy, expected)
                # A source QEMU migration is the same VM state mechanism
                # used by snapshots. Stop to avoid guest 15s tap timeout
                # while serialising, then restore in a different process.
                qmp.call('stop')
                qmp.call('migrate', uri='exec:cat > panel.state')
                def completed():
                    m = qmp.call('query-migrate')
                    if m['status'] in ('failed','cancelled'):
                        raise RuntimeError(f'migration failed: {m}')
                    return m['status'] == 'completed'
                PANEL['until'](proc, completed, 'save migration', timeout=60)
                state = root/'panel.state'
                result['state_bytes'] = state.stat().st_size
                if not result['state_bytes']:
                    raise RuntimeError('empty migration stream')
            finally:
                if qmp:
                    qmp.close()
                proc.kill()
                proc.wait()
        if restore_profile:
            _, dest_machine, _ = config(restore_profile)
        else:
            dest_machine = machine
        dest = logs/'restored.log'
        with dest.open('wb') as out, subprocess.Popen(common + ['-M', dest_machine,
                '-qmp', 'unix:dest-qmp,server=on,wait=off', '-incoming', 'exec:cat panel.state'],
                cwd=root, stdout=out, stderr=subprocess.STDOUT) as proc:
            qmp = None
            try:
                if restore_profile or reject_legacy:
                    # Fresh process must explicitly reject mismatched or legacy ABI profile.
                    code = proc.wait(timeout=60)
                    log = dest.read_text(errors='replace')
                    if restore_profile:
                        ids = {'dc': 4, 'tjc': 5, 'lc': 6, 'lc6': 7}
                        diagnostic = f'{ids[restore_profile]} != {ids[profile]}'
                        if code == 0 or 'creality-t113/panel-contract' not in log or diagnostic not in log:
                            raise RuntimeError(f'wrong profile was not specifically rejected: {code}')
                        result['rejected_profile'] = restore_profile
                    else:
                        if code == 0 or 'snapshot lacks opt-in panel contract state' not in log:
                            raise RuntimeError(f'legacy profile was not specifically rejected: {code}')
                        result['rejected_legacy'] = True
                else:
                    PANEL['until'](proc, (root/'dest-qmp').exists, 'destination QMP')
                    qmp = PANEL['QMP'](root/'dest-qmp')
                    PANEL['until'](proc, lambda: qmp.call('query-migrate')['status'] == 'completed',
                                   'restore migration', timeout=60)
                    if qmp.call('query-status')['status'] != 'running':
                        qmp.call('cont')
                    for i in range(1, 6):
                        if i != 1:
                            xy = target(proc, dest, i)
                        receipt = observe(qmp, logs, f'after-{i}', xy, expected)
                        qmp.tap(*xy)
                        PANEL['until'](proc, lambda: f'PANEL_GUEST touch {i}' in
                                       dest.read_text(errors='replace'), f'restored Goodix event {i}')
                        receipt['goodix_event'] = True
                        result['targets'].append(receipt)
                    PANEL['until'](proc, lambda: 'PANEL_GUEST complete' in
                                   dest.read_text(errors='replace'), 'restored guest completion')
                    if 'Machine model:' in dest.read_text(errors='replace'):
                        raise RuntimeError('destination rebooted instead of resuming')
            finally:
                if qmp:
                    qmp.close()
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
    result['passed'] = True
    (logs/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu', type=Path)
    parser.add_argument('image', type=Path)
    parser.add_argument('logs', type=Path)
    parser.add_argument('--profile', required=True, choices=('gc9503','tjc-dsi','nv3049','dc','tjc','lc','lc6'))
    parser.add_argument('--expect', default='ready')
    parser.add_argument('--restore-profile', choices=('dc','tjc','lc','lc6'),
                        help='negative: load under different RGB contract')
    parser.add_argument('--source-qemu', type=Path, help='optional historical emulator for legacy snapshot rejection')
    parser.add_argument('--reject-legacy', action='store_true')
    args = parser.parse_args()
    if args.reject_legacy != bool(args.source_qemu) or (args.restore_profile and args.reject_legacy):
        parser.error('legacy rejection requires an explicit historical source emulator only')
    if args.restore_profile and (args.profile not in ('dc','tjc','lc','lc6') or args.restore_profile == args.profile):
        parser.error('mismatch requires distinct SPI profiles')
    run(args.qemu.resolve(), args.image.resolve(), args.logs.resolve(), args.profile,
        args.expect, restore_profile=args.restore_profile,
        source_qemu=args.source_qemu.resolve() if args.source_qemu else None, reject_legacy=args.reject_legacy)


if __name__ == '__main__':
    main()
