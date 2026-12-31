import copy
import json
from pathlib import Path
import runpy
import tempfile
import unittest

contract = runpy.run_path(str(Path(__file__).with_name('provisional-storage-contract.py')))


class ProvisionalStorage(unittest.TestCase):
    def profile(self, model):
        return json.loads((contract['FIXTURES']/contract['PROFILES'][model]).read_text())

    def test_pro_remains_source_qualified_slots_with_synthetic_remainder(self):
        profile = self.profile('k2-pro')
        clean = contract['layout_for'](profile, 'clean')
        self.assertTrue(contract['qualified_slots'](clean, profile))
        self.assertEqual(len(clean['partitions']), 8)
        self.assertEqual(clean['partitions'][-1], {'partition': 8, 'start': 1388544,
            'sectors': profile['sectors']-33-1388544, 'label': 'UDISK'})
        wrong = contract['layout_for'](profile, 'wrong-slot')
        self.assertEqual(wrong['partitions'][3]['start'], 92160)
        self.assertFalse(contract['qualified_slots'](wrong, profile))
        ambiguous = contract['layout_for'](profile, 'duplicate-label')
        self.assertEqual(ambiguous['partitions'][2]['label'], 'UDISK')
        self.assertTrue(contract['qualified_slots'](ambiguous, profile))

    def test_base_exact_owner_stock_map_and_slots(self):
        profile = self.profile('k2')
        expected = [
            (1, 73728, 16384, 'boot-resource'), (2, 90112, 2048, 'env'),
            (3, 92160, 2048, 'env-redund'), (4, 94208, 32768, 'bootA'),
            (5, 126976, 32768, 'bootB'), (6, 159744, 614400, 'rootfsA'),
            (7, 774144, 614400, 'rootfsB'), (8, 1388544, 2048, 'dsp0'),
            (9, 1390592, 32768, 'private'), (10, 1423360, 524288, 'rootfs_data'),
            (11, 1947648, 65536, 'rvA'), (12, 2013184, 65536, 'rvB'),
            (13, 2078720, 131072, 'rv_data'), (14, 2209792, 13063775, 'UDISK'),
        ]
        clean = contract['layout_for'](profile, 'clean')
        self.assertEqual(clean['sectors'], 15273600)
        self.assertEqual(profile['sector_bytes'], 512)
        self.assertEqual([(p['partition'], p['start'], p['sectors'], p['label'])
                          for p in clean['partitions']], expected)
        self.assertTrue(contract['qualified_slots'](clean, profile))
        observed = profile['observed_geometry']
        self.assertEqual(observed['stock_disk_dev'], '179:0')
        self.assertEqual([p['stock_dev'] for p in observed['partitions']],
                         [f'179:{i}' for i in range(1, 8)]+[f'259:{i}' for i in range(7)])
        self.assertEqual(observed['partitions'][-1]['stock_filesystem'],
                         {'type': 'ext4', 'block_size': 4096, 'blocks_low': 1632971})
        self.assertEqual(profile['status'], 'provisional')

    def test_base_negative_rows_change_only_intended_partition_and_remain_valid_gpt(self):
        profile = self.profile('k2')
        clean = contract['layout_for'](profile, 'clean')
        wrong = contract['layout_for'](profile, 'wrong-slot')
        ambiguous = contract['layout_for'](profile, 'duplicate-label')
        self.assertEqual(wrong['partitions'][3], {'partition': 4, 'start': 96256,
                                                 'sectors': 30720, 'label': 'bootA'})
        self.assertEqual(wrong['partitions'][:3]+wrong['partitions'][4:],
                         clean['partitions'][:3]+clean['partitions'][4:])
        self.assertFalse(contract['qualified_slots'](wrong, profile))
        self.assertEqual(ambiguous['partitions'][12], dict(clean['partitions'][12], label='UDISK'))
        self.assertEqual(ambiguous['partitions'][:12]+ambiguous['partitions'][13:],
                         clean['partitions'][:12]+clean['partitions'][13:])
        self.assertEqual(sum(p['label']=='UDISK' for p in ambiguous['partitions']), 2)
        self.assertTrue(contract['qualified_slots'](ambiguous, profile))
        for layout in (clean, wrong, ambiguous):
            for a, b in zip(layout['partitions'], layout['partitions'][1:]):
                self.assertLessEqual(a['start']+a['sectors'], b['start'])
            self.assertEqual(layout['partitions'][-1]['start']+layout['partitions'][-1]['sectors'],
                             profile['sectors']-33)

    def test_invalid_observed_map_fails_closed(self):
        profile = self.profile('k2')
        for changes in ({'partition': 5}, {'start': 92160}, {'sectors': 32767}, {'stock_dev': '179:1'}):
            altered = copy.deepcopy(profile)
            altered['observed_geometry']['partitions'][3].update(changes)
            with self.assertRaises(ValueError):
                contract['observed_layout'](altered)

    def test_guest_device_numbers_are_read_and_reported_not_assumed_stock(self):
        profile = self.profile('k2')
        fields = [f'K2_STORAGE dev partition={i} value=179:{i}' for i in range(1, 15)]
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory)/'geometry.log'
            header = 'K2_STORAGE disk-dev=179:0 logical=512\n'
            log.write_text(header+'\n'.join(fields)+'\n')
            receipt = contract['guest_device_evidence'](log, profile)
            self.assertEqual(receipt['guest_partition_dev']['14'], '179:14')
            self.assertEqual(receipt['stock_partition_dev']['14'], '259:6')
            self.assertFalse(receipt['device_numbers_match_stock'])
            for rows in (fields[:-1], fields+[fields[0]], [x.replace('179:14', '179:1') for x in fields]):
                log.write_text(header+'\n'.join(rows)+'\n')
                with self.assertRaises(RuntimeError):
                    contract['guest_device_evidence'](log, profile)
            log.write_text(header.replace('512', '4096')+'\n'.join(fields)+'\n')
            with self.assertRaises(RuntimeError):
                contract['guest_device_evidence'](log, profile)


if __name__ == '__main__':
    unittest.main()
