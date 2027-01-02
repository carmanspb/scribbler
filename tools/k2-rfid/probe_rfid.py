#!/usr/bin/env python3
"""Probe the genuine, unmodified K2 G21 RFID application over guest USART0."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time

STOCK_SHA256 = "23eeaa282f70afebfe1a1f88d990276e324fad0c4fdc29fe082c6a6809dd43ca"
REQUEST = bytes.fromhex("f71103ff1406")
EXPECTED = bytes.fromhex(
    "f7111e0014303130000000000000000000000000000000000000000000000000c7"
)
BOARD = {
    "name": "RFID G21 standalone",
    "mcus": [{"name": "rfid", "family": "gd32e230",
              "serial": "/dev/ttyS5", "firmware": "rfd0_010_G21-rfd0_000_010.bin"}],
    "axes": [], "drivers": [], "travel": [[0, 0], [0, 0]],
    "bed_size": [1, 1], "start": [0, 0, 0],
}


def crc8(data):
    value = 0
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = ((value << 1) ^ (7 if value & 128 else 0)) & 255
    return value


def read_window(sock, seconds):
    data = bytearray()
    end = time.monotonic() + seconds
    while (remaining := end - time.monotonic()) > 0:
        sock.settimeout(min(.1, remaining))
        try:
            chunk = sock.recv(4096)
            if not chunk:
                raise RuntimeError("guest UART closed")
            data.extend(chunk)
        except TimeoutError:
            pass
    return bytes(data)


def probe(qemu, image, out, *, negative, startup, window, repeats):
    out.mkdir(parents=True, exist_ok=False)
    board = out / "board.json"
    board.write_text(json.dumps(BOARD, indent=2) + "\n")
    env = os.environ.copy()
    env.update(SCRIBBLER_RFID_G21="0" if negative else "1",
               SCRIBBLER_SYSTICK_SKIP="0")
    # Keep Unix socket path short even when the caller's output tree is deep.
    with tempfile.TemporaryDirectory(prefix="g21-") as short:
        uart = Path(short) / "uart"
        command = [
            str(qemu), "-M",
            f"printer-boards,desc={board},world={out / 'world'},chip=0,"
            "bootloader=on,boot-hw=rfd0_010_G21",
            "-kernel", str(image), "-nodefaults", "-display", "none",
            "-chardev", f"socket,id=uart,path={uart},server=on,wait=on",
            "-serial", "chardev:uart", "-monitor", "none",
            "-icount", "shift=0,align=off,sleep=off", "-d", "unimp",
            "-D", str(out / "trace.log"),
        ]
        with (out / "stdout.log").open("wb") as stdout, (out / "stderr.log").open("wb") as stderr:
            proc = subprocess.Popen(command, env=env, cwd=out, stdout=stdout, stderr=stderr)
            try:
                deadline = time.monotonic() + 10
                while not uart.exists():
                    if proc.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError("QEMU did not expose guest UART")
                    time.sleep(.02)
                with socket.socket(socket.AF_UNIX) as sock:
                    sock.connect(str(uart))
                    initial = read_window(sock, startup)
                    (out / "startup.bin").write_bytes(initial)
                    if initial:
                        raise RuntimeError(f"unsolicited startup UART bytes: {initial.hex()}")
                    transactions = []
                    for index in range(repeats):
                        sock.sendall(REQUEST)
                        raw = read_window(sock, window)
                        (out / f"reply{index}.bin").write_bytes(raw)
                        valid = (len(raw) == len(EXPECTED) and raw[:5] == EXPECTED[:5]
                                 and crc8(raw[2:-1]) == raw[-1])
                        transactions.append({"tx": REQUEST.hex(), "rx": raw.hex(),
                                             "correlated_crc_valid": valid})
                        if negative:
                            if raw:
                                raise RuntimeError(f"unexpected baseline UART bytes: {raw.hex()}")
                        elif not valid or raw != EXPECTED:
                            raise RuntimeError(f"missing, uncorrelated, duplicate or incorrect reply: {raw.hex()}")
                    if proc.poll() is not None:
                        raise RuntimeError("QEMU exited before proof completed")
                    report = {
                        "stock_sha256": STOCK_SHA256,
                        "qemu_sha256": hashlib.sha256(qemu.read_bytes()).hexdigest(),
                        "model_enabled": not negative, "transactions": transactions,
                        "physical_qualified": False, "tag_mechanics_qualified": False,
                    }
                    (out / "evidence.json").write_text(json.dumps(report, indent=2) + "\n")
                    print(f"{out}: {repeats} {'silent negative windows' if negative else 'exact CRC-valid genuine replies'}")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", type=Path, required=True)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True,
                        help="new directory for local proof evidence")
    parser.add_argument("--startup-seconds", type=float, default=4)
    parser.add_argument("--window-seconds", type=float, default=2)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--negative", action="store_true",
                        help="model disabled; require no response")
    args = parser.parse_args()
    if args.repeats < 2 or args.startup_seconds <= 0 or args.window_seconds <= 0:
        parser.error("at least two repeats and positive time windows required")
    image = args.image.resolve(strict=True)
    actual = hashlib.sha256(image.read_bytes()).hexdigest()
    if actual != STOCK_SHA256:
        parser.error(f"unsupported stock image SHA256 {actual}")
    probe(args.qemu.resolve(strict=True), image, args.output.resolve(),
          negative=args.negative, startup=args.startup_seconds,
          window=args.window_seconds, repeats=args.repeats)


if __name__ == "__main__":
    main()
