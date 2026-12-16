"""Actual scratch SQLite with simulated Win32 handles, no native ACL evidence."""
from contextlib import contextmanager, closing
from dataclasses import replace
import ctypes as C
from pathlib import Path, PureWindowsPath
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import nw_retained_collector as c
import nw_rollback_snapshot as s
import windows_canonical_db_guard as g
import windows_claim_guard as cg
from test_windows_canonical_db_guard import Fake, ROOT, OWNER, DIR, FILE, PIN
from test_nw_rollback_snapshot import LEASE, EVENT, event, claim

LEDGER_ROOT = PureWindowsPath(r'C:\protected\ledger')
CLAIM_ROOT = PureWindowsPath(r'C:\protected\claims')
LEDGER = LEDGER_ROOT/c.LEDGER
PINS = c.CollectorPins(PIN, c.LedgerPin(str(LEDGER_ROOT), OWNER, 123, 7, 8),
                       cg.ClaimPin(str(CLAIM_ROOT), OWNER, 123, 9))


class NativeFixture(Fake):
    def __init__(self):
        super().__init__(); self.sidecars()
        for path, index, directory in ((LEDGER_ROOT, 7, True), (LEDGER, 8, False),
                                       (CLAIM_ROOT, 9, True)):
            self.paths[path] = g.Identity(123, index, directory)
            self.desc[path] = DIR if directory else FILE
        self.contents = {LEDGER: event(1, '0'*64)[1]}
        self.add_claim('first', 10); self.add_claim('second', 11)
        self.reads = []; self.enumerations = 0
        self.on_names = lambda: None
        self.on_read = lambda path: None

    def add_claim(self, name, index):
        filename, raw = claim(name)
        path = CLAIM_ROOT/filename
        self.paths[path] = g.Identity(123, index, False); self.desc[path] = FILE
        self.contents[path] = raw

    @contextmanager
    def open_claim(self, path):
        with self.open(path, directory=False) as handle:
            yield handle

    def size(self, handle):
        return len(self.contents[self.opened[handle][0]])

    def read_exact(self, handle, expected, limit):
        path = self.opened[handle][0]
        self.on_read(path)
        raw = self.contents[path]
        c.need(len(raw) == expected and expected <= limit, 'COLLECTOR_SIZE_DRIFT')
        self.reads.append((path, handle))
        return raw

    def names(self, root):
        self.enumerations += 1
        self.on_names()
        return tuple(path.name for path in self.paths if path.parent == root)


class CollectorTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        self.db_path = Path(td.name)/'pipeline_registry.sqlite'
        self.db = sqlite3.connect(self.db_path, isolation_level=None); self.addCleanup(self.db.close)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute(LEASE); self.db.execute(EVENT)
        self.native = NativeFixture()
        self.barriers = 0; self.allow = True

    def barrier(self):
        self.barriers += 1
        return self.allow

    @contextmanager
    def open_db(self, path):
        self.assertEqual(path, ROOT/g.DB)
        # Actual SQLite read-only connection; the Windows path/handle pin is
        # exercised separately by the native fixture. No Windows claim here.
        with closing(sqlite3.connect(self.db_path.as_uri()+'?mode=ro', uri=True,
                                     isolation_level=None)) as conn:
            conn.execute('PRAGMA query_only=ON')
            yield conn

    def capture(self):
        try:
            return c._capture(PINS, self.native, self.barrier, self.open_db)
        finally:
            self.assertFalse(self.native.opened)
            self.assertEqual(len(self.native.closes), len(set(self.native.closes)))

    def expected(self):
        self.db.execute('BEGIN')
        try:
            return s.collect(self.db, ledger_bytes=self.native.contents[LEDGER],
                claims=tuple((p.name, raw) for p, raw in self.native.contents.items() if p.parent == CLAIM_ROOT))
        finally:
            self.db.execute('ROLLBACK')

    def code(self, code, fn=None):
        with self.assertRaisesRegex(ValueError, code):
            (fn or self.capture)()

    def test_exact_snapshot_and_all_files_retained(self):
        original = self.expected()
        real_collect = s.collect
        def observe(conn, **kw):
            opened = [p for p, _ in self.native.opened.values()]
            self.assertIn(LEDGER, opened)
            self.assertIn(CLAIM_ROOT/'first.claim.json', opened)
            self.assertIn(CLAIM_ROOT/'second.claim.json', opened)
            self.assertEqual(conn.execute('PRAGMA query_only').fetchone(), (1,))
            return real_collect(conn, **kw)
        with patch.object(s, 'collect', side_effect=observe):
            self.assertEqual(self.capture(), original)
        self.assertGreaterEqual(self.barriers, 4)
        self.assertEqual(len(self.native.reads), 9)  # initial, retained, reopened
        self.assertEqual(self.native.enumerations, 3)

    def test_empty_existing_ledger_allowed(self):
        self.native.contents[LEDGER] = b''
        self.assertEqual(self.capture(), self.expected())

    def test_missing_ledger_does_not_create(self):
        del self.native.paths[LEDGER]
        self.code('DB_GUARD_OPEN_2')
        self.assertNotIn(LEDGER, self.native.paths)

    def test_wrong_ledger_file_identity(self):
        self.native.paths[LEDGER] = g.Identity(123, 88, False)
        self.code('COLLECTOR_FILE_PIN_DRIFT')

    def test_unexpected_and_duplicate_names_refused(self):
        for names in (('unrelated.txt',), ('../first.claim.json',),
                      ('first.claim.json', 'first.claim.json'), ('FIRST.claim.json',)):
            with self.subTest(names=names), patch.object(self.native, 'names', return_value=names):
                self.code('COLLECTOR_CLAIM_NAMES')

    def test_inventory_addition_during_collection(self):
        def change():
            if self.native.enumerations == 2:
                self.native.add_claim('new', 12)
        self.native.on_names = change
        self.code('COLLECTOR_INVENTORY_DRIFT')

    def test_inventory_removal_during_collection(self):
        def change():
            if self.native.enumerations == 3:
                del self.native.paths[CLAIM_ROOT/'first.claim.json']
        self.native.on_names = change
        self.code('COLLECTOR_INVENTORY_DRIFT')

    def test_file_identity_alias_refused(self):
        self.native.paths[CLAIM_ROOT/'second.claim.json'] = self.native.paths[CLAIM_ROOT/'first.claim.json']
        self.code('COLLECTOR_FILE_ALIAS')

    def test_same_size_content_drift(self):
        def change(path):
            if path == LEDGER and len(self.native.reads) >= 3:
                self.native.contents[path] = self.native.contents[path].replace(b'REGISTER', b'RESUME  ')
        self.native.on_read = change
        self.code('COLLECTOR_CONTENT_DRIFT')

    def test_name_to_handle_drift(self):
        def change():
            if self.native.enumerations == 2:
                self.native.paths[LEDGER] = g.Identity(123, 88, False)
        self.native.on_names = change
        self.code('COLLECTOR_FILE_IDENTITY_DRIFT')

    def test_claim_acl_drift(self):
        def change():
            if self.native.enumerations == 2:
                self.native.desc[CLAIM_ROOT/'first.claim.json'] = replace(FILE, dacl=())
        self.native.on_names = change
        self.code('DB_GUARD_DACL_DRIFT')

    def test_size_bound(self):
        with patch.object(s, 'MAX_STATE_BYTES', 1):
            self.code('COLLECTOR_FILE_SIZE')
        with patch.object(s, 'MAX_CLAIM_BYTES', 1):
            self.code('COLLECTOR_FILE_SIZE')

    def test_bad_ledger_chain_and_claim_format(self):
        original = self.native.contents[LEDGER]
        self.native.contents[LEDGER] = original[:-1]
        self.code('SNAPSHOT_LEDGER_SIZE_OR_TORN')
        self.native.contents[LEDGER] = original
        self.native.contents[CLAIM_ROOT/'first.claim.json'] = b'{}\n'
        self.code('SNAPSHOT_CLAIM_RECORD')

    def test_barrier_initial_and_late_loss(self):
        self.allow = False
        self.code('COLLECTOR_BARRIER_REQUIRED')
        self.allow = True
        def change(path):
            if len(self.native.reads) >= 3:
                self.allow = False
        self.native.on_read = change
        self.code('COLLECTOR_BARRIER_REQUIRED')

    def test_wal_sidecar_identity_drift(self):
        def change():
            if self.native.enumerations == 1:
                self.native.paths[ROOT/g.SHM] = g.Identity(123, 99, False)
        self.native.on_names = change
        self.code('DB_GUARD_SIDECAR_DRIFT')

    def test_missing_sidecars_refuse_before_reader(self):
        del self.native.paths[ROOT/g.WAL]
        del self.native.paths[ROOT/g.SHM]
        with patch.object(self, 'open_db', side_effect=AssertionError('must not open reader')) as open_db:
            self.code('DB_GUARD_OPEN_2')
            open_db.assert_not_called()

    def test_writable_db_connection_refused(self):
        @contextmanager
        def writable(path):
            yield self.db
        self.open_db = writable
        self.code('COLLECTOR_DATABASE_READ_ONLY')

    def test_suppressed_db_error_not_success(self):
        original = self.open_db
        @contextmanager
        def suppress(path):
            try:
                with original(path) as conn:
                    yield conn
            except ValueError:
                pass
        self.open_db = suppress
        def change():
            if self.native.enumerations == 2:
                self.native.add_claim('new', 12)
        self.native.on_names = change
        self.code('COLLECTOR_SCOPE_SUPPRESSED')

    def test_pin_scope_and_owner(self):
        for pins in (dict(ledger=replace(PINS.ledger, directory=str(ROOT/'nested'))),
                     dict(claims=replace(PINS.claims, owner='S-1-5-21-1-2-3-1002')),
                     dict(ledger=replace(PINS.ledger, file_index=PIN.file_index))):
            with self.assertRaises(ValueError):
                replace(PINS, **pins)

    def test_sticky_fault(self):
        collector = c.WindowsRetainedCollector(pins=PINS, verify_barrier=self.barrier)
        with patch.object(c, '_NativeCollector', return_value=self.native), patch.object(c, '_read_only_db', self.open_db):
            self.allow = False
            self.code('COLLECTOR_BARRIER_REQUIRED', collector)
            self.allow = True
            self.code('COLLECTOR_UNAVAILABLE', collector)
        self.assertFalse(self.native.opened)

    def test_non_windows_refusal(self):
        collector = c.WindowsRetainedCollector(pins=PINS, verify_barrier=self.barrier)
        with patch.object(g.sys, 'platform', 'linux'):
            self.code('DB_GUARD_WINDOWS64_REQUIRED', collector)


class BoundedReadTests(unittest.TestCase):
    """Exercise the new byte-reading algorithm with synthetic Win32 calls."""
    def native(self, raw, *, short=None, sizes=None):
        n = object.__new__(c._NativeCollector)
        n.D = C.c_uint32
        n.size = lambda handle: len(raw) if sizes is None else next(sizes)
        position = [0]; calls = []
        def seek(handle, offset, result, mode):
            position[0] = offset
            C.cast(result, C.POINTER(C.c_int64)).contents.value = offset
            return 1
        def read(handle, buf, count, received, overlap):
            calls.append(count)
            actual = min(count, len(raw)-position[0])
            if short is not None:
                actual = min(actual, short)
            C.memmove(buf, raw[position[0]:position[0]+actual], actual)
            position[0] += actual
            C.cast(received, C.POINTER(C.c_uint32)).contents.value = actual
            return 1
        n.SetFilePointerEx = seek; n.ReadFile = read
        n.check = lambda fn, *args: fn(*args)
        return n, calls

    def test_multiple_chunks_and_short_reads(self):
        raw = bytes(range(256))*600
        n, calls = self.native(raw, short=31000)
        self.assertEqual(n.read_exact(1, len(raw), len(raw)), raw)
        self.assertGreater(len(calls), 2)
        self.assertLessEqual(max(calls), c._CHUNK)

    def test_zero_before_end_and_size_drift(self):
        n, _ = self.native(b'abc', short=0)
        with self.assertRaisesRegex(ValueError, 'COLLECTOR_READ_SIZE'):
            n.read_exact(1, 3, 10)
        n, _ = self.native(b'abc', sizes=iter((3, 4)))
        with self.assertRaisesRegex(ValueError, 'COLLECTOR_SIZE_DRIFT'):
            n.read_exact(1, 3, 10)

    def test_empty_and_bound(self):
        n, calls = self.native(b'')
        self.assertEqual(n.read_exact(1, 0, 0), b'')
        self.assertEqual(calls, [])
        with self.assertRaisesRegex(ValueError, 'COLLECTOR_FILE_SIZE'):
            n.read_exact(1, 1, 0)


if __name__ == '__main__':
    unittest.main()
