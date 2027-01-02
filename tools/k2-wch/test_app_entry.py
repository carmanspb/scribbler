#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise QingKe-specific instructions using a synthetic RAM-only program."""

import argparse
from pathlib import Path
import struct
import subprocess
import tempfile


def addi(rd, rs1, value):
    return (value & 0xfff) << 20 | rs1 << 15 | rd << 7 | 0x13


def lui(rd, value):
    return value & 0xfffff000 | rd << 7 | 0x37


def load(rd, rs1, imm, funct):
    return imm << 20 | rs1 << 15 | funct << 12 | rd << 7 | 3


def xw(rd, base, imm, store=False, half=False):
    if base == 2:
        offset = (((imm >> 1) & 7) << 8 | ((imm >> 4) & 1) << 7
                  if half else imm << 7)
        return (0x8000 | (store << 6) | (half << 5) |
                offset | ((rd - 8) << 2))
    offset = (((imm >> 3) & (7 if half else 3)) << 10 |
              ((imm >> 1) & 3) << 5)
    if not half:
        offset |= (imm & 1) << 12
    return (0x2000 | (store << 15) | (half << 1) | offset |
            ((base - 8) << 7) | ((rd - 8) << 2))


def csr(csr_num, rd, src, op):
    return csr_num << 20 | src << 15 | op << 12 | rd << 7 | 0x73


def bne(rs1, rs2, offset):
    return (((offset >> 12) & 1) << 31 | ((offset >> 5) & 0x3f) << 25 |
            rs2 << 20 | rs1 << 15 | 1 << 12 | ((offset >> 1) & 0xf) << 8 |
            ((offset >> 11) & 1) << 7 | 0x63)


def program(v2):
    data = bytearray()
    branches = []

    def emit(insn, compressed=False):
        data.extend(struct.pack("<H" if compressed else "<I", insn))

    def compare(r1, r2):
        branches.append((len(data), r1, r2))
        emit(0)

    emit(lui(8, 0x20000000))
    emit(addi(8, 8, 0x100))
    emit(addi(2, 8, -0x80))
    for base, off, half in ((8, 31, False), (8, 62, True),
                            (2, 15, False), (2, 30, True)):
        if half:
            emit(lui(9, 0xf000))
            emit(addi(9, 9, 0x234))
        else:
            emit(addi(9, 0, 0x8a))
        emit(xw(9, base, off, store=True, half=half), compressed=True)
        emit(load(10, base, off, 5 if half else 4))
        compare(9, 10)
        emit(xw(11, base, off, half=half), compressed=True)
        compare(9, 11)

    emit(addi(9, 0, 7 if v2 else 1))
    emit(csr(0x804, 0, 9, 1))
    emit(csr(0x804, 10, 0, 2))
    compare(9, 10)
    emit(lui(9, 0x2000 if v2 else 0x3000))
    emit(addi(9, 9, 3))
    emit(csr(0x305, 0, 9, 1))
    emit(csr(0x305, 10, 0, 2))
    compare(9, 10)

    # Marker accesses deliberately reach the strict unsupported-MMIO
    # boundary. They cannot issue any real hardware or UART command.
    emit(lui(8, 0x40000000))
    emit(load(9, 8, 0x100, 2))  # successful checks
    fail = len(data)
    emit(lui(8, 0x40000000))
    emit(load(9, 8, 0x104, 2))
    for offset, r1, r2 in branches:
        struct.pack_into("<I", data, offset, bne(r1, r2, fail - offset))
    return data


def store(rs2, rs1, imm, funct=2):
    return ((imm >> 5) & 0x7f) << 25 | rs2 << 20 | rs1 << 15 | \
        funct << 12 | (imm & 31) << 7 | 0x23


def jal(offset):
    return ((offset >> 20) & 1) << 31 | ((offset >> 1) & 0x3ff) << 21 | \
        ((offset >> 11) & 1) << 20 | ((offset >> 12) & 0xff) << 12 | 0x6f


def irq_program():
    data = bytearray(0x200)
    struct.pack_into("<I", data, 0, jal(0x100))
    struct.pack_into("<I", data, 32 * 4, 0x2200)

    main = []
    branches = []

    def compare(r1, r2):
        branches.append((len(main), r1, r2))
        main.append(0)

    main.extend((
        lui(2, 0x20000000), addi(2, 2, 0x7fc),
        lui(8, 0x20000000), lui(9, 0x20000000), addi(9, 9, 0x7fc),
        addi(10, 0, 0x155), addi(11, 0, 0x266),
        addi(5, 0, 1), csr(0x804, 0, 5, 1),
        lui(5, 0x2000), addi(5, 5, 3), csr(0x305, 0, 5, 1),
        lui(5, 0x2000), addi(5, 5, -0x778), csr(0x300, 0, 5, 1),
        lui(5, 0xe000e000), addi(6, 0, 1),
        store(6, 5, 0x104), store(6, 5, 0x204),
        load(7, 8, 0, 2), bne(7, 6, -4),
        addi(7, 0, 0x155)))
    compare(10, 7)
    main.append(addi(7, 0, 0x266))
    compare(11, 7)
    compare(2, 9)
    # A successful first-level interrupt returns to its caller, which
    # writes a real byte to the USART data register.
    main.extend((lui(5, 0x40014000), addi(5, 5, -0x800),
                 lui(6, 0x2000), addi(6, 6, 8),
                 store(6, 5, 0xc), addi(6, 0, 0x42),
                 store(6, 5, 4),
                 lui(5, 0x40000000), load(6, 5, 0x100, 2)))
    fail = len(main)
    main.extend((lui(5, 0x40000000), load(6, 5, 0x104, 2)))
    for i, r1, r2 in branches:
        main[i] = bne(r1, r2, (fail - i) * 4)
    if len(main) * 4 > 0x100:
        raise AssertionError("test handler overlaps code")
    struct.pack_into("<" + "I" * len(main), data, 0x100, *main)
    # IRQ handler clobbers caller-saved registers and reports completion in
    # RAM. HPE must restore them and SP without assistance from the handler.
    handler = (addi(10, 0, 9), addi(11, 0, 8), lui(5, 0x20000000),
               addi(6, 0, 1), store(6, 5, 0), 0x30200073)
    data.extend(struct.pack("<" + "I" * len(handler), *handler))
    return data


def run(qemu):
    with tempfile.TemporaryDirectory(prefix="wch-app-test-") as scratch:
        path = Path(scratch) / "synthetic.bin"
        for model, v2 in (("wch-v003-app", True), ("wch-v30x-app", False)):
            path.write_bytes(program(v2))
            proc = subprocess.run(
                [str(qemu), "-M", model, "-kernel", str(path),
                 "-nographic", "-monitor", "none", "-serial", "none",
                 "-no-reboot"], capture_output=True, text=True, timeout=3)
            if proc.returncode != 1 or "read offset 0x100 size 4" not in proc.stderr:
                raise RuntimeError(f"{model}: {proc.returncode}: {proc.stderr}")
            print(f"{model}: all eight XW forms and startup CSR checks passed")
        path.write_bytes(irq_program())
        proc = subprocess.run(
            [str(qemu), "-M", "wch-v003-app", "-kernel", str(path),
             "-nographic", "-monitor", "none", "-serial", "stdio",
             "-no-reboot"], capture_output=True, text=True, timeout=3)
        if (proc.returncode != 1 or proc.stdout != "B" or
                "read offset 0x100 size 4" not in proc.stderr):
            raise RuntimeError(f"V2 PFIC/HPE test: {proc.returncode}: "
                               f"{proc.stdout!r}: {proc.stderr}")
        print("wch-v003-app: PFIC/HPE IRQ and guest-emitted UART byte passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", required=True, type=Path)
    run(parser.parse_args().qemu)
