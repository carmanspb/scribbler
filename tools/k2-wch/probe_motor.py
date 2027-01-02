#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise genuine stock motor read-only UART commands in an isolated bench."""

import argparse
import json
import math
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
import time

from inspect_app import inspect
from probe_belt import crc8

# Explicit stationary bench inputs, not a measured PCB or motor plant.
# The stock image's seven-byte encoder configuration table at file offset
# 0x1c69c specifies 08/0d/0e/11/12/da/ea and 0c/01/08/05/a0/01/01.
# Other sensor bytes, calibration reference and ADC/GPIO readings are
# declared lab assumptions. Do not silently use these in printer fixtures.
MACHINE = (
    "wch-v30x-app,pll-variant=other,ideal-adc-calibration=on,uart-idle=on,"
    "adc-inputs=1:2048;2:2048;3:2048;16:1100;17:1500,"
    "virtual-uid=00112233445566778899aabb,factory-word=0019044c,"
    "flash-kib=256,flash-blank-wch=on,encoder-angle=1234,encoder-status=0,"
    "encoder-extra=8:0c;e:38;f:00;10:00;12:a0;13:00;14:00;15:00;"
    "16:00;17:00;18:00;da:01;db:00;dc:00;dd:00;de:00;"
    "ea:01;eb:00;ec:00;ed:00;ee:00;ef:00;f0:00;f1:00,"
    "gpio-inputs=B:0000;C:0000"
)


def request(addr, command, payload):
    body = bytes((0xf7, addr, len(payload) + 3, 0, command)) + payload
    return body + bytes((crc8(body[2:]),))


def receive(sock, deadline, pending, raw):
    """Extract CRC-valid guest frames without accepting startup noise."""
    while True:
        while pending and pending[0] != 0xf7:
            del pending[0]
        if len(pending) >= 3:
            length = pending[2] + 3
            if length < 6:
                del pending[0]
                continue
            if len(pending) >= length:
                frame = bytes(pending[:length])
                del pending[:length]
                if crc8(frame[2:-1]) != frame[-1]:
                    raise ValueError(f"guest frame CRC mismatch: {frame.hex()}")
                yield frame
                continue
        if time.monotonic() >= deadline:
            if pending:
                raise ValueError(f"incomplete guest frame at window boundary: {pending.hex()}")
            return
        sock.settimeout(min(.2, max(.001, deadline - time.monotonic())))
        try:
            data = sock.recv(4096)
        except TimeoutError:
            continue
        if not data:
            raise ValueError("virtual UART disconnected")
        pending.extend(data)
        raw.extend(data)


def correlated_reply(frames, addr, function, length):
    if len(frames) != 1:
        raise ValueError(f"expected one reply; received {len(frames)}")
    reply = frames[0]
    if reply[1] != addr or reply[4] != function or reply[2] != length + 3:
        raise ValueError(f"uncorrelated reply: {reply.hex()}")
    if reply[3] & ~7:
        raise ValueError(f"unexpected status: {reply.hex()}")
    return reply


def probe(qemu, image, startup, timeout, output):
    image_evidence = inspect(image)
    if image_evidence["kind"] != "motor":
        raise ValueError("expected identified motor application")
    raw, pending = bytearray(), bytearray()
    transactions = []
    output.mkdir(parents=True, exist_ok=False)
    log_path = output / "qemu.log"
    with tempfile.TemporaryDirectory(prefix="wch-motor-") as scratch, \
            log_path.open("wb") as log:
        endpoint = Path(scratch) / "uart"
        proc = subprocess.Popen(
            [str(qemu), "-M", MACHINE, "-kernel", str(image),
             "-nographic", "-monitor", "none", "-no-reboot",
             "-chardev", f"socket,id=uart,path={endpoint},server=on,wait=on",
             "-serial", "chardev:uart", "-icount", "shift=6,align=off,sleep=off"],
            stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + timeout
            while not endpoint.exists():
                if proc.poll() is not None or time.monotonic() >= deadline:
                    raise ValueError("QEMU did not open virtual UART")
                time.sleep(.005)
            with socket.socket(socket.AF_UNIX) as sock:
                sock.connect(str(endpoint))
                # Allow actual stock SysTick delays to finish; do not skip or
                # patch the guest. Icount is not a physical timing test.
                if list(receive(sock, time.monotonic() + startup, pending, raw)):
                    raise ValueError("unsolicited guest frame during startup")
                if proc.poll() is not None:
                    raise ValueError("stock guest exited during startup")
                wake = request(0xff, 0x0e, b"\x01")
                sock.sendall(wake)
                if list(receive(sock, time.monotonic() + .8, pending, raw)):
                    raise ValueError("unexpected response to no-ack discovery wake")
                for function, payload, count in (
                        (0x0e, b"\x02", 1), (0x0e, b"\x02", 1),
                        (0x08, b"\x11", 4), (0x0c, b"\x0b", 8)):
                    tx = request(0x81, function, payload)
                    sock.sendall(tx)
                    # Observe the entire per-request window rather than
                    # returning the first matching response. Duplicate or
                    # unsolicited valid frames fail this proof, including
                    # repeated reads with identical command/address.
                    frames = list(receive(sock, time.monotonic() + timeout, pending, raw))
                    reply = correlated_reply(frames, 0x81, function, count)
                    value = reply[5:-1]
                    if function == 0x0e and value != b"\x81":
                        raise ValueError("stock reported wrong station address")
                    transactions.append({"request": tx.hex(), "reply": reply.hex(),
                                         "status": reply[3], "payload": value.hex()})
                temp = struct.unpack("<f", bytes.fromhex(transactions[2]["payload"]))[0]
                error, warning = struct.unpack("<II", bytes.fromhex(transactions[3]["payload"]))
                status = transactions[3]["status"]
                if (not math.isfinite(temp) or bool(status & 2) != bool(error) or
                        bool(status & 4) != bool(warning)):
                    raise ValueError("protection or temperature response inconsistent")
                if proc.poll() is not None:
                    raise ValueError("stock guest exited after probe")
                evidence = {"stock_app_executed": True, "crc_verified": True,
                            "sha256": image_evidence["sha256"], "address": 0x81,
                            "transactions": transactions, "virtual_mcu_temperature": temp,
                            "error_mask": error, "warning_mask": warning,
                            "physical_calibration_qualified": False,
                            "wire_timing_qualified": False, "motor_dynamics_qualified": False,
                            "virtual_machine": MACHINE}
                (output / "replies.json").write_text(json.dumps(evidence, indent=2) + "\n")
                return evidence
        except (OSError, ValueError) as exc:
            raise ValueError(f"{exc}; QEMU: " + log_path.read_text(errors="replace")[-600:]) from exc
        finally:
            (output / "uart.bin").write_bytes(raw)
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--startup", type=float, default=60)
    parser.add_argument("--timeout", type=float, default=3)
    parser.add_argument("image", type=Path)
    args = parser.parse_args()
    if not 1 <= args.startup <= 300 or not 0 < args.timeout <= 30:
        parser.error("startup must be 1–300 seconds and timeout 0–30 seconds")
    print(json.dumps(probe(args.qemu.resolve(), args.image.resolve(), args.startup,
                           args.timeout, args.output.resolve()), sort_keys=True))


if __name__ == "__main__":
    main()
