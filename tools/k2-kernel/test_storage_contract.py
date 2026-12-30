"""Sparse storage evidence guards and exact factory geometry."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('storage_contract', HERE/'storage-contract.py')
contract = importlib.util.module_from_spec(spec)
spec.loader.exec_module(contract)


class StorageContractTests(unittest.TestCase):
    def test_exact_layout(self):
        layout=contract.geom('clean')
        self.assertEqual(layout['sectors'],61071360)
        self.assertEqual(len(layout['partitions']),14)
        starts=[p['start'] for p in layout['partitions']]
        self.assertEqual(starts,sorted(starts))
        self.assertEqual(layout['partitions'][-1]['label'],'UDISK')
        self.assertEqual(layout['partitions'][-1]['start']+
                         layout['partitions'][-1]['sectors'],layout['sectors']-33)
        self.assertEqual(sum(p['label']=='UDISK' for p in
                             contract.geom('duplicate-label')['partitions']),2)

    def test_sparse_signature_detects_new_extent_and_mutated_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'sparse'
            with path.open('wb') as f:
                f.truncate(16*1024*1024)
                f.seek(1024*1024)
                f.write(b'fixture')
            before=contract.signature(path,0,path.stat().st_size)
            self.assertLess(before['allocated_bytes_hashed'],path.stat().st_size)
            with path.open('r+b') as f:
                f.seek(1024*1024)
                f.write(b'changed')
            self.assertNotEqual(before,contract.signature(path,0,path.stat().st_size))
            current=contract.signature(path,0,path.stat().st_size)
            with path.open('r+b') as f:
                f.seek(8*1024*1024)
                f.write(b'\0'*4096)
            self.assertNotEqual(current,contract.signature(path,0,path.stat().st_size))
