"""Boot a synthetic K2 peripheral set. F021 selects its own tree with shared DSI wiring."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time

import check

HERE = Path(__file__).resolve().parent
RADIOS = {
    'ap6256-cis': 'c00v02D0dA9BF',
    'ap6212a-cis': 'c00v02D0dA9A6',
    'aic8800dc': 'c07vC8A1dC08D',
    'aic8800d80-cis': 'c07vC8A1d0082',
}
PLUS = ('CR0CN240319C13', 'CR0CN240110C10', 'CR0CN240319C14')
PRO = 'F012_CR0CN200400C10'
BASE = ('F021_CR0CN200400C10', 'F021_CR0CN200400C10_1')


def initramfs(root):
    folder = root / 'initramfs'
    folder.mkdir()
    for name in ('dev', 'sys'):
        (folder / name).mkdir()
    subprocess.run(['arm-linux-gnueabihf-gcc', '-Os', '-static', '-Wall', '-Wextra', '-Werror',
                    HERE / 'devices.c', '-o', folder / 'init'], check=True)
    with (root / 'init.cpio').open('wb') as out:
        subprocess.run(['cpio', '--quiet', '-o', '-H', 'newc', '--owner=0:0'], cwd=folder,
                       input=b'dev\nsys\ninit\n', stdout=out, check=True)
    subprocess.run(['arm-linux-gnueabihf-as', HERE / 'entry.S', '-o', 'entry.o'], cwd=root, check=True)
    subprocess.run(['arm-linux-gnueabihf-objcopy', '-O', 'binary', 'entry.o', 'stub'], cwd=root, check=True)


def machine_options(board):
    if board in PLUS:
        return 'screen=480x800,panel=rgb,rs485-uart=5,backlight=5:PF0:low'
    variants = json.loads((HERE.parents[1] / 'host/core/src/boards.json').read_text())['t113']['variants']
    return variants['k2' if board in BASE else 'k2-pro']['machine_options']


def run(qemu, root, work, board, panel, radio, *, base_kernel=False, cameras=False):
    addr = 0x49000000
    args = work / 'args'
    args.write_bytes(check.handoff(panel, base=base_kernel))
    for key, offset in [('start', 0), ('end', (root / 'init.cpio').stat().st_size)]:
        subprocess.run(['fdtput', '-t', 'x', args, '/chosen', 'linux,initrd-' + key,
                        hex(addr + offset)], check=True)
    machine = f'creality-t113,{machine_options(board)},wifi={radio},rs485-boards=boards'
    with (work / 'disk').open('wb') as disk:
        disk.truncate(256 << 20)
        disk.seek(1 << 20)
        disk.write(b'K2EMMCTEST')
    cmd = [qemu, '-M', machine, '-nodefaults', '-serial', 'stdio', '-serial', 'null',
           '-serial', 'file:main', '-serial', 'file:nozzle', '-nic', 'none',
           '-display', 'none', '-no-reboot', '-drive', 'if=sd,file=disk,format=raw',
           '-chardev', 'null,id=probe', '-device', 'scribbler-usb2-hub,bus=usb-bus.2,port=1',
           '-device', 'scribbler-usb-serial,bus=usb-bus.2,port=1.1,chip=cdc-acm,chardev=probe']
    if cameras:
        resolution = '1920x1080' if board in PLUS else '1280x720'
        cmd.extend(['-chardev', 'null,id=c0', '-device',
                    f'scribbler-uvc,bus=usb-bus.0,port=1,id=primary,chardev=c0,h264=on,res={resolution},transfer=bulk',
                    '-chardev', 'null,id=c2', '-device',
                    'scribbler-uvc,bus=usb-bus.2,port=1.2,id=secondary,chardev=c2,res=1600x1200'])
    for path, offset in [(root / 'z', '0x44000000'), (args, '0x40000100'),
                         (root / 'init.cpio', hex(addr)), (root / 'stub', '0x4b000000,cpu-num=0')]:
        cmd.extend(['-device', f'loader,file={path},addr={offset},force-raw=on'])
    log = work / 'serial'
    with log.open('wb') as out, subprocess.Popen(cmd, cwd=work, stdout=out, stderr=subprocess.STDOUT) as proc:
        try:
            deadline = time.monotonic() + 35
            while proc.poll() is None and time.monotonic() < deadline:
                if b'K2DEV complete' in log.read_bytes():
                    break
                time.sleep(.2)
        finally:
            if proc.poll() is None:
                proc.kill()
            else:
                raise RuntimeError(f'emulator exited {proc.returncode}: {log.read_text(errors="replace")[-300:]}')
    return log.read_text(errors='replace')


def devices(board, motor, rfid, cfs):
    parts = {'fd': (2, f'mot2_{motor}_C30-mot2_002_081'), 'fe': (1, cfs)}
    if board not in BASE:
        parts['fb'] = (4, f'rfd0_010_G21-rfd0_000_{rfid}')
    if board in PLUS:
        parts['fc'] = (3, 'bet0_023_C03-bet0_000_001')
    return parts


def fixture(parts):
    return ''.join(f'boot {group} {kind:02x} {group:0>24} {version}\n'
                   for group, (kind, version) in parts.items())


def variants():
    # Cover every board/panel/radio combination. Rotate independent RS-485 fixtures.
    for board in (*PLUS, PRO, *BASE):
        plus = board in PLUS
        radios = list(RADIOS)[:2] if plus else list(RADIOS)[2:]
        versions = (['G30:142', 'G30:150', 'G32:142', 'G32:152', 'G32:153',
                     'G31:221', 'G31:222', 'G31:236', 'G31:239', 'G51:237', 'G51:239']
                    if plus else ['G30:150', 'G32:153'] if board in BASE
                    else ['G30:150', 'G32:153', 'G31:236', 'G31:238', 'G51:237', 'G51:238'])
        panels = check.PLUS if plus else check.PRO
        for i in range(max(len(versions), len(panels) * len(radios))):
            chip, version = versions[i % len(versions)].split(':')
            cfs = (f'cfs0_050_{chip}-cfs0_000_{version}' if chip in ('G30', 'G32')
                   else f'cfs6_100_{chip}-cfs6_{version}_000')
            parts = devices(board, ('021', '022', '023')[i % 3],
                            '009' if plus and i % 2 else '010', cfs)
            yield board, panels[(i // 2) % len(panels)], radios[i % 2], parts
    yield PLUS[0], check.PLUS[0], 'none', {}


def assess(log, panel, radio, parts, main, nozzle, *, base_kernel=False, cameras=False):
    issues = [e for e in check.errors(log, panel, base=base_kernel) if not e.startswith('Waiting for root')]
    compatible = 'creality,k2' if base_kernel else 'creality,k2pro' if panel in check.PRO else 'creality,k2plus'
    if re.findall(r'^K2SYS /sys/firmware/devicetree/base/compatible ([^\r\n]+)', log, re.M) != [compatible]:
        issues.append('device tree compatible: ' + compatible)
    for marker in ('K2DEV complete', 'K2DEV eMMC read', 'K2SYS /sys/block/mmcblk0/size 524288',
                   'dwmac-sun8i 4500000.ethernet:', 'K2SYS /sys/class/net/eth0/ifindex ',
                   'K2SYS /sys/class/tty/ttyACM0/dev ', '2501400.serial: ttyS5 at MMIO 0x2501400'):
        if marker not in log:
            issues.append(marker)
    if main != b'K2UART2' or nozzle != b'K2UART3':
        issues.append('UART routing')
    bus = re.search(r'ehci-platform 4200000.usb: new USB bus registered, assigned bus number (\d+)', log)
    if not bus or f'cdc_acm {bus[1]}-1.1:1.0: ttyACM0:' not in log:
        issues.append('CDC ACM hub port')
    aliases = re.findall(r'^K2SYS /sys/bus/sdio/devices/[^/]+:1/modalias sdio:(\S+)', log, re.M)
    if aliases != ([] if radio == 'none' else [RADIOS[radio]]):
        issues.append(f'SDIO {aliases}')
    replies = re.findall(r'^K2BUS (\S+) (\S+)', log, re.M)
    if sorted(replies) != sorted((key, value[1]) for key, value in parts.items()):
        issues.append(f'RS485 {replies}')
    if cameras:
        issues.extend(check.device_errors(log, panel in check.PRO))
    return issues


def base_profile(board):
    """Generate a Scribbler machine for each stock F021 Z wiring hypothesis."""
    path = HERE.parents[1] / 'host/core/parts'
    machine = json.loads((path / 'printers/creality/k2.json').read_text())['machine']
    main = json.loads((path / 'boards/creality/k2-mainboard.json').read_text())
    switch = machine['parts']['z_limit']
    if (switch['on'] != 'main.Z_LIMIT0' or switch['cfg'] != 'z_align' or
            main['connectors']['Z_LIMIT0']['signals']['signal'] != 'mcu.PA15'):
        raise ValueError('unexpected F021 Z limit wiring')
    if board == BASE[1]:
        del machine['parts']['z_limit']
    elif board != BASE[0]:
        raise ValueError(board)
    machine['title'] = board
    return machine


def test_case(root, qemu, logs, case):
    index, (board, panel, radio, parts) = case
    name = f'{index:02}-{board}-{radio}'
    base = board in BASE
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        work = Path(tmp)
        (work / 'boards').write_text(fixture(parts))
        try:
            log = run(qemu, root, work, board, panel, radio, base_kernel=base)
        except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
            log = f'Probe failed: {exc}'
        (logs / (name + '.log')).write_text(log)
        errors = assess(log, panel, radio, parts, *(
            (work / port).read_bytes() if (work / port).exists() else b''
            for port in ('main', 'nozzle')), base_kernel=base)
    print(name, panel, errors or 'PASS', flush=True)
    return dict(board=board, panel=panel, radio=radio, versions=[v for _, v in parts.values()],
                status='FAIL' if errors else 'PASS', errors=errors, log=name + '.log')


def report(rows, digest):
    lines = ['## ARM peripheral checks', f'Kernel image SHA-256 `{digest}`', '',
             'Synthetic peripheral combinations. F021 selects the actual Base kernel tree, '
             'which shares DSI wiring with Pro. Board labels describe fixture groups, not PCB detection. '
             'Z wiring profiles are checked separately, without running motion or heaters.', '',
             'Each pass requires framebuffer and Goodix registration, UART2/3 transmission, '
             'UART5 discovery and version replies for the listed fixtures, SDIO function 1 identity, '
             'Ethernet registration, a synthetic eMMC read and CDC ACM on hub port 1.1. '
             'The empty fixture checks for false detections.', '',
             '| Profile | Panel | SDIO | RS-485 test identities | Result |', '|---|---|---|---|---|']
    for r in rows:
        versions = ', '.join(r['versions']) or 'none'
        lines.append(f"| {r['board']} | {r['panel']} | {r['radio']} | {versions} | {r['status']} |")
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu', type=Path)
    parser.add_argument('image', type=Path)
    parser.add_argument('logs', type=Path)
    parser.add_argument('--jobs', type=int, default=2)
    args = parser.parse_args()
    args.logs.mkdir(parents=True)
    image = args.image.read_bytes()
    digest = hashlib.sha256(image).hexdigest()
    for board in BASE:
        (args.logs / (board + '.json')).write_text(json.dumps(base_profile(board), indent=2))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        initramfs(root)
        (root / 'z').write_bytes(check.payload(image))
        with ThreadPoolExecutor(args.jobs) as pool:
            rows = list(pool.map(lambda c: test_case(root, args.qemu.resolve(), args.logs, c),
                                 enumerate(variants())))
    (args.logs / 'hardware.json').write_text(json.dumps(dict(sha256=digest, cases=rows), indent=2))
    (args.logs / 'hardware.md').write_text(report(rows, digest))
    return int(any(row['errors'] for row in rows))


if __name__ == '__main__':
    raise SystemExit(main())
