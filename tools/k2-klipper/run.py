"""Run a K2 Plus virtual SD print with a local Klipper checkout and Scribbler."""
import argparse
import json
import math
import os
import pty
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import tty
from contextlib import ExitStack
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
IMAGES = ('mcu0_140_G32-mcu0_022_000.bin', 'noz0_130_G30-noz0_021_000.bin')
BOX = """box 43465341000000000000000a cfs0_050_G32-cfs0_000_153 CFS0000000000000001
slot 1 A AB1240276A21010010FFFFFF0330000001000000
slot 1 B unknown
slot 1 C none
slot 1 D none
climate 1 25 40
tube 1100
selfstart 1
"""


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def start(stack, name, command, **kwargs):
    log = stack.enter_context(open(name + '.log', 'wb'))
    proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, **kwargs)
    stack.callback(stop, proc)
    return proc


def configure(source, ports):
    shutil.copytree(source / 'printer/klipper', 'config')
    shutil.copy('config/models/k2-plus.cfg', 'config/printer.cfg')
    for directory in ('gcodes', 'state'):
        Path(directory).mkdir()
    for path in (Path('config/printer.cfg'), Path('config/cfs.cfg')):
        text = path.read_text().replace('/mnt/UDISK/.k2-unlocked/printer_data', str(Path.cwd()))
        for number, port in zip((2, 3, 5), ports):
            text = text.replace('/dev/ttyS%d' % number, port)
        require('/dev/ttyS' not in text, 'Unmapped serial device')
        path.write_text(text)
    mapped = re.findall(r'^serial:\s*(\S+)', Path('config/printer.cfg').read_text(), re.M)
    require(mapped == ports, 'Expected exactly three virtual serial devices')


def launch(args, stack):
    arm = REPO / 'qemu/hw/arm'
    subprocess.run(['cc', '-O2', '-DT113_RS485_TEST', '-I', arm, HERE / 'bus.c',
                    arm / 'creality_cfs.c', arm / 'creality_nano.c', '-lm', '-o', 'bus'], check=True)
    with open('printer.json', 'wb') as out:
        subprocess.run([sys.executable, args.profile], stdout=out, check=True)
    procs = {}
    ports = []
    for i, filename in enumerate(IMAGES):
        machine = f'printer-boards,desc=printer.json,world=world,chip={i},sim={args.firmware / filename}'
        name = f'chip{i}'
        qmp = [] if i else ['-qmp', 'unix:qmp,server=on,wait=off']
        procs[name] = start(stack, name, [args.qemu, '-nodefaults', '-display', 'none',
                                         '-M', machine, '-serial', 'pty', *qmp])
        for _ in range(100):
            time.sleep(.05)
            port = re.search(r'/dev/pts/\d+', Path(name + '.log').read_text(errors='replace'))
            if port and Path('qmp').exists():
                break
            require(procs[name].poll() is None, f'See {name}.log')
        require(port and Path('qmp').exists(), 'Missing virtual serial port or QMP socket')
        ports.append(port[0])
    master, slave = pty.openpty()
    for fd in (master, slave):
        stack.callback(os.close, fd)
    tty.setraw(slave)
    ports.append(os.ttyname(slave))
    configure(args.config, ports)
    desc = (REPO / 'host/core/src/rs485-k2-belts.txt').read_text()
    # Synthetic Z and Z1 responses based on the existing Y drive.
    for addr in ('83', '84'):
        desc += '\n' + '\n'.join(line.replace(' 81', ' ' + addr, 1)
                                 for line in desc.splitlines()
                                 if line.startswith(('drive 81', 'param 81 '))) + '\n'
    Path('boards').write_text(desc + BOX)
    procs['bus'] = start(stack, 'bus', ['./bus', str(master)], pass_fds=(master,),
                         stdin=stack.enter_context(open('boards')))
    procs['link'] = start(stack, 'link', [sys.executable, HERE / 'link.py'])
    procs['host'] = start(stack, 'host', [sys.executable, args.klipper / 'klippy/klippy.py',
                                        'config/printer.cfg', '-I', 'input', '-a', 'api',
                                        '-l', 'klippy.log'])
    return procs


def rpc(method, **params):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(300)
        client.connect('api')
        message = dict(id=1, method=method, params=params)
        client.sendall(json.dumps(message).encode() + b'\x03')
        data = bytearray()
        while b'\x03' not in data:
            part = client.recv(65536)
            require(part, 'Klipper disconnected')
            data.extend(part)
        response = json.loads(data.split(b'\x03')[0])
        require('result' in response, str(response.get('error')))
        return response['result']


def command(script):
    print(script, flush=True)
    rpc('gcode/script', script=script)


def sample(procs):
    for name, proc in procs.items():
        require(proc.poll() is None, f'{name} exited, see {name}.log')
    objects = dict.fromkeys(['webhooks', 'motor_control', 'box', 'print_stats',
                             'pause_resume', 'virtual_sdcard', 'gcode_move', 'toolhead',
                             'heater_bed', 'extruder'])
    objects['bed_mesh'] = ['probed_matrix']
    state = rpc('objects/query', objects=objects)['status']
    Path('last.json').write_text(json.dumps(state, indent=2))
    require(state['webhooks']['state'] == 'ready', state['webhooks']['state_message'])
    require(state['print_stats']['state'] != 'error', state['print_stats']['message'])
    return state


def startup(procs):
    for _ in range(180):
        time.sleep(.5)
        require(procs['host'].poll() is None, 'See host.log')
        if not Path('api').exists():
            continue
        info = rpc('info')
        if info['state'] == 'startup':
            continue
        require(info['state'] == 'ready', info['state_message'])
        state = sample(procs)
        box = state['box']
        if (state['motor_control']['motor_ready'] and box['data_ready']
                and len(box['boxes']) == 1 and box['boxes'][0]['online']
                and box['boxes'][0]['state'] == 'IDLE' and Path('sensor').exists()):
            require(not state['toolhead']['homed_axes'], 'Expected unhomed startup')
            return
    raise TimeoutError('Klipper, motor or CFS startup incomplete')


def exercise(procs):
    startup(procs)
    # Keep the job active after the last move until the host cancels it.
    job = (HERE / 'print.gcode').read_text() + 'G4 P200\n' * 400
    Path('gcodes/print.gcode').write_text(job)
    command('BOX_PRINT_MAP MAP=0:0,1:1')
    command('SDCARD_PRINT_FILE FILENAME=print.gcode')
    loaded = []
    heating = set()
    started = False
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        state = sample(procs)
        phase = state['print_stats']['state']
        started |= phase == 'printing'
        for heater in ('heater_bed', 'extruder'):
            value = state[heater]
            target = 50 if heater == 'heater_bed' else 210
            if value['target'] >= target and value['temperature'] >= target - 3:
                heating.add(heater)
        slot = state['box']['loaded_slot']
        if slot in (0, 1) and slot not in loaded:
            loaded.append(slot)
            print('Loaded', slot, flush=True)
        if phase == 'paused':
            break
        require(phase not in ('cancelled', 'complete'), 'Job ended before PAUSE')
        time.sleep(.5)
    else:
        raise TimeoutError('Print never paused')
    require(started and state['pause_resume']['is_paused'], 'Missing print or pause')
    require(state['toolhead']['homed_axes'] == 'xyz', 'Missing homing')
    require(len(heating) == 2, 'Missing bed or nozzle heating')
    mesh = state['bed_mesh']['probed_matrix']
    require(len(mesh) == 11 and all(len(row) == 11 and all(map(math.isfinite, row))
                                    for row in mesh), 'Incomplete 11x11 mesh')
    low, high = min(map(min, mesh)), max(map(max, mesh))
    print(f'Simulated mesh range {low:.4f} to {high:.4f} mm. Accuracy not assessed.')
    require(loaded == [0, 1], 'Expected both CFS slots in order')
    signals = [line.split()[0] for line in Path('link.log').read_text().splitlines()]
    require(signals == ['0', '1', '0', '2'], f'Unexpected sensor sequence {signals}')
    Path('paused.json').write_text(json.dumps(state, indent=2))
    command('RESUME')
    for _ in range(240):
        state = sample(procs)
        pos = state['gcode_move']['gcode_position']
        if (state['print_stats']['state'] == 'printing'
                and not state['pause_resume']['is_paused']
                and all(abs(x - y) < .01 for x, y in zip(pos, (185, 185, 12)))):
            break
        time.sleep(.5)
    else:
        raise TimeoutError('No motion after RESUME')
    command('M400')
    command('CANCEL_PRINT')
    command('M400')
    state = sample(procs)
    require(state['print_stats']['state'] == 'cancelled'
            and not state['virtual_sdcard']['is_active']
            and not state['pause_resume']['is_paused']
            and not state['extruder']['target'] and not state['heater_bed']['target'],
            'Incomplete cancellation')
    print('PASS startup, homing, heating, mesh, tool change, pause, resume and cancel')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'firmware', 'klipper', 'config'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--profile', type=Path, default=REPO / 'tools/k2-plus/profile.py')
    args = parser.parse_args()
    for key, path in vars(args).items():
        setattr(args, key, path.resolve(strict=True))
    require(',' not in str(args.firmware), 'QEMU needs a firmware path without commas')
    # Klipper runs on the host clock, so neither MCU can pause time independently.
    os.environ.update(SCRIBBLER_LAG_SLOW='1', SCRIBBLER_BUSY_SLOW='1',
                      SCRIBBLER_PROBE_SLOW='1')
    directory = tempfile.mkdtemp(prefix='k2-plus-')
    print('Local evidence', directory, flush=True)
    os.chdir(directory)
    with ExitStack() as stack:
        exercise(launch(args, stack))


if __name__ == '__main__':
    main()
