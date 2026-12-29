import json
from pathlib import Path
import runpy
import unittest

contract = runpy.run_path(str(Path(__file__).with_name('provisional-storage-contract.py')))


class ProvisionalStorage(unittest.TestCase):
    def test_independent_slot_contract_and_synthetic_size(self):
        for model, fname in contract['PROFILES'].items():
            profile = json.loads((contract['FIXTURES']/fname).read_text())
            clean = contract['layout_for'](profile, 'clean')
            self.assertTrue(contract['qualified_slots'](clean, profile))
            self.assertEqual(len(clean['partitions']), 8)
            self.assertEqual(clean['partitions'][-1]['start'] + clean['partitions'][-1]['sectors'], profile['sectors']-33)
            wrong = contract['layout_for'](profile, 'wrong-slot')
            self.assertFalse(contract['qualified_slots'](wrong, profile))
            ambiguous = contract['layout_for'](profile, 'duplicate-label')
            self.assertEqual(sum(p['label']=='UDISK' for p in ambiguous['partitions']), 2)
            self.assertTrue(contract['qualified_slots'](ambiguous, profile))


if __name__ == '__main__':
    unittest.main()
