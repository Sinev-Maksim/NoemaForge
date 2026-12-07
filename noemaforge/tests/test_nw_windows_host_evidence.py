"""Pure negative tests; Win32 handles and native auth remain host-pending."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import nw_windows_host_evidence as h
import nw_windows_native_auth_preflight as a

SID='S-1-15-2-1-2-3-4-5-6-7'
SID2='S-1-15-2-2-2-3-4-5-6-7'


class HostEvidenceTests(unittest.TestCase):
    def test_exact_peer_and_all_drifts(self):
        e=h.PeerEvidence(123,456,SID,789,'a'*64)
        kw=dict(expected_pid=123,expected_creation_ticks=456,expected_sid=SID,expected_server_pid=789,expected_acl_sha256='a'*64)
        self.assertEqual(len(h.verify_peer(e,**kw)),64)
        for k,v in (('pid',124),('creation_ticks',457),('package_sid',SID2),('server_pid',790),('pipe_acl_sha256','b'*64)):
            with self.subTest(k=k), self.assertRaisesRegex(ValueError,'HOST_PEER_IDENTITY_DRIFT'):h.verify_peer(replace(e,**{k:v}),**kw)
    def test_native_observation_refuses_non_windows(self):
        with patch.object(h.os,'name','posix'),self.assertRaisesRegex(ValueError,'HOST_NATIVE_WINDOWS_REQUIRED'):h.observe_pipe_peer(1,2,3)
    def test_lease_denies_replay_role_epoch_and_exec(self):
        kw=dict(epoch_sha256='a'*64,peer_sha256='b'*64,role='implementer',call_id='c1')
        g=h.ReadOnlyLeaseGate(**kw,expires_monotonic=50,clock=lambda:1)
        with self.assertRaisesRegex(ValueError,'HOST_LEASE_ACTION_DENIED'):g.consume(**kw,sequence=1,action='exec.run')
        for change in ({'role':'reviewer'},{'epoch_sha256':'c'*64},{'peer_sha256':'d'*64},{'call_id':'c2'}):
            with self.assertRaisesRegex(ValueError,'HOST_LEASE_SCOPE_DRIFT'):g.consume(**(kw|change),sequence=1,action='ping')
        self.assertEqual(g.consume(**kw,sequence=1,action='ping'),'READ_ONLY_DIAGNOSTIC_VALIDATED_NO_DISPATCH')
        for seq in (1,3,True):
            with self.assertRaisesRegex(ValueError,'HOST_LEASE_SEQUENCE'):g.consume(**kw,sequence=seq,action='status')
        g.consume(**kw,sequence=2,action='status');g.close()
        with self.assertRaisesRegex(ValueError,'HOST_LEASE_EXPIRED_OR_CLOSED'):g.consume(**kw,sequence=3,action='status')
    def test_expired_lease(self):
        t=[0];kw=dict(epoch_sha256='a'*64,peer_sha256='b'*64,role='reviewer',call_id='r1')
        g=h.ReadOnlyLeaseGate(**kw,expires_monotonic=10,clock=lambda:t[0]);t[0]=10
        with self.assertRaisesRegex(ValueError,'HOST_LEASE_EXPIRED_OR_CLOSED'):g.consume(**kw,sequence=1,action='ping')
    def test_scope_binds_both_roles_and_artifacts(self):
        kw=dict(task_id='ipc',git_head_sha1='a'*40,candidate_sha256='b'*64,baseline_test_sha256='c'*64,
                role_sid={'implementer':SID,'reviewer':SID2},auth_sha256={'implementer':'d'*64,'reviewer':'e'*64},
                acl_sha256='f'*64,egress_sha256='0'*64,toolproxy_epoch_sha256='1'*64)
        digest=h.scope_fingerprint(**kw)
        for change in ({'candidate_sha256':'2'*64},{'egress_sha256':'3'*64},{'toolproxy_epoch_sha256':'4'*64},
                       {'auth_sha256':{'implementer':'5'*64,'reviewer':'e'*64}}):
            self.assertNotEqual(digest,h.scope_fingerprint(**(kw|change)))
        with self.assertRaisesRegex(ValueError,'HOST_ROLE_SCOPE'):h.scope_fingerprint(**(kw|{'role_sid':{'implementer':SID,'reviewer':SID}}))
    def test_fixed_help_only_and_fresh_role_home(self):
        from pathlib import PureWindowsPath
        root=PureWindowsPath('C:/scratch/role');system=PureWindowsPath('C:/Windows/System32')
        for role,commands in a.HELP_COMMANDS.items():
            self.assertTrue(all(v[-1]=='--help' for v in commands.values()))
            env=a.build_child_env(system,root,role)
            for k in ('HOME','USERPROFILE','APPDATA','LOCALAPPDATA','TEMP','TMP'):
                self.assertIn(root,PureWindowsPath(env[k]).parents)
            self.assertIn('CLAUDE_CONFIG_DIR' if role=='claude' else 'CODEX_HOME',env)
            self.assertNotIn('ANTHROPIC_API_KEY',env);self.assertNotIn('OPENAI_API_KEY',env)
    def test_help_observation_never_treats_absence_as_proof(self):
        r=a.classify_help(b'Usage: codex login [OPTIONS]\n--device-auth\n','codex','login')
        self.assertTrue(r['observed']['--device-auth'])
        r=a.classify_help(b'Usage: codex login\n--device-auth-other\n','codex','login')
        self.assertFalse(r['observed']['--device-auth']);self.assertIn('--device-auth',r['not_observed'])
        self.assertNotIn('logged_in',r)
        with self.assertRaises(a.ProbeError):a.classify_help(b'not a help page','codex','login')
    def test_unknown_help_command_rejected_before_os(self):
        with self.assertRaisesRegex(a.ProbeError,'FIXED_HELP_COMMAND_REQUIRED'):a.probe('claude','login')

if __name__=='__main__':unittest.main()
