#!/usr/bin/env python3
"""Focused qtest MMIO checks for opt-in G21 TIMER5; no firmware or protocol."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from probe_rfid import BOARD

TIMER = 0x40001000
RCU = 0x40021000
GATE = RCU + 0x1C
RESET = RCU + 0x10
CTL, INTEN, INTF, EVENT, CNT, PSC, ARR = (TIMER + x for x in
                                       (0, 0xC, 0x10, 0x14, 0x24, 0x28, 0x2C))
BIT = 1 << 4


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    board = out / "board.json"
    board.write_text(json.dumps(BOARD))
    env = os.environ.copy()
    env["SCRIBBLER_RFID_G21"] = "1"
    with (out / "qtest.stderr").open("w") as stderr:
        command = [
            str(args.qemu.resolve(strict=True)), "-M",
            f"printer-boards,desc={board},world={out / 'world'},chip=0",
            "-nodefaults", "-display", "none", "-serial", "none", "-monitor", "none",
            "-accel", "qtest", "-qtest", "stdio",
        ]
        proc = subprocess.Popen(command, text=True, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=stderr, env=env)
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

            def expect(addr, expected):
                actual = int(exchange(f"readl {addr:#x}")[0], 16)
                if actual != expected:
                    raise RuntimeError(f"read {addr:#x}: expected {expected}, got {actual}")

            def step(ns):
                exchange(f"clock_step {ns}")

            # Clock gate denies access; writes while off are ignored.
            write(ARR, 3)
            expect(ARR, 0)
            write(GATE, BIT)
            expect(ARR, 65535)
            # Unbuffered ARR applies while stopped without an update event.
            write(PSC, 71)
            write(EVENT, 1)
            write(INTF, 0)
            write(ARR, 99)
            expect(ARR, 99)
            write(INTEN, 1)
            write(CTL, 1)
            step(25000)
            expect(CNT, 25)
            # Repeated enable must not reset the running count/phase.
            write(CTL, 1)
            step(25000)
            expect(CNT, 50)
            # Gate and CEN preserve the count, and cancel stale expiration.
            write(GATE, 0)
            step(1000000)
            expect(INTF, 0)
            write(GATE, BIT)
            expect(CNT, 50)
            expect(INTF, 0)
            step(25000)
            expect(CNT, 75)
            write(CTL, 0)
            step(1000000)
            expect(CNT, 75)
            expect(INTF, 0)
            write(CTL, 1)
            step(24000)
            expect(CNT, 99)
            expect(INTF, 0)
            step(1000)
            expect(CNT, 0)
            expect(INTF, 1)
            write(INTF, 0)
            step(1000)
            expect(INTF, 0)

            # Peripheral reset cancels a scheduled event, clears state,
            # and blocks writes while asserted. Release alone cannot start it.
            write(RESET, BIT)
            expect(CTL, 0)
            write(CTL, 1)
            step(1000000)
            write(RESET, 0)
            expect(CTL, 0)
            expect(INTEN, 0)
            expect(INTF, 0)
            expect(CNT, 0)
            expect(PSC, 0)
            expect(ARR, 65535)
            step(1000000)
            expect(INTF, 0)
            print("TIMER5 stopped ARR, update, clock gate, stop/resume and reset: PASS")
        finally:
            proc.terminate()
            proc.wait(timeout=5)


if __name__ == "__main__":
    main()
