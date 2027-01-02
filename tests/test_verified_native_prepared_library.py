"""Explicit prepared proof handles: diverse input, exact contract and lifetime."""
import copy,hashlib,json,shutil,tempfile,unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_direct_library import NativeDirectLibrary
from glyph.verified_native_region_cli import verify as verify_region
from glyph.verified_native_multi_verify import verify as verify_multi
from glyph.verified_native_island_verify import verify as verify_island
from test_verified_native_packet import sidecar
from test_verified_native_island import wrap
from test_verified_native_region_frontend import generated
import test_verified_native_multi_frontend as fixture

class PreparedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20 OpenSSL')
        cls.tmp=tempfile.TemporaryDirectory();cls.libpath=Path(cls.tmp.name)/'direct.so';pin=build(cls.libpath,shared=True)['sha256'];cls.lib=NativeDirectLibrary(cls.libpath,pin)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def exercise(self,raw,cfg,island=False):
        c=sidecar(cfg)['contract']
        with self.lib.prepare(raw,json.dumps(c),'step',pure_island=island) as prepared:
            proof=prepared.artifacts();cert=json.loads(proof['certificate'])
            self.assertTrue(cert['source_proof_prepared'])
            self.assertEqual(json.loads(proof['resolved-contract']),{**c,**({'queries':[]} if 'queries' not in c and 'components' not in c else {})})
            if island:self.assertTrue(verify_island(raw,'step',cfg,proof['island-source'].decode(),proof['plan'])['verified'])
            elif 'components' in cfg:self.assertTrue(verify_multi(raw,'step',cfg['components'],proof['plan'])['verified'])
            else:self.assertTrue(verify_region(raw,'step',cfg.get('queries',[]),proof['plan'])[1]['verified'])
            calls=[]
            for i,item in enumerate(cfg['scenarios']):
                q=copy.deepcopy(cfg);q['scenarios']=[copy.deepcopy(item)];q['scenarios'][0]['name']=f'input-{i}'
                ok,a=self.lib.run(raw,json.dumps(q),'step',pure_island=island)
                packet=a['packet'];meta=json.dumps(sidecar(q));pin=hashlib.sha256(packet).hexdigest()
                expected_pass,expected=self.lib.run(raw,meta,'step',pure_island=island,packet=packet,packet_sha256=pin)
                self.assertEqual(ok,expected_pass);self.assertEqual(proof['plan'],expected['plan'])
                calls.append((meta,packet,pin,expected_pass,expected))
            self.assertGreater(len(set(x[4]['result'] for x in calls)),1)
            def run(i):
                meta,packet,pin,ok,expected=calls[i%len(calls)]
                actual,got=prepared.run(meta,packet,pin);self.assertEqual(actual,ok)
                for k,v in expected.items():
                    if k=='certificate':
                        cert=json.loads(got[k]);self.assertTrue(cert.pop('source_proof_reused'));self.assertEqual(cert,json.loads(v))
                    else:self.assertEqual(got[k],v,(i,k))
                return True
            with ThreadPoolExecutor(max_workers=4) as ex:self.assertTrue(all(ex.map(run,range(32))))
            meta,packet,pin,*_=calls[0]
            with self.assertRaisesRegex(ValueError,'SHA256'):prepared.run(meta,packet,'0'*64)
            bad=json.loads(meta);bad['scenarios'][0]['ticks']+=1
            with self.assertRaises(ValueError):prepared.run(json.dumps(bad),packet,pin)
            bad=json.loads(meta)
            if 'components' in cfg:
                k=next(iter(bad['contract']['components']));bad['contract']['components'][k]['queries']=[]
            else:bad['contract']['queries']=[]
            with self.assertRaisesRegex(ValueError,'contract'):prepared.run(json.dumps(bad),packet,pin)
            # A rejected run doesn't poison the same prepared handle.
            self.assertTrue(run(0))
        with self.assertRaisesRegex(ValueError,'closed'):prepared.artifacts()
        with self.assertRaisesRegex(ValueError,'closed'):prepared.run(meta,packet,pin)
        prepared.close()
    def test_diverse_packets_and_concurrency(self):
        raw,cfg=generated(32,False);cfg['scenarios']=cfg['scenarios'][:4]
        self.exercise(raw,cfg);self.exercise(wrap(raw,'State',True),cfg,True)
        raw,cfg=generated(64,True);cfg['format']='glyph.verified-region.periodic.v1';cfg['scenarios']=cfg['scenarios'][:4]
        for i,s in enumerate(cfg['scenarios']):
            for k in ('ticks','events','initial_input'):s.pop(k)
            s['spans']=[dict(duration=3,input=dict(x='Run',enable=True)),dict(duration=2,input=dict(x='Hold',enable=False))];s['repeats']=1+i*8;s['assertions']=[]
        self.exercise(raw,cfg)
        raw,cfg=fixture.NativeFrontendTests.generated(None,7,3);cfg['scenarios']=cfg['scenarios'][:4]
        self.exercise(raw,cfg);self.exercise(wrap(raw,'Top'),cfg,True)
    def test_different_original_and_contract_rejected(self):
        raw,cfg=generated(8,False);cfg['scenarios']=cfg['scenarios'][:2];c=sidecar(cfg)['contract']
        with self.lib.prepare(raw,json.dumps(c),'step') as p:
            changed=raw.replace('5>s.a','4>s.a')
            ok,other=self.lib.run(changed,json.dumps(cfg),'step');packet=other['packet'];pin=hashlib.sha256(packet).hexdigest()
            with self.assertRaisesRegex(ValueError,'identity'):p.run(json.dumps(sidecar(cfg)),packet,pin)
            ok,valid=self.lib.run(raw,json.dumps(cfg),'step');packet=valid['packet'];pin=hashlib.sha256(packet).hexdigest()
            bad=json.loads(json.dumps(sidecar(cfg)));bad['contract']['format']='glyph.verified-region.periodic.v1'
            with self.assertRaisesRegex(ValueError,'contract'):p.run(json.dumps(bad),packet,pin)
        with self.assertRaises(ValueError):self.lib.prepare(raw,json.dumps(cfg),'step')
        with self.assertRaises(ValueError):self.lib.prepare(raw.replace('5>s.a','s.a>=0'),json.dumps(c),'step')
        with self.assertRaises(ValueError):self.lib.prepare(raw,json.dumps({'format':'glyph.verified-auto.scenarios.v1','observations':{'queries':[]}}),'step')
if __name__=='__main__':unittest.main()
