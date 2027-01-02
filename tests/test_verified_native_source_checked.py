"""Fresh source checked observations: exact assertions, legacy route compatibility."""
import ctypes as C, hashlib, json, concurrent.futures, shutil, tempfile, unittest
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_direct_library import NativeDirectLibrary
from glyph.verified_native_packet_encoder import NativePacketEncoder
import test_verified_native_observations as observation_cases
from test_verified_native_packet import sidecar
class FreshSourceCheckedTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  if not shutil.which('g++'):raise unittest.SkipTest('C++20 required')
  cls.tmp=tempfile.TemporaryDirectory();path=Path(cls.tmp.name)/'l.so';pin=build(path,shared=True, jobs=2)['sha256'];cls.L=NativeDirectLibrary(path,pin)
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def test_fresh_source_exact_assertions_and_rejection(self):
  L=self.L;l=L.lib;PTR=C.c_void_p;SZ=C.c_size_t;U=C.c_uint64;run=l.glyph_native_direct_source_checked_into_v1;run.argtypes=[PTR,SZ,PTR,SZ,PTR,SZ,C.c_uint,PTR,SZ,PTR,PTR,SZ,C.POINTER(SZ),PTR,PTR,PTR,SZ,C.POINTER(SZ),PTR,SZ];run.restype=C.c_int
  checks=0
  for case,(raw,cfg,island) in enumerate(observation_cases.ObservationTests().cases()):
   src=raw.encode();contract=json.dumps(sidecar(cfg)['contract']);ismulti=cfg['format']=='glyph.verified-multi-control.scenarios.v1'
   with L.prepare(raw,contract,'step',pure_island=island)as p:
    schema=json.loads(p.artifacts()['packet-schema']);
    for row in cfg['scenarios']:
     if ismulti:
      assertions={k:[]for k in cfg['components']};row['assertions']=assertions
      for root in schema['roots']:
       aa=assertions[root['field']]
       for f in root['state_fields']:
        for kind in ('final','never','eventually'):
         for value in f['domain'][:2]:aa.append(dict(name='a'+str(len(aa)),kind=kind,field=f['name'],value=value))
       for q in cfg['components'][root['field']]['queries']:
        for kind in ('query_never','query_eventually'):aa.append(dict(name='a'+str(len(aa)),kind=kind,query=q['name']))
      for d in schema['affine_children']:
       aa=assertions[d['field']]
       for k in d['state_bits'][:5]:
        for v in (False,True):aa.append(dict(name='a'+str(len(aa)),kind='final',field=k,value=v))
       for q in cfg['components'][d['field']]['queries']:
        for kind in ('query_never','query_eventually','query_always'):aa.append(dict(name='a'+str(len(aa)),kind=kind,query=q['name']))
     else:
      aa=[];row['assertions']=aa
      for mode in schema['modes']:
       aa.extend([dict(name='a'+str(len(aa)),kind='final',field=schema['mode_field'],value=mode),dict(name='a'+str(len(aa)+1),kind='never',mode=mode),dict(name='a'+str(len(aa)+2),kind='eventually',mode=mode)])
      for c in schema['counters']:
       aa.append(dict(name='a'+str(len(aa)),kind='final',field=c['name'],value=0));aa.append(dict(name='a'+str(len(aa)),kind='final',field=c['name'],value=c['maximum']))
      for q in cfg.get('queries',[]):
       for k in ('query_never','query_eventually'):aa.append(dict(name='a'+str(len(aa)),kind=k,query=q['name']))
    meta,packet,pin=NativePacketEncoder(schema).encode(cfg['scenarios']);size=p.observation_size(packet);off=56+len(schema['roots']) if ismulti else 116
    def compare(i):
     pk=bytearray(packet);pk[off]^=i;pk=bytes(pk);pin=hashlib.sha256(pk).digest();ok,old=p.run_compact(meta,pk,pin.hex());report=json.loads(old['report']);cnt=report['assertion_count'];b=(cnt+7)//8;out=C.create_string_buffer(size+1);out[size]=b'Z';bits=C.create_string_buffer(b+1);bits[b]=b'Z';n=SZ(99);count=SZ(99);dig=C.create_string_buffer(32);st=(U*7)();e=C.create_string_buffer(1024);rc=run(src,len(src),meta,len(meta),b'step',4,int(island),pk,len(pk),pin,out,size,C.byref(n),dig,st,bits,b,C.byref(count),e,len(e));assert rc==(0 if ok else 1),e.value;assert n.value==size and count.value==cnt and out.raw[:size]==old['result'] and out[size]==b'Z' and bits[b]==b'Z';assert dig.raw.hex()==report['result_sha256'] and bits.raw[:b].hex()==report['assertion_bits_le_hex'];assert list(st)[:len(report['diagnostics']['stats'])]==report['diagnostics']['stats'];return cnt
    with concurrent.futures.ThreadPoolExecutor(max_workers=8)as pool:res=list(pool.map(compare,range(16)))
    checks+=len(res);assert res[0]>0
    for variant in ('pin','source','horizon','metadata','cap','alias','error-alias'):
     so=src;sc=meta;pk=packet;pin=hashlib.sha256(pk).digest();cap=size;n=SZ(99);cnt=SZ(99);out=C.create_string_buffer(b'X'*size,size);dig=C.create_string_buffer(b'Y'*32,32);st=(U*7)(*([99]*7));bits=C.create_string_buffer(8192);e=C.create_string_buffer(1024);ep=e;es=len(e);bp=bits;bc=len(bits)
     if variant=='pin':pin=bytes(32)
     elif variant=='source':so=src+b'\n\n'
     elif variant=='horizon':a=json.loads(sc);a['scenarios'][0]['ticks']+=1;sc=json.dumps(a).encode()
     elif variant=='metadata':a=json.loads(sc);a['scenarios'][0]['assertions']=None;sc=json.dumps(a).encode()
     elif variant=='cap':cap=size-1
     elif variant=='alias':bp=out;bc=min(size,8192)
     elif variant=='error-alias':ep=out;es=size
     rc=run(so,len(so),sc,len(sc),b'step',4,int(island),pk,len(pk),pin,out,cap,C.byref(n),dig,st,bp,bc,C.byref(cnt),ep,es);assert rc==2,(case,variant,e.value);assert n.value==99 and cnt.value==99 and dig.raw==b'Y'*32 and list(st)==[99]*7 and out.raw==b'X'*size,(variant,e.value)
  self.assertGreaterEqual(checks,160)
 def test_wrapper_zero_assertions_and_stable_buffer(self):
  raw,cfg,island=next(observation_cases.ObservationTests().cases());L=self.L
  for row in cfg['scenarios']:row['assertions']={k:[]for k in cfg['components']}if cfg['format']=='glyph.verified-multi-control.scenarios.v1'else[]
  with L.prepare(raw,json.dumps(sidecar(cfg)['contract']),'step',pure_island=island)as p:
   schema=p.artifacts()['packet-schema'];meta,pk,pin=NativePacketEncoder(schema).encode(cfg['scenarios']);out=(C.c_uint8*p.observation_size(pk))();bits=(C.c_uint8*0)();ok,old=p.run_compact(meta,pk,pin);assert ok
   for packet in (pk,(C.c_uint8*len(pk)).from_buffer_copy(pk)):
    passed,n,digest,stats,cnt=L.run_source_checked_into(raw,meta,'step',packet,pin,out,bits,pure_island=island);self.assertTrue(passed);self.assertEqual((n,cnt,bytes(out),digest),(len(out),0,old['result'],hashlib.sha256(old['result']).hexdigest()))
    snap=bytes(out)
    with self.assertRaises(ValueError):L.run_source_checked_into(raw,meta,'step',packet,'0'*64,out,bits,pure_island=island)
    self.assertEqual(bytes(out),snap)
 def test_large_sidecar_reuse_preserves_assertion_bits_and_pinned_prepared_contract(self):
  import copy
  raw,cfg,island=next((r,c,i)for r,c,i in observation_cases.ObservationTests().cases() if c['format']=='glyph.verified-region.scenarios.v1' and not i)
  L=self.L
  with L.prepare(raw,json.dumps(sidecar(cfg)['contract']),'step')as p:
   schema=json.loads(p.artifacts()['packet-schema']);initial=copy.deepcopy(cfg['scenarios'][0]);initial['ticks']=2;initial['events']=[];rows=[]
   for i in range(256):
    row=copy.deepcopy(initial);row['name']='s'+str(i);row['assertions']=[dict(name='a'+str(j),kind='final',field=schema['mode_field'],value=schema['modes'][j%len(schema['modes'])])for j in range(128)];rows.append(row)
   meta,packet,pin=NativePacketEncoder(schema).encode(rows);size=p.observation_size(packet);out=(C.c_uint8*size)();bits=(C.c_uint8*4096)();ok,old=p.run_compact(meta,packet,pin);report=json.loads(old['report']);expected=(ok,size,report['result_sha256'],32768,old['result'],report['assertion_bits_le_hex'])
   def fresh(side):
    passed,n,digest,stats,count=L.run_source_checked_into(raw,side,'step',packet,pin,out,bits);return passed,n,digest,count,bytes(out),bytes(bits).hex()
   self.assertEqual(fresh(meta),expected)
   with p.prepare_assertions(meta)as a:
    self.assertEqual(a.sidecar_sha256(),hashlib.sha256(meta).hexdigest());passed,n,digest,stats=p.run_checked_observations_into(a,packet,pin,out,bits);self.assertEqual((passed,n,digest,a.count,bytes(out),bytes(bits).hex()),expected)
   # A byte-different but semantically equal encoding must use its own pin.
   formatted=json.dumps(json.loads(meta),indent=1).encode();self.assertNotEqual(meta,formatted);self.assertEqual(fresh(formatted),expected)
   with p.prepare_assertions(formatted)as a:self.assertEqual(a.sidecar_sha256(),hashlib.sha256(formatted).hexdigest())
   broken=json.loads(meta);broken['scenarios'][-1]['assertions'][-1]['name']=broken['scenarios'][-1]['assertions'][0]['name'];before=(bytes(out),bytes(bits))
   with self.assertRaises(ValueError):fresh(json.dumps(broken).encode())
   self.assertEqual((bytes(out),bytes(bits)),before)
if __name__=='__main__':unittest.main()
