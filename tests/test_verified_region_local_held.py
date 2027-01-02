"""Per-input local monotone/acyclic proof from complete reachable mode graph."""
import unittest,shutil,tempfile,subprocess,ctypes as C,random,struct,itertools,concurrent.futures
from pathlib import Path
from glyph.verified_region_plan_cli import compile_plan
from glyph.verified_region_packet import RegionInputEncoder
U=C.c_uint64;SZ=C.c_size_t;PTR=C.c_void_p
SOURCE='''+Mode=Rise|Fall|End|LoopA|LoopB
*State(mode:Mode,a:u32,b:u32)
*Input(go:B,exit:B)
>step(s:State,x:Input):State
  x.exit&s.mode==Fall >> State(LoopA,s.a,s.b)
  s.mode==Rise&x.go&s.a<30000000 >> State(Rise,s.a+1,s.b)
  s.mode==Rise&s.a>=30000000 >> State(Fall,s.a,s.b)
  s.mode==Fall&x.go&s.b<30000000 >> State(Fall,s.a,s.b+1)
  s.mode==Fall&s.b>=30000000 >> State(End,s.a,s.b)
  s.mode==LoopA&x.go&s.a<4294967295&s.b<4294967295 >> State(LoopA,s.a+1,s.b+1)
  s.mode==LoopA >> State(LoopB,s.a,s.b)
  s.mode==LoopB >> State(LoopA,s.a,s.b)
  _ >> s
'''
QUERIES=[dict(name='a_half',mode=None,terms=[dict(field='a',op='>=',value=15000000)]),dict(name='b_half',mode=None,terms=[dict(field='b',op='>=',value=15000000)])]
AUDIT=r'''
#include "glyph_region_resident_v1.cpp"
template<size_t N> bool local(const Base* b,uint32_t* a,uint32_t* f,size_t n){auto p=dynamic_cast<const Plan<N>*>(b);if(!p)return false;if(p->NI!=n)throw 1;std::copy(p->LOCAL_ACYCLIC.begin(),p->LOCAL_ACYCLIC.end(),a);std::copy(p->LOCAL_FAST.begin(),p->LOCAL_FAST.end(),f);return true;}
extern "C" int glyph_probe_local(const Base*b,uint32_t*a,uint32_t*f,size_t n){try{return local<0>(b,a,f,n)||local<1>(b,a,f,n)||local<2>(b,a,f,n)||local<3>(b,a,f,n)||local<4>(b,a,f,n)?0:1;}catch(...){return 1;}}
'''
@unittest.skipUnless(shutil.which('g++'),'g++ required')
class LocalHeldTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory();d=Path(cls.tmp.name);src=d/'audit.cpp';src.write_text(AUDIT);lib=d/'audit.so';resources=Path(__file__).resolve().parents[1]/'glyph'/'resources'
  subprocess.run(['g++','-std=c++20','-O2','-shared','-fPIC','-pthread','-I',str(resources),str(src),'-o',str(lib)],check=True,capture_output=True,timeout=180)
  cls.l=C.CDLL(str(lib));cls.l.glyph_region_create.argtypes=[PTR,SZ,PTR,PTR,SZ];cls.l.glyph_region_create.restype=PTR;cls.l.glyph_region_destroy.argtypes=[PTR];cls.l.glyph_region_run_detailed.argtypes=[PTR,PTR,SZ,C.c_uint,U,PTR,SZ,C.POINTER(SZ),C.POINTER(U),C.POINTER(U),SZ,PTR,SZ];cls.l.glyph_probe_local.argtypes=[PTR,PTR,PTR,SZ]
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def create(self):
  model,plan,_=compile_plan(SOURCE,'step',QUERIES);n=struct.unpack_from('<Q',plan,104)[0];w=(U*n).from_buffer_copy(plan[112:]);e=C.create_string_buffer(1024);h=self.l.glyph_region_create(w,n,plan[8:40],e,len(e));self.assertTrue(h,e.value);return model,plan,h
 def run_packet(self,h,pk,eng=4,cap=200000000,fail=False):
  out=C.create_string_buffer(b'X'*186,186);used=SZ(99);st=(U*7)(*([99]*7));dt=(U*7)(*([99]*7));e=C.create_string_buffer(1024);rc=self.l.glyph_region_run_detailed(h,pk,len(pk),eng,cap,out,len(out),C.byref(used),st,dt,7,e,len(e))
  if fail:
   self.assertNotEqual(rc,0);self.assertEqual(used.value,0);self.assertEqual(out.raw,b'X'*186);self.assertEqual(list(st),[0]*7);self.assertEqual(list(dt),[0]*7);return
  self.assertEqual(rc,0,e.value);self.assertEqual(used.value,186);self.assertEqual(list(st),list(dt));return out.raw,list(st)
 def test_independent_local_proof_masks_across_all_modes_and_inputs(self):
  _,plan,h=self.create()
  try:
   n=struct.unpack_from('<Q',plan,104)[0];it=iter(struct.unpack_from(f'<{n}Q',plan,112));dim,nm,ni,nq,nc=[next(it)for _ in range(5)];hi=[next(it)for _ in range(dim)];up=[tuple(next(it)for _ in range(next(it)))for _ in hi];cells=list(itertools.product(*(range(len(c))for c in up)));rows=[tuple(next(it)for _ in range(1+2*dim))for _ in range(nm*ni*nc)];masks=(C.c_uint32*ni)();fast=(C.c_uint32*ni)();self.assertEqual(self.l.glyph_probe_local(h,masks,fast,ni),0);checked=0
   for iv in range(ni):
    edges=[set()for _ in range(nm)];bad=set();multi=set();dirs=[[set()for _ in range(dim)]for _ in range(nm)]
    for m in range(nm):
     for j,c in enumerate(cells):
      a=rows[(iv*nm+m)*nc+j];to=a[0]
      if to!=m:edges[m].add(to);continue
      moving=0
      for k in range(dim):
       op,val=a[1+2*k:3+2*k];lo=up[k][c[k]-1]+1 if c[k]else 0;hi=up[k][c[k]]
       if op in (2,3)and val:moving+=1;dirs[m][k].add(op)
       elif op==1 and not(lo==hi==val):
        if val>=hi:dirs[m][k].add(2)
        elif val<=lo:dirs[m][k].add(3)
        else:bad.add(m)
      if moving>1:multi.add(m)
     if any(len(x)>1 for x in dirs[m]):bad.add(m)
    for m in range(nm):
     seen=set();stack=list(edges[m])
     while stack:
      k=stack.pop()
      if k not in seen:seen.add(k);stack.extend(edges[k])
     if m in seen:bad.add(m)
    for m in range(nm):
     seen=set();stack=[m]
     while stack:
      k=stack.pop()
      if k not in seen:seen.add(k);stack.extend(edges[k])
     self.assertEqual(bool(masks[iv]>>m&1),not bool(seen&bad));self.assertEqual(bool(fast[iv]>>m&1),not bool(seen&(bad|multi)));checked+=1
   self.assertEqual(checked,20);self.assertEqual(list(masks),[7,4,7,4]);self.assertEqual(list(fast),[7,4,7,4])
  finally:self.l.glyph_region_destroy(h)
 def test_local_paths_and_later_cycle_fallback_with_wire_validation(self):
  model,_,h=self.create();enc=RegionInputEncoder(model);r=random.Random(233)
  try:
   packets=[]
   for i in range(16):
    ticks=5000;times=sorted(r.sample(range(ticks),2000));events=[(t,dict(go=bool(r.randrange(2)),exit=bool(i%2 and r.randrange(5)==0)))for t in times];packets.append(enc.encode_full('Rise',dict(a=29999990,b=29999990),dict(go=True,exit=False),ticks,events))
   ref=[self.run_packet(h,x,0)[0]for x in packets];expected=[self.run_packet(h,x)for x in packets];self.assertEqual(ref,[x[0]for x in expected]);
   with concurrent.futures.ThreadPoolExecutor(max_workers=8)as ex:self.assertEqual(list(ex.map(lambda x:self.run_packet(h,x),packets*2)),expected*2)
   for exit in (False,True):
    ticks=100000000;times=sorted(r.sample(range(1,ticks),100000));ev=[(t,dict(go=bool(r.randrange(2)),exit=False))for t in times]
    if exit:ev[-100]=(ev[-100][0],dict(go=True,exit=True))
    pk=enc.encode_full('Rise',dict(a=0,b=0),dict(go=True,exit=False),ticks,ev);out,stats=self.run_packet(h,pk);self.assertEqual(out,self.run_packet(h,pk,3)[0]);self.assertEqual(self.run_packet(h,pk,cap=stats[5]),(out,stats))
    if stats[5]>1:self.run_packet(h,pk,cap=stats[5]-1,fail=True)
    bad=bytearray(pk);struct.pack_into('<H',bad,len(pk)-2,65535);self.run_packet(h,bytes(bad),fail=True)
  finally:self.l.glyph_region_destroy(h)
