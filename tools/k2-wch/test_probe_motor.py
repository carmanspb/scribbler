#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Test motor probe correlation without pretending to exercise stock firmware."""
import unittest
from probe_motor import correlated_reply


class ProbeCorrelation(unittest.TestCase):
    def test_one_correlated_reply(self):
        reply = bytes.fromhex("f78104040e81ab")
        self.assertEqual(correlated_reply([reply], 0x81, 0x0e, 1), reply)

    def test_no_or_duplicate_reply(self):
        reply = bytes.fromhex("f78104040e81ab")
        for frames in ([], [reply, reply]):
            with self.assertRaises(ValueError):
                correlated_reply(frames, 0x81, 0x0e, 1)

    def test_unexpected_reply(self):
        reply = bytes.fromhex("f7810704087d6d95425f")
        with self.assertRaises(ValueError):
            correlated_reply([reply], 0x81, 0x0e, 1)


if __name__ == "__main__":
    unittest.main()
