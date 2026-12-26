"""Check the generated K2 Plus machine description without firmware."""

import json
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent


class ProfileTest(unittest.TestCase):
    def test_nozzle_bus_and_probe(self):
        output = subprocess.check_output([sys.executable, str(HERE / "profile.py")])
        board = json.loads(output)
        main, nozzle = board["mcus"]
        self.assertNotIn("behind", main)
        self.assertEqual(nozzle["name"], "nozzle")
        self.assertIn("drive 81", nozzle["behind"].splitlines())
        self.assertEqual(board["wire"], {"0": "0:PC7", "1": "1:PA15"})
        gauge, = board["gauges"]
        self.assertTrue(gauge["cs1237"])
        self.assertEqual((gauge["clock"], gauge["data"]), ("1:PB13", "1:PB14"))
        self.assertEqual(board["z_limits"], {
            "0": "0:PA15", "1": "0:PA8", "at": 350, "high": False,
        })


if __name__ == "__main__":
    unittest.main()
