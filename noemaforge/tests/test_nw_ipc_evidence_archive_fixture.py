"""Optional extra real saved archive fixture, executed only when user supplies it."""
from pathlib import Path
import hashlib
import os
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import nw_ipc_execution_bridge as b


class HistoricalArchiveFixture(unittest.TestCase):
    def test_exact_original_archive_and_all_2376_entries(self):
        path = os.environ.get('NW_IPC_SAVED_ARCHIVE')
        if not path:
            self.skipTest('Original private saved ZIP is an optional, external-only fixture')
        p=Path(path)
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),
                         '2a57f7d1de4f2daea06b7d0bc91f8c9e2e5e14dcde18947b3f6e7823cf5e22cb')
        r=b.read_evidence_zip(p)
        self.assertEqual(r['saved_verdict'],'FAIL_B1_B2_B3_B4')
        self.assertEqual(len(r['_expected_inventory']),2376)
        self.assertEqual(r['remaining_calls_legacy_owner_authorization'],{'claude':1,'codex':1})

if __name__=='__main__':unittest.main()
