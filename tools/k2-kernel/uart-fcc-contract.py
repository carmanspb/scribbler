#!/usr/bin/env python3
"""Check T113 capacity reads and isolation from the standard UART register bank."""
import argparse
from pathlib import Path
import socket
import subprocess
import tempfile
import time


def exchange(sock, stream, command):
    sock.sendall((command + '\n').encode())
    words = stream.readline().decode().split()
    if not words or words[0] != 'OK':
        raise RuntimeError(f'QTest {command}: {words}')
    return int(words[1], 16) if len(words) > 1 else None


def run(qemu):
    with tempfile.TemporaryDirectory(prefix='t113-fcc-') as scratch:
        root = Path(scratch)
        endpoint = root / 'qtest'
        command = [str(qemu), '-M', 'creality-t113,screen=480x800,panel=rgb,wifi=none', '-nodefaults',
                   '-display', 'none', '-nic', 'none', '-serial', 'null', '-S',
                   '-qtest', 'unix:qtest,server=on,wait=off', '-qtest-log', '/dev/null']
        with (root / 'qemu.log').open('wb') as log, subprocess.Popen(
                command, cwd=root, stdout=log, stderr=subprocess.STDOUT) as proc:
            try:
                until = time.monotonic() + 15
                while not endpoint.exists():
                    if proc.poll() is not None or time.monotonic() >= until:
                        raise RuntimeError('T113 QTest startup failed')
                    time.sleep(.05)
                with socket.socket(socket.AF_UNIX) as sock:
                    sock.settimeout(5)
                    sock.connect(str(endpoint))
                    with sock.makefile('rb') as stream:
                        for i in range(6):
                            uart = 0x02500000 + i * 0x400
                            fcc = uart + 0xf0
                            expected = ((64 if i == 0 else 256) << 8) | 3
                            actual = exchange(sock, stream, f'readl {fcc:#x}')
                            if actual != expected:
                                raise RuntimeError(
                                    f'UART{i} FCC {actual:#x}, expected {expected:#x}')
                            # An attempted overwrite must not alter the observed capacity.
                            exchange(sock, stream, f'writel {fcc:#x} 0xffffffff')
                            if exchange(sock, stream, f'readl {fcc:#x}') != expected:
                                raise RuntimeError(f'UART{i} FCC became writable')
                            # Existing 16550 scratch register is independently writable.
                            scratch_reg = uart + 0x1c
                            exchange(sock, stream, f'writel {scratch_reg:#x} 0x5a')
                            if exchange(sock, stream, f'readl {scratch_reg:#x}') != 0x5a:
                                raise RuntimeError(f'UART{i} standard register bank changed')
                            print(f'UART{i} FCC {actual:#x}: PASS')
            finally:
                proc.kill()
                proc.wait()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu', type=Path)
    run(parser.parse_args().qemu.resolve())
