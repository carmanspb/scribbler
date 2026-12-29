"""Negative controls for the physical-evidence USB receipt, not guest mocks."""
import copy
import importlib.util
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('usb_contract', HERE / 'usb-contract.py')
usb = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(usb)

LOG = """Machine model: Creality K2 Plus
ehci-platform 4101000.usb: IRQ threshold 64 microframes (8000 us)
ehci-platform 4200000.usb: IRQ threshold 1 microframes (125 us)
USB_ROUTES camera=4101000/1 cdc=4200000/1.1
USB_POLICY chamber_marker=1 regular_marker=0 chamber_log2=6 regular_log2=0
H264 1920x1080 1/15
K2 chamber bulk capture: IRQ every 5 buffers, 8 ms scan
IRQ_SAMPLE before monotonic_us=100
242:         10 GIC-0  62 Level     ehci_hcd:usb1
245:         20 GIC-0  65 Level     ehci_hcd:usb4
CDC replies=120 errors=0 max_us=1900
USB_OVERLAP all_cdc_during_capture=1
IRQ_SAMPLE after monotonic_us=123
242:         15 GIC-0  62 Level     ehci_hcd:usb1
245:         30 GIC-0  65 Level     ehci_hcd:usb4
CAMERA frames=180 clean=180 errors=0 startup_errors=0 sequence_gaps=0
USB_GUEST_RESULT rc=0
"""
RECEIPT = dict(responses=120, bad_queries=0, frame_requests=180,
               registers={'chamber': {'address': '0x4101000', 'itc': 64, 'usbcmd': 64 << 16},
                          'regular': {'address': '0x4200000', 'itc': 1, 'usbcmd': 1 << 16}})


class ContractTests(unittest.TestCase):
    def assess(self, log=LOG, receipt=RECEIPT):
        return usb.assess(log, copy.deepcopy(receipt))

    def test_clean(self):
        result = self.assess()
        self.assertEqual(result['policy_errors'], [])
        self.assertEqual(result['transport_errors'], [])
        self.assertEqual(result['virtual_irq_deltas'], {'chamber': 5, 'regular': 10})

    def test_old_policy_rejected_even_if_transport_good(self):
        old = LOG.replace('64 microframes (8000 us)', '1 microframes (125 us)').replace(
            'chamber_log2=6', 'chamber_log2=0')
        receipt = copy.deepcopy(RECEIPT)
        receipt['registers']['chamber'].update(itc=1, usbcmd=1 << 16)
        result = self.assess(old, receipt)
        self.assertEqual(result['transport_errors'], [])
        self.assertEqual(result['policy_errors'], ['device-tree moderation and topology',
                    'chamber driver ITC', 'chamber programmed USBCMD.ITC'])

    def test_log_claim_alone_cannot_pass(self):
        receipt = copy.deepcopy(RECEIPT)
        receipt['registers']['chamber']['usbcmd'] = 1 << 16
        self.assertIn('chamber programmed USBCMD.ITC', self.assess(receipt=receipt)['policy_errors'])
        receipt = copy.deepcopy(RECEIPT)
        receipt['registers']['regular'].update(itc=64, usbcmd=64 << 16)
        self.assertIn('regular programmed USBCMD.ITC', self.assess(receipt=receipt)['policy_errors'])
        self.assertIn('device-tree moderation and topology',
                      self.assess(LOG.replace('regular_marker=0', 'regular_marker=1'))['policy_errors'])

    def test_transport_and_overlap_are_independent(self):
        for log in (LOG.replace('replies=120', 'replies=119'),
                    LOG.replace('all_cdc_during_capture=1', 'all_cdc_during_capture=0'),
                    LOG.replace('camera=4101000/1', 'camera=4200000/1'),
                    LOG.replace('245:         30', '245:         20'),
                    LOG.replace('sequence_gaps=0', 'sequence_gaps=1'),
                    LOG + 'CAMERA_GAP frame=40 expected=40 actual=41\n',
                    LOG + 'Kernel panic\n'):
            with self.subTest(log=log):
                self.assertTrue(self.assess(log)['transport_errors'])
        receipt = copy.deepcopy(RECEIPT)
        receipt['bad_queries'] = 1
        self.assertTrue(self.assess(receipt=receipt)['transport_errors'])

    def test_startup_warn_requires_full_window(self):
        log = LOG.replace('CAMERA frames=180', 'CAMERA_FLAG frame=0 sequence=0 bytes=42 flags=12041\nCAMERA frames=181').replace('startup_errors=0', 'startup_errors=1')
        result = self.assess(log)
        self.assertTrue(result['capture']['startup_warning'])
        self.assertEqual(result['transport_errors'], [])
        for invalid in (log.replace('sequence=0', 'sequence=2'),
                        log.replace('clean=180', 'clean=179'),
                        log + 'CAMERA_FLAG frame=5 sequence=5 bytes=20 flags=12041\n',
                        log.replace('bytes=42', 'bytes=0'),
                        log.replace('sequence_gaps=0', 'sequence_gaps=1')):
            self.assertTrue(self.assess(invalid)['transport_errors'])

    def test_crc_reference(self):
        # Exact known Klipper framing, independent from guest C implementation.
        self.assertEqual(usb.query(0).hex(), '08100100285e9f7e')
        self.assertEqual(len(usb.response(1)), 48)
        self.assertNotEqual(usb.response(1), usb.response(2))


if __name__ == '__main__':
    unittest.main()
