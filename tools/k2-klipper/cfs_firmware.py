"""Measure a conventional CFS application's idle status reply on its own RS-485 port."""
import argparse
import hashlib
import json
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path


LOADER = Path(__file__).resolve().parents[2] / 'firmware/unit-boot/cfs.bin'
UID = bytes.fromhex('43465341000000000000000a')
SERIAL = 'NOCRYVMCFS000000001'
ICOUNT = 'shift=3,sleep=on,align=on'


def crc8(data):
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ (7 if crc & 128 else 0)) & 255
    return crc


def request(address, cmd, payload=b''):
    # Stock discovery and assignment use 00, application queries use ff.
    flag = 0xff if cmd in (0x14, 0x0a) else 0
    body = bytes([len(payload) + 3, flag, cmd]) + payload
    return bytes([0xf7, address]) + body + bytes([crc8(body)])


def receive(bus, deadline):
    def read(size):
        data = bytearray()
        while len(data) < size:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('CFS response timed out')
            bus.settimeout(remaining)
            chunk = bus.recv(size - len(data))
            if not chunk:
                raise EOFError('CFS disconnected')
            data.extend(chunk)
        return bytes(data)

    header = read(3)
    if header[0] != 0xf7 or header[2] < 3:
        raise ValueError('Invalid CFS envelope')
    frame = header + read(header[2])
    if crc8(frame[2:-1]) != frame[-1]:
        raise ValueError('Invalid CFS CRC')
    return frame


def exchange(bus, address, cmd, data=b''):
    bus.sendall(request(address, cmd, data))
    deadline = time.monotonic() + 3
    while True:
        frame = receive(bus, deadline)
        # The address assignment can produce three identical acknowledgements.
        if cmd == 0x14 and frame == request(1, 0xa0, b'\x01\x00' + UID):
            continue
        expected = 1 if cmd == 0xa0 else address
        if frame[1] != expected or frame[4] != cmd or frame[3] != 0:
            raise ValueError(f'Unexpected CFS reply {frame.hex()}')
        return frame[5:-1]


def measure(bus, version):
    # Self-start takes five virtual seconds, then the application initializes.
    # Application mode is 0. A loader discovery response (mode 1) cannot pass.
    for _ in range(6):
        try:
            identity = exchange(bus, 0xfe, 0xa1, b'\xfe\xfe')
        except TimeoutError:
            continue
        if identity == b'\x01\x00' + UID:
            break
        if identity != b'\x01\x01' + UID:
            raise ValueError('Unexpected CFS identity')
        time.sleep(1)
    else:
        raise TimeoutError('CFS application did not start')
    if exchange(bus, 0xfe, 0xa0, b'\x01' + UID) != identity:
        raise ValueError('CFS address assignment failed')
    if exchange(bus, 1, 0x14) != (version + SERIAL).encode():
        raise ValueError('CFS version or serial mismatch')
    return exchange(bus, 1, 0x0a)


def probe(qemu, program):
    match = re.fullmatch(r'cfs0_050_(G30|G32)-cfs0_000_([0-9]{3})\.bin', program.name)
    if not match:
        raise ValueError('Expected a conventional G30 or G32 CFS application')
    image = program.read_bytes()
    with tempfile.TemporaryDirectory(prefix='cfs-probe-') as tmp:
        path = Path(tmp)
        (path / 'loader').write_bytes(LOADER.read_bytes())
        (path / 'program').write_bytes(image)
        (path / 'unit').write_text(
            f'unit {UID.hex()} {program.stem}\nselfstart 5\nserial {SERIAL}\n'
            'slot A none\nslot B none\nslot C none\nslot D none\npath 1600\n')
        cmd = [str(qemu.resolve()), '-nodefaults', '-display', 'none', '-icount', ICOUNT,
               '-M', 'creality-unit,board=cfs,index=1,box=0,desc=unit,flash=flash,'
               'loader=loader,program=program', '-serial', 'unix:bus,server=on,wait=off']
        with subprocess.Popen(cmd, cwd=path, stdout=sys.stderr) as proc, socket.socket(socket.AF_UNIX) as bus:
            try:
                for _ in range(200):
                    if proc.poll() is not None:
                        raise RuntimeError('CFS emulator exited during startup')
                    try:
                        bus.connect(str(path / 'bus'))
                        break
                    except (FileNotFoundError, ConnectionRefusedError):
                        time.sleep(.05)
                else:
                    raise TimeoutError('CFS socket unavailable')
                time.sleep(8)
                payload = measure(bus, match[2])
            finally:
                proc.terminate()
                try:
                    proc.wait(3)
                except subprocess.TimeoutExpired:
                    proc.kill()
    return dict(application=program.name, sha256=hashlib.sha256(image).hexdigest(),
                idle_bytes=len(payload), idle_hex=payload.hex())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', type=Path, required=True)
    parser.add_argument('--expect-bytes', type=int, default=6)
    parser.add_argument('applications', nargs='+', type=Path)
    args = parser.parse_args()
    failures = 0
    for program in args.applications:
        try:
            result = probe(args.qemu, program)
            result['passed'] = result['idle_bytes'] == args.expect_bytes
        except (EOFError, OSError, RuntimeError, ValueError) as exc:
            result = dict(application=program.name, error=str(exc), passed=False)
        print(json.dumps(result), flush=True)
        failures += not result['passed']
    raise SystemExit(int(bool(failures)))


if __name__ == '__main__':
    main()
