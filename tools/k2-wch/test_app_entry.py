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


def andi(rd, rs1, value):
    return (value & 0xfff) << 20 | rs1 << 15 | 7 << 12 | rd << 7 | 0x13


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
    if not v2:
        # Manufacturer-documented GINTENR maps only mstatus MIE/MPIE;
        # the stock app also writes unrelated 0x6000 bits.
        emit(lui(9, 0x6000))
        emit(csr(0x800, 0, 9, 1))
        emit(csr(0x800, 10, 0, 2))
        compare(0, 10)
        emit(addi(9, 9, 0x88))
        emit(csr(0x800, 0, 9, 1))
        emit(csr(0x800, 10, 0, 2))
        emit(addi(11, 0, 0x88))
        compare(11, 10)
        emit(csr(0x800, 0, 0, 1))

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


def irq_program(v2=True):
    data = bytearray(0x200)
    base = 0x2000 if v2 else 0x3000
    irq = 32 if v2 else 55
    struct.pack_into("<I", data, 0, jal(0x100))
    struct.pack_into("<I", data, irq * 4, base + 0x200)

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
        lui(5, base), addi(5, 5, 3), csr(0x305, 0, 5, 1),
        lui(5, 0x2000), addi(5, 5, -0x778), csr(0x300, 0, 5, 1)))
    if not v2:
        main.extend((addi(28, 0, 0x377), addi(30, 0, 0x488)))
    main.extend((lui(5, 0xe000e000),
                 addi(6, 0, 1) if v2 else lui(6, 1 << 23),
                 store(6, 5, 0x104), store(6, 5, 0x204), addi(6, 0, 1),
                 load(7, 8, 0, 2), bne(7, 6, -4),
                 addi(7, 0, 0x155)))
    compare(10, 7)
    main.append(addi(7, 0, 0x266))
    compare(11, 7)
    compare(2, 9)
    if not v2:
        main.append(addi(7, 0, 0x377))
        compare(28, 7)
        main.append(addi(7, 0, 0x488))
        compare(30, 7)
    # A successful first-level interrupt returns to its caller, which
    # writes a real byte to the USART data register.
    main.extend((lui(5, 0x40014000 if v2 else 0x40005000),
                 addi(5, 5, -0x800),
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
    handler = [addi(10, 0, 9), addi(11, 0, 8), lui(5, 0x20000000),
               addi(6, 0, 1), store(6, 5, 0)]
    if not v2:
        handler.extend((addi(28, 0, 3), addi(30, 0, 4)))
    handler.append(0x30200073)
    data.extend(struct.pack("<" + "I" * len(handler), *handler))
    return data


def dma_program():
    # Stock-independent peripheral control check: guest places two distinct
    # bytes in SRAM, enables USART3 TX DMA channel2, verifies count and
    # sticky completion flags, then clears flags through INTFCR.
    code = [
        lui(8, 0x20000000), addi(9, 0, 0x44), store(9, 8, 0, 0),
        addi(9, 0, 0x4d), store(9, 8, 1, 0),
        lui(5, 0x40005000), addi(5, 5, -0x800),
        lui(6, 0x2000), addi(6, 6, 8), store(6, 5, 0xc),
        addi(6, 0, 0x80), store(6, 5, 0x14),
        lui(7, 0x40020000), addi(6, 5, 4), store(6, 7, 0x24),
        store(8, 7, 0x28), addi(6, 0, 2), store(6, 7, 0x20),
        addi(6, 0, 0x91), store(6, 7, 0x1c),
        load(9, 7, 0x20, 2), 0,
        load(9, 7, 0, 2), addi(6, 0, 0x70), 0,
        addi(6, 0, 0x10), store(6, 7, 4),
        load(9, 7, 0, 2), 0,
        lui(8, 0x40000000), load(9, 8, 0x100, 2),
    ]
    fail = len(code)
    code.extend((lui(8, 0x40000000), load(9, 8, 0x104, 2)))
    for index, expected in ((21, 0), (24, 6), (28, 0)):
        code[index] = bne(9, expected, (fail - index) * 4)
    return struct.pack("<" + "I" * len(code), *code)


def dma_rx_program():
    code = [
        lui(8, 0x20000000),
        lui(5, 0x40005000), addi(5, 5, -0x800),
        addi(6, 0, 0x40), store(6, 5, 0x14),
        lui(7, 0x40020000),
        addi(6, 5, 4), store(6, 7, 0x38),
        store(8, 7, 0x3c), addi(6, 0, 1), store(6, 7, 0x34),
        addi(6, 0, 0x81), store(6, 7, 0x30),
        lui(6, 0x2000), addi(6, 6, 4), store(6, 5, 0xc),
        load(9, 7, 0x34, 2), bne(9, 0, -4),
        load(9, 8, 0, 4), addi(6, 0, 0x52), 0,
        lui(8, 0x40000000), load(9, 8, 0x100, 2),
    ]
    fail = len(code)
    code.extend((lui(8, 0x40000000), load(9, 8, 0x104, 2)))
    code[20] = bne(9, 6, (fail - 20) * 4)
    return struct.pack("<" + "I" * len(code), *code)


def uart_idle_program():
    # Functional peripheral test, not a motor protocol or timing fixture.
    # Configure the virtual clock and USART3 DMA RX, receive a real byte,
    # wait for IDLE and clear it by reading STATR followed by DATAR.
    code = [
        lui(7, 0x40021000), lui(6, 0x0029c000), addi(6, 6, 0x400),
        store(6, 7, 4), lui(6, 0x01010000), addi(6, 6, 0x83),
        store(6, 7, 0), lui(6, 0x0029c000), addi(6, 6, 0x402),
        store(6, 7, 4),
        lui(8, 0x20000000), lui(5, 0x40005000), addi(5, 5, -0x800),
        addi(6, 0, 0x138), store(6, 5, 8),
        addi(6, 0, 0x40), store(6, 5, 0x14),
        lui(7, 0x40020000), addi(6, 5, 4), store(6, 7, 0x38),
        store(8, 7, 0x3c), addi(6, 0, 1), store(6, 7, 0x34),
        addi(6, 0, 0x81), store(6, 7, 0x30),
        lui(6, 0x2000), addi(6, 6, 4), store(6, 5, 0xc),
        load(9, 7, 0x34, 2), bne(9, 0, -4),
        addi(6, 0, 0x10), load(9, 5, 0, 2), andi(9, 9, 0x10),
        bne(9, 6, -8), load(9, 5, 4, 2), load(9, 5, 0, 2),
        andi(9, 9, 0x10), 0, load(9, 8, 0, 4), addi(6, 0, 0x52), 0,
        lui(7, 0x40021000), lui(6, 0x40000), store(6, 7, 0x10),
        load(9, 5, 0xc, 2), 0, load(9, 5, 0, 2), addi(6, 0, 0xc0), 0,
        lui(8, 0x40000000), load(9, 8, 0x100, 2),
    ]
    fail = len(code)
    code.extend((lui(8, 0x40000000), load(9, 8, 0x104, 2)))
    for index, expected in ((37, 0), (40, 6), (45, 0), (48, 6)):
        code[index] = bne(9, expected, (fail - index) * 4)
    return struct.pack("<" + "I" * len(code), *code)


def tim1_pause_program():
    # Stop a center-aligned counter on its downward leg, then resume.
    # A deliberately long prescaler makes the direction and CNT checks
    # independent of instruction timing within the register-read sequence.
    code = [
        lui(7, 0x40021000), lui(6, 0x0029c000), addi(6, 6, 0x400),
        store(6, 7, 4), lui(6, 0x01010000), addi(6, 6, 0x83),
        store(6, 7, 0), lui(6, 0x0029c000), addi(6, 6, 0x402),
        store(6, 7, 4), lui(6, 0x1000), addi(6, 6, -0x800), store(6, 7, 0x18),
        lui(5, 0x40013000), addi(5, 5, -0x400),
        addi(6, 0, 1000), store(6, 5, 0x2c), store(6, 5, 0x28),
        addi(6, 0, 0xa0), store(6, 5, 0),
        addi(6, 0, 1), store(6, 5, 0x14),
        addi(6, 0, 0xa1), store(6, 5, 0),
        addi(6, 0, 0x10), load(9, 5, 0, 2), andi(9, 9, 0x10),
        bne(9, 6, -8), addi(6, 0, 0xa0), store(6, 5, 0),
        load(10, 5, 0x24, 2), addi(6, 0, 0xa1), store(6, 5, 0),
        load(9, 5, 0, 2), andi(9, 9, 0x10), addi(6, 0, 0x10), 0,
        load(9, 5, 0x24, 2), 0,
        lui(8, 0x40000000), load(9, 8, 0x100, 2),
    ]
    fail = len(code)
    code.extend((lui(8, 0x40000000), load(9, 8, 0x104, 2)))
    code[36] = bne(9, 6, (fail - 36) * 4)
    code[38] = bne(9, 10, (fail - 38) * 4)
    return struct.pack("<" + "I" * len(code), *code)


def gp_stopped_arr_program():
    # Load the prescaler while stopped, then write an unbuffered ARR=3.
    # CEN must cause a UIF within the bounded loop, not use reset ARR=65535.
    code = [
        lui(7, 0x40021000), lui(6, 0x0029c000), addi(6, 6, 0x400),
        store(6, 7, 4), lui(6, 0x01010000), addi(6, 6, 0x83),
        store(6, 7, 0), lui(6, 0x0029c000), addi(6, 6, 0x402),
        store(6, 7, 4), addi(6, 0, 1), store(6, 7, 0x1c),
        lui(5, 0x40000000), addi(6, 0, 1000), store(6, 5, 0x28),
        addi(6, 0, 1), store(6, 5, 0x14), store(0, 5, 0x10),
        addi(6, 0, 3), store(6, 5, 0x2c), addi(6, 0, 1), store(6, 5, 0),
        addi(10, 0, 1000), load(9, 5, 0x10, 2), andi(9, 9, 1),
        0, addi(10, 10, -1), bne(10, 0, -16),
        load(9, 5, 0x104, 2), load(9, 5, 0x100, 2),
    ]
    code[25] = bne(9, 0, (29 - 25) * 4)
    return struct.pack("<" + "I" * len(code), *code)


def gp_timer_guard_program(clock_gate=False, mode_change=False):
    # Functional negative control: unsupported dynamic clock gating or
    # a counter outside its active ARR must stop instead of scheduling
    # an invented timer event after unsigned arithmetic underflow.
    code = [
        lui(7, 0x40021000), lui(6, 0x0029c000), addi(6, 6, 0x400),
        store(6, 7, 4), lui(6, 0x01010000), addi(6, 6, 0x83),
        store(6, 7, 0), lui(6, 0x0029c000), addi(6, 6, 0x402),
        store(6, 7, 4), addi(6, 0, 1), store(6, 7, 0x1c),
        lui(5, 0x40000000), addi(6, 0, 1000 if clock_gate else 3), store(6, 5, 0x2c),
        addi(6, 0, 1), store(6, 5, 0x14),
    ]
    if not clock_gate:
        code.extend((addi(6, 0, 5), store(6, 5, 0x24)))
    code.extend((addi(6, 0, 1), store(6, 5, 0)))
    if mode_change:
        code.extend((addi(6, 0, 7), store(6, 5, 8)))
    elif clock_gate:
        code.extend((store(0, 7, 0x1c),))
    code.extend((load(9, 5, 0x104, 2),))
    return struct.pack("<" + "I" * len(code), *code)


def adc_reset_program():
    code = [
        lui(5, 0x40012000), addi(5, 5, 0x400),
        addi(6, 0, 1), store(6, 5, 8),
        addi(6, 0, 9), store(6, 5, 8),
        load(9, 5, 8, 2), addi(6, 0, 1), 0,
        addi(6, 0, 5), store(6, 5, 8),
        lui(8, 0x40000000), load(9, 8, 0x104, 2),
    ]
    code[8] = bne(9, 6, (11 - 8) * 4)
    return struct.pack("<" + "I" * len(code), *code)


def adc_ideal_program():
    # Explicit zero-mismatch internal calibration only; ADC1 remains
    # sample-free, while ADC2 dual-injected slave config cannot trigger
    # independent conversion. Reading ADC data is still a hard boundary.
    code = [lui(5, 0x40012000), addi(5, 5, 0x400),
            addi(6, 0, 1), store(6, 5, 8),
            addi(6, 0, 9), store(6, 5, 8),
            addi(6, 0, 5), store(6, 5, 8),
            load(9, 5, 8, 2), addi(6, 0, 1), 0,
            load(9, 5, 0x4c, 2), 0,
            load(9, 5, 0, 2), 0,
            lui(6, 0x50000), store(6, 5, 4),
            addi(5, 5, 0x400), lui(6, 0x200000),
            store(6, 5, 8), addi(6, 6, 1), store(6, 5, 8),
            load(9, 5, 0, 2), 0,
            load(9, 5, 0x3c, 2)]
    fail = len(code)
    code.extend((lui(8, 0x40000000), load(9, 8, 0x104, 2)))
    for i, reg in ((10, 6), (12, 0), (14, 0), (23, 0)):
        code[i] = bne(9, reg, (fail - i) * 4)
    return struct.pack("<" + "I" * len(code), *code)


def tim1_config_program():
    # Stopped advanced timer: reset ARR, register round-trip, UIF on UG
    # and RW0 clear. Active counter is deliberately unsupported.
    code = [lui(5, 0x40013000), addi(5, 5, -0x400),
            load(9, 5, 0x2c, 5), lui(6, 0x10000),
            addi(6, 6, -1), 0,
            addi(6, 0, 123), store(6, 5, 0x2c, 1),
            load(9, 5, 0x2c, 5), 0,
            addi(6, 0, 1), store(6, 5, 0x14, 1),
            load(9, 5, 0x10, 5), 0, store(0, 5, 0x10, 1),
            load(9, 5, 0x10, 5), 0,
            store(6, 5, 0, 1)]
    fail = len(code)
    code.extend((lui(8, 0x40000000), load(9, 8, 0x104, 2)))
    for i, reg in ((5, 6), (9, 6), (13, 6), (16, 0)):
        code[i] = bne(9, reg, (fail - i) * 4)
    return struct.pack("<" + "I" * len(code), *code)


def timer_gate_program():
    # Deterministic virtual instruction clock. The active loop advances
    # TIM2 partway toward ARR; the gated loop exceeds a full period.
    # Assert no counter advance or fresh UIF/IRQ until reenabled.
    code = []
    branches = []
    lower = []

    def compare(a, b):
        branches.append((len(code), a, b))
        code.append(0)

    def wait(reg, count):
        code.extend((lui(reg, count), addi(reg, reg, -1), bne(reg, 0, -4)))

    code.extend((
        lui(5, 0x40000000), lui(6, 0x40021000),
        store(0, 6, 4), addi(7, 0, 1), store(7, 6, 0x1c),
        addi(9, 0, 999), store(9, 5, 0x2c), store(0, 5, 0x28),
        store(7, 5, 0x14), store(0, 5, 0x10),
        store(7, 5, 0xc), store(7, 5, 0),
    ))
    wait(10, 0x1000)
    code.extend((store(0, 6, 0x1c), load(11, 5, 0x24, 2)))
    # Counter must have advanced but not wrapped. The explicit zero
    # comparison branches to failure only when actually zero.
    code.append(bne(11, 0, 8))
    branches.append((len(code), 0, 0))
    code.append(0)  # unconditional failure patched below
    wait(10, 0x20000)
    code.extend((load(12, 5, 0x24, 2), load(13, 5, 0x10, 2)))
    compare(11, 12)
    compare(13, 0)
    code.extend((lui(14, 0xe000e000), load(13, 14, 0x24, 2)))
    compare(13, 0)  # no TIM2 pending interrupt
    code.extend((load(13, 5, 0, 2),))
    compare(13, 7)
    code.extend((store(7, 6, 0x1c), load(12, 5, 0x24, 2)))
    lower.append((len(code), 12, 11))
    code.append(0)  # resumed counter must not restart from zero
    wait(10, 0x20000)
    code.extend((load(13, 5, 0x10, 2),))
    compare(13, 7)
    code.extend((load(13, 14, 0x24, 2), addi(15, 0, 64)))
    compare(13, 15)  # TIM2 IRQ38 is now pending
    # Stopped counter must remain stopped across gate cycling too.
    code.extend((store(0, 5, 0), store(0, 5, 0x10),
                 store(0, 6, 0x1c), store(7, 6, 0x1c)))
    wait(10, 0x20000)
    code.extend((load(13, 5, 0x10, 2),))
    compare(13, 0)
    code.append(load(9, 5, 0x100, 2))
    fail = len(code)
    code.append(load(9, 5, 0x104, 2))
    for index, a, b in branches:
        code[index] = jal((fail - index) * 4) if a == b == 0 else \
            bne(a, b, (fail - index) * 4)
    for index, a, b in lower:
        code[index] = (bne(a, b, (fail - index) * 4) & ~(7 << 12)) | (6 << 12)
    return struct.pack("<" + "I" * len(code), *code)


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
        for model, v2 in (("wch-v003-app", True), ("wch-v30x-app", False)):
            path.write_bytes(irq_program(v2))
            proc = subprocess.run(
                [str(qemu), "-M", model, "-kernel", str(path),
                 "-nographic", "-monitor", "none", "-serial", "stdio",
                 "-no-reboot"], capture_output=True, text=True, timeout=3)
            if (proc.returncode != 1 or proc.stdout != "B" or
                    "read offset 0x100 size 4" not in proc.stderr):
                raise RuntimeError(f"{model} PFIC/HPE test: {proc.returncode}: "
                                   f"{proc.stdout!r}: {proc.stderr}")
            print(f"{model}: PFIC/HPE IRQ and guest-emitted UART byte passed")

        path.write_bytes(dma_program())
        proc = subprocess.run(
            [str(qemu), "-M", "wch-v30x-app", "-kernel", str(path),
             "-nographic", "-monitor", "none", "-serial", "stdio",
             "-no-reboot"], capture_output=True, text=True, timeout=3)
        if (proc.returncode != 1 or proc.stdout != "DM" or
                "read offset 0x100 size 4" not in proc.stderr):
            raise RuntimeError(f"V30x DMA test: {proc.returncode}: "
                               f"{proc.stdout!r}: {proc.stderr}")
        print("wch-v30x-app: guest SRAM DMA TX and count/flags passed")

        path.write_bytes(dma_rx_program())
        proc = subprocess.run(
            [str(qemu), "-M", "wch-v30x-app", "-kernel", str(path),
             "-nographic", "-monitor", "none", "-serial", "stdio",
             "-no-reboot"], input="R", capture_output=True, text=True,
            timeout=3)
        if (proc.returncode != 1 or proc.stdout or
                "read offset 0x100 size 4" not in proc.stderr):
            raise RuntimeError(f"V30x DMA RX test: {proc.returncode}: "
                               f"{proc.stdout!r}: {proc.stderr}")
        print("wch-v30x-app: character input DMA RX into guest SRAM passed")

        path.write_bytes(uart_idle_program())
        proc = subprocess.run(
            [str(qemu), "-M", "wch-v30x-app,pll-variant=other,uart-idle=on",
             "-kernel", str(path), "-nographic", "-monitor", "none",
             "-serial", "stdio", "-no-reboot", "-icount", "shift=6"],
            input="R", capture_output=True, text=True, timeout=3)
        if (proc.returncode != 1 or proc.stdout or
                "read offset 0x100 size 4" not in proc.stderr):
            raise RuntimeError(f"V30x UART idle: {proc.returncode}: "
                               f"{proc.stdout!r}: {proc.stderr}")
        print("wch-v30x-app: RX DMA, USART IDLE set/clear and peripheral reset passed")

        path.write_bytes(tim1_pause_program())
        proc = subprocess.run(
            [str(qemu), "-M", "wch-v30x-app,pll-variant=other,adc-inputs=1:2048",
             "-kernel", str(path), "-nographic", "-monitor", "none",
             "-serial", "none", "-no-reboot", "-icount", "shift=6"],
            capture_output=True, text=True, timeout=3)
        if proc.returncode != 1 or "read offset 0x100 size 4" not in proc.stderr:
            raise RuntimeError(f"V30x TIM1 pause/resume: {proc.returncode}: {proc.stderr}")
        print("wch-v30x-app: center-aligned TIM1 pause/resume preserves down-count")

        path.write_bytes(gp_stopped_arr_program())
        proc = subprocess.run(
            [str(qemu), "-M", "wch-v30x-app,pll-variant=other",
             "-kernel", str(path), "-nographic", "-monitor", "none",
             "-serial", "none", "-no-reboot", "-icount", "shift=6"],
            capture_output=True, text=True, timeout=3)
        if proc.returncode != 1 or "read offset 0x100 size 4" not in proc.stderr:
            raise RuntimeError(f"V30x stopped ARR: {proc.returncode}: {proc.stderr}")
        print("wch-v30x-app: unbuffered ARR write while stopped updates active period")

        for clock_gate, mode_change, message in (
                (False, False, "TIM2 counter exceeds active ARR"),
                (True, False, "dynamic active V30x clock change unsupported"),
                (True, True, "changing active TIM2 input mode unsupported")):
            path.write_bytes(gp_timer_guard_program(clock_gate, mode_change))
            proc = subprocess.run(
                [str(qemu), "-M", "wch-v30x-app,pll-variant=other",
                 "-kernel", str(path), "-nographic", "-monitor", "none",
                 "-serial", "none", "-no-reboot", "-icount", "shift=6"],
                capture_output=True, text=True, timeout=3)
            if proc.returncode != 1 or message not in proc.stderr:
                raise RuntimeError(f"V30x timer guard: {proc.returncode}: {proc.stderr}")
        print("wch-v30x-app: invalid active timer count, clock gate and mode change rejected")

        path.write_bytes(adc_reset_program())
        proc = subprocess.run(
            [str(qemu), "-M", "wch-v30x-app", "-kernel", str(path),
             "-nographic", "-monitor", "none", "-serial", "none",
             "-no-reboot"], capture_output=True, text=True, timeout=3)
        if (proc.returncode != 1 or
                "ADC calibration/conversion requires analog plant"
                " (CTLR2=0x5," not in proc.stderr):
            raise RuntimeError(f"V30x ADC boundary: {proc.returncode}: "
                               f"{proc.stderr}")
        print("wch-v30x-app: ADC reset and unmodeled calibration stop passed")

        path.write_bytes(adc_ideal_program())
        proc = subprocess.run(
            [str(qemu), "-M", "wch-v30x-app,ideal-adc-calibration=on",
             "-kernel", str(path), "-nographic", "-monitor", "none",
             "-serial", "none", "-no-reboot"], capture_output=True,
            text=True, timeout=3)
        if (proc.returncode != 1 or
                "ADC sample read requires analog plant" not in proc.stderr):
            raise RuntimeError(f"V30x ideal internal ADC test: {proc.returncode}: "
                               f"{proc.stderr}")
        print("wch-v30x-app: ideal ADC calibration and slave state passed; sample blocked")

        path.write_bytes(tim1_config_program())
        proc = subprocess.run(
            [str(qemu), "-M", "wch-v30x-app", "-kernel", str(path),
             "-nographic", "-monitor", "none", "-serial", "none",
             "-no-reboot"], capture_output=True, text=True, timeout=3)
        if (proc.returncode != 1 or
                "TIM1 active counter/PWM requires timer" not in proc.stderr or
                "ARR=123" not in proc.stderr):
            raise RuntimeError(f"V30x stopped TIM1 test: {proc.returncode}: "
                               f"{proc.stderr}")
        print("wch-v30x-app: stopped TIM1 register and flag checks passed; active counter blocked")

        path.write_bytes(timer_gate_program())
        proc = subprocess.run(
            [str(qemu), "-M", "wch-v003-app", "-kernel", str(path),
             "-nographic", "-monitor", "none", "-serial", "none",
             "-icount", "shift=0,align=off,sleep=off", "-no-reboot"],
            capture_output=True, text=True, timeout=3)
        if proc.returncode != 1 or "read offset 0x100 size 4" not in proc.stderr:
            raise RuntimeError(f"TIM2 gate test: {proc.returncode}: {proc.stderr}")
        print("wch-v003-app: TIM2 clock gate pause/resume controls passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", required=True, type=Path)
    run(parser.parse_args().qemu)
