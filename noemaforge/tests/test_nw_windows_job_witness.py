"""Pure policy, ownership/lifecycle and ABI checks; no native Windows claims."""
from dataclasses import replace
import ctypes as C
from pathlib import Path
import sys
import unittest
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nw_windows_job_witness as w

OWNER = 'S-1-5-21-1-2-3-4'
PACKAGE = 'S-1-15-2-1-2-3-4-5-6-7'
IMAGE = r'C:\NW\bin\claude.exe'
EXPECTED = w.ExpectedRoot(123, OWNER, PACKAGE, IMAGE, ())
ROOT = w.RootObservation(123, 456, OWNER, PACKAGE, IMAGE, (), True, True, False, True, True)
JOB = w.JobObservation(w.JOB_FLAGS, 8, 2 * 1024**3, 1, 1, 0, (123,))
DRAINED = replace(JOB, total=3, active=0, limit_terminated=0, pids=())


class FakeNative:
    def __init__(self):
        self.observed_root = ROOT; self.observed_job = JOB
        self.is_alive = True; self.ident = (123, 456); self.code = 0
        self.duplicated = []; self.closed = []; self.fail_duplicate = None
        self.fail_close = None; self.seen = []

    def duplicate(self, h):
        if h == self.fail_duplicate: raise ValueError('duplicate failed')
        self.duplicated.append(h); return h + 100

    def close(self, h):
        self.closed.append(h)
        if h == self.fail_close: raise ValueError('close failed')

    def root(self, p, j):
        self.seen.append(('root', p, j)); return self.observed_root

    def job(self, j):
        self.seen.append(('job', j)); return self.observed_job

    def alive(self, p): return self.is_alive
    def identity(self, p): return self.ident
    def exit_code(self, p): return self.code


class PolicyTests(unittest.TestCase):
    def test_exact_fresh_root(self):
        w._validate_root(EXPECTED, ROOT, JOB)

    def test_root_drift(self):
        for changed in (dict(pid=124), dict(creation_ticks=0), dict(owner_sid=PACKAGE),
                        dict(package_sid=OWNER), dict(image=r'C:\other.exe'),
                        dict(capabilities=w.INTERNET), dict(low_integrity=False),
                        dict(appcontainer=False), dict(elevated=True), dict(in_job=False),
                        dict(alive=False), dict(low_integrity=1)):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                w._validate_root(EXPECTED, replace(ROOT, **changed), JOB)

    def test_capability_exact(self):
        expect = replace(EXPECTED, capabilities=w.INTERNET)
        w._validate_root(expect, replace(ROOT, capabilities=w.INTERNET), JOB)
        for caps in ((), (('S-1-15-3-1', 0),), (('S-1-15-3-2',4),)):
            with self.assertRaises(ValueError):
                w._validate_root(expect, replace(ROOT, capabilities=caps), JOB)

    def test_invalid_expected(self):
        for changed in (dict(pid=True), dict(pid=0), dict(pid=2**32), dict(owner_sid='S-1-5-18'),
                        dict(package_sid='S-1-15-2-1-2-3-4-5-6-07'), dict(image=r'C:\NW\..\x.exe'),
                        dict(image=r'\\server\share\x.exe'), dict(image=r'C:\x.exe:alt'),
                        dict(capabilities=(('S-1-15-3-2',4),)), dict(capabilities=[]),
                        dict(process_limit=9), dict(job_memory=0)):
            with self.subTest(changed=changed), self.assertRaises(ValueError): replace(EXPECTED, **changed)

    def test_exact_job_limits(self):
        for changed in (dict(flags=JOB.flags|0x800), dict(flags=JOB.flags & ~0x2000),
                        dict(process_limit=9), dict(job_memory=JOB.job_memory+1)):
            with self.assertRaisesRegex(ValueError,'JOB_WITNESS_LIMIT_DRIFT'):
                w._validate_root(EXPECTED, ROOT, replace(JOB, **changed))

    def test_fresh_job_only(self):
        for changed in (dict(total=2, active=2, pids=(123,124)), dict(total=2, limit_terminated=1),
                        dict(pids=(124,)), dict(active=0,pids=(),limit_terminated=1)):
            with self.assertRaisesRegex(ValueError,'JOB_WITNESS_NOT_FRESH_SINGLE_ROOT'):
                w._validate_root(EXPECTED, ROOT, replace(JOB, **changed))

    def test_accounting_ambiguity(self):
        for changed in (dict(total=0), dict(limit_terminated=2), dict(pids=(123,123),active=2,total=2),
                        dict(active=-1), dict(pids=(True,)), dict(pids=[])):
            with self.assertRaisesRegex(ValueError,'JOB_WITNESS_ACCOUNTING_DRIFT'):
                w._validate_root(EXPECTED, ROOT, replace(JOB, **changed))

    def test_expected_case_insensitive_windows_path(self):
        w._validate_root(EXPECTED, replace(ROOT,image=IMAGE.lower()), JOB)

    def test_windows64_abi_layout(self):
        self.assertEqual(C.sizeof(w._Extended),144)
        self.assertEqual(C.sizeof(w._Accounting),48)
        self.assertEqual(C.sizeof(w._SidAttr),16)
        self.assertEqual(w._ProcessList.pids.offset,8)
        self.assertEqual(C.sizeof(w._ProcessList),72)
        self.assertEqual(w._Basic.flags.offset,16)
        self.assertEqual(w._Extended.job_memory.offset,120)

    def test_token_sid_bounds_and_decode(self):
        raw=b'\x01\x01'+(5).to_bytes(6,'big')+(18).to_bytes(4,'little')
        buf=C.create_string_buffer(raw,len(raw)); ptr=C.addressof(buf)
        self.assertEqual(w._Native._sid_from(buf,ptr),'S-1-5-18')
        for bad in (None,ptr-1,ptr+5):
            with self.assertRaises(ValueError): w._Native._sid_from(buf,bad)
        buf[1]=b'\x0f'
        with self.assertRaises(ValueError): w._Native._sid_from(buf,ptr)

    def test_non_windows_fails_closed(self):
        with mock.patch.object(w.sys,'platform','linux'):
            with self.assertRaisesRegex(ValueError,'JOB_WITNESS_WINDOWS64_REQUIRED'):
                w.retain_root_job(expected=EXPECTED,process_handle=10,job_handle=20)


class LifecycleTests(unittest.TestCase):
    def make(self):
        n=FakeNative(); x=w._Witness(n,EXPECTED,10,20); self.addCleanup(x.close)
        return n,x

    def test_owns_duplicates_not_borrowed_handles(self):
        n,x=self.make()
        self.assertEqual(n.duplicated,[10,20]); self.assertIn(('root',110,120),n.seen)
        x.close(); x.close(); self.assertEqual(n.closed,[120,110])

    def test_second_duplicate_failure_closes_first(self):
        n=FakeNative();n.fail_duplicate=20
        with self.assertRaisesRegex(ValueError,'duplicate failed'):w._Witness(n,EXPECTED,10,20)
        self.assertEqual(n.closed,[110])

    def test_initial_observation_failure_closes_both(self):
        n=FakeNative();n.observed_job=replace(JOB,flags=0)
        with self.assertRaisesRegex(ValueError,'JOB_WITNESS_LIMIT_DRIFT'):w._Witness(n,EXPECTED,10,20)
        self.assertEqual(n.closed,[120,110])

    def test_handle_values_required(self):
        for p,j in ((0,20),(True,20),(10,10),(10,2**64-1)):
            n=FakeNative()
            with self.assertRaisesRegex(ValueError,'JOB_WITNESS_HANDLES_REQUIRED'):w._Witness(n,EXPECTED,p,j)
            self.assertEqual(n.duplicated,[])

    def test_reobserve_root_identity(self):
        n,x=self.make(); self.assertEqual(x.observe_before_resume(),ROOT)
        n.observed_root=replace(ROOT,creation_ticks=457); n.ident=(123,457)
        with self.assertRaisesRegex(ValueError,'JOB_WITNESS_ROOT_CHANGED'):x.observe_before_resume()

    def test_reobserve_job_policy(self):
        n,x=self.make();n.observed_job=replace(JOB,flags=0)
        with self.assertRaisesRegex(ValueError,'JOB_WITNESS_LIMIT_DRIFT'):x.observe_before_resume()

    def test_drained_uses_actual_root_and_job(self):
        n,x=self.make();n.is_alive=False;n.observed_job=DRAINED;n.code=17
        result=x.observe_drained(); self.assertEqual(result,w.DrainObservation(123,456,17,3,3))
        self.assertNotIn('PASS',result.status); self.assertIn('NO_DISPATCH',result.status)
        with self.assertRaisesRegex(ValueError,'JOB_WITNESS_DRAINED'):x.observe_drained()

    def test_normal_single_exit_zero_win32_limit_terminations(self):
        n,x=self.make();n.is_alive=False;n.observed_job=replace(DRAINED,total=1)
        self.assertEqual(x.observe_drained(),w.DrainObservation(123,456,0,1,1))

    def test_limit_violation_not_clean_drain(self):
        n,x=self.make();n.is_alive=False;n.observed_job=replace(DRAINED,limit_terminated=1)
        with self.assertRaisesRegex(ValueError,'JOB_WITNESS_DRAIN_UNPROVEN'):x.observe_drained()

    def test_active_root_even_if_job_empty_rejected(self):
        n,x=self.make();n.observed_job=DRAINED
        with self.assertRaisesRegex(ValueError,'JOB_WITNESS_ROOT_EXIT_UNPROVEN'):x.observe_drained()

    def test_dead_root_with_live_child_rejected(self):
        n,x=self.make();n.is_alive=False;n.observed_job=replace(JOB,total=2,limit_terminated=0,pids=(124,))
        with self.assertRaisesRegex(ValueError,'JOB_WITNESS_DRAIN_UNPROVEN'):x.observe_drained()

    def test_dead_root_wrong_identity_rejected(self):
        n,x=self.make();n.is_alive=False;n.ident=(123,457);n.observed_job=DRAINED
        with self.assertRaisesRegex(ValueError,'JOB_WITNESS_ROOT_EXIT_UNPROVEN'):x.observe_drained()

    def test_inconsistent_drain_snapshots_rejected(self):
        n,x=self.make();n.is_alive=False
        with mock.patch.object(n,'job',side_effect=[DRAINED,replace(DRAINED,total=4)]):
            with self.assertRaisesRegex(ValueError,'JOB_WITNESS_DRAIN_UNPROVEN'):x.observe_drained()

    def test_empty_new_job_is_not_drain(self):
        n,x=self.make();n.is_alive=False;n.observed_job=replace(DRAINED,total=0,limit_terminated=0)
        with self.assertRaisesRegex(ValueError,'JOB_WITNESS_DRAIN_UNPROVEN'):x.observe_drained()

    def test_root_exit_code_259_valid_if_signaled(self):
        n,x=self.make();n.is_alive=False;n.observed_job=DRAINED;n.code=259
        self.assertEqual(x.observe_drained().exit_code,259)

    def test_bad_exit_code_rejected(self):
        n,x=self.make();n.is_alive=False;n.observed_job=DRAINED;n.code=-1
        with self.assertRaisesRegex(ValueError,'JOB_WITNESS_DRAIN_UNPROVEN'):x.observe_drained()

    def test_no_observation_after_close(self):
        _,x=self.make();x.close()
        with self.assertRaisesRegex(ValueError,'JOB_WITNESS_CLOSED'):x.observe_drained()

    def test_close_failure_not_silently_ignored(self):
        n,x=self.make();n.fail_close=120
        with self.assertRaisesRegex(ValueError,'close failed'):x.close()
        self.assertEqual(n.closed,[120,110]);n.fail_close=None;x.close()
        self.assertEqual(n.closed,[120,110,120])


if __name__ == '__main__': unittest.main()
