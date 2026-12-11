"""Pure policy and handle-orchestration tests; fake Win32, no real ACL claim."""
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path, PureWindowsPath
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import windows_canonical_db_guard as g

OWNER='S-1-5-21-1-2-3-1001'
ROOT=PureWindowsPath(r'C:\protected\state')
PIN=g.DbPin(str(ROOT),OWNER,123,4)
DIR=g.Descriptor(OWNER,0x1014,((0,3,g.FULL,OWNER),(0,3,g.FULL,g.SYSTEM)),((17,3,3,g.MEDIUM),))
FILE=g.Descriptor(OWNER,0x14,((0,16,g.FULL,OWNER),(0,16,g.FULL,g.SYSTEM)),((17,16,3,g.MEDIUM),))
EXPLICIT=replace(FILE,control=0x1014,dacl=tuple((a,0,b,c) for a,_,b,c in FILE.dacl),label=((17,0,3,g.MEDIUM),))

# Exact observed descriptor on all three files in the Windows H65 run.
OBSERVED=replace(EXPLICIT,control=0x8814,label=FILE.label)

def sid(s):
    n=list(map(int,s.split('-')[1:]));return bytes((n[0],len(n)-2))+n[1].to_bytes(6,'big')+struct.pack('<'+'I'*(len(n)-2),*n[2:])

def acl(rows):
    parts=[]
    for kind,flags,mask,s in rows:
        raw=sid(s);parts.append(struct.pack('<BBHI',kind,flags,len(raw)+8,mask)+raw)
    payload=b''.join(parts);return struct.pack('<BBHHH',2,0,len(payload)+8,len(parts),0)+payload

class Fake:
    def __init__(self):
        self.paths={p:g.Identity(123,i,True) for i,p in enumerate((*reversed(ROOT.parents),ROOT),1)}
        self.paths[ROOT/g.DB]=g.Identity(123,4,False)
        self.desc={ROOT:DIR,ROOT/g.DB:FILE};self.opened={};self.count=0;self.closes=[];self.token_ok=True;self.vol=123
    def broker(self,owner):g.need(self.token_ok and owner==OWNER,'DB_GUARD_BROKER_TOKEN')
    def volume(self,path):return self.vol
    @contextmanager
    def open(self,path,*,directory,optional=False,sidecar=False):
        if path not in self.paths:
            if optional:yield None;return
            raise ValueError('DB_GUARD_OPEN_2')
        self.count+=1;h=self.count;self.opened[h]=(path,self.paths[path]);g.need(directory==self.paths[path].directory,'DB_GUARD_REPARSE_LINK_TYPE')
        try:yield h
        finally:self.closes.append(h);self.opened.pop(h)
    def identity(self,h,path,*,directory):
        p,i=self.opened[h];g.need(p==path and directory==i.directory,'DB_GUARD_FINAL_PATH');return i
    def descriptor(self,h):return self.desc[self.opened[h][0]]
    def sidecars(self):
        for name,i in [(g.WAL,5),(g.SHM,6)]:self.paths[ROOT/name]=g.Identity(123,i,False);self.desc[ROOT/name]=FILE

class PolicyTests(unittest.TestCase):
    def test_exact_policies(self):
        for d,is_dir in ((DIR,True),(FILE,False),(EXPLICIT,False)):g.verify_descriptor(OWNER,d,directory=is_dir)
    def test_observed_windows_file_policy(self):
        g.verify_descriptor(OWNER,OBSERVED,directory=False)
        with self.assertRaises(ValueError):g.verify_descriptor(OWNER,OBSERVED,directory=True)
    def test_observed_variant_refuses_other_control_label_and_aces(self):
        for d in (replace(OBSERVED,control=0x14),replace(OBSERVED,control=0x8c14),
                  replace(OBSERVED,control=0x881c),replace(OBSERVED,label=EXPLICIT.label),
                  replace(OBSERVED,label=((17,16,1,g.MEDIUM),)),
                  replace(OBSERVED,dacl=(OBSERVED.dacl[0],(0,0,g.FULL,'S-1-1-0'))),
                  replace(OBSERVED,dacl=(OBSERVED.dacl[0],(0,0,1,g.SYSTEM))),
                  replace(OBSERVED,dacl=(OBSERVED.dacl[0],FILE.dacl[1]))):
            with self.subTest(d=d),self.assertRaises(ValueError):g.verify_descriptor(OWNER,d,directory=False)
    def test_decode_preserves_flags(self):
        for rows in (DIR.dacl,FILE.dacl,FILE.label):self.assertEqual(g.decode_acl(acl(rows)),rows)
    def test_binary_invalid_flags_types_and_length(self):
        for row in ((0,8,g.FULL,OWNER),(1,0,g.FULL,OWNER),(5,0,g.FULL,OWNER),(0,4,g.FULL,OWNER)):
            with self.assertRaises(ValueError):g.decode_acl(acl((row,)))
        for raw in (b'',acl(DIR.dacl)[:-1],acl(DIR.dacl)+b'\0'):
            with self.assertRaises(ValueError):g.decode_acl(raw)
    def test_wrong_owner(self):
        with self.assertRaisesRegex(ValueError,'OWNER_DRIFT'):g.verify_descriptor(OWNER,replace(DIR,owner=g.SYSTEM),directory=True)
    def test_directory_must_be_protected_and_inheritable(self):
        for d in (replace(DIR,control=0x14),replace(DIR,dacl=EXPLICIT.dacl),replace(DIR,label=EXPLICIT.label)):
            with self.assertRaises(ValueError):g.verify_descriptor(OWNER,d,directory=True)
    def test_extra_ace_rejected(self):
        with self.assertRaises(ValueError):g.verify_descriptor(OWNER,replace(FILE,dacl=FILE.dacl+((0,0,g.FULL,'S-1-1-0'),)),directory=False)
    def test_mic_requires_read_and_write_up_denial(self):
        for lab in ((),((17,16,1,g.MEDIUM),),((17,16,3,'S-1-16-4096'),)):
            with self.assertRaises(ValueError):g.verify_descriptor(OWNER,replace(FILE,label=lab),directory=False)
    def test_inheritance_control_must_match(self):
        for d in (replace(FILE,control=0x1014),replace(EXPLICIT,control=0x14),replace(FILE,dacl=(FILE.dacl[0],EXPLICIT.dacl[1]))):
            with self.assertRaises(ValueError):g.verify_descriptor(OWNER,d,directory=False)
    def test_invalid_paths(self):
        for p in (r'\\server\share',r'C:\a\..\b',r'C:\a\NUL',r'C:\a\x:ads','C:\\a\\b.','C:\\a\\b ',r'C:a',r'C:\a\b/c'):
            with self.assertRaises(ValueError):g.directory_path(p)
    def test_invalid_pins(self):
        for kwargs in ({'owner':'S-1-5-21-01-2-3-4'},{'file_index':0},{'file_index':True},{'volume':-1}):
            with self.assertRaises(ValueError):replace(PIN,**kwargs)

class GuardTests(unittest.TestCase):
    def setUp(self):self.n=Fake()
    def guard(self):
        obj=g._Guard(PIN,self.n);self.addCleanup(obj.close);return obj
    def test_no_sidecars_preflight_then_active(self):
        with self.guard() as x:
            self.assertEqual(len(self.n.opened),4);self.n.sidecars();x.verify_active();x.verify_active();self.assertEqual(len(self.n.opened),4)
        self.assertFalse(self.n.opened);self.assertEqual(len(set(self.n.closes)),len(self.n.closes))
    def test_observed_variant_all_files_and_live_pair(self):
        self.n.desc[ROOT/g.DB]=OBSERVED
        with self.guard() as x:
            self.n.sidecars()
            self.n.desc[ROOT/g.WAL]=self.n.desc[ROOT/g.SHM]=OBSERVED
            x.verify_active();x.verify_active()
    def test_observed_variant_does_not_bypass_parent_protection(self):
        self.n.desc[ROOT/g.DB]=OBSERVED;self.n.sidecars()
        self.n.desc[ROOT/g.WAL]=self.n.desc[ROOT/g.SHM]=OBSERVED
        x=self.guard();x.verify_active();self.n.desc[ROOT]=replace(DIR,control=0x14)
        with self.assertRaisesRegex(ValueError,'DIRECTORY_DACL'):x.verify_active()
        self.n.desc[ROOT]=DIR
        with self.assertRaisesRegex(ValueError,'UNAVAILABLE'):x.verify_active()
    def test_missing_sidecars_faults(self):
        x=self.guard()
        with self.assertRaises(ValueError):x.verify_active()
        self.n.sidecars()
        with self.assertRaisesRegex(ValueError,'UNAVAILABLE'):x.verify_active()
    def test_partial_pair_fails_preflight(self):
        self.n.sidecars();del self.n.paths[ROOT/g.SHM]
        with self.assertRaisesRegex(ValueError,'SIDECAR_PAIR'):self.guard()
        self.assertFalse(self.n.opened)
    def test_existing_pair_pinned_at_preflight(self):
        self.n.sidecars();x=self.guard();self.n.paths[ROOT/g.WAL]=g.Identity(123,99,False)
        with self.assertRaisesRegex(ValueError,'SIDECAR_DRIFT'):x.verify_active()
    def test_changed_sidecar_after_active(self):
        x=self.guard();self.n.sidecars();x.verify_active();self.n.paths[ROOT/g.SHM]=g.Identity(123,99,False)
        with self.assertRaisesRegex(ValueError,'SIDECAR_DRIFT'):x.verify_active()
    def test_sidecar_alias(self):
        self.n.sidecars();self.n.paths[ROOT/g.WAL]=self.n.paths[ROOT/g.DB]
        with self.assertRaisesRegex(ValueError,'SIDECAR_ALIAS'):self.guard()
    def test_dacl_drift(self):
        x=self.guard();self.n.sidecars();self.n.desc[ROOT/g.WAL]=replace(FILE,dacl=())
        with self.assertRaisesRegex(ValueError,'DACL_DRIFT'):x.verify_active()
    def test_directory_mic_drift(self):
        x=self.guard();self.n.sidecars();self.n.desc[ROOT]=replace(DIR,label=())
        with self.assertRaisesRegex(ValueError,'DIRECTORY_MIC'):x.verify_active()
    def test_main_path_replaced(self):
        x=self.guard();self.n.paths[ROOT/g.DB]=g.Identity(123,11,False)
        with self.assertRaisesRegex(ValueError,'NAME_DRIFT'):x.verify_active()
    def test_ancestor_replaced(self):
        x=self.guard();self.n.paths[ROOT.parent]=g.Identity(123,11,True)
        with self.assertRaisesRegex(ValueError,'NAME_DRIFT'):x.verify_active()
    def test_rollback_journal_refused(self):
        self.n.paths[ROOT/g.JOURNAL]=g.Identity(123,12,False)
        with self.assertRaisesRegex(ValueError,'ROLLBACK_JOURNAL_PRESENT'):self.guard()
        self.assertFalse(self.n.opened)
    def test_wrong_main_pin(self):
        self.n.paths[ROOT/g.DB]=g.Identity(123,12,False)
        with self.assertRaisesRegex(ValueError,'PIN_DRIFT'):self.guard()
        self.assertFalse(self.n.opened)
    def test_volume_drift(self):
        x=self.guard();self.n.vol=222
        with self.assertRaisesRegex(ValueError,'VOLUME_DRIFT'):x.verify_active()
    def test_broker_token_drift(self):
        x=self.guard();self.n.token_ok=False
        with self.assertRaisesRegex(ValueError,'BROKER_TOKEN'):x.verify_active()
    def test_closed_refuses_use(self):
        x=self.guard();x.close()
        with self.assertRaisesRegex(ValueError,'UNAVAILABLE'):x.verify_active()
    def test_non_windows_rejected(self):
        with patch.object(g.sys,'platform','linux'),self.assertRaisesRegex(ValueError,'WINDOWS64_REQUIRED'):g.retain_db_guard(PIN)

if __name__=='__main__':unittest.main()
