"""One combined Windows diagnostic gate; no provider processes or real grant.

Reuse the qualified H55 native fixture, observing real canonical session return
codes without changing production decisions. The H6 phase uses the real key
loader and grant verifier with a synthetic attestor/ledger and disposable key.
"""
import base64
from contextlib import closing, ExitStack
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import tempfile
from unittest.mock import patch

import caps
import pipeline_runtime as runtime
import windows_toolproxy_ipc as ipc
import windows_toolproxy_preflight as preflight
import windows_toolproxy_session as session
import windows_toolproxy_canonical_server as server_module
import windows_owner_key_store as store
import nw_h55_product_fixture as previous
from nw_h62_store_qualification import FixtureStore
from nw_native_cli_authority import NativeHostAuthority, ProtectedOwnerKey
from nw_native_cli_grant import canonical as grant_canonical, verify_owner_grant
from test_nw_native_cli_authority import AuthorityTests


def need(ok, code):
    if not ok:
        raise ValueError(code)


def make_plan(run_id):
    return {'operation':'DISPOSABLE_H5_CANONICAL_AND_H6_PROTECTED_AUTHORITY',
            'run_id':run_id,'roles':previous.make_plan(run_id),
            'lease_count':1,'key_count':1,'synthetic_grant_only':True,
            'provider_calls':0,'real_grant':False}


def approval_for(plan):
    return hashlib.sha256(previous.canonical(plan)).hexdigest()


def qualify(*, run_id, approval):
    plan=make_plan(run_id)
    need(approval==approval_for(plan),'NEXT_APPROVAL_DRIFT')
    scratch=Path(tempfile.mkdtemp(prefix='nw-next-native-')).resolve()
    native=None; h5=None; h6=None; error=None; safe_cleanup=True
    try:
        # The exact Windows-qualified provisioning routine is reused for a
        # NEW synthetic key; previous role/key-file denial matrix is not run.
        native=FixtureStore()
        protected=scratch/'protected'
        key=secrets.token_bytes(32)
        pin=native.provision(protected,key)
        config=ProtectedOwnerKey(str(protected),native.owner,pin)
        fixture=AuthorityTests('test_complete_order_and_claim_replay')
        try:
            fixture.setUp()
            fixture.envelope['hmac_sha256']=hmac.new(key,grant_canonical(fixture.p),hashlib.sha256).hexdigest()
            fixture.g=verify_owner_grant(fixture.envelope,trusted_key=key,expected_task_id='ipc',
                        expected_head='a'*64,expected_host_epoch='b'*64,expected_scope_sha256='c'*64)
            fixture.state['lab_accounting']['grants']['g1']=fixture.g
            del key
            fixture.a=NativeHostAuthority(fixture.s,protected_key=config,load_grant=lambda _:fixture.envelope,
                                       attestor=fixture.attestor,claim_root=fixture.claims)
            with patch.object(store,'load_owner_key',wraps=store.load_owner_key) as loader:
                with fixture.lease() as lease:
                    binding=fixture.before_resume(lease)
                    fixture.a.verify_suspended_process(lease,plan=fixture.plan,pid=1,process_handle=2,job_handle=3,binding=binding)
                    fixture.a.check(lease,plan=fixture.plan,phase='before_resume')
                    fixture.a.check(lease,plan=fixture.plan,phase='after_exit')
                need(loader.call_count==12,'NEXT_H6_RELOAD_COUNT')
                need(fixture.a.key is None and (fixture.claims/'c1.claim.json').is_file(),'NEXT_H6_KEY_OR_CLAIM_STATE')
            h6={'status':'H63_PROTECTED_AUTHORITY_FIXTURE_PASS','native_key_loads':12,
                'actual_grant_verifier':True,'synthetic_attestor':True,'synthetic_ledger':True,
                'synthetic_claim':True,'real_key_store_attested':False,'owner_grant_issued':False}
        finally:
            need(fixture.doCleanups(),'NEXT_H6_FIXTURE_CLEANUP')
        # H5: both real role clients compete for a SINGLE disposable lease.
        # All wire replies remain DENY; exactly one claim and explicit replay
        # rejection must be observed. Scope/token/state never enter client argv.
        contracts=protected/'contracts'; tokens=protected/'tokens'; state=protected/'state'
        (contracts/'epochs'/'epoch-1').mkdir(parents=True)
        (contracts/'epochs'/'current_epoch.txt').write_text('epoch-1',encoding='utf-8')
        scopes={}; credentials={}; observations={}; servers={}
        db=state/'pipeline_registry.sqlite'
        # This is the actual patched pipeline CLI, not an imitation lease table.
        need(runtime.main(['--state',str(state),'lease','acquire','--owner','broker-1','--task-id','task-1',
                          '--lease-id','lease-1','--ttl-seconds','600'])==0,'NEXT_H5_LEASE_ACQUIRE')
        with patch.dict(os.environ,{'NOEMAFORGE_CONTRACTS_ROOT':str(contracts)}):
            for role in previous.ROLES:
                scopes[role]=preflight.BoundScope(role,'run-1','project-1','task-1','stream-1','epoch-1','lease-1','broker-1','fs.read')
                credentials[role]=caps.issue_token(str(tokens),{'role':role,'run_id':'run-1','project_id':'project-1'},[{'action':'fs.read'}],ttl_sec=600)
        for role in previous.ROLES:
            need(preflight.check_bound_state(scope=scopes[role],token=credentials[role],tokens_dir=tokens,contracts_root=contracts,lease_db=db)==preflight.MATCH,'NEXT_H5_PREFLIGHT_SETUP')
        original_client=previous.encoded_client
        original_session=session.BoundDenySession

        class ObservedSession(original_session):
            def consume_after_handshake(self, frame):
                result=super().consume_after_handshake(frame)
                observations.setdefault(self._scope.role,[]).append(result)
                return result

        class CanonicalSingleExchange(server_module.CanonicalRoleDenyServer):
            def _handle_connection(self,conn):
                super()._handle_connection(conn)
                need(self._stop.wait(25),'NEXT_H5_POST_RESPONSE_STOP_TIMEOUT')

        def make_server(*,boundary,**kwargs):
            role=boundary._role
            need(role in scopes and role not in servers,'NEXT_H5_ROLE_SCOPE')
            kwargs['io_timeout']=5
            instance=CanonicalSingleExchange(boundary=boundary,scope=scopes[role],token=credentials[role],
                           tokens_dir=tokens,contracts_root=contracts,lease_db=db,**kwargs)
            servers[role]=instance
            return instance

        def client(own,other):
            script=base64.b64decode(original_client(own,other),validate=True).decode('utf-16-le')
            old="($obj.blockers -cnotcontains 'EXEC_RUN_DISABLED')"
            need(script.count(old)==1,'NEXT_H5_CLIENT_ANCHOR')
            # fs.read must not carry the exec.run-specific blocker.
            script=script.replace(old,"($obj.blockers -ccontains 'EXEC_RUN_DISABLED')")
            return base64.b64encode(script.encode('utf-16-le')).decode('ascii')

        def check(instance):
            stats=instance.stats();audit=instance.audit_snapshot()
            return (stats.get('connections')==1 and stats.get('denied')==1 and
                    all(stats.get(k)==0 for k in ('errors','timeouts','handshake_failures','oversize')) and
                    len(audit)==2 and all(r.get('decision')=='deny' for r in audit) and
                    audit[0].get('code') in (session.MATCH,'SESSION_REJECTED_NO_DISPATCH') and
                    audit[1].get('code')=='WINDOWS_TOOLPROXY_FAIL_CLOSED' and
                    audit[0].get('trace_id')==audit[1].get('trace_id'))

        with ExitStack() as stack:
            for obj,name,value in ((previous,'FIXED_REQUEST',{'action':'fs.read','meta':{'stream_id':'present'}}),
                (previous,'SingleExchangeFixtureServer',make_server),(previous,'encoded_client',client),
                (previous,'check_server',check),(previous,'AUDIT_CODES',previous.AUDIT_CODES|{session.MATCH,'SESSION_REJECTED_NO_DISPATCH'}),
                (server_module,'BoundDenySession',ObservedSession)):
                stack.enter_context(patch.object(obj,name,value))
            safe_cleanup=False
            h5=previous.qualify_product(run_id=run_id,approval=hashlib.sha256(previous.canonical(plan['roles'])).hexdigest())
        # Only clean, completely stopped servers can permit deletion of state.
        safe_cleanup=h5.get('cleanup_verified') is True
        h5['session_results']=observations
        need(h5.get('status')=='H55_PRODUCT_ROLE_DENY_PASS','NEXT_H5_TRANSPORT_BLOCKED')
        need(set(observations)==set(previous.ROLES) and sorted(v for rows in observations.values() for v in rows)==sorted([session.MATCH,'SESSION_LEASE_REPLAY']),'NEXT_H5_EXACT_CLAIM_REPLAY_REQUIRED')
        winner=next(role for role,values in observations.items() if values==[session.MATCH])
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as conn:
            rows=conn.execute("SELECT lease_id,state,metadata FROM llm_leases").fetchall()
            events=conn.execute("SELECT payload FROM events WHERE event_type=?",(session.EVENT,)).fetchall()
        need(len(rows)==1 and rows[0][:2]==('lease-1','active') and len(events)==1,'NEXT_H5_DURABLE_CLAIM_COUNT')
        metadata=json.loads(rows[0][2])[session.CLAIM_KEY]
        need(metadata['role']==winner and json.loads(events[0][0])=={'lease_id':'lease-1',**metadata},'NEXT_H5_DURABLE_CLAIM_MISMATCH')
        h5.update(status='H554_NATIVE_CANONICAL_DIAGNOSTIC_PASS',durable_claims=1,replay_denials=1,winner_role=winner,
                  canonical_diagnostic_verified=True,canonical_capability_epoch_lease_attested=False,product_toolproxy_attested=False)
    except BaseException as exc:
        # Do not echo credentials, arbitrary native text or payloads.
        error=str(exc) if isinstance(exc,ValueError) and str(exc).startswith('NEXT_') else type(exc).__name__
    finally:
        if safe_cleanup:
            try:shutil.rmtree(scratch)
            except OSError:safe_cleanup=False;error=error or 'NEXT_SCRATCH_CLEANUP_FAILED'
    ok=error is None and safe_cleanup and h5 is not None and h6 is not None
    return {'status':'NW_COMBINED_NATIVE_DIAGNOSTIC_PASS' if ok else 'NW_COMBINED_NATIVE_DIAGNOSTIC_BLOCKED',
            'error':error,'h5':h5,'h6':h6,'scratch_cleanup_verified':safe_cleanup,
            'retained_scratch':None if safe_cleanup else str(scratch),'provider_calls':0,
            'owner_grant_issued':False,'product_toolproxy_attested':False,'release':'BLOCKED'}
