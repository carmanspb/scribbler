import unittest

import check
import hardware as hw


class Hardware(unittest.TestCase):
    def test_profiles(self):
        rows = list(hw.variants())
        for board in (*hw.PLUS, hw.PRO, *hw.BASE):
            panels = check.PLUS if board in hw.PLUS else check.PRO
            radios = list(hw.RADIOS)[:2] if board in hw.PLUS else list(hw.RADIOS)[2:]
            self.assertEqual({(p, r) for b, p, r, _ in rows if b == board and r != 'none'},
                             {(p, r) for p in panels for r in radios})
            self.assertIn('rs485-uart=5', hw.machine_options(board))
        self.assertIn('z_limit', hw.base_profile(hw.BASE[0])['parts'])
        self.assertNotIn('z_limit', hw.base_profile(hw.BASE[1])['parts'])
        self.assertTrue(all(('fc' in parts) == (board in hw.PLUS)
                            for board, _, _, parts in rows if parts))

    def test_false_positives(self):
        panel = check.PLUS[0]
        log = f"""Machine model: Creality K2 Plus
K2SYS /sys/firmware/devicetree/base/compatible creality,k2plus
input: Goodix Capacitive TouchScreen
fb0: sun4i-drmdrmfb
4101000.usb: EHCI Host Controller
4200000.usb: EHCI Host Controller
k2-panel-enabled={panel}
ehci-platform 4200000.usb: new USB bus registered, assigned bus number 4
cdc_acm 4-1.1:1.0: ttyACM0: USB ACM device
2501400.serial: ttyS5 at MMIO 0x2501400
K2SYS /sys/bus/sdio/devices/mmc1:0001:1/modalias sdio:c00v02D0dA9A6
K2SYS /sys/block/mmcblk0/size 524288
dwmac-sun8i 4500000.ethernet:
K2SYS /sys/class/net/eth0/ifindex 3
K2SYS /sys/class/tty/ttyACM0/dev 166:0
K2DEV eMMC read
K2BUS fb rfd0_010_G21-rfd0_000_010
K2DEV complete
"""
        def evaluate(text):
            return hw.assess(text, panel, 'ap6212a-cis', {'fb': (4, 'rfd0_010_G21-rfd0_000_010')},
                             b'K2UART2', b'K2UART3')
        self.assertEqual(evaluate(log), [])
        for old, new in [('creality,k2plus', 'creality,k2pro'), ('A9A6', 'A9BF'), (':1/modalias', ':2/modalias'), ('4-1.1', '2-1.1'),
                         ('000_010', '000_009'), ('K2BUS', 'ignored'), ('eMMC read', 'timeout'),
                         ('complete', 'missing'), ('eth0', 'eth1'), ('ttyS5', 'ttyS1')]:
            self.assertTrue(evaluate(log.replace(old, new)), old)
        self.assertTrue(evaluate(log + 'Kernel panic'))
        self.assertTrue(hw.assess(log, panel, 'none', {}, b'K2UART2', b'K2UART3'))
