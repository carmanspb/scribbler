import unittest
from pathlib import Path
import tempfile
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
                      if r.get('guest') and r['printer'].get('board') == board}
            self.assertTrue(required <= actual)
        base = [r for r in rows if r.get('guest') and r['guest']['base_kernel']]
        self.assertEqual({r['printer']['hardware_structure'] for r in base}, {'0', '1'})
        self.assertTrue(all(r['guest']['board'] in hardware.BASE for r in base))

    def test_strict_rgb_profiles_are_discovered(self):
        rows = {r['fixture_id']: r for r in provisional.profiles()}
        for variant in ('dc', 'tjc', 'lc', 'lc6'):
            row = rows[f'f008-st7701-spi-{variant}']
            self.assertEqual(row['guest']['contract'], 'st7701-rgb')
            self.assertEqual(row['guest']['variant'], variant)
            self.assertEqual(row['guest']['panel'], row['panel_selector'])

    def test_unbound_tls_is_explicitly_untested(self):
        row = next(r for r in provisional.profiles() if 'tlsc6x' in r['fixture_id'])
        self.assertNotIn('guest', row)
        with mock.patch.object(hardware, 'run', side_effect=AssertionError):
            result = provisional.test_case(None, None, None, row)
        self.assertEqual(result['status'], 'NOT TESTED')

    def test_storage_profiles_discovered_and_executed_by_dispatch(self):
        rows = [row for row in provisional.profiles() if provisional.is_storage(row)]
        self.assertEqual({row['fixture_id'] for row in rows}, {
            'f012-dv4032-provisional-storage', 'f021-dg4008-provisional-storage'})
        self.assertEqual({row['model'] for row in rows}, {'k2-pro', 'k2'})
        for row in rows:
            self.assertIn('hardware_structure', row['printer'])
            self.assertIn('report', row['physical_evidence'])
            self.assertIn('limits', row['physical_evidence'])
        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp)
            for row in rows:
                cases = [{'case': case, 'udisk': status, 'image_sha256': 'test',
                          'read_only_ranges_unchanged': True}
                         for case, status in (('clean', 'mounted-read-only'),
                             ('wrong-slot', 'not-run-invalid-slot-geometry'),
                             ('duplicate-label', 'read-only-mount-failed'))]
                with mock.patch.object(provisional, 'storage_runner', return_value={
                    'run_profile': mock.Mock(return_value=cases)}) as factory:
                    result = provisional.test_case(None, 'qemu', logs, row,
                                                   storage_inputs='inputs')
                self.assertEqual(result['status'], 'PASS (emulated)')
                run = factory.return_value['run_profile']
                run.assert_called_once_with('qemu', 'inputs', logs/row['fixture_id'], row, None)
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(provisional, 'storage_runner', return_value={
                    'run_profile': mock.Mock(return_value=cases[:1])}):
                result = provisional.test_case(None, 'qemu', Path(tmp), rows[0],
                                               storage_inputs='inputs')
            self.assertEqual(result['status'], 'FAIL')
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(provisional, 'storage_runner', return_value={
                    'run_profile': mock.Mock(side_effect=RuntimeError('guest rejected'))}):
                result = provisional.test_case(None, 'qemu', Path(tmp), rows[0],
                                               storage_inputs='inputs')
            self.assertEqual(result['status'], 'FAIL')

    def test_wrong_base_model_cannot_pass(self):
        panel = 'st7701_9bit_mipi_tjc_480_800'
        log = 'Machine model: Creality K2 Pro\n'
        errors = hardware.assess(log, panel, 'aic8800dc', {}, b'', b'', base_kernel=True)
        self.assertIn('Machine model: Creality K2', errors)
