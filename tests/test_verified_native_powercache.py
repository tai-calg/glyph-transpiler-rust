"""Prepared structural power sharing is exact across different packet states,
and never changes cold logical work accounting or its rejection boundary."""
import copy,ctypes as C,hashlib,json,shutil,subprocess,tempfile,unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_direct_library import NativeDirectLibrary
from glyph.verified_native_multi_verify import verify,split_artifact
from glyph.verified_multi_control import prepare_multi,run_multi
from glyph.assembly_frontend import parse_compilation_model
from test_verified_native_packet import sidecar
import test_verified_native_multi_frontend as fixture

class PowerCacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20 OpenSSL')
        cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name);p=cls.root/'direct.so';pin=build(p,shared=True)['sha256'];cls.lib=NativeDirectLibrary(p,pin)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def test_structural_cache_distinct_data_and_concurrent(self):
        for shared in (False,True):
            raw,cfg=fixture.NativeFrontendTests.generated(None,31,7)
            if shared:
                raw=raw.replace('*Top(r:RA,k:RB,d:D,e:D)','*Top(r:RA,k:RB,d:D,e:D,d2:D,d3:D)')
                lines=raw.splitlines()
                for j,line in enumerate(lines):
                    if line.startswith('>step('):lines[j]=line[:-1]+',fd(s.d2,DI(s.r.gate&!x.control.hold,x.ext.inject,s.k.gate|x.ext.mix)),fd(s.d3,DI(s.r.gate&!x.control.hold,x.ext.inject,s.k.gate|x.ext.mix)))'
                raw='\n'.join(lines)+'\n'
                for k in ('d2','d3'):cfg['components'][k]=copy.deepcopy(cfg['components']['d'])
            base=copy.deepcopy(cfg['scenarios'][3]);base['ticks']=100_000_000;base['events']=[]
            base['assertions']={k:[] for k in cfg['components']}
            if shared:
                for k in ('d2','d3'):base['initial_state'][k]=copy.deepcopy(base['initial_state']['d'])
            contract=sidecar(cfg)['contract']
            with self.lib.prepare(raw,json.dumps(contract),'step') as p:
                self.assertTrue(verify(raw,'step',cfg['components'],p.artifacts()['plan'])['verified'])
                cases=[]
                for i in range(5):
                    s=copy.deepcopy(base);s['name']=f'input-{i}';s['ticks']-=i*13
                    # Same control plan/held input, different affine state and horizon.
                    s['initial_state']['d'][f'x{i}']=not s['initial_state']['d'][f'x{i}']
                    if shared:s['initial_state']['d2'][f'x{i+2}']=not s['initial_state']['d2'][f'x{i+2}']
                    q=copy.deepcopy(cfg);q['scenarios']=[s]
                    ok,old=self.lib.run(raw,json.dumps(q),'step');packet=old['packet'];meta=json.dumps(sidecar(q));pin=hashlib.sha256(packet).hexdigest()
                    # Independent source-level periodic reference on every distinct state.
                    ref=run_multi(prepare_multi(parse_compilation_model(raw,'<memo independent>'),'step',q['components']),q)
                    report=json.loads(old['report']);self.assertEqual(report['scenarios'][0]['last_state'],ref['scenarios'][0]['last_state'])
                    for k,v in ref['scenarios'][0]['observations'].items():
                        actual=copy.deepcopy(report['scenarios'][0]['observations'][k])
                        if 'queries' not in v and actual.get('queries')=={}:actual.pop('queries')
                        self.assertEqual(actual,json.loads(json.dumps(v)))
                    cases.append((meta,packet,pin,ok,old))
                self.assertEqual(p.memo_stats(),dict(entries=0,hits=0,extensions=0))
                def run(i):
                    meta,packet,pin,ok,old=cases[i%len(cases)]
                    a,r=p.run(meta,packet,pin);self.assertEqual(a,ok)
                    for f in ('plan','packet','result','report'):self.assertEqual(r[f],old[f])
                    a,c=p.run_compact(meta,packet,pin);self.assertEqual(a,ok);self.assertEqual(c['result'],old['result'])
                    self.assertEqual(json.loads(c['report'])['diagnostics'],json.loads(old['report'])['diagnostics'])
                    return True
                self.assertTrue(run(0));first=p.memo_stats();self.assertGreater(first['entries'],0);self.assertGreater(first['extensions'],0)
                with ThreadPoolExecutor(max_workers=4) as ex:self.assertTrue(all(ex.map(run,range(1,21))))
                last=p.memo_stats();self.assertGreater(last['hits'],first['hits']);self.assertLessEqual(last['entries'],64)
                self.assertGreater(len(set(x[4]['result'] for x in cases)),1)

    def test_cached_work_limit_not_relaxed(self):
        raw,cfg=fixture.NativeFrontendTests.generated(None,31,7);cfg['scenarios']=cfg['scenarios'][3:4]
        cfg['scenarios'][0]['ticks']=1_000_000;cfg['scenarios'][0]['events']=[]
        ok,out=self.lib.run(raw,json.dumps(cfg),'step')
        fp,_,_,words,_=split_artifact(out['plan'])
        packet=out['packet'];expected=out['result'];report=json.loads(out['report']);work=report['diagnostics']['stats'][3]
        self.assertGreater(work,1)
        native=self.root/'raw-resident.so';source=Path(__file__).resolve().parents[1]/'glyph/resources/glyph_multi_resident_v1.cpp'
        subprocess.run(['g++','-std=c++20','-O3','-shared','-fPIC','-DGLYPH_NATIVE_LINK_ISOLATE',str(source),'-o',str(native)],check=True,capture_output=True,timeout=180)
        l=C.CDLL(str(native));wu=(C.c_uint64*len(words))(*words)
        l.glyph_multi_prepared_create.argtypes=[C.POINTER(C.c_uint64),C.c_size_t,C.c_char_p];l.glyph_multi_prepared_create.restype=C.c_void_p
        l.glyph_multi_prepared_destroy.argtypes=[C.c_void_p];l.glyph_multi_prepared_destroy.restype=None
        l.glyph_multi_prepared_run.argtypes=[C.c_void_p,C.c_char_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.c_uint64];l.glyph_multi_prepared_run.restype=C.c_int
        l.glyph_multi_run_stats.argtypes=[C.c_int,C.POINTER(C.c_uint64),C.c_size_t,C.c_char_p,C.c_char_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.c_uint64];l.glyph_multi_run_stats.restype=C.c_int
        h=l.glyph_multi_prepared_create(wu,len(words),fp);self.assertTrue(h)
        try:
            buf=C.create_string_buffer(len(expected));stats=(C.c_uint64*4)()
            for iteration in range(3):
                self.assertEqual(l.glyph_multi_prepared_run(h,packet,len(packet),buf,len(buf),stats,work),0)
                self.assertEqual(buf.raw,expected);self.assertEqual(list(stats),report['diagnostics']['stats'])
            for budget in (1,work-1):
                cold=l.glyph_multi_run_stats(1,wu,len(words),fp,packet,len(packet),buf,len(buf),stats,budget)
                warm=l.glyph_multi_prepared_run(h,packet,len(packet),buf,len(buf),stats,budget)
                self.assertEqual(cold,5);self.assertEqual(warm,cold)
        finally:l.glyph_multi_prepared_destroy(h)
if __name__=='__main__':unittest.main()
