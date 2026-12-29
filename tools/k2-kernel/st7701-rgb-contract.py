#!/usr/bin/env python3
"""Actual ARM boot, pixels and independent Goodix taps for provisional RGB panels."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parents[1] / 'qemu/hw/arm/fixtures/provisional'
VARIANTS = ('tjc', 'lc', 'lc6', 'dc')
_spec = importlib.util.spec_from_file_location('panel_contract', HERE / 'panel-contract.py')
_common = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_common)


def profile(variant):
    return json.loads((FIXTURES / f'f008-st7701-rgb-{variant}.json').read_text())


def run(qemu, image, logs, variant, *, guest_variant=None, expect='ready'):
    fixture = profile(variant)
    guest = profile(guest_variant or variant)
    machine = ('creality-t113,screen=480x800,panel=rgb,'
               f'panel-contract={fixture["fixture_id"]},'
               'backlight=5:PF0:low,wifi=none')
    logs.mkdir(parents=True, exist_ok=False)
    result = _common.run(qemu.resolve(), image.resolve(), logs.resolve(),
                         panel=guest['panel_selector'], machine=machine,
                         qemu_args=('-icount', 'shift=1,align=on,sleep=on'))
    result.update(fixture_id=fixture['fixture_id'], status='provisional',
                  guest_selector=guest['panel_selector'], expected_state=expect,
                  profile_sha256=hashlib.sha256((FIXTURES /
                      f'f008-st7701-rgb-{variant}.json').read_bytes()).hexdigest(),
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
    parser.add_argument('--expect', default='ready', choices=(
        'ready', 'rgb-reset-incomplete', 'rgb-no-spi-command',
        'st7701-wrong-command-or-parameter', 'st7701-command-before-settle',
        'rgb-scanout-before-init-settle', 'rgb-backlight-before-scanout-settle',
        'rgb-clock-or-reset-disabled'))
    args = parser.parse_args()
    return int(not run(args.qemu, args.image, args.logs, args.variant,
                       guest_variant=args.guest_variant, expect=args.expect))


if __name__ == '__main__':
    raise SystemExit(main())
