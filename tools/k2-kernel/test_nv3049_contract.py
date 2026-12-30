"""A rejected initialization must produce genuinely black sampled pixels."""
from pathlib import Path
import runpy
import unittest

contract = runpy.run_path(str(Path(__file__).with_name('nv3049-contract.py')))


class NV3049NegativeTests(unittest.TestCase):
    def test_black_pixels_required_at_targets_and_outside(self):
        check = contract['black_targets']
        black = dict(pixel=(0, 0, 0), outside=(0, 0, 0), visible=False)
        self.assertTrue(check({'targets': [black] * 5}))
        self.assertFalse(check({'targets': []}))
        for field in ('pixel', 'outside'):
            for color in ((255, 255, 255), (255, 0, 0), (0, 1, 0)):
                nonblack = dict(black, **{field: color})
                self.assertFalse(check({'targets': [black] * 4 + [nonblack]}))


if __name__ == '__main__':
    unittest.main()
