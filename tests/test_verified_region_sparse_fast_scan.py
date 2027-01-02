"""Sparse fast descriptors are closed under held transitions; fused scan
preserves observations, exact wire rejection and deterministic work limits."""
import unittest,shutil,tempfile,subprocess,ctypes as C,random,struct,concurrent.futures
from pathlib import Path
from glyph.verified_region_plan_cli import compile_plan
from glyph.verified_region_packet import RegionInputEncoder
U=C.c_uint64;SZ=C.c_size_t;PTR=C.c_void_p
MODES=['Ready','Done']+['Cycle'+chr(65+i) for i in range(14)]
SOURCE='+Mode='+'|'.join(MODES)+'\n*State(mode:Mode,a:u32,b:u32)\n*Input(go:B,out:B)\n>step(s:State,x:Input):State\n  x.out&s.mode==Ready >> State(CycleA,s.a,s.b)\n  s.mode==Ready&x.go&s.a<1000000 >> State(Ready,s.a+1,s.b)\n  s.mode==Ready&s.a>=1000000 >> State(Done,s.a,s.b)\n'+''.join(f'  s.mode=={m} >> State({MODES[2+(i+1)%14]},s.a,s.b)\n'for i,m in enumerate(MODES[2:]))+'  _ >> s\n'
QUERIES=[dict(name=f'{k}{i}',mode=None,terms=[dict(field=k,op='>=',value=200000*i)])for k in ('a','b')for i in range(1,8)]
AUDIT=r'''
#include "glyph_region_resident_v1.cpp"
template<size_t N> bool audit(const Base* b,size_t* counts,size_t n){
 auto p=dynamic_cast<const Plan<N>*>(b);if(!p)return false;
 if(n!=p->NM*p->NI||!p->maybe_fast(100000))throw 1;
 for(size_t g=0;g<n;g++){
  auto len=(g+1<n?p->FAST_BASE[g+1]:p->FAST_FLAT.size())-p->FAST_BASE[g];
  bool valid=p->local_fast(g/p->NM,g%p->NM)||p->FAST_CONSTANT[g/p->NM];
  if(valid!=(len>0))throw 2;
  counts[g]=len;
  if(valid)for(size_t c=0;c<p->NC;c++){
   auto to=p->TABLE[g*p->NC+c].mode;
   if(!p->local_fast(g/p->NM,to)&&!p->FAST_CONSTANT[g/p->NM])throw 3;
  }
 }
 return true;
}
extern "C" int glyph_probe_sparse(const Base*b,size_t*c,size_t n){try{return audit<0>(b,c,n)||audit<1>(b,c,n)||audit<2>(b,c,n)||audit<3>(b,c,n)||audit<4>(b,c,n)?0:1;}catch(...){return 1;}}
'''
@unittest.skipUnless(shutil.which('g++'),'g++ required')
class SparseFastScanTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory();d=Path(cls.tmp.name);src=d/'audit.cpp';src.write_text(AUDIT);so=d/'audit.so';resources=Path(__file__).resolve().parents[1]/'glyph'/'resources'
  subprocess.run(['g++','-std=c++20','-O2','-shared','-fPIC','-pthread','-I',str(resources),str(src),'-o',str(so)],check=True,capture_output=True,timeout=180)
  cls.l=C.CDLL(str(so));cls.l.glyph_region_create.argtypes=[PTR,SZ,PTR,PTR,SZ];cls.l.glyph_region_create.restype=PTR;cls.l.glyph_region_destroy.argtypes=[PTR];cls.l.glyph_region_run_detailed.argtypes=[PTR,PTR,SZ,C.c_uint,U,PTR,SZ,C.POINTER(SZ),C.POINTER(U),C.POINTER(U),SZ,PTR,SZ];cls.l.glyph_probe_sparse.argtypes=[PTR,PTR,SZ]
  cls.model,cls.plan,_=compile_plan(SOURCE,'step',QUERIES)
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def create(self):
  n=struct.unpack_from('<Q',self.plan,104)[0];w=(U*n).from_buffer_copy(self.plan[112:]);e=C.create_string_buffer(1024);h=self.l.glyph_region_create(w,n,self.plan[8:40],e,len(e));self.assertTrue(h,e.value);return h
 def run_pkt(self,h,pk,eng=4,cap=200000000,fail=False):
  # 16 modes + 14 queries => 30 observation items.
  n=56+16*30+2+16
  out=C.create_string_buffer(b'X'*n,n);used=SZ(99);st=(U*7)(*([99]*7));dt=(U*7)(*([99]*7));e=C.create_string_buffer(1024);rc=self.l.glyph_region_run_detailed(h,pk,len(pk),eng,cap,out,n,C.byref(used),st,dt,7,e,len(e))
  if fail:
   self.assertNotEqual(rc,0);self.assertEqual((used.value,out.raw,list(st),list(dt)),(0,b'X'*n,[0]*7,[0]*7));return
  self.assertEqual(rc,0,e.value);self.assertEqual((used.value,list(st)),(n,list(dt)));return out.raw,list(st)
 def test_exact_closed_sparse_table_and_all_modes(self):
  h=self.create();enc=RegionInputEncoder(self.model);r=random.Random(238)
  try:
   counts=(SZ*64)();self.assertEqual(self.l.glyph_probe_sparse(h,counts,64),0)
   # Only Ready under not-out and Done under every input are admissible.
   self.assertEqual(sum(x>0 for x in counts),6);self.assertLess(sum(counts),4096)
   for mode in MODES:
    for go in (False,True):
     for out in (False,True):
      # Gate threshold is 2176; cover all modes with dense nonperiodic labels.
      ticks=5500;times=sorted(r.sample(range(1,ticks),4500));ev=[(t,dict(go=bool(r.randrange(2)),out=bool(out and t==times[-500])))for t in times]
      pk=enc.encode_full(mode,dict(a=999900,b=123),dict(go=go,out=out),ticks,ev)
      self.assertEqual(self.run_pkt(h,pk)[0],self.run_pkt(h,pk,0)[0])
  finally:self.l.glyph_region_destroy(h)
 def test_scan_probe_boundaries_late_fallback_and_failures(self):
  h=self.create();enc=RegionInputEncoder(self.model);r=random.Random(2381)
  try:
   pks=[]
   for exit in (False,True):
    ticks=12000000;times=sorted(r.sample(range(1,ticks),10000));ev=[(t,dict(go=bool(r.randrange(2)),out=False))for t in times]
    if exit:ev[1000]=(ev[1000][0],dict(go=True,out=True))
    pks.append(enc.encode_full('Ready',dict(a=0,b=123),dict(go=True,out=False),ticks,ev))
   ref=[self.run_pkt(h,pk)for pk in pks]
   self.assertEqual([x[0]for x in ref],[self.run_pkt(h,pk,3)[0]for pk in pks])
   with concurrent.futures.ThreadPoolExecutor(max_workers=8)as ex:self.assertEqual(list(ex.map(lambda pk:self.run_pkt(h,pk),pks*4)),ref*4)
   for pk,(out,st) in zip(pks,ref):
    self.assertEqual(self.run_pkt(h,pk,cap=st[5]),(out,st))
    if st[5]>1:self.run_pkt(h,pk,cap=st[5]-1,fail=True)
    for offset,data in [(-2,struct.pack('<H',65535)),(-10,struct.pack('<Q',12000000)),(-10,pk[-20:-12])]:
     bad=bytearray(pk);bad[len(pk)+offset:len(pk)+offset+len(data)]=data;self.run_pkt(h,bytes(bad),fail=True)
    self.run_pkt(h,pk[:-1],fail=True)
  finally:self.l.glyph_region_destroy(h)
