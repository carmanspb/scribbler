#!/usr/bin/env python3
"""Actual ARM Plus GC9503 pixel/Goodix contract, with independent DT mutations."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURE = HERE.parents[1] / 'qemu/hw/arm/fixtures/confirmed/f008-c13-gc9503-artifact.json'
PANEL = 'gc9503cv_ue_480_800'
MACHINE = ('creality-t113,screen=480x800,panel=rgb,'
           'panel-contract=f008-c13-gc9503-goodix,'
           'backlight=5:PF0:low,wifi=none')
_spec = importlib.util.spec_from_file_location('panel_contract', HERE / 'panel-contract.py')
_common = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_common)


def assess(result, expect):
    if (result['boot_model'] != ['Creality K2 Plus'] or
            not result['panel_driver_enabled'] or result['kernel_errors'] or
            result['goodix_events'] != 5):
        return False
    if expect == 'ready':
        return result['visible_targets'] == 5 and result['panel_states'] == ['ready']
    return (result['visible_targets'] == 0 and result['panel_states'] == [expect]
            and all(t['pixel'] == (0, 0, 0) and t['outside'] == (0, 0, 0)
                    for t in result['targets']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu', type=Path)
    parser.add_argument('image', type=Path)
    parser.add_argument('logs', type=Path)
    parser.add_argument('--known', action='store_true')
    parser.add_argument('--expect', default='ready',
                        choices=('ready', 'rgb-reset-incomplete', 'rgb-no-spi-command'))
    args = parser.parse_args()
    if args.known and hashlib.sha256(args.image.read_bytes()).hexdigest() != json.loads(
            FIXTURE.read_text())['image_sha256']:
        parser.error('artifact hash differs from frozen provenance')
    args.logs.mkdir(parents=True, exist_ok=False)
    result = _common.run(args.qemu.resolve(), args.image, args.logs.resolve(),
                         panel=PANEL, machine=MACHINE)
    (args.logs / 'result.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result, indent=2))
    return int(not assess(result, args.expect))


if __name__ == '__main__':
    raise SystemExit(main())
