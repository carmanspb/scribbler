#!/usr/bin/env python3
"""Exercise one confirmed K2 Plus USB controller policy in a real ARM guest.

The USB devices, H.264 input, and CDC reply payload are synthetic. The test
reads actual programmed EHCI registers from the virtual machine; it does not
predict physical interrupt rates or run Cartographer firmware.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import threading
import time

import check

HERE = Path(__file__).resolve().parent
FIXTURE = HERE.parents[1] / 'qemu/hw/arm/fixtures/confirmed/c13-chamber-usb.json'
MACHINE = 'creality-t113,screen=480x800,panel=rgb,wifi=none,backlight=5:PF0:low'
FRAMES = 180
REPLIES = 120
CONTROLLERS = {'chamber': 0x04101000, 'regular': 0x04200000}
FLAG = r'CAMERA_FLAG frame=(\d+) sequence=(\d+) bytes=(\d+) flags=([a-fA-F0-9]+)'
TOTAL = r'CAMERA frames=(\d+) clean=(\d+) errors=(\d+) startup_errors=(\d+) sequence_gaps=(\d+)'
PROFILE = json.loads(FIXTURE.read_text())
OLD = PROFILE['physical_evidence']['prior']['image_sha256']
GOOD = PROFILE['physical_evidence']['positive']['image_sha256']


def seal(raw):
    crc = 0xffff
    for byte in raw:
        d = byte ^ (crc & 255)
        d ^= (d & 15) << 4
        crc = (((d << 8) | (crc >> 8)) ^ (d >> 4) ^ (d << 3)) & 65535
    return raw + crc.to_bytes(2, 'big') + b'\x7e'


def query(seq):
    return seal(bytes([8, 0x10 | (seq & 15), 1, 0, 40]))


def response(seq):
    return seal(bytes([48, 0x10 | (seq & 15), 0, 0, 40]) + bytes(range(40)))


def camera_server(sock, receipt):
    try:
        with sock.accept()[0] as conn, conn.makefile('rb') as requests:
            sent = False
            for line in requests:
                if not line.startswith(b'want '):
                    continue
                receipt['frame_requests'] += 1
                if sent:
                    conn.sendall(b'same\n')
                else:
                    w, h = map(int, line.split()[-2:])
                    if (w, h) != (1920, 1080):
                        raise ValueError('unexpected camera dimensions')
                    data = b'\x80' * (w * h * 2)
                    conn.sendall(b'frame %d\n' % len(data) + data)
                    sent = True
    except (OSError, ValueError) as exc:
        receipt['camera_server_error'] = str(exc)


def serial_server(sock, receipt):
    try:
        with sock.accept()[0] as conn:
            pending = b''
            while receipt['responses'] < REPLIES:
                data = conn.recv(4096)
                if not data:
                    break
                pending += data
                while len(pending) >= 8:
                    message, pending = pending[:8], pending[8:]
                    seq = receipt['responses']
                    if message != query(seq) or seq >= REPLIES:
                        receipt['bad_queries'] += 1
                        return
                    conn.sendall(response(seq + 1))
                    receipt['responses'] += 1
            if pending:
                receipt['bad_queries'] += 1
    except OSError as exc:
        receipt['serial_server_error'] = str(exc)


def prepare(root, image):
    (root / 'z').write_bytes(check.payload(image))
    folder = root / 'initramfs'
    folder.mkdir()
    for name in ('dev', 'sys', 'proc'):
        (folder / name).mkdir()
    subprocess.run(['arm-linux-gnueabihf-gcc', '-Os', '-static', '-Wall', '-Wextra',
                    '-Werror', '-pthread', HERE / 'usb-guest.c', '-o', folder / 'init'], check=True)
    with (root / 'init.cpio').open('wb') as out:
        subprocess.run(['cpio', '--quiet', '-o', '-H', 'newc', '--owner=0:0'], cwd=folder,
                       input=b'dev\nsys\nproc\ninit\n', stdout=out, check=True)
    subprocess.run(['arm-linux-gnueabihf-as', HERE / 'entry.S', '-o', 'entry.o'], cwd=root, check=True)
    subprocess.run(['arm-linux-gnueabihf-objcopy', '-O', 'binary', 'entry.o', 'stub'], cwd=root, check=True)
    args = root / 'args'
    args.write_bytes(check.handoff(check.PLUS[0]))
    for key, offset in [('start', 0), ('end', (root / 'init.cpio').stat().st_size)]:
        subprocess.run(['fdtput', '-t', 'x', args, '/chosen', 'linux,initrd-' + key,
                        hex(0x49000000 + offset)], check=True)


def qmp_request(sock, stream, command, **args):
    sock.sendall(json.dumps({'execute': command, 'arguments': args}).encode() + b'\r\n')
    while True:
        line = stream.readline()
        if not line:
            raise RuntimeError('QMP disconnected')
        response = json.loads(line)
        if 'error' in response:
            raise RuntimeError(f'{command}: {response["error"]}')
        if 'return' in response:
            return response['return']


def read_registers(root, proc):
    # Read only the virtual hardware registers via QMP/HMP. Never use /dev/mem
    # or read a physical printer. EHCI CAPLENGTH locates operational USBCMD.
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(10)
        sock.connect(str(root / 'qmp'))
        with sock.makefile('rb') as stream:
            if 'QMP' not in json.loads(stream.readline()):
                raise RuntimeError('missing QMP greeting')
            qmp_request(sock, stream, 'qmp_capabilities')

            def word(address):
                if proc.poll() is not None:
                    raise RuntimeError('guest exited during register read')
                result = qmp_request(sock, stream, 'human-monitor-command',
                                     **{'command-line': f'xp /1wx 0x{address:x}'})
                match = re.search(r':\s*0x([0-9a-fA-F]{8})', result)
                if not match:
                    raise RuntimeError(f'unreadable virtual register at {address:#x}: {result!r}')
                return int(match[1], 16)

            values = {}
            for name, base in CONTROLLERS.items():
                caps = word(base)
                caplength = caps & 255
                if caplength < 0x10 or caplength > 0x40 or caplength % 4:
                    raise RuntimeError(f'invalid EHCI CAPLENGTH {caplength:#x}')
                command = word(base + caplength)
                values[name] = dict(address=hex(base), caplength=caplength,
                                    usbcmd=command, itc=(command >> 16) & 255)
            return values


def unique(log, pattern):
    matches = re.findall(pattern, log)
    return matches[0] if len(matches) == 1 else None


def capture_result(log):
    flags = re.findall(FLAG, log)
    totals = unique(log, TOTAL + r'\r?(?:\n|$)')
    clean = totals == ('180', '180', '0', '0', '0') and not log.count('CAMERA_FLAG')
    startup = (totals == ('181', '180', '0', '1', '0') and log.count('CAMERA_FLAG') == 1
               and len(flags) == 1 and flags[0][:2] == ('0', '0')
               and int(flags[0][2]) > 0 and int(flags[0][3], 16) & 0x40)
    if log.count('CAMERA frames=') != 1 or 'CAMERA_GAP ' in log or not (clean or startup):
        return None
    return dict(total=int(totals[0]), clean=FRAMES, startup_warning=bool(startup),
                sequence_gaps=0)


def irq_activity(log):
    # Linux IRQ numbers and USB bus numbers can change; use the T113 GIC
    # line identities. These counts are evidence of delivery, not a rate gate.
    samples = re.split(r'IRQ_SAMPLE (before|after) monotonic_us=(\d+)', log)
    if len(samples) != 7 or samples[1] != 'before' or samples[4] != 'after':
        return None
    if int(samples[5]) <= int(samples[2]):
        return None

    def counter(block, line):
        matches = re.findall(r'^\s*\d+:\s+([\d ]+) GIC-0\s+' + str(line) +
                             r' Level\s+ehci_hcd:usb\d+', block, re.M)
        if len(matches) != 1:
            return None
        return sum(map(int, matches[0].split()))

    result = {}
    for name, line in [('chamber', 62), ('regular', 65)]:
        before, after = counter(samples[3], line), counter(samples[6], line)
        if before is None or after is None or after <= before:
            return None
        result[name] = after - before
    return result


def assess(log, receipt):
    transport_errors, policy_errors = [], []
    captured = capture_result(log)
    if captured is None or receipt['frame_requests'] < FRAMES:
        transport_errors.append('incomplete or corrupt H.264 capture')
    if unique(log, r'CDC replies=(\d+) errors=(\d+) max_us=\d+') != ('120', '0'):
        transport_errors.append('CDC replies')
    if (receipt['responses'] != REPLIES or receipt['bad_queries'] or
        receipt.get('serial_server_error')):
        transport_errors.append('synthetic CDC responder')
    if unique(log, r'USB_OVERLAP all_cdc_during_capture=(\d+)') != '1':
        transport_errors.append('missing concurrent capture evidence')
    if unique(log, r'USB_GUEST_RESULT rc=(\d+)') != '0':
        transport_errors.append('guest result')
    if unique(log, r'Machine model: ([^\r\n]+)') != 'Creality K2 Plus':
        transport_errors.append('wrong guest model')
    if log.count('USB_ROUTES camera=4101000/1 cdc=4200000/1.1') != 1:
        transport_errors.append('wrong controller/port/USB identity')
    if 'H264 1920x1080 1/15' not in log or 'K2 chamber bulk capture: IRQ every 5 buffers, 8 ms scan' not in log:
        transport_errors.append('wrong capture configuration')
    if any(item in log for item in ('Kernel panic', 'Oops:', 'Internal error:', 'BUG:')):
        transport_errors.append('kernel fault')
    policy = unique(log, r'USB_POLICY chamber_marker=(\d+) regular_marker=(\d+) chamber_log2=(-?\d+) regular_log2=(-?\d+)')
    if policy != ('1', '0', '6', '0'):
        policy_errors.append('device-tree moderation and topology')
    if 'ehci-platform 4101000.usb: IRQ threshold 64 microframes (8000 us)' not in log:
        policy_errors.append('chamber driver ITC')
    if 'ehci-platform 4200000.usb: IRQ threshold 1 microframes (125 us)' not in log:
        policy_errors.append('regular driver ITC')
    for name in ('chamber', 'regular'):
        value = PROFILE['contract'][name]['itc']
        reg = receipt.get('registers', {}).get(name, {})
        command = reg.get('usbcmd')
        if (not isinstance(command, int) or command < 0 or (command >> 16) & 255 != value
            or reg.get('itc') != value or reg.get('address') != PROFILE['contract'][name]['address']):
            policy_errors.append(f'{name} programmed USBCMD.ITC')
    activity = irq_activity(log)
    if activity is None:
        transport_errors.append('missing or inactive EHCI interrupt samples')
    receipt.update(capture=captured, virtual_irq_deltas=activity, transport_errors=transport_errors,
                   policy_errors=policy_errors, dt_policy=policy)
    return receipt


def run(qemu, image, logs):
    data = image.read_bytes()
    receipt = dict(image_sha256=hashlib.sha256(data).hexdigest(), responses=0,
                   frame_requests=0, bad_queries=0)
    with tempfile.TemporaryDirectory(prefix='k2-usb-') as tmp:
        root = Path(tmp)
        prepare(root, data)
        command = [str(qemu), '-M', MACHINE, '-nodefaults', '-serial', 'stdio',
                   '-display', 'none', '-nic', 'none', '-no-reboot',
                   '-qmp', 'unix:qmp,server=on,wait=off',
                   '-chardev', 'socket,id=c,path=cam',
                   '-device', 'scribbler-uvc,bus=usb-bus.0,port=1,id=primary,chardev=c,h264=on,res=1920x1080,fps=15,transfer=bulk',
                   '-device', 'scribbler-usb2-hub,bus=usb-bus.2,port=1',
                   '-chardev', 'socket,id=cdc,path=cdc',
                   '-device', 'scribbler-usb-serial,bus=usb-bus.2,port=1.1,chip=cdc-acm,chardev=cdc']
        for name, addr in [('z', '0x44000000'), ('args', '0x40000100'),
                           ('init.cpio', '0x49000000'), ('stub', '0x4b000000,cpu-num=0')]:
            command.extend(['-device', f'loader,file={name},addr={addr},force-raw=on'])
        serial_log = logs / 'serial.log'
        sockets = []
        threads = []
        try:
            for path, fn in [('cam', camera_server), ('cdc', serial_server)]:
                sock = socket.socket(socket.AF_UNIX)
                sock.bind(str(root / path))
                sock.listen(1)
                sock.settimeout(55)
                sockets.append(sock)
                thread = threading.Thread(target=fn, args=(sock, receipt), daemon=True)
                threads.append(thread)
                thread.start()
            with serial_log.open('wb') as out, subprocess.Popen(
                command, cwd=root, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT
            ) as proc:
                deadline = time.monotonic() + 55
                try:
                    while time.monotonic() < deadline and proc.poll() is None:
                        log = serial_log.read_text(errors='replace')
                        if 'USB_CONCURRENT_START' in log and 'registers' not in receipt:
                            receipt['registers'] = read_registers(root, proc)
                        if 'USB_GUEST_RESULT' in log:
                            break
                        time.sleep(.1)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
        finally:
            for sock in sockets:
                sock.close()
            for thread in threads:
                thread.join(timeout=1)
    log = serial_log.read_text(errors='replace')
    receipt['virtual_irq_samples'] = re.findall(
        r'IRQ_SAMPLE (?:before|after) monotonic_us=\d+|^\s*\d+:.*ehci_hcd:usb[^\r\n]*', log, re.M)
    return assess(log, receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu', type=Path)
    parser.add_argument('image', type=Path)
    parser.add_argument('logs', type=Path)
    parser.add_argument('--known', choices=('old', 'good'))
    args = parser.parse_args()
    digest = hashlib.sha256(args.image.read_bytes()).hexdigest()
    if args.known and digest != {'old': OLD, 'good': GOOD}[args.known]:
        raise ValueError('wrong known reference image')
    args.logs.mkdir(parents=True, exist_ok=False)
    receipt = run(args.qemu.resolve(), args.image.resolve(), args.logs)
    (args.logs / 'result.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt, indent=2))
    expected_old = ['device-tree moderation and topology', 'chamber driver ITC',
                    'chamber programmed USBCMD.ITC']
    return int(bool(receipt['transport_errors']) or
               receipt['policy_errors'] != (expected_old if args.known == 'old' else []))


if __name__ == '__main__':
    raise SystemExit(main())
