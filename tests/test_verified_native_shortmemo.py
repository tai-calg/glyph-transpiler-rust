"""Cross-invocation short-span transforms, never observation or result caching."""
import copy,ctypes as C,hashlib,json,random,shutil,subprocess,tempfile,unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_direct_library import NativeDirectLibrary
from glyph.verified_native_multi_verify import verify,split_artifact
from glyph.verified_multi_control import prepare_multi,run_multi
from glyph.assembly_frontend import parse_compilation_model
from test_verified_native_packet import sidecar
import test_verified_native_multi_frontend as fixture

def short_case(shared=False,n=31):
    raw,cfg=fixture.NativeFrontendTests.generated(None,n,n//2)
    if shared:
        raw=raw.replace('*Top(r:RA,k:RB,d:D,e:D)','*Top(r:RA,k:RB,d:D,e:D,d2:D,d3:D)')
        lines=raw.splitlines()
        for j,line in enumerate(lines):
            if line.startswith('>step('):lines[j]=line[:-1]+',fd(s.d2,DI(s.r.gate&!x.control.hold,x.ext.inject,s.k.gate|x.ext.mix)),fd(s.d3,DI(s.r.gate&!x.control.hold,x.ext.inject,s.k.gate|x.ext.mix)))'
        raw='\n'.join(lines)+'\n'
        for k in ('d2','d3'):cfg['components'][k]=copy.deepcopy(cfg['components']['d'])
    def inp(j):return dict(control=dict(reset=j%17==0,hold=j%7==0),ext=dict(inject=bool(j&1),mix=bool(j&2)))
    base=copy.deepcopy(cfg['scenarios'][3]);base['assertions']={k:[] for k in cfg['components']}
    if shared:
        for k in ('d2','d3'):base['initial_state'][k]=copy.deepcopy(base['initial_state']['d'])
    rng=random.Random(421)
    rows=[]
    for k,period in enumerate((3,10,64,None)):
        s=copy.deepcopy(base);s['name']='row-'+str(k);s['events']=[];s['initial_input']=inp(0)
        s['initial_state']['d'][f'x{k}']=not s['initial_state']['d'][f'x{k}']
        tick=0
        for j in range(2300):
            s['events'].append(dict(tick=tick,set=inp(j if j%7 else max(0,j-1))))
            tick+=period if period else rng.randrange(1,72)
        s['ticks']=tick;rows.append(s)
    cfg['scenarios']=rows
    return raw,cfg

class ShortMemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20 OpenSSL')
        cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name);p=cls.root/'direct.so';pin=build(p,shared=True)['sha256'];cls.lib=NativeDirectLibrary(p,pin)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def test_new_state_duration_and_concurrent(self):
        for shared in (False,True):
            raw,cfg=short_case(shared,31)
            with self.lib.prepare(raw,json.dumps(sidecar(cfg)['contract']),'step') as p:
                self.assertTrue(verify(raw,'step',cfg['components'],p.artifacts()['plan'])['verified'])
                cases=[]
                for s in cfg['scenarios']:
                    q={**cfg,'scenarios':[s]}
                    ok,old=self.lib.run(raw,json.dumps(q),'step')
                    ref=run_multi(prepare_multi(parse_compilation_model(raw,'<short memo independent>'),'step',q['components']),q)
                    report=json.loads(old['report']);self.assertEqual(report['scenarios'][0]['last_state'],ref['scenarios'][0]['last_state'])
                    for k,v in ref['scenarios'][0]['observations'].items():
                        actual=copy.deepcopy(report['scenarios'][0]['observations'][k])
                        if 'queries' not in v and actual.get('queries')=={}:actual.pop('queries')
                        self.assertEqual(actual,json.loads(json.dumps(v)))
                    cases.append((json.dumps(sidecar(q)),old['packet'],ok,old))
                self.assertEqual(p.short_memo_stats(),dict(entries=0,hits=0,builds=0))
                def run(i):
                    meta,packet,ok,old=cases[i%len(cases)];pin=hashlib.sha256(packet).hexdigest()
                    a,r=p.run(meta,packet,pin);self.assertEqual(a,ok)
                    for f in ('packet','plan','result','report'):self.assertEqual(r[f],old[f])
                    a,c=p.run_compact(meta,packet,pin);self.assertEqual(a,ok);self.assertEqual(c['result'],old['result'])
                    self.assertEqual(json.loads(c['report'])['diagnostics'],json.loads(old['report'])['diagnostics'])
                    return True
                for i in range(4):self.assertTrue(run(i))
                first=p.short_memo_stats();self.assertGreater(first['entries'],0);self.assertGreater(first['builds'],0);self.assertLessEqual(first['entries'],256)
                with ThreadPoolExecutor(max_workers=4) as ex:self.assertTrue(all(ex.map(run,range(12))))
                last=p.short_memo_stats();self.assertGreater(last['hits'],first['hits']);self.assertLessEqual(last['entries'],256)
    def test_unresolved_witness_never_short_cached(self):
        raw,cfg=fixture.NativeFrontendTests.generated(None,7,3)
        s=copy.deepcopy(cfg['scenarios'][0]);s['name']='held';s['ticks']=20000;s['assertions']={k:[] for k in cfg['components']}
        s['initial_state']['r']={'mode':'Blue','gate':False};s['initial_state']['k']={'mode':'Small','gate':False}
        s['initial_state']['d']={k:False for k in s['initial_state']['d']};s['initial_state']['e']={k:False for k in s['initial_state']['e']}
        control={'reset':False,'hold':True};s['initial_input']=dict(control=control,ext={'inject':False,'mix':False})
        s['events']=[dict(tick=j*10,set={'control':control,'ext':{'inject':bool(j&1),'mix':False}}) for j in range(2000)];cfg['scenarios']=[s]
        ok,rawout=self.lib.run(raw,json.dumps(cfg),'step');packet=rawout['packet'];pin=hashlib.sha256(packet).hexdigest()
        with self.lib.prepare(raw,json.dumps(sidecar(cfg)['contract']),'step') as p:
            for _ in range(3):
                a,r=p.run(json.dumps(sidecar(cfg)),packet,pin);self.assertEqual(a,ok);self.assertEqual(r['result'],rawout['result'])
                self.assertEqual(r['report'],rawout['report'])
            self.assertEqual(p.short_memo_stats(),dict(entries=0,hits=0,builds=0))
    def test_exact_work_at_different_budgets(self):
        raw,cfg=short_case(False,7);cfg['scenarios']=cfg['scenarios'][1:2]
        ok,out=self.lib.run(raw,json.dumps(cfg),'step');fp,_,_,words,_=split_artifact(out['plan']);packet=out['packet'];expected=out['result'];work=json.loads(out['report'])['diagnostics']['stats'][3]
        native=self.root/'raw-resident.so';source=Path(__file__).resolve().parents[1]/'glyph/resources/glyph_multi_resident_v1.cpp'
        subprocess.run(['g++','-std=c++20','-O3','-shared','-fPIC','-DGLYPH_NATIVE_LINK_ISOLATE',str(source),'-o',str(native)],check=True,capture_output=True,timeout=180)
        l=C.CDLL(str(native));wu=(C.c_uint64*len(words))(*words)
        l.glyph_multi_prepared_create.argtypes=[C.POINTER(C.c_uint64),C.c_size_t,C.c_char_p];l.glyph_multi_prepared_create.restype=C.c_void_p
        l.glyph_multi_prepared_destroy.argtypes=[C.c_void_p];l.glyph_multi_prepared_destroy.restype=None
        l.glyph_multi_prepared_run.argtypes=[C.c_void_p,C.c_char_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.c_uint64];l.glyph_multi_prepared_run.restype=C.c_int
        l.glyph_multi_run_stats.argtypes=[C.c_int,C.POINTER(C.c_uint64),C.c_size_t,C.c_char_p,C.c_char_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.c_uint64];l.glyph_multi_run_stats.restype=C.c_int
        h=l.glyph_multi_prepared_create(wu,len(words),fp);self.assertTrue(h)
        try:
            a=C.create_string_buffer(len(expected));b=C.create_string_buffer(len(expected));sa=(C.c_uint64*4)();sb=(C.c_uint64*4)()
            for budget in (200000000,work,work-1,work//2,10000,1,200000000):
                a=C.create_string_buffer(len(expected));b=C.create_string_buffer(len(expected));sa=(C.c_uint64*4)();sb=(C.c_uint64*4)()
                ra=l.glyph_multi_run_stats(1,wu,len(words),fp,packet,len(packet),a,len(a),sa,budget)
                rb=l.glyph_multi_prepared_run(h,packet,len(packet),b,len(b),sb,budget)
                self.assertEqual(ra,rb)
                if not ra:self.assertEqual((a.raw,list(sa)),(b.raw,list(sb)))
        finally:l.glyph_multi_prepared_destroy(h)
if __name__=='__main__':unittest.main()
