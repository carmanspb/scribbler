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

    def test_base_handoff_uses_explicit_model_and_exact_dsi_panel(self):
        for panel in check.PRO:
            args = subprocess.run(['fdtget', '-t', 's', '-', '/chosen', 'bootargs'],
                input=check.handoff(panel, base=True), stdout=subprocess.PIPE,
                check=True).stdout.decode().split()
            self.assertIn('k2_compat_model=k2', args)
            self.assertIn('lcm_id=' + panel, args)
        with self.assertRaises(ValueError):
            check.handoff(check.PLUS[0], base=True)

    def test_device_paths_follow_controllers_across_bus_renumbering(self):
        log = """2500800.serial: ttyS2 at MMIO 0x2500800 (irq)
2500c00.serial: ttyS3 at MMIO 0x2500c00 (irq)
2501400.serial: ttyS5 at MMIO 0x2501400 (irq)
ehci-platform 4101000.usb: new USB bus registered, assigned bus number 4
ehci-platform 4200000.usb: new USB bus registered, assigned bus number 1
uvcvideo 4-1:1.0: Found UVC 1.10 device
uvcvideo 1-1.2:1.0: Found UVC 1.10 device
"""
        self.assertFalse(check.device_errors(log, False))
        self.assertEqual(check.device_errors(log, True), ['SDIO card'])
        self.assertFalse(check.device_errors(log + 'mmc1: new high speed SDIO card at address 0001', True))
        for old, new in [('4-1:', '1-1:'), ('1-1.2:', '1-1.3:'), ('ttyS3', 'ttyS4')]:
            self.assertTrue(check.device_errors(log.replace(old, new), False))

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
        self.assertTrue(check.errors(log, panel, base=True))
        self.assertFalse(check.errors(log.replace('Creality K2 Pro', 'Creality K2'),
                                      panel, base=True))


if __name__ == '__main__':
    unittest.main()
