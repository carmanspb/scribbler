import unittest
from unittest import mock

import hardware
import provisional


class Provisional(unittest.TestCase):
    def test_profile_coverage(self):
        rows = list(provisional.profiles())
        self.assertEqual(len({row['fixture_id'] for row in rows}), len(rows))
        self.assertTrue(all(r['status'] == 'provisional' for r in rows))
        plus = [r for r in rows if r['printer']['factory_model'] == 'F008']
        for board in ('CR0CN240110C10', 'CR0CN240319C14'):
            required = {'st7701_9bit_spi_'+suffix+'_480_800'
                        for suffix in ('tjc', 'tjc_lc', 'tjc_lc6')}
            actual = {r['guest']['panel'] for r in plus
                      if r.get('guest') and r['printer']['board'] == board}
            self.assertTrue(required <= actual)
        base = [r for r in rows if r.get('guest') and r['guest']['base_kernel']]
        self.assertEqual({r['printer']['hardware_structure'] for r in base}, {'0', '1'})
        self.assertTrue(all(r['guest']['board'] in hardware.BASE for r in base))

    def test_unbound_tls_is_explicitly_untested(self):
        row = next(r for r in provisional.profiles() if 'tlsc6x' in r['fixture_id'])
        self.assertNotIn('guest', row)
        with mock.patch.object(hardware, 'run', side_effect=AssertionError):
            result = provisional.test_case(None, None, None, row)
        self.assertEqual(result['status'], 'NOT TESTED')

    def test_wrong_base_model_cannot_pass(self):
        panel = 'st7701_9bit_mipi_tjc_480_800'
        log = 'Machine model: Creality K2 Pro\n'
        errors = hardware.assess(log, panel, 'aic8800dc', {}, b'', b'', base_kernel=True)
        self.assertIn('Machine model: Creality K2', errors)
