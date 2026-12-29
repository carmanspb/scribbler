#!/usr/bin/env python3
"""Exercise independent provisional NV3049 DSI panel on actual ARM guest."""
import argparse
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PANEL = 'nv3049_mipi_tjc39_480_800'
MACHINE = ('creality-t113,screen=480x800,panel=dsi,'
           'panel-contract=provisional-f012-f021-nv3049-stock1189,'
           'backlight=5:PF0:low,wifi=aic8800dc')


def black_targets(result):
    targets = result['targets']
    return len(targets) == 5 and all(
        tuple(t['pixel']) == (0, 0, 0) and tuple(t['outside']) == (0, 0, 0)
        and not t['visible'] for t in targets)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu', type=Path)
    parser.add_argument('image', type=Path)
    parser.add_argument('logs', type=Path)
    parser.add_argument('--model', choices=('k2-pro', 'k2'), required=True)
    parser.add_argument('--expect', choices=('visible', 'black'), default='visible')
    parser.add_argument('--expect-reason', help='exact expected modeled rejection for black tests')
    parser.add_argument('--wrong-panel', action='store_true')
    args = parser.parse_args()
    if (args.expect == 'black') != bool(args.expect_reason):
        parser.error('black tests require exact --expect-reason')
    panel = 'st7701_9bit_mipi_tjc_480_800' if args.wrong_panel else PANEL
    base = args.model == 'k2'
    args.logs.mkdir(parents=True, exist_ok=False)
    shared = runpy.run_path(str(HERE / 'panel-contract.py'))
    result = shared['run'](args.qemu.resolve(), args.image, args.logs.resolve(),
                           panel=panel, machine=MACHINE, base=base)
    result['provisional'] = True
    result['model'] = args.model
    result['panel'] = panel
    result['expected'] = args.expect
    (args.logs / 'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
    return int(not (result['boot_model'] == ['Creality K2' if base else 'Creality K2 Pro']
                    and result['panel_driver_enabled'] and not result['kernel_errors']
                    and result['goodix_events'] == 5
                    and result['visible_targets'] == (5 if args.expect == 'visible' else 0)
                    and (args.expect != 'black' or black_targets(result))
                    and result['panel_states'] == ([args.expect_reason] if args.expect == 'black' else ['ready'])))


if __name__ == '__main__':
    raise SystemExit(main())
