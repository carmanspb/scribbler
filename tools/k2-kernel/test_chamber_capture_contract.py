"""Binding of evidence scoped camera rows to raw actual matrix logs."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('chamber_capture_contract',HERE/'chamber-capture-contract.py')
contract=importlib.util.module_from_spec(spec)
spec.loader.exec_module(contract)
FIXTURE=json.loads(contract.FIXTURE.read_text())
MODEL=SimpleNamespace(
    STARTUP='startup-warning',
    CAPTURE_TOTAL=r'PROBE frames=(\d+) clean=(\d+) errors=(\d+) startup_errors=(\d+) sequence_gaps=(\d+)',
    stream_errors=lambda text,*_: ['startup-warning'] if 'flag frame=0' in text else [])
IMAGE='a'*64


def populate(root):
    cases=[]
    for expected in FIXTURE['cases']:
        selectors={key:expected[key] for key in ('model','panel','mode')}
        cases.append(dict(**selectors,host='chamber',status='PASS',startup_warning=False,errors=[]))
        filename=f'{expected["model"]}-{expected["panel"]}-chamber-{expected["mode"]}.log'
        (root/filename).write_text(
            f'[0] Machine model: {expected["kernel_model"]}\n'
            f'[1] k2-panel-enabled={expected["panel"]}\n'
            '[2] ehci-platform 4101000.usb: new USB bus registered, assigned bus number 4\n'
            '[3] uvcvideo 4-1:1.0: Found UVC 1.10 device scribbler camera (1d6b:0102)\n'
            f'H264 {expected["width"]}x{expected["height"]} 1/15\n'
            'PROBE frames=60 clean=60 errors=0 startup_errors=0 sequence_gaps=0\n')
        cases[-1].update(image_sha256=IMAGE,serial_sha256=contract.digest(root/filename))
    return {'sha256':IMAGE,'cases':cases}


class ChamberCaptureContractTests(unittest.TestCase):
    def test_exact_four_receipts_and_wrong_digest_or_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            rows=populate(root)
            result=contract.assess(MODEL,FIXTURE,rows,root,IMAGE)
            self.assertEqual(len(result),4)
            self.assertTrue(all(x['clean_frames']==60 and x['sequence_gaps']==0 for x in result))
            with self.assertRaisesRegex(ValueError,'digest mismatch'):
                contract.assess(MODEL,FIXTURE,rows,root,'b'*64)
            duplicate=copy.deepcopy(rows)
            duplicate['cases'].append(duplicate['cases'][0])
            with self.assertRaisesRegex(ValueError,'duplicate'):
                contract.assess(MODEL,FIXTURE,duplicate,root,IMAGE)
            missing=copy.deepcopy(rows)
            missing['cases'].pop()
            with self.assertRaisesRegex(ValueError,'missing'):
                contract.assess(MODEL,FIXTURE,missing,root,IMAGE)

    def test_real_log_binding_rejects_wrong_identity_and_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            rows=populate(root)
            target=root/'K2-st7701_9bit_mipi_tjc_480_800-chamber-bulk.log'
            good=target.read_text()
            target.write_text(good.replace('1d6b:0102','1d6c:0103'))
            with self.assertRaisesRegex(ValueError,'unbound or mismatched'):
                contract.assess(MODEL,FIXTURE,rows,root,IMAGE)
            rows['cases'][-1]['serial_sha256']=contract.digest(target)
            with self.assertRaisesRegex(ValueError,'synthetic camera identity'):
                contract.assess(MODEL,FIXTURE,rows,root,IMAGE)
            target.write_text(good.replace('Creality K2\n','Creality K2 Pro\n'))
            rows['cases'][-1]['serial_sha256']=contract.digest(target)
            with self.assertRaisesRegex(ValueError,'actual guest model'):
                contract.assess(MODEL,FIXTURE,rows,root,IMAGE)

    def test_matrix_warning_must_match_clean_followup_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            rows=populate(root)
            target=root/'K2-st7701_9bit_mipi_tjc_480_800-chamber-bulk.log'
            good=target.read_text()
            target.write_text(good.replace('PROBE frames=60 clean=60 errors=0 startup_errors=0',
                'flag frame=0 sequence=0 bytes=512 flags=40\n'
                'PROBE frames=61 clean=60 errors=0 startup_errors=1'))
            rows['cases'][-1]['serial_sha256']=contract.digest(target)
            with self.assertRaisesRegex(ValueError,'row and actual capture log disagree'):
                contract.assess(MODEL,FIXTURE,rows,root,IMAGE)
            rows['cases'][-1].update(status='WARN',startup_warning=True)
            result=contract.assess(MODEL,FIXTURE,rows,root,IMAGE)
            self.assertTrue(result[-1]['startup_warning'])
            target.write_text(target.read_text().replace('sequence_gaps=0','sequence_gaps=1'))
            rows['cases'][-1]['serial_sha256']=contract.digest(target)
            with self.assertRaisesRegex(ValueError,'total does not satisfy'):
                contract.assess(MODEL,FIXTURE,rows,root,IMAGE)
