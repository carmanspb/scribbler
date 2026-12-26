"""Connect Scribbler's virtual filament path to the simulated toolhead over QMP."""
import json
import os
import socket
import time
from pathlib import Path


def bridge(client):
    stream = client.makefile('rb')
    json.loads(stream.readline())['QMP']

    def query(command, **args):
        request = dict(execute=command, arguments=args)
        client.sendall(json.dumps(request).encode() + b'\n')
        while True:
            reply = json.loads(stream.readline())
            if 'event' not in reply:
                return reply['return']

    query('qmp_capabilities')
    previous = None
    while True:
        state = json.loads(query('qom-get', path='/machine', property='status'))
        cuts = state.get('kit', {}).get('lever', {}).get('cuts', 0)
        Path('machine.tmp').write_text(f"{state['e']} {cuts}")
        os.replace('machine.tmp', 'machine')
        if Path('sensor').exists():
            sensor = int(Path('sensor').read_text())
            if sensor != previous:
                query('qom-set', path='/machine', property='control',
                      value='filament0=' + ('in' if sensor else 'out'))
                print(sensor, state['e'], flush=True)
                previous = sensor
        time.sleep(.05)


if __name__ == '__main__':
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(5)
        client.connect('qmp')
        bridge(client)
