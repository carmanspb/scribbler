"""Ensure stale or torn slot evidence cannot satisfy a hardware gate."""
import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    'aic_registration_contract', HERE / 'aic-registration-contract.py')
contract = importlib.util.module_from_spec(spec)
spec.loader.exec_module(contract)


class RegistrationEvidenceTests(unittest.TestCase):
    def test_exact_model_names_include_shared_broadcom_runner(self):
        self.assertEqual(contract.MODEL_NAMES, {'k2': 'Creality K2',
                         'k2-pro': 'Creality K2 Pro', 'k2-plus': 'Creality K2 Plus'})

    def test_stale_corrupted_and_valid_records(self):
        payload = b'wifi-check=registered-down\n'
        nonce = bytes(range(16))
        with tempfile.TemporaryDirectory() as tmp:
            disk = Path(tmp) / 'disk'
            with disk.open('wb') as f:
                f.truncate(contract.BASE + contract.WINDOW)
            offset = contract.BASE + 4096
            with disk.open('r+b') as f:
                f.seek(offset)
                f.write(struct.pack('<16s16sII', b'K2ROOTRECv1', b'z'*16,
                                    len(payload), zlib.crc32(payload)))
                f.seek(offset+4096)
                f.write(payload)
            self.assertIsNone(contract.record(disk, nonce, False))
            with disk.open('r+b') as f:
                f.seek(offset)
                f.write(struct.pack('<16s16sII', b'K2ROOTRECv1', nonce,
                                    len(payload), zlib.crc32(payload)^1))
            self.assertIsNone(contract.record(disk, nonce, False))
            with disk.open('r+b') as f:
                f.seek(offset)
                f.write(struct.pack('<16s16sII', b'K2ROOTRECv1', nonce,
                                    len(payload), zlib.crc32(payload)))
            self.assertEqual(contract.record(disk, nonce, False), payload)
