"""Proof of held-input equivalence on every reachable mode/counter cell."""
import concurrent.futures,ctypes as C,itertools,random,shutil,struct,subprocess,tempfile,unittest
from pathlib import Path
from glyph.verified_region_plan_cli import compile_plan
from glyph.verified_region_packet import RegionInputEncoder
U=C.c_uint64;SZ=C.c_size_t;PTR=C.c_void_p
SOURCE='''+Mode=Rise|Fall|Hold|Other
*State(mode:Mode,a:u32,b:u32)
*Input(go:B,aux1:B,aux2:B,selector:B)
>step(s:State,x:Input):State
  s.mode==Rise&x.go&s.a<30000000 >> State(Rise,s.a+1,s.b)
  s.mode==Rise&s.a>=30000000 >> State(Fall,s.a,s.b)
  s.mode==Fall&x.go&s.b<30000000 >> State(Fall,s.a,s.b+1)
  s.mode==Fall&s.b>=30000000 >> State(Hold,s.a,s.b)
  s.mode==Hold&!x.go >> State(Rise,0,0)
  s.mode==Other&x.selector >> State(Rise,0,0)
  _ >> s
'''
DISTINCT=SOURCE.replace('  s.mode==Fall&x.go&s.b<30000000 >>','  s.mode==Fall&x.selector >> State(Other,s.a,s.b)\n  s.mode==Fall&x.go&s.b<30000000 >>')
QUERIES=[dict(name='a_half',mode=None,terms=[dict(field='a',op='>=',value=15000000)]),dict(name='b_half',mode=None,terms=[dict(field='b',op='>=',value=15000000)]),dict(name='rare',mode='Other',terms=[])]
AUDIT=r'''
#include "glyph_region_resident_v1.cpp"
template<size_t N> bool audit(const Base* b,uint16_t* out,size_t n){auto p=dynamic_cast<const Plan<N>*>(b);if(!p)return false;if(!p->semantic_ready()||p->SEMANTIC_CLASS.size()!=n)throw std::runtime_error("shape");std::copy(p->SEMANTIC_CLASS.begin(),p->SEMANTIC_CLASS.end(),out);return true;}
extern "C" int glyph_probe_semantic_audit(const Base* b,uint16_t* out,size_t n){try{if(!b||!out)return 1;return (audit<0>(b,out,n)||audit<1>(b,out,n)||audit<2>(b,out,n)||audit<3>(b,out,n)||audit<4>(b,out,n))?0:1;}catch(...){return 1;}}
'''
@unittest.skipUnless(shutil.which('g++'),'g++ required')
class ReachableClassesTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory();d=Path(cls.tmp.name);src=d/'audit.cpp';src.write_text(AUDIT);lib=d/'audit.so';resources=Path(__file__).resolve().parents[1]/'glyph'/'resources'
  subprocess.run(['g++','-std=c++20','-O2','-shared','-fPIC','-pthread','-I',str(resources),str(src),'-o',str(lib)],check=True,capture_output=True,timeout=180)
  cls.l=C.CDLL(str(lib));cls.l.glyph_region_create.argtypes=[PTR,SZ,PTR,PTR,SZ];cls.l.glyph_region_create.restype=PTR;cls.l.glyph_region_destroy.argtypes=[PTR];cls.l.glyph_region_run_detailed.argtypes=[PTR,PTR,SZ,C.c_uint,U,PTR,SZ,C.POINTER(SZ),C.POINTER(U),C.POINTER(U),SZ,PTR,SZ];cls.l.glyph_probe_semantic_audit.argtypes=[PTR,PTR,SZ]
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def create(self,raw):
  p,plan,_=compile_plan(raw,'step',QUERIES);n=struct.unpack_from('<Q',plan,104)[0];w=(U*n).from_buffer_copy(plan[112:]);error=C.create_string_buffer(1024);h=self.l.glyph_region_create(w,n,plan[8:40],error,len(error));self.assertTrue(h,error.value);return p,plan,h
 def run_packet(self,h,pk,engine=4,cap=200000000,fail=False):
  out=C.create_string_buffer(b'X'*186,186);used=SZ(99);st=(U*7)(*([99]*7));dt=(U*7)(*([99]*7));e=C.create_string_buffer(1024);rc=self.l.glyph_region_run_detailed(h,pk,len(pk),engine,cap,out,len(out),C.byref(used),st,dt,7,e,len(e))
  if fail:
   self.assertNotEqual(rc,0);self.assertEqual(used.value,0);self.assertEqual(out.raw,b'X'*186);self.assertEqual(list(st),[0]*7);self.assertEqual(list(dt),[0]*7);return
  self.assertEqual(rc,0,e.value);self.assertEqual(used.value,186);self.assertEqual(list(st),list(dt));return out.raw,list(st)
 def test_exact_reachable_class_pairs_and_nonlocal_counterexamples(self):
  all_pairs=local=rejected=0
  for raw in (SOURCE,DISTINCT):
   _,plan,h=self.create(raw)
   try:
    n=struct.unpack_from('<Q',plan,104)[0];it=iter(struct.unpack_from(f'<{n}Q',plan,112));dim,nm,ni,nq,nc=[next(it)for _ in range(5)];self.assertEqual(dim,2)
    for _ in range(dim):next(it)
    for _ in range(dim):[next(it)for _ in range(next(it))]
    rows=[tuple(next(it)for _ in range(1+2*dim))for _ in range(nm*ni*nc)]
    def row(v,m):return tuple(rows[(v*nm+m)*nc:(v*nm+m+1)*nc])
    def reach(v,start):
     seen=set();q=[start]
     while q:
      m=q.pop()
      if m not in seen:seen.add(m);q.extend(x[0]for x in row(v,m))
     return seen
    got=(C.c_uint16*(nm*ni))();self.assertEqual(self.l.glyph_probe_semantic_audit(h,got,len(got)),0)
    for m,a,b in itertools.product(range(nm),range(ni),range(ni)):
     ar=reach(a,m);br=reach(b,m);same=ar==br and all(row(a,k)==row(b,k)for k in ar);self.assertEqual(got[m*ni+a]==got[m*ni+b],same);all_pairs+=1
     local+=same and any(row(a,k)!=row(b,k)for k in range(nm));rejected+=row(a,m)==row(b,m)and not same
   finally:self.l.glyph_region_destroy(h)
  self.assertGreaterEqual(all_pairs,2048);self.assertGreater(local,100);self.assertGreater(rejected,100)
 def test_nonstationary_window_steps_and_malformed_records(self):
  rng=random.Random(93232)
  for raw in (SOURCE,DISTINCT):
   p,_,h=self.create(raw);enc=RegionInputEncoder(p)
   def inp(go=True,sel=False):return dict(go=go,selector=sel,aux1=bool(rng.randrange(2)),aux2=bool(rng.randrange(2)))
   try:
    small=[]
    for _ in range(12):
     ticks=5000;times=sorted(rng.sample(range(ticks),2000));ev=[(t,inp(rng.randrange(10)!=0,bool(rng.randrange(2))))for t in times]
     small.append(enc.encode_full(rng.choice(['Rise','Fall','Hold','Other']),{'a':rng.choice([0,29999999,30000000]),'b':rng.choice([0,29999999,30000000])},inp(),ticks,ev))
    ref=[self.run_packet(h,x,0)[0]for x in small];expected=[self.run_packet(h,x)for x in small];self.assertEqual([z[0]for z in expected],ref)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8)as ex:self.assertEqual(list(ex.map(lambda x:self.run_packet(h,x),small*2)),expected*2)
    ticks=100000000;count=100000;times=sorted(rng.sample(range(1,ticks),count));ev=[(t,inp(sel=bool(rng.randrange(2))))for t in times];pk=enc.encode_full('Rise',{'a':0,'b':0},inp(),ticks,ev);out,stats=self.run_packet(h,pk);self.assertEqual(out,self.run_packet(h,pk,1)[0]);self.assertEqual(self.run_packet(h,pk),(out,stats))
    if raw==SOURCE:
     self.assertLess(stats[1],100);self.assertEqual(struct.unpack_from('<QQ',out,56),(30000001,0));self.assertEqual(struct.unpack_from('<QQ',out,72),(30000001,30000001));self.assertEqual(struct.unpack_from('<QQ',out,88),(39999999,60000002));self.assertEqual(struct.unpack_from('<HQQ',out,168),(2,30000000,30000000))
    for k in (0,1,127,128,4095,4096,count-2,count-1):
     bad=bytearray(pk);struct.pack_into('<H',bad,76+10*k+8,65535);self.run_packet(h,bytes(bad),fail=True)
     bad=bytearray(pk);struct.pack_into('<Q',bad,76+10*k,ticks);self.run_packet(h,bytes(bad),fail=True)
    self.assertEqual(self.run_packet(h,pk,cap=stats[5]),(out,stats))
    if stats[5]>1:self.run_packet(h,pk,cap=stats[5]-1,fail=True)
   finally:self.l.glyph_region_destroy(h)
