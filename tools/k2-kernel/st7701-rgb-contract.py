#!/usr/bin/env python3
"""Actual ARM boot, pixels and independent Goodix taps for provisional RGB panels."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import socket
import time

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parents[1] / 'qemu/hw/arm/fixtures/provisional'
VARIANTS = ('tjc', 'lc', 'lc6', 'dc')
_spec = importlib.util.spec_from_file_location('panel_contract', HERE / 'panel-contract.py')
_common = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_common)


def profile(variant):
    return json.loads((FIXTURES / f'f008-st7701-spi-{variant}-profile.json').read_text())


# Qtest directly perturbs only the disposable emulator's MMIO, not Linux
# or a physical printer. Begin from a visible real guest target, turn the
# backlight off, hold the selected CCU gate low with TCON enables unchanged,
# wait, relight before releasing the gate, then restore the register values.
CLOCK_GATES = {
    'module': (0x02001b60, 1 << 31),
    'bus': (0x02001b7c, 1),
    'reset': (0x02001b7c, 1 << 16),
}


def clock_gate_negative(gate):
    def disturb(root, qmp, logs, x, y):
        before = logs / 'clock-before.ppm'
        time.sleep(.25)
        qmp.call('screendump', filename=str(before))
        rgb = _common.pixel(before, x, y)
        outside = _common.pixel(before, x+25, y)
        if (qmp.status() != 'ready' or max(outside) >= 10 or
                not (rgb[1] > 20 and rgb[1] > 2*max(rgb[0], rgb[2]))):
            raise RuntimeError('clock negative requires previously visible target')
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(10)
            sock.connect(str(root/'qtest'))
            with sock.makefile('rb') as stream:
                def cmd(command):
                    sock.sendall((command+'\n').encode())
                    reply = stream.readline().decode().split()
                    if not reply or reply[0] != 'OK':
                        raise RuntimeError(f'qtest {command}: {reply}')
                    return int(reply[1], 16) if len(reply) > 1 else None
                ccu, mask = CLOCK_GATES[gate]
                pio = 0x02000100  # PF0 backlight enable data register
                original_ccu = cmd(f'readl {ccu:#x}')
                original_pio = cmd(f'readl {pio:#x}')
                if not original_ccu & mask or not original_pio & 1:
                    raise RuntimeError('clock negative requires enabled gate and backlight')
                try:
                    cmd(f'writel {pio:#x} {original_pio & ~1:#x}')
                    cmd(f'writel {ccu:#x} {original_ccu & ~mask:#x}')
                    time.sleep(.25)
                    cmd(f'writel {pio:#x} {original_pio:#x}')
                    gated = qmp.status()
                    cmd(f'writel {ccu:#x} {original_ccu:#x}')
                    restored = qmp.status()
                    (logs/'clock-negative.json').write_text(json.dumps({
                        'gate':gate, 'ccu_register':hex(ccu), 'original':hex(original_ccu),
                        'gated_state':gated,'restored_state':restored},indent=2)+'\n')
                finally:
                    cmd(f'writel {ccu:#x} {original_ccu:#x}')
                    cmd(f'writel {pio:#x} {original_pio:#x}')
    return disturb


def software_reset_negative(root, qmp, logs, x, y):
    before = logs / 'software-reset-before.ppm'
    time.sleep(.25)
    qmp.call('screendump', filename=str(before))
    rgb = _common.pixel(before, x, y)
    if qmp.status() != 'ready' or not (rgb[1] > 20 and rgb[1] > 2*max(rgb[0], rgb[2])):
        raise RuntimeError('software reset requires previously visible target')
    # Actual nine-bit GPIO transaction on the shared PB12/PB11/PB10 bus.
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(10)
        sock.connect(str(root/'qtest'))
        with sock.makefile('rb') as stream:
            def cmd(command):
                sock.sendall((command+'\n').encode())
                reply = stream.readline().decode().split()
                if not reply or reply[0] != 'OK':
                    raise RuntimeError(f'qtest {command}: {reply}')
                return int(reply[1], 16) if len(reply) > 1 else None
            pio = 0x02000040
            original = cmd(f'readl {pio:#x}')
            cs, clock, data = 1 << 12, 1 << 11, 1 << 10
            def pins(value):
                cmd(f'writel {pio:#x} {(original & ~(cs | clock | data)) | value:#x}')
            try:
                pins(cs | clock)
                pins(clock)
                for bit in range(8, -1, -1):
                    level = data if 1 & (1 << bit) else 0
                    pins(level)
                    pins(level | clock)
                pins(cs | clock)
                state = qmp.status()
                (logs/'software-reset-negative.json').write_text(json.dumps({
                    'command':'0x01', 'state':state}, indent=2)+'\n')
            finally:
                cmd(f'writel {pio:#x} {original:#x}')


def run(qemu, image, logs, variant, *, guest_variant=None, expect='ready', clock_gate=None, software_reset=False):
    fixture = profile(variant)
    guest = profile(guest_variant or variant)
    machine = ('creality-t113,screen=480x800,panel=rgb,'
               f'panel-contract={fixture["fixture_id"]},'
               'backlight=5:PF0:low,wifi=none')
    logs.mkdir(parents=True, exist_ok=False)
    qemu_args = ('-icount', 'shift=1,align=on,sleep=on')
    if clock_gate or software_reset:
        qemu_args += ('-qtest', 'unix:qtest,server=on,wait=off', '-qtest-log', '/dev/null')
    result = _common.run(qemu.resolve(), image.resolve(), logs.resolve(),
                         panel=guest['panel_selector'], machine=machine,
                         qemu_args=qemu_args,
                         first_target=(clock_gate_negative(clock_gate) if clock_gate else
                                       software_reset_negative if software_reset else None))
    result.update(fixture_id=fixture['fixture_id'], status='provisional',
                  guest_selector=guest['panel_selector'], expected_state=expect,
                  profile_sha256=hashlib.sha256((FIXTURES /
                      f'f008-st7701-spi-{variant}-profile.json').read_bytes()).hexdigest(),
                  serial_sha256=hashlib.sha256((logs / 'serial.log').read_bytes()).hexdigest())
    valid = (result['boot_model'] == ['Creality K2 Plus'] and
             result['panel_driver_enabled'] and not result['kernel_errors'] and
             result['goodix_events'] == 5 and result['panel_states'] == [expect])
    black = all(t['pixel'] == (0, 0, 0) and t['outside'] == (0, 0, 0)
                for t in result['targets'])
    result['passed'] = valid and (result['visible_targets'] == 5 if expect == 'ready'
                                 else result['visible_targets'] == 0 and black)
    (logs / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    return result['passed']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu', type=Path)
    parser.add_argument('image', type=Path)
    parser.add_argument('logs', type=Path)
    parser.add_argument('--variant', required=True, choices=VARIANTS)
    parser.add_argument('--guest-variant', choices=VARIANTS)
    negatives = parser.add_mutually_exclusive_group()
    negatives.add_argument('--clock-gate-negative', choices=CLOCK_GATES)
    negatives.add_argument('--software-reset-negative', action='store_true')
    parser.add_argument('--expect', default='ready', choices=(
        'ready', 'rgb-reset-incomplete', 'rgb-no-spi-command',
        'st7701-wrong-command-or-parameter', 'st7701-command-before-settle',
        'rgb-scanout-before-init-settle', 'rgb-backlight-before-scanout-settle',
        'rgb-clock-or-reset-disabled', 'st7701-software-reset-after-init'))
    args = parser.parse_args()
    if args.clock_gate_negative and args.expect != 'rgb-backlight-before-scanout-settle':
        parser.error('clock gate negative requires the backlight-before-scanout expectation')
    if args.software_reset_negative and args.expect != 'st7701-software-reset-after-init':
        parser.error('software reset negative requires the reset-after-init expectation')
    return int(not run(args.qemu, args.image, args.logs, args.variant,
                       guest_variant=args.guest_variant, expect=args.expect,
                       clock_gate=args.clock_gate_negative, software_reset=args.software_reset_negative))


if __name__ == '__main__':
    raise SystemExit(main())
