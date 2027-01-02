#!/usr/bin/env python3
"""Exercise the G21 PA0/PA1 reader model via qtest GPIO, without stock firmware."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from probe_rfid import BOARD

GPIO = 0x48000000
CTL, OMODE, ISTAT, BOP = (GPIO + x for x in (0, 4, 0x10, 0x18))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    board = out / "board.json"
    board.write_text(json.dumps(BOARD))
    env = dict(os.environ, SCRIBBLER_RFID_G21="1")
    with (out / "qtest.stderr").open("w") as stderr:
        proc = subprocess.Popen([
            str(args.qemu.resolve(strict=True)), "-M",
            f"printer-boards,desc={board},world={out / 'world'},chip=0",
            "-nodefaults", "-display", "none", "-serial", "none",
            "-monitor", "none", "-accel", "qtest", "-qtest", "stdio",
        ], text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=stderr, env=env)
        try:
            def exchange(line):
                proc.stdin.write(line + "\n")
                proc.stdin.flush()
                response = proc.stdout.readline().strip().split()
                if not response or response[0] != "OK":
                    raise RuntimeError(f"{line}: {response!r}")
                return response[1:]

            def write(addr, value):
                exchange(f"writel {addr:#x} {value:#x}")

            def pins(scl, sda):
                value = int(scl) | (int(sda) << 1)
                write(BOP, value | ((~value & 3) << 16))

            def data():
                return (int(exchange(f"readl {ISTAT:#x}")[0], 16) >> 1) & 1

            def start():
                pins(1, 1)
                pins(1, 0)
                pins(0, 0)

            def stop():
                pins(0, 0)
                pins(1, 0)
                pins(1, 1)

            def tx(value, ack=True):
                for i in range(7, -1, -1):
                    bit = (value >> i) & 1
                    pins(0, bit)
                    pins(1, bit)
                    pins(0, bit)
                pins(0, 1)
                pins(1, 1)
                actual = data()
                pins(0, 1)
                if actual != int(not ack):
                    raise RuntimeError(f"I2C ACK mismatch for {value:#x}: {actual}")

            def rx():
                value = 0
                for _ in range(8):
                    pins(0, 1)
                    pins(1, 1)
                    value = (value << 1) | data()
                    pins(0, 1)
                pins(1, 1)  # NACK terminal byte
                pins(0, 1)
                return value

            def setreg(reg, value):
                start()
                tx(0x50)
                tx(reg)
                tx(value)
                stop()

            def getreg(reg):
                start()
                tx(0x50)
                tx(reg)
                stop()
                start()
                tx(0x51)
                value = rx()
                stop()
                return value

            def expect(reg, expected):
                value = getreg(reg)
                if value != expected:
                    raise RuntimeError(f"RFID reg {reg:#x}: expected {expected:#x}, got {value:#x}")

            # Open drain both pins, high means released.
            write(OMODE, 3)
            pins(1, 1)
            write(CTL, 5)
            start()
            tx(0x52, ack=False)  # device absent at 7-bit address 0x29
            stop()
            setreg(0x01, 0x0F)  # soft reset
            expect(0x01, 0x20)
            setreg(0x04, 0x7F)  # clear interrupt flags
            setreg(0x0A, 0x80)  # flush FIFO
            setreg(0x09, 0x26)  # REQA
            setreg(0x01, 0x0C)  # transceive
            setreg(0x0D, 0x87)  # start send, 7 bits
            expect(0x0A, 0)    # empty tag field: no ATQA or other card data
            expect(0x04, 1)    # timeout only
            print("G21 I2C address, reset and explicit empty tag field: PASS")
        finally:
            proc.terminate()
            proc.wait(timeout=5)


if __name__ == "__main__":
    main()
