"""Offline protocol checks. Wire fixtures are from isolated application runs."""
import socket
import unittest
from pathlib import Path

import cfs_firmware as cfs


DISCOVERY = 'f7fe1100a1010043465341000000000000000a11'
ASSIGNED = 'f7011100a0010043465341000000000000000aa4'
VERSION = 'f7011900143135304e4f435259564d434653303030303030303031b2'
IDLE = 'f70109000a192200000000b3'
LEGACY = 'f70107000a192200009a'


class Protocol(unittest.TestCase):
    def test_stock_requests(self):
        self.assertEqual(cfs.request(254, 161, b'\xfe\xfe').hex(), 'f7fe0500a1fefef8')
        self.assertEqual(cfs.request(1, 0x14).hex(), 'f70103ff1406')
        self.assertEqual(cfs.request(1, 0x0a).hex(), 'f70103ff0a5c')

    def replay(self, frames):
        client, server = socket.socketpair()
        self.addCleanup(client.close)
        self.addCleanup(server.close)
        server.sendall(bytes.fromhex(frames))
        server.shutdown(socket.SHUT_WR)
        return client

    def test_complete_handshake_and_duplicate_assignments(self):
        bus = self.replay(DISCOVERY + ASSIGNED * 3 + VERSION + IDLE)
        self.assertEqual(cfs.measure(bus, '150'), bytes.fromhex('192200000000'))

    def test_reports_short_payload_without_padding(self):
        self.assertEqual(cfs.exchange(self.replay(LEGACY), 1, 10), bytes.fromhex('19220000'))

    def test_corrupt_and_truncated_frames(self):
        for wire in (IDLE[:-2] + '00', 'ff' + IDLE[2:], 'f70102'):
            with self.assertRaises(ValueError):
                cfs.exchange(self.replay(wire), 1, 10)
        with self.assertRaises(EOFError):
            cfs.exchange(self.replay(IDLE[:-2]), 1, 10)

    def test_bad_command_status_or_address(self):
        for wire in (VERSION, 'f70103010a9e', 'f702' + IDLE[4:]):
            with self.assertRaises(ValueError):
                cfs.exchange(self.replay(wire), 1, 10)

    def test_identity_and_version_mismatch(self):
        with self.assertRaisesRegex(ValueError, 'identity'):
            cfs.measure(self.replay(cfs.request(254, 161, b'wrong').hex()), '150')
        with self.assertRaisesRegex(ValueError, 'version'):
            cfs.measure(self.replay(DISCOVERY + ASSIGNED + VERSION), '153')

    def test_rejects_unrelated_image(self):
        with self.assertRaises(ValueError):
            cfs.probe(Path('qemu'), Path('cfs2_030_G31-cfs2_000_054.bin'))


if __name__ == '__main__':
    unittest.main()
