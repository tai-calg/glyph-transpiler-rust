"""Compact return path cannot skip observation/shape/typed assertion checks."""
import copy,hashlib,json,shutil,tempfile,unittest
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_direct_library import NativeDirectLibrary
from test_verified_native_packet import sidecar
from test_verified_native_region_frontend import generated
from test_verified_native_island import wrap
import test_verified_native_multi_frontend as fixture

class CompactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20 OpenSSL')
        cls.tmp=tempfile.TemporaryDirectory();p=Path(cls.tmp.name)/'direct.so';pin=build(p,shared=True)['sha256'];cls.lib=NativeDirectLibrary(p,pin)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def compare(self,raw,cfg,island=False):
        q=sidecar(cfg);meta=json.dumps(q).encode();ok,full=self.lib.run(raw,json.dumps(cfg),'step',pure_island=island)
        packet=full['packet'];pin=hashlib.sha256(packet).hexdigest()
        with self.lib.prepare(raw,json.dumps(q['contract']),'step',pure_island=island) as p:
            ok1,complete=p.run(meta,packet,pin);ok2,compact=p.run_compact(meta,packet,pin)
            self.assertEqual(ok,ok1);self.assertEqual(ok,ok2);self.assertEqual(set(compact),{'result','report'})
            self.assertEqual(complete['result'],compact['result']);self.assertEqual(full['result'],compact['result'])
            a=json.loads(complete['report']);b=json.loads(compact['report'])
            for k in ('all_pass','diagnostics','route','packet_sha256','result_sha256','verified_native_structure'):self.assertEqual(a[k],b[k])
            self.assertEqual(b['packet_sidecar_sha256'],hashlib.sha256(meta).hexdigest());self.assertTrue(b['source_proof_reused'])
            flags=[]
            for row in a['scenarios']:
                checks=row['assertions']
                if isinstance(checks,dict):
                    for arr in checks.values():flags.extend(x['passed'] for x in arr)
                else:flags.extend(x['passed'] for x in checks)
            self.assertEqual(b['assertion_count'],len(flags));bits=bytes.fromhex(b['assertion_bits_le_hex'])
            self.assertEqual(len(bits),(len(flags)+7)//8);self.assertEqual(flags,[bool(bits[i//8]>>(i%8)&1) for i in range(len(flags))])
            if len(flags)%8:self.assertEqual(bits[-1]>>(len(flags)%8),0)
            self.assertEqual(ok,all(flags))
            with self.assertRaises(ValueError):p.run_compact(meta,packet,'0'*64)
            with self.assertRaises(ValueError):p.run_compact(meta,packet+b'\0',hashlib.sha256(packet+b'\0').hexdigest())
            bad=copy.deepcopy(q)
            if 'components' in cfg:
                k=next(iter(bad['scenarios'][0]['assertions']));bad['scenarios'][0]['assertions'][k]=[dict(name='bad',kind='query_eventually',query='no such query')]
            else:bad['scenarios'][0]['assertions']=[dict(name='bad',kind='query_eventually',query='no such query')]
            for method in (p.run,p.run_compact):
                with self.assertRaises(ValueError):method(json.dumps(bad),packet,pin)
            self.assertEqual(p.run_compact(meta,packet,pin)[1],compact)
    def test_all_assertion_kinds(self):
        for rel in (False,True):
            raw,cfg=generated(32,rel);cfg['scenarios']=cfg['scenarios'][:4]
            for s in cfg['scenarios']:
                s['assertions']=[
                    dict(name='m',kind='final',field='mode',value='Work'),
                    dict(name='a',kind='final',field='a',value=3),
                    dict(name='ever',kind='eventually',mode='Idle'),
                    dict(name='never',kind='never',mode='Done'),
                    dict(name='qe',kind='query_eventually',query='middle'),
                    dict(name='qn',kind='query_never',query='boundary')]
            self.compare(raw,cfg)
            if rel:self.compare(wrap(raw,'State',True),cfg,True)
        raw,cfg=fixture.NativeFrontendTests.generated(None,7,3);cfg['scenarios']=cfg['scenarios'][:4]
        for s in cfg['scenarios']:
            s['assertions']['r']=[
                dict(name='f',kind='final',field='mode',value='Red'),
                dict(name='ever',kind='eventually',field='gate',value=True),
                dict(name='never',kind='never',field='mode',value='Blue'),
                dict(name='qe',kind='query_eventually',query='pair'),
                dict(name='qn',kind='query_never',query='pair')]
            s['assertions']['d']=[
                dict(name='f',kind='final',field='x0',value=True),
                dict(name='qe',kind='query_eventually',query='parity'),
                dict(name='qn',kind='query_never',query='parity'),
                dict(name='qa',kind='query_always',query='parity')]
        self.compare(raw,cfg);self.compare(wrap(raw,'Top'),cfg,True)
    def test_empty_and_periodic(self):
        raw,cfg=generated(16,True);cfg['format']='glyph.verified-region.periodic.v1';s=cfg['scenarios'][0];cfg['scenarios']=[dict(name='period',initial_state=s['initial_state'],spans=[dict(duration=3,input=s['initial_input'])],repeats=50,assertions=[])]
        self.compare(raw,cfg)
if __name__=='__main__':unittest.main()
