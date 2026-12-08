import base64
import pathlib
import tempfile
import unittest
from unittest import mock
import nw_h55_product_fixture as f
import windows_toolproxy_ipc as ipc


class FixtureTests(unittest.TestCase):
    def test_exact_plan(self):
        p=f.make_plan('a'*32);f.validate_plan(p,'a'*32)
        self.assertNotEqual(p['implementer']['address'],p['reviewer']['address'])
        for row in p.values():ipc.validate_pipe_address(row['address'])

    def test_plan_drift_refused(self):
        p=f.make_plan('a'*32);p['reviewer']['address']=p['implementer']['address']
        with self.assertRaises(ValueError):f.validate_plan(p,'a'*32)
        for bad in ['a'*31,'A'*32,'../x',None]:
            with self.assertRaises(ValueError):f.make_plan(bad)

    def test_client_fixed_and_scoped(self):
        p=f.make_plan('a'*32);own=p['implementer']['address'];other=p['reviewer']['address']
        enc=f.encoded_client(own,other);script=base64.b64decode(enc).decode('utf-16-le')
        self.assertIn("$x=OpenPipe '"+other[9:]+"'",script)
        self.assertIn("$c=OpenPipe '"+own[9:]+"'",script)
        for item in ('NFTP-CH1','NFTP-RS1','NFTP-OK1','EXEC_RUN_DISABLED','PRIVILEGED_BINDING_DISABLED','$result=0','exit $result','1180043'):
            self.assertIn(item,script)
        self.assertLess(len(enc),30000)
        self.assertEqual(f.TEST_KEY,bytes(range(32)))
        self.assertIn(base64.b64encode(ipc.encode_frame(f.FIXED_REQUEST)).decode('ascii'),script)
        self.assertEqual(f.FIXED_REQUEST,{'action':'exec.run','meta':{'stream_id':'present'}})

    def test_wrong_address_no_script(self):
        good=ipc.new_pipe_address()
        for own,other in [('x',good),(good,good),(good,r'\\server\pipe\p')]:
            with self.assertRaises((ValueError,ipc.IpcConfigError)):f.encoded_client(own,other)

    def test_approval_before_native_init(self):
        with mock.patch.object(f,'Native',side_effect=AssertionError('native touched')):
            with self.assertRaisesRegex(ValueError,'APPROVAL_DRIFT'):f.qualify_product(run_id='b'*32,approval='wrong')

    def test_server_audit_exact(self):
        srv=mock.Mock();stats=dict(connections=1,denied=1,errors=0,timeouts=0,handshake_failures=0,oversize=0)
        srv.stats.return_value=stats;srv.audit_snapshot.return_value=[{'decision':'deny','code':'WINDOWS_TOOLPROXY_FAIL_CLOSED'}]
        self.assertTrue(f.check_server(srv))
        for k in stats:
            old=stats[k];stats[k]=old+1;self.assertFalse(f.check_server(srv));stats[k]=old
        srv.audit_snapshot.return_value=[];self.assertFalse(f.check_server(srv))

    def test_stop_report_requires_all_fields(self):
        n=mock.Mock();child=f.Child(n,pathlib.Path('.'),'implementer','sid')
        child.server=mock.Mock();child.server.stop.return_value={'clean':True,'thread_alive':True,'listener_closed':True}
        with self.assertRaisesRegex(ValueError,'STOP_UNVERIFIED'):child.stop_server()
        self.assertFalse(child.clean_stop)
        child.server.stop.return_value={'clean':True,'thread_alive':False,'listener_closed':True}
        child.stop_server();self.assertTrue(child.clean_stop)

    def test_cleanup_retains_handles_if_stop_not_proven(self):
        n=mock.Mock();child=f.Child(n,pathlib.Path('.'),'implementer','sid')
        child.pi.hProcess=123;child.pi.hThread=456;child.server=mock.Mock();child.server.stop.side_effect=ValueError('unclean')
        errors=child.cleanup();self.assertIn('H55_HANDLES_RETAINED_UNCERTAIN',errors);n.CloseHandle.assert_not_called()


if __name__=='__main__':unittest.main()
