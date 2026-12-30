#!/usr/bin/env python3
"""Boot real shared ARM kernels against the frozen F012 panel contract.

A PPM pixel check must establish visible output before an input event can count
as a visible-target tap. Even a black panel still gets an independent Goodix
input exercise (synthetic coordinates, not optical qualification).
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time

import check

HERE = Path(__file__).resolve().parent
PANEL = 'st7701_9bit_mipi_tjc_480_800'
MACHINE = ('creality-t113,screen=480x800,panel=dsi,'
           'panel-contract=f012-c10-tjc-goodix-stock1183,'
           'backlight=5:PF0:low,wifi=aic8800dc')
ARTIFACTS = json.loads((HERE.parents[1] / 'qemu/hw/arm/fixtures/confirmed/f012-tjc-artifacts.json').read_text())
KNOWN = {kind: item['image_sha256'] for kind, item in ARTIFACTS.items()}


def until(proc, fn, what, timeout=20):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if proc.poll() is not None:
            raise RuntimeError(f'guest exited while waiting for {what}')
        result = fn()
        if result:
            return result
        time.sleep(.1)
    raise RuntimeError(f'timeout waiting for {what}')


class QMP:
    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(10)
        self.sock.connect(str(path))
        self.stream = self.sock.makefile('rb')
        greeting = json.loads(self.stream.readline())
        if 'QMP' not in greeting:
            raise RuntimeError('missing QMP greeting')
        self.call('qmp_capabilities')

    def call(self, cmd, **args):
        self.sock.sendall(json.dumps({'execute': cmd, 'arguments': args}).encode() + b'\r\n')
        while True:
            response = json.loads(self.stream.readline())
            if 'error' in response:
                raise RuntimeError(f'{cmd}: {response["error"]}')
            if 'return' in response:
                return response['return']

    def status(self):
        return self.call('qom-get', path='/machine', property='panel-contract-status')

    def tap(self, x, y):
        self.call('input-send-event', events=[
            {'type': 'abs', 'data': {'axis': 'x', 'value': int(x*32768/480)}},
            {'type': 'abs', 'data': {'axis': 'y', 'value': int(y*32768/800)}},
            {'type': 'btn', 'data': {'button': 'left', 'down': True}},
        ])
        time.sleep(.12)
        self.call('input-send-event', events=[
            {'type': 'btn', 'data': {'button': 'left', 'down': False}},
        ])

    def close(self):
        self.stream.close()
        self.sock.close()


def pixel(ppm, x, y):
    data = ppm.read_bytes()
    match = re.match(rb'P6\s+(\d+)\s+(\d+)\s+255\s', data)
    if not match or match.groups() != (b'480', b'800'):
        raise RuntimeError('unexpected PPM format/geometry')
    at = match.end() + 3 * (y * 480 + x)
    return tuple(data[at:at+3])


def prepare(root, img, panel=PANEL, *, base=False):
    (root / 'z').write_bytes(check.payload(img))
    folder = root / 'initramfs'
    folder.mkdir()
    for name in ('dev', 'sys'):
        (folder / name).mkdir()
    subprocess.run(['arm-linux-gnueabihf-gcc', '-Os', '-static', '-Wall', '-Wextra', '-Werror',
                    HERE / 'panel-guest.c', '-o', folder / 'init'], check=True)
    with (root / 'init.cpio').open('wb') as out:
        subprocess.run(['cpio', '--quiet', '-o', '-H', 'newc', '--owner=0:0'], cwd=folder,
                       input=b'dev\nsys\ninit\n', stdout=out, check=True)
    subprocess.run(['arm-linux-gnueabihf-as', HERE / 'entry.S', '-o', 'entry.o'], cwd=root, check=True)
    subprocess.run(['arm-linux-gnueabihf-objcopy', '-O', 'binary', 'entry.o', 'stub'], cwd=root, check=True)
    args = root / 'args'
    args.write_bytes(check.handoff(panel, base=base))
    for key, offset in [('start', 0), ('end', (root / 'init.cpio').stat().st_size)]:
        subprocess.run(['fdtput', '-t', 'x', args, '/chosen', 'linux,initrd-' + key,
                        hex(0x49000000 + offset)], check=True)


def run(qemu, image, logs, *, panel=PANEL, machine=MACHINE, qemu_args=(), base=False,
        first_target=None):
    img = image.read_bytes()
    result = {'image_sha256': hashlib.sha256(img).hexdigest(), 'targets': []}
    with tempfile.TemporaryDirectory(prefix='tjc-') as tmp:
        root = Path(tmp)
        prepare(root, img, panel, base=base)
        command = [str(qemu), '-M', machine, '-nodefaults', '-serial', 'stdio',
                   '-display', 'none', '-nic', 'none', '-no-reboot',
                   '-qmp', 'unix:qmp,server=on,wait=off', *qemu_args]
        for name, addr in [('z','0x44000000'),('args','0x40000100'),
                           ('init.cpio','0x49000000'),('stub','0x4b000000,cpu-num=0')]:
            command.extend(['-device', f'loader,file={name},addr={addr},force-raw=on'])
        serial = logs / 'serial.log'
        with serial.open('wb') as out, subprocess.Popen(command, cwd=root,
                stdout=out, stderr=subprocess.STDOUT) as proc:
            qmp = None
            try:
                until(proc, (root / 'qmp').exists, 'QMP socket')
                qmp = QMP(root / 'qmp')
                for i in range(1, 6):
                    match = until(proc, lambda: re.search(
                        rf'PANEL_GUEST target {i} (\d+) (\d+)',
                        serial.read_text(errors='replace')), f'target {i}')
                    x, y = map(int, match.groups())
                    if i == 1 and first_target is not None:
                        first_target(root, qmp, logs, x, y)
                    ppm = logs / f'target-{i}.ppm'
                    time.sleep(.25)
                    qmp.call('screendump', filename=str(ppm))
                    rgb = pixel(ppm, x, y)
                    ready = qmp.status()
                    visible = rgb[1] > 20 and rgb[1] > 2 * max(rgb[0], rgb[2])
                    # Adjacent black pixel confirms this is the target, not a
                    # uniformly illuminated display or stale earlier frame.
                    outside = pixel(ppm, x+25, y)
                    visible = visible and max(outside) < 10
                    qmp.tap(x, y)
                    until(proc, lambda: f'PANEL_GUEST touch {i}' in
                          serial.read_text(errors='replace'), f'Goodix event {i}')
                    result['targets'].append({'xy': [x,y], 'pixel': rgb,
                        'outside': outside, 'visible': visible,
                        'panel_state': ready, 'goodix_event': True})
                until(proc, lambda: 'PANEL_GUEST complete' in
                      serial.read_text(errors='replace'), 'guest completion')
            finally:
                if qmp:
                    qmp.close()
                proc.kill()
                proc.wait()
    result['visible_targets'] = sum(t['visible'] and t['panel_state'] == 'ready'
                                    for t in result['targets'])
    result['goodix_events'] = sum(t['goodix_event'] for t in result['targets'])
    result['panel_states'] = sorted(set(t['panel_state'] for t in result['targets']))
    log = serial.read_text(errors='replace')
    result['boot_model'] = re.findall(r'Machine model: ([^\r\n]+)', log)
    result['panel_driver_enabled'] = set(re.findall(r'k2-panel-enabled=(\S+)', log)) == {panel}
    result['kernel_errors'] = [marker for marker in ('Kernel panic', 'Oops:', 'Internal error:', 'BUG:')
                               if marker in log]
    result['sdio_enumerated'] = bool(re.search(r'mmc\d+: new high speed SDIO card at address ', log))
    result['wifi_registration_tested'] = False
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu', type=Path)
    parser.add_argument('image', type=Path)
    parser.add_argument('logs', type=Path)
    parser.add_argument('--known', choices=KNOWN,
                        help='verify original A/B artifact identity, not behavior')
    parser.add_argument('--expect', choices=('visible','black'), default='visible')
    args = parser.parse_args()
    if args.known and hashlib.sha256(args.image.read_bytes()).hexdigest() != KNOWN[args.known]:
        parser.error('artifact hash differs from frozen provenance')
    args.logs.mkdir(parents=True, exist_ok=False)
    try:
        result = run(args.qemu.resolve(), args.image, args.logs.resolve())
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        (args.logs / 'error.txt').write_text(str(exc)+'\n')
        raise
    (args.logs / 'result.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result, indent=2))
    # A negative litmus is successful only when the actual guest boots and
    # receives independent Goodix events but the device model stays blank.
    expected = 5 if args.expect == 'visible' else 0
    if (result['boot_model'] != ['Creality K2 Pro'] or not result['panel_driver_enabled']
            or result['kernel_errors']):
        return 1
    black_pixels = all(t['pixel'] == (0, 0, 0) and t['outside'] == (0, 0, 0)
                       for t in result['targets'])
    if args.expect == 'black' and (not black_pixels or 'ready' in result['panel_states']):
        return 1
    if args.known == 'black' and args.expect == 'black' and result['panel_states'] != [
            'vendor-d0-before-254ms-settle']:
        return 1
    return int(result['visible_targets'] != expected or result['goodix_events'] != 5)


if __name__ == '__main__':
    raise SystemExit(main())
