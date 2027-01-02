#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
import tempfile
from pathlib import Path
import struct
import unittest

from inspect_app import SAMPLES, check_layout, inspect, reset_jump


def synthetic_layout(sample):
    data = bytearray(sample.size)
    jump = sample.reset_offset
    imm = ((jump >> 20 & 1) << 31 | (jump >> 1 & 0x3ff) << 21 |
           (jump >> 11 & 1) << 20 | (jump >> 12 & 0xff) << 12)
    struct.pack_into("<I", data, 0, imm | 0x6f)
    for vector in sample.vector_offsets:
        struct.pack_into("<I", data, vector, sample.offset + jump)
    # Encode the inferred stack with a synthetic high/low PC-relative pair.
    off = jump + (8 if sample.kind == "motor" else 0)
    reg = 2 if sample.kind == "motor" else 3
    target = sample.stack_top + (0 if sample.kind == "motor" else 0x30)
    delta = target - sample.offset - off
    high = (delta + 0x800) & ~0xfff
    low = (delta - high) & 0xfff
    struct.pack_into("<II", data, off,
                     high | (reg << 7) | 0x17,
                     (low << 20) | (reg << 15) | (reg << 7) | 0x13)
    if sample.kind == "belt":
        struct.pack_into("<I", data, off + 8,
                         (0xfd0 << 20) | (3 << 15) | (2 << 7) | 0x13)
    return data


class LayoutTests(unittest.TestCase):
    def test_linked_layout_not_execution(self):
        for sample in SAMPLES:
            with self.subTest(sample=sample.kind):
                data = synthetic_layout(sample)
                result = check_layout(data, sample)
                self.assertEqual(result["stack_top"], sample.stack_top)
                self.assertFalse(result["executed"])
                self.assertTrue(result["application_only"])

    def test_invalid_vector_and_stack_rejected(self):
        for sample in SAMPLES:
            with self.subTest(sample=sample.kind):
                data = synthetic_layout(sample)
                struct.pack_into("<I", data, sample.vector_offsets[0], 0)
                with self.assertRaisesRegex(ValueError, "vector pointer"):
                    check_layout(data, sample)
                data = synthetic_layout(sample)
                off = sample.reset_offset + (12 if sample.kind == "motor" else 8)
                data[off + 3] ^= 1
                with self.assertRaisesRegex(ValueError, "startup stack"):
                    check_layout(data, sample)

    def test_unknown_digest_never_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pretend-stock.bin"
            path.write_bytes(synthetic_layout(SAMPLES[0]))
            with self.assertRaisesRegex(ValueError, "unknown image digest"):
                inspect(path)

    def test_reset_opcode_and_signed_displacement(self):
        self.assertEqual(reset_jump(struct.pack("<I", 0xffdff06f)), -4)
        with self.assertRaisesRegex(ValueError, "initial instruction"):
            reset_jump(b"\0" * 4)


if __name__ == "__main__":
    unittest.main()
