import base64
import unittest
from unittest import mock
import nw_h55_product_fixture as f


class ExitQualificationTests(unittest.TestCase):
    def setUp(self):
        self.children={}
        self.states={}
        for i,role in enumerate(f.ROLES,1):
            c=mock.Mock();c.pi.hProcess=i;c.server.running=True
            c.server.stats.return_value=dict.fromkeys(f.STATS_KEYS,0)
            c.server.audit_snapshot.return_value=[]
            c.exit_code.return_value=0
            self.children[role]=c;self.states[i]=258
    def complete(self,role):
        c=self.children[role];self.states[c.pi.hProcess]=0
        c.server.stats.return_value.update(connections=1,denied=1)
        c.server.audit_snapshot.return_value=[{'decision':'deny','code':'WINDOWS_TOOLPROXY_FAIL_CLOSED'}]
    def wait(self,handle,timeout):
        self.assertEqual(timeout,0);return self.states[handle]
    def run_exchange(self,**kwargs):
        return f.wait_for_exchange(self.children,wait_process=self.wait,now=kwargs.get('now',lambda:0),sleep=kwargs.get('sleep',lambda _:self.fail('unexpected wait')))
    def script(self):
        p=f.make_plan('a'*32)
        return base64.b64decode(f.encoded_client(p['implementer']['address'],p['reviewer']['address'])).decode('utf-16-le')
    def test_client_no_file_channel(self):
        s=self.script()
        for text in ('$env:TEMP','WriteAllBytes','WriteAllText','release.ok','done.ok','Mark ','.Flush()','Start-Sleep'):
            self.assertNotIn(text,s)
        self.assertEqual(s.count('$task.Wait(4000)'),2)
        self.assertEqual(s.count('$result=0'),1)
        self.assertIn('exit $result',s)
    def test_success_only_after_cross_and_full_typed_deny_and_dispose(self):
        s=self.script()
        keys=['if (-not $crossDenied)',"'NFTP-CH1'","'NFTP-OK1'","'WINDOWS_TOOLPROXY_FAIL_CLOSED'","'PRIVILEGED_BINDING_DISABLED'",'$c.Dispose(); $c=$null','$result=0','exit $result']
        indices=[s.index(k) for k in keys];self.assertEqual(indices,sorted(indices))
        self.assertIn('catch {$result=49}',s)
        self.assertIn('$e.HResult -eq -2147024891',s)
    def test_exit_stage_codes_distinct(self):
        s=self.script()
        for code in (42,43,49,51,52,53,54,55,56,57,58,59,60):
            self.assertIn('$result='+str(code),s);self.assertIn(code,f.EXIT_STAGES)
    def test_success_requires_both_roles(self):
        for r in f.ROLES:self.complete(r)
        self.run_exchange()
        self.children.pop('reviewer')
        with self.assertRaisesRegex(ValueError,'TWO_ROLES_REQUIRED'):self.run_exchange()
    def test_audit_alone_is_not_success(self):
        for r in f.ROLES:self.complete(r)
        self.states=dict.fromkeys(self.states,258)
        with self.assertRaisesRegex(ValueError,'EXIT_EXCHANGE_TIMEOUT'):
            self.run_exchange(now=iter([0,21]).__next__,sleep=lambda _:None)
        for c in self.children.values():c.exit_code.assert_not_called()
    def test_one_role_only_not_pass(self):
        self.complete('implementer')
        with self.assertRaisesRegex(ValueError,'EXIT_EXCHANGE_TIMEOUT'):
            self.run_exchange(now=iter([0,21]).__next__,sleep=lambda _:None)
    def test_zero_exit_without_audit_not_pass(self):
        self.states[1]=0
        with self.assertRaisesRegex(ValueError,'AUDIT_DRIFT_implementer'):self.run_exchange()
    def test_nonzero_exit_with_audit_not_pass(self):
        self.complete('implementer');self.children['implementer'].exit_code.return_value=59
        with self.assertRaisesRegex(ValueError,'CLIENT_EXIT_implementer_59_reply_read_or_validation'):self.run_exchange()
    def test_wait_failed_refused(self):
        self.states[1]=0xffffffff
        with self.assertRaisesRegex(ValueError,'PROCESS_WAIT_UNVERIFIED'):self.run_exchange()
    def test_stopped_server_refused(self):
        self.children['implementer'].server.running=False
        with self.assertRaisesRegex(ValueError,'SERVER_STOPPED'):self.run_exchange()
    def test_error_audit_refused(self):
        self.children['implementer'].server.audit_snapshot.return_value=[{'decision':'error','code':'RESPONSE_SEND_FAILED'}]
        with self.assertRaisesRegex(ValueError,'SERVER_AUDIT_ERROR'):self.run_exchange()
    def test_error_counter_refused(self):
        self.children['implementer'].server.stats.return_value['timeouts']=1
        with self.assertRaisesRegex(ValueError,'SERVER_COUNTER_ERROR'):self.run_exchange()
    def test_diagnostics_redacted(self):
        c=self.children['implementer'];c.server.audit_snapshot.return_value=[{'decision':'secret','code':'secret','trace_id':'private'}]
        report=f.progress(c,wait_process=self.wait)
        self.assertEqual(report['audit'],[{'decision':'OTHER','code':'OTHER'}]);self.assertEqual(report['phase'],'running');self.assertIsNone(report['exit_code'])
    def test_barrier_calls_product_then_waits(self):
        # Bypass native constructor only for this unit test, never a native PASS.
        srv=object.__new__(f.SingleExchangeFixtureServer);srv._stop=mock.Mock();srv._stop.wait.return_value=True
        sequence=[]
        srv._stop.wait.side_effect=lambda sec:sequence.append(('wait',sec)) or True
        with mock.patch.object(f.RoleBoundDenyServer,'_handle_connection',side_effect=lambda c:sequence.append(('product',c))):
            srv._handle_connection('inert-conn')
        self.assertEqual(sequence,[('product','inert-conn'),('wait',25)])
    def test_barrier_timeout_fails(self):
        srv=object.__new__(f.SingleExchangeFixtureServer);srv._stop=mock.Mock();srv._stop.wait.return_value=False
        with mock.patch.object(f.RoleBoundDenyServer,'_handle_connection'):
            with self.assertRaisesRegex(ValueError,'POST_RESPONSE_STOP_TIMEOUT'):srv._handle_connection(None)
    def test_barrier_does_not_hide_product_exception(self):
        srv=object.__new__(f.SingleExchangeFixtureServer);srv._stop=mock.Mock()
        with mock.patch.object(f.RoleBoundDenyServer,'_handle_connection',side_effect=RuntimeError('product failed')):
            with self.assertRaisesRegex(RuntimeError,'product failed'):srv._handle_connection(None)
        srv._stop.wait.assert_not_called()

if __name__=='__main__':unittest.main()
