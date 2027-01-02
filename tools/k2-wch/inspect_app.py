#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Identify sampled stock WCH controller applications; never execute them."""

from dataclasses import dataclass
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys


@dataclass(frozen=True)
class Sample:
    kind: str
    sha256: str
    size: int
    offset: int
    reset_offset: int
    vector_offsets: tuple
    stack_top: int
    family_candidate: str


SAMPLES = (
    Sample("motor", "92ff31301827406519ccad899125aa7895eeaefef240713b5543011bb7675826",
           116396, 0x3000, 0x73c, (0x40, 0x44, 0xa0), 0x20005000,
           "QingKe V30x-class (exact MCU unknown)"),
    Sample("belt", "a4c03fe286f4da04e8fd31bf50c33717d7bcec6487bc17b050ee17e556075d40",
           6560, 0x2000, 0x101a, (0x8, 0xc, 0x80), 0x20000800,
           "QingKe V003-class (exact MCU unknown)"),
)


def signed(value, bits):
    return value - (1 << bits) if value & (1 << (bits - 1)) else value


def word(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def reset_jump(data):
    """Decode the initial JAL x0 relative to the application entry."""
    insn = word(data, 0)
    if insn & 0xfff != 0x06f:
        raise ValueError("initial instruction is not JAL x0")
    imm = (((insn >> 31) & 1) << 20 |
           ((insn >> 12) & 0xff) << 12 |
           ((insn >> 20) & 1) << 11 |
           ((insn >> 21) & 0x3ff) << 1)
    return signed(imm, 21)


def read_auipc(data, offset, base, register):
    insn = word(data, offset)
    if insn & 0xfff != (register << 7) | 0x17:
        raise ValueError("unexpected startup AUIPC")
    return base + offset + signed(insn & 0xfffff000, 32)


def read_addi(data, offset, destination, source):
    insn = word(data, offset)
    if insn & 0xfffff != ((source << 15) | (destination << 7) | 0x13):
        raise ValueError("unexpected startup ADDI")
    return signed(insn >> 20, 12)


def check_layout(data, sample):
    """Check independent linked flash and SRAM evidence for a known image."""
    if len(data) != sample.size:
        raise ValueError("unexpected application size")
    entry = reset_jump(data)
    if entry != sample.reset_offset or not 0 <= entry < len(data):
        raise ValueError("reset jump disagrees with known application layout")
    vectors = [word(data, offset) for offset in sample.vector_offsets]
    if any(value % 2 or not sample.offset <= value < sample.offset + len(data)
           for value in vectors):
        raise ValueError("vector pointer outside linked application")
    if sample.kind == "motor":
        sp = read_auipc(data, entry + 8, sample.offset, 2)
        sp += read_addi(data, entry + 12, 2, 2)
    else:
        gp = read_auipc(data, entry, sample.offset, 3)
        gp += read_addi(data, entry + 4, 3, 3)
        sp = gp + read_addi(data, entry + 8, 2, 3)
    if sp != sample.stack_top:
        raise ValueError("startup stack disagrees with linked SRAM evidence")
    return {"kind": sample.kind, "sha256": sample.sha256,
            "size": sample.size, "linked_flash_alias": sample.offset,
            "reset_target": sample.offset + entry, "stack_top": sp,
            "family_candidate": sample.family_candidate,
            "application_only": True, "executed": False}


def inspect(path):
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    sample = next((s for s in SAMPLES if s.sha256 == digest), None)
    if sample is None:
        raise ValueError("unknown image digest; not an identified stock sample")
    return check_layout(data, sample)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, nargs="+")
    args = parser.parse_args(argv)
    failed = False
    for path in args.image:
        try:
            print(json.dumps(inspect(path), sort_keys=True))
        except (OSError, ValueError, struct.error) as exc:
            print(f"{path.name}: {exc}", file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
