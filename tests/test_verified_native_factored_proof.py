"""Independent complete Cartesian proof and lean fingerprint on large cells."""
import ctypes as C,hashlib,json,random,shutil,subprocess,tempfile,unittest
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_direct_library import NativeDirectLibrary
from glyph.verified_native_packet_encoder import NativePacketEncoder
from glyph.verified_native_region_cli import verify
from test_verified_region_sparse_fast_scan import SOURCE,QUERIES
def wide(width,rel=False,thresholds=3):
 modes=['Ready','Done']+['Phase'+chr(65+i) for i in range(6 if not rel else 2)]
 fields=['a','b','c','d'] if not rel else ['a','b','c']
 inp='go:B,out:B,reset:B' if not rel else 'go:B,out:B'
 raw='+Mode='+'|'.join(modes)+'\n*State(mode:Mode,'+','.join(f'{k}:u{width}' for k in fields)+')\n*Input('+inp+')\n>step(s:State,x:Input):State\n'
 def state(m,update={}):return 'State('+m+','+','.join(update.get(f,'s.'+f) for f in fields)+')'
 if not rel:raw+='  x.reset >> '+state('Ready',{f:'0' for f in fields})+'\n'
 raw+='  s.mode==Ready&x.go&s.a<3 >> '+state('Ready',{'a':'s.a+1'})+'\n'
 raw+='  s.mode==Ready&s.a>=3&(x.out|!x.go) >> '+state('Done')+'\n'
 if rel:
  raw+='  s.a<s.b&s.b<s.c&s.c<s.a >> '+state('Done',{'a':'s.a+1'})+'\n'
  raw+='  s.a<s.b&!(s.b>s.c)&x.go >> '+state('Done')+'\n'
 for i,m in enumerate(modes[2:]):raw+=f'  s.mode=={m} >> '+state(modes[2+(i+1)%(len(modes)-2)])+'\n'
 raw+='  _ >> s\n'
 qs=[dict(name=f'{f}{t}',mode=None,terms=[dict(field=f,op='>=',value=t)])for f in fields for t in range(1,thresholds+1)]
 return raw,qs
HASH_AUDIT=r'''
#define GLYPH_NATIVE_PROOF_LIBRARY
#include "glyph_native_multi_frontend.cpp"
extern "C" int hash_test(const U* w,size_t n,const U* d,size_t m,unsigned char* out){
 try{B prefix=bytes("test-prefix");Words words(w,w+n),desc(d,d+m);B full=prefix;for(U x:words)put(full,x);for(U x:desc)put(full,x);auto ref=sha(full);auto stream=sha_words(prefix,words,&desc),portable=sha_words(prefix,words,&desc,true);need(stream==ref&&portable==ref,"identity");memcpy(out,ref.data(),32);return 0;}catch(...){return 2;}
}
'''
@unittest.skipUnless(shutil.which('g++'),'g++ required')
class FactoredProofTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory();p=Path(cls.tmp.name)/'lib.so';pin=build(p,shared=True,jobs=2)['sha256'];cls.L=NativeDirectLibrary(p,pin)
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def check(self,raw,qs,fields,inp):
  contract=dict(format='glyph.verified-region.scenarios.v1',queries=qs)
  with self.L.prepare(raw,json.dumps(contract),'step')as p:
   a=p.artifacts();_,cert=verify(raw,'step',qs,a['plan']);self.assertTrue(cert['verified'])
   schema=json.loads(a['packet-schema']);r=random.Random(242);ticks=100000;times=sorted(r.sample(range(1,ticks),500))
   rows=[]
   for exit in (False,True):
    ev=[dict(tick=t,set=dict(go=bool(r.randrange(2)),out=bool(exit and i==100)))for i,t in enumerate(times)]
    rows.append(dict(name='out'if exit else 'safe',initial_state=dict(mode='Ready',**{k:i for i,k in enumerate(fields)}),initial_input=inp,ticks=ticks,events=ev,assertions=[dict(name='f',kind='final',field='mode',value='Done'),dict(name='q',kind='query_eventually',query=qs[0]['name'])]))
   meta,pk,pin=NativePacketEncoder(schema).encode(rows);sz=p.observation_size(pk);ok,ref=p.run_compact(meta,pk,pin);rep=json.loads(ref['report']);cnt=rep['assertion_count'];out=(C.c_uint8*sz)();bits=(C.c_uint8*((cnt+7)//8))()
   passed,n,dig,stats,nassert=self.L.run_source_checked_into(raw,meta,'step',pk,pin,out,bits)
   self.assertEqual((passed,n,dig,nassert,bytes(out),bytes(bits).hex()),(ok,sz,rep['result_sha256'],cnt,ref['result'],rep['assertion_bits_le_hex']))
   self.assertEqual(list(stats),rep['diagnostics']['stats'])
   before=(bytes(out),bytes(bits))
   for so,pk2,pin2 in [(raw+'\n',pk,pin),(raw,pk[:-1],hashlib.sha256(pk[:-1]).hexdigest()),(raw,pk,'0'*64)]:
    with self.assertRaises(ValueError):self.L.run_source_checked_into(so,meta,'step',pk2,pin2,out,bits)
    self.assertEqual((bytes(out),bytes(bits)),before)
 def test_complete_bitset_partitions_and_fresh_source(self):
  self.check(SOURCE,QUERIES,['a','b'],dict(go=True,out=False))
  # Exact boundary of 16,384 Cartesian rows, and relational 15,552 rows
  # with impossible order cells, including the u64 width boundary.
  for width,rel in ((8,False),(64,True)):
   raw,qs=wide(width,rel,3 if not rel else 2)
   self.check(raw,qs,['a','b','c']if rel else['a','b','c','d'],dict(go=True,out=False) if rel else dict(go=True,out=False,reset=False))
   bad=raw.replace('s.a<3','s.a>=0')
   with self.assertRaises(ValueError):self.L.prepare(bad,json.dumps(dict(format='glyph.verified-region.scenarios.v1',queries=qs)),'step')
 def test_lean_word_stream_native_and_portable(self):
  d=Path(self.tmp.name);cpp=d/'hash.cpp';cpp.write_text(HASH_AUDIT);so=d/'hash.so';r=Path(__file__).resolve().parents[1]/'glyph'/'resources'
  subprocess.run(['g++','-std=c++20','-O2','-fPIC','-shared','-Wno-deprecated-declarations','-I',str(r),str(cpp),'-lcrypto','-o',str(so)],check=True,capture_output=True,timeout=180)
  l=C.CDLL(str(so));l.hash_test.argtypes=[C.POINTER(C.c_uint64),C.c_size_t,C.POINTER(C.c_uint64),C.c_size_t,C.c_void_p];l.hash_test.restype=C.c_int
  rng=random.Random(242)
  for n in(0,1,511,512,513,16384,200000):
   for m in (0,1,513):
    w=(C.c_uint64*max(n,1))(*(rng.getrandbits(64)for _ in range(n)));de=(C.c_uint64*max(m,1))(*(rng.getrandbits(64)for _ in range(m)));out=C.create_string_buffer(32)
    self.assertEqual(l.hash_test(w,n,de,m,out),0)
    expected=hashlib.sha256(b'test-prefix'+b''.join(int(x).to_bytes(8,'little')for x in w[:n])+b''.join(int(x).to_bytes(8,'little')for x in de[:m])).digest()
    self.assertEqual(out.raw,expected)
