#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Test motor probe correlation without pretending to exercise stock firmware."""
import time
import unittest
from probe_motor import correlated_reply, receive


class ProbeCorrelation(unittest.TestCase):
    def test_one_correlated_reply(self):
        reply = bytes.fromhex("f78104040e81ab")
        self.assertEqual(correlated_reply([reply], 0x81, 0x0e, 1), reply)

    def test_no_or_duplicate_reply(self):
        reply = bytes.fromhex("f78104040e81ab")
        for frames in ([], [reply, reply]):
            with self.assertRaises(ValueError):
                correlated_reply(frames, 0x81, 0x0e, 1)

    def test_incomplete_duplicate_fails_at_window_boundary(self):
        reply = bytes.fromhex("f78104040e81ab")
        class Stream:
            data = reply + reply[:4]

            def settimeout(self, timeout):
                self.timeout = timeout

            def recv(self, _count):
                if self.data:
                    result, self.data = self.data, b""
                    return result
                time.sleep(self.timeout)
                raise TimeoutError

        with self.assertRaisesRegex(ValueError, "incomplete guest frame"):
            list(receive(Stream(), time.monotonic() + .02, bytearray(), bytearray()))

    def test_unexpected_reply(self):
        reply = bytes.fromhex("f7810704087d6d95425f")
        with self.assertRaises(ValueError):
            correlated_reply([reply], 0x81, 0x0e, 1)


if __name__ == "__main__":
    unittest.main()
