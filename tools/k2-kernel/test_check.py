import struct
import subprocess
import unittest

import check


class KernelProbe(unittest.TestCase):
    def test_boot_payload_excludes_android_padding(self):
        data = bytearray(4096)
        data[:8] = b'ANDROID!'
        struct.pack_into('<I', data, 8, 128)
        struct.pack_into('<I', data, 36, 2048)
        data[2084:2088] = bytes.fromhex('18286f01')
        self.assertEqual(check.payload(data), data[2048:2176])
        for invalid in (data[:15], data[:2100], bytes(4096)):
            with self.assertRaises(ValueError):
                check.payload(invalid)

    def test_cmdline_has_exactly_one_terminated_panel(self):
        for panel in check.PLUS + check.PRO:
            result = subprocess.run(['fdtget', '-t', 's', '-', '/chosen', 'bootargs'],
                                    input=check.handoff(panel), stdout=subprocess.PIPE, check=True)
            tokens = result.stdout.decode().split()
            self.assertEqual([t for t in tokens if t.startswith('lcm_id=')], ['lcm_id=' + panel])

    def test_log_needs_all_markers_and_no_crash(self):
        panel = check.PRO[0]
        lines = ['Machine model: Creality K2 Pro', 'input: Goodix Capacitive TouchScreen',
                 'fb0: sun4i-drmdrmfb', 'Waiting for root device /dev/mmcblk0p8...',
                 '4101000.usb: EHCI Host Controller', '4200000.usb: EHCI Host Controller',
                 'k2-panel-enabled=' + panel]
        log = '\n'.join(lines)
        self.assertFalse(check.errors(log, panel))
        for line in lines:
            self.assertTrue(check.errors(log.replace(line, ''), panel))
        for extra in ('Kernel panic', 'Oops:', 'k2-panel-enabled=' + check.PRO[1]):
            self.assertTrue(check.errors(log + '\n' + extra, panel))
        self.assertTrue(check.errors(log, check.PLUS[0]))


if __name__ == '__main__':
    unittest.main()
