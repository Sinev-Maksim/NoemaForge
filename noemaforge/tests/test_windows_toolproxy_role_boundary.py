"""H5.5 tests for the actual deny-only IPC integration, not an authority test."""
import pathlib
import sys
import threading
import time
import types
import unittest
from unittest import mock
import multiprocessing.connection as mc

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'src'))
import windows_toolproxy_ipc as ipc
import windows_toolproxy_role_boundary as rb

SID = 'S-1-15-2-1-2-3-4-5-6-7'
OWNER = 'S-1-5-21-1-2-3-4'
DIGEST = 'a' * 64


class BoundaryTests(unittest.TestCase):
    def setUp(self):
        self.native = mock.Mock()
        self.native.process_identity.return_value = (123, 456)
        self.native.peer_identity.return_value = (123, 789)
        self.native.create_pipe.side_effect = [(101, DIGEST), (102, DIGEST)]
        self.native.readback.return_value = DIGEST
        self.patch = mock.patch.object(rb, '_NativeRolePipe', return_value=self.native)
        self.patch.start(); self.addCleanup(self.patch.stop)
        self.boundary = rb.RolePipeBoundary(role='implementer', role_sid=SID, process_handle=21, job_handle=22)
        self.address = ipc.new_pipe_address()

    def create(self):
        return self.boundary.create_instance(self.address, first=True, buffer_bytes=8192)

    def test_exact_client_mask(self):
        self.assertEqual(rb.CLIENT_MASK, ipc._PIPE_CLIENT_ACCESS)
        self.assertEqual(rb.CLIENT_MASK, 1180043)
        self.assertFalse(rb.CLIENT_MASK & 0x40000004)

    def test_first_and_spare_same_policy(self):
        self.assertEqual(self.create(), 101)
        self.assertEqual(self.boundary.create_instance(self.address, first=False, buffer_bytes=8192), 102)
        self.assertEqual(self.native.create_pipe.call_args_list, [mock.call(self.address, SID, first=True, buffer_bytes=8192), mock.call(self.address, SID, first=False, buffer_bytes=8192)])

    def test_no_spare_before_first(self):
        with self.assertRaisesRegex(ValueError, 'INSTANCE_SCOPE'):
            self.boundary.create_instance(self.address, first=False, buffer_bytes=8192)
        self.native.create_pipe.assert_not_called()

    def test_no_second_first_or_other_name(self):
        self.create()
        for address, first in [(self.address, True), (ipc.new_pipe_address(), False)]:
            with self.assertRaisesRegex(ValueError, 'INSTANCE_SCOPE'):
                self.boundary.create_instance(address, first=first, buffer_bytes=8192)
        self.assertEqual(self.native.create_pipe.call_count, 1)

    def test_new_instance_drift_closes_handle(self):
        self.create(); self.native.create_pipe.side_effect = None
        self.native.create_pipe.return_value = (102, 'b' * 64)
        with self.assertRaisesRegex(ValueError, 'INSTANCE_POLICY_DRIFT'):
            self.boundary.create_instance(self.address, first=False, buffer_bytes=8192)
        self.native.check.assert_called_once_with(self.native.CloseHandle, 102)

    def test_verified_peer_is_only_transport_check(self):
        self.create(); self.assertIs(self.boundary.verify_connected(101), True)
        self.native.readback.assert_called_once_with(101, SID, 'connected')
        self.assertFalse(ipc.evaluate_authorization(ipc.AuthorizationEvidence(*([True]*7)), action='exec.run').authorized)

    def test_wrong_pid_denied_before_descriptor_check(self):
        self.create(); self.native.peer_identity.return_value = (999, 789)
        with self.assertRaisesRegex(ValueError, 'CLIENT_PID_DRIFT'):
            self.boundary.verify_connected(101)
        self.native.readback.assert_not_called()

    def test_reused_pid_creation_drift(self):
        self.create(); self.native.process_identity.return_value = (123, 457)
        with self.assertRaisesRegex(ValueError, 'PROCESS_IDENTITY_DRIFT'):
            self.boundary.verify_connected(101)

    def test_descriptor_drift(self):
        self.create(); self.native.readback.return_value = 'b'*64
        with self.assertRaisesRegex(ValueError, 'CONNECTED_POLICY_DRIFT'):
            self.boundary.verify_connected(101)

    def test_peer_changes_after_readback(self):
        self.create(); self.native.peer_identity.side_effect = [(123, 789), (124, 789)]
        with self.assertRaisesRegex(ValueError, 'PEER_CHANGED'):
            self.boundary.verify_connected(101)

    def test_invalid_handles_and_role(self):
        for kw in [{'role':'other'}, {'role_sid':'S-1-5-18'}, {'process_handle':True}, {'job_handle':21}]:
            params=dict(role='implementer', role_sid=SID, process_handle=21, job_handle=22);params.update(kw)
            with self.assertRaises(ValueError): rb.RolePipeBoundary(**params)

    def test_server_uses_exact_boundary(self):
        srv=rb.RoleBoundDenyServer(boundary=self.boundary)
        with mock.patch.object(ipc, '_make_pipe_listener') as listener:
            self.assertIs(srv._open_listener(), listener.return_value)
            listener.assert_called_once_with(srv.address,boundary=self.boundary)
        with self.assertRaises(ValueError): rb.RoleBoundDenyServer(boundary=mock.Mock())


class ListenerTests(unittest.TestCase):
    def setUp(self):
        class FakeListener:
            def __init__(self,address):
                self._address=address;self._handle_queue=[self._new_handle(first=True)]
                self.close=lambda: None
        self.win=types.SimpleNamespace(ERROR_NO_DATA=232, WAIT_OBJECT_0=0)
        self.win.CloseHandle=mock.Mock()
        self.ov=mock.Mock();self.ov.GetOverlappedResult.return_value=(0,0)
        self.win.ConnectNamedPipe=mock.Mock(return_value=self.ov)
        self.win.WaitForMultipleObjects=mock.Mock(return_value=0)
        self.conn=mock.Mock()
        patches=[mock.patch.dict(sys.modules,{'_winapi':self.win}), mock.patch.object(mc,'PipeListener',FakeListener,create=True),mock.patch.object(mc,'PipeConnection',self.conn,create=True)]
        for p in patches:p.start();self.addCleanup(p.stop)
        self.boundary=mock.Mock();self.boundary.create_instance.side_effect=[101,102];self.boundary.verify_connected.return_value=True
        self.address=ipc.new_pipe_address();self.listener=ipc._make_pipe_listener(self.address,boundary=self.boundary)

    def test_scoped_listener_checks_before_transfer(self):
        self.assertIs(self.listener.accept(),self.conn.return_value)
        self.boundary.verify_connected.assert_called_once_with(101)
        self.conn.assert_called_once_with(101)
        self.assertEqual(self.boundary.create_instance.call_count,2)
        self.win.CloseHandle.assert_not_called()

    def test_failed_peer_never_reaches_connection(self):
        self.boundary.verify_connected.return_value=False
        with self.assertRaises(ipc.TransportClosed):self.listener.accept()
        self.conn.assert_not_called();self.win.CloseHandle.assert_called_once_with(101)

    def test_native_error_no_fallback(self):
        self.boundary.verify_connected.side_effect=ValueError('drift')
        with self.assertRaises(ValueError):self.listener.accept()
        self.conn.assert_not_called();self.win.CloseHandle.assert_called_once_with(101)

    def test_departed_peer_no_transfer(self):
        exc=OSError('departed');exc.winerror=232;self.win.ConnectNamedPipe.side_effect=exc
        with self.assertRaises(ipc.TransportClosed):self.listener.accept()
        self.boundary.verify_connected.assert_not_called();self.conn.assert_not_called();self.win.CloseHandle.assert_called_once_with(101)

    def test_cancelled_before_peer_verification(self):
        stop=threading.Event()
        def finish(*args):stop.set();return (0,0)
        self.ov.GetOverlappedResult.side_effect=finish
        with self.assertRaises(ipc.TransportClosed):self.listener.accept(stop)
        self.boundary.verify_connected.assert_not_called();self.conn.assert_not_called();self.win.CloseHandle.assert_called_once_with(101)

    def test_client_requests_minimum_access(self):
        self.win.CreateFile=mock.Mock(return_value=99);self.win.NULL=0;self.win.OPEN_EXISTING=3
        self.win.FILE_FLAG_OVERLAPPED=0x40000000;self.win.PIPE_READMODE_MESSAGE=2
        self.win.SetNamedPipeHandleState=mock.Mock()
        ipc._pipe_connect(self.address,time.monotonic()+2)
        self.assertEqual(self.win.CreateFile.call_args.args[1],0x0012018B)
        self.assertEqual(self.win.CreateFile.call_args.args[5],0x40110000)


if __name__=='__main__':unittest.main()
