#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Verify genuine stock belt read-only replies in the experimental QEMU."""

import argparse
import json
from pathlib import Path
import socket
import subprocess
import tempfile
import time

from inspect_app import inspect


def crc8(data):
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ (7 if crc & 0x80 else 0)) & 0xff
    return crc


def read_exact(sock, count, deadline):
    data = bytearray()
    while len(data) < count:
        sock.settimeout(max(0, deadline - time.monotonic()))
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise ValueError("UART disconnected")
        data.extend(chunk)
    return bytes(data)


def probe(qemu, image, strap, timeout):
    expected = 0x21 if strap == "low" else 0x22
    with tempfile.TemporaryDirectory(prefix="wch-belt-") as scratch:
        endpoint = Path(scratch) / "uart"
        log_path = Path(scratch) / "qemu.log"
        with log_path.open("wb") as log:
            process = subprocess.Popen(
                [str(qemu), "-M", f"wch-v003-app,address-strap={strap}",
                 "-kernel", str(image), "-nographic", "-monitor", "none",
                 "-chardev", f"socket,id=uart,path={endpoint},server=on,wait=on",
                 "-serial", "chardev:uart", "-no-reboot"],
                stdout=log, stderr=log)
            try:
                deadline = time.monotonic() + timeout
                while not endpoint.exists():
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise ValueError("QEMU did not open the virtual UART")
                    time.sleep(.005)
                with socket.socket(socket.AF_UNIX) as sock:
                    sock.settimeout(max(0, deadline - time.monotonic()))
                    sock.connect(str(endpoint))
                    greeting = read_exact(sock, len(b"belt_mdl start!\n"), deadline)
                    if greeting != b"belt_mdl start!\n":
                        raise ValueError("unexpected application startup output")
                    readings = {}
                    for function, payload, wanted in (
                            (0, b"", bytes.fromhex("01020304")),
                            (2, b"\x03", b"\x03" + b"\xff" * 12),
                            (6, b"", b"\0" * 4)):
                        request = bytes((0xf7, expected, 3 + len(payload), 0,
                                         function)) + payload
                        sock.sendall(request + bytes((crc8(request[2:]),)))
                        deadline = time.monotonic() + timeout
                        header = read_exact(sock, 3, deadline)
                        if header != bytes((0xf7, expected, 3 + len(wanted))):
                            raise ValueError(f"invalid reply header {header.hex()}")
                        reply = header + read_exact(sock, header[2], deadline)
                        if (reply[-1] != crc8(reply[2:-1]) or
                                reply[3:5] != bytes((0, function))):
                            raise ValueError("reply CRC, status or command mismatch")
                        if reply[5:-1] != wanted:
                            raise ValueError(f"unexpected read {function}: "
                                             f"{reply[5:-1].hex()}")
                        readings[function] = reply[5:-1].hex()
                    return {"strap": strap, "address": expected,
                            "version": readings[0], "flash_record": readings[2],
                            "virtual_gauge": readings[6], "crc_verified": True,
                            "stock_app_executed": True,
                            "wire_timing_qualified": False,
                            "physical_calibration_qualified": False}
            except (OSError, ValueError) as exc:
                raise ValueError(f"{strap}: {exc}; QEMU: "
                                 + log_path.read_text(errors="replace")[-500:]) from exc
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--qemu", required=True, type=Path)
    args.add_argument("image", type=Path)
    args.add_argument("--strap", choices=("low", "high", "both"), default="both")
    args.add_argument("--timeout", type=float, default=3)
    options = args.parse_args()
    if not 0 < options.timeout <= 30:
        args.error("--timeout must be between 0 and 30 seconds")
    evidence = inspect(options.image)
    if evidence["kind"] != "belt":
        args.error("expected identified belt application")
    for strap in (("low", "high") if options.strap == "both" else (options.strap,)):
        result = probe(options.qemu.resolve(), options.image.resolve(), strap,
                       options.timeout)
        result["sha256"] = evidence["sha256"]
        print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
