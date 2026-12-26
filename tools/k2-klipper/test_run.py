"""Offline checks for the lifecycle verdict, independent of firmware and QEMU."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import run


class Lifecycle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(tmp.name)
        Path('gcodes').mkdir()
        Path('link.log').write_text('0 0\n1 0\n0 74\n2 74\n')
        self.mesh = [[0.] * 11 for _ in range(11)]
        self.cancel_target = 0

    def states(self):
        for phase, slot in [('printing', 0), ('printing', 1), ('paused', 1),
                            ('printing', 1), ('cancelled', 1)]:
            target = self.cancel_target if phase == 'cancelled' else 210
            yield dict(print_stats=dict(state=phase), box=dict(loaded_slot=slot),
                       pause_resume=dict(is_paused=phase == 'paused'),
                       virtual_sdcard=dict(is_active=phase == 'printing'),
                       heater_bed=dict(target=50 if phase != 'cancelled' else 0, temperature=50),
                       extruder=dict(target=target, temperature=210),
                       toolhead=dict(homed_axes='xyz'), bed_mesh=dict(probed_matrix=self.mesh),
                       gcode_move=dict(gcode_position=[185, 185, 12, 1]))

    def replay(self):
        with patch.object(run, 'startup'), patch.object(run.time, 'sleep'), \
                patch.object(run, 'sample', side_effect=self.states()), \
                patch.object(run, 'command') as command:
            run.exercise({})
            return [call.args[0] for call in command.call_args_list]

    def test_job(self):
        self.assertEqual(self.replay(), ['BOX_PRINT_MAP MAP=0:0,1:1',
                         'SDCARD_PRINT_FILE FILENAME=print.gcode', 'RESUME',
                         'M400', 'CANCEL_PRINT', 'M400'])

    def test_missing_probe_row(self):
        self.mesh.pop()
        with self.assertRaisesRegex(RuntimeError, 'mesh'):
            self.replay()

    def test_missing_unload(self):
        Path('link.log').write_text('0 0\n1 0\n2 74\n')
        with self.assertRaisesRegex(RuntimeError, 'sensor'):
            self.replay()

    def test_heater_left_on(self):
        self.cancel_target = 210
        with self.assertRaisesRegex(RuntimeError, 'cancellation'):
            self.replay()


if __name__ == '__main__':
    unittest.main()
