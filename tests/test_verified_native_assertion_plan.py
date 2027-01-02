"""Compiled scenario assertions: full compact bit order and validation."""
import ctypes as C,hashlib,json,shutil,tempfile,unittest
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_direct_library import NativeDirectLibrary
from glyph.verified_native_packet_encoder import NativePacketEncoder
from test_verified_native_observations import ObservationTests
from test_verified_native_packet import sidecar

class AssertionPlanTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  if not shutil.which('g++'):raise unittest.SkipTest('C++20 required')
  cls.tmp=tempfile.TemporaryDirectory();p=Path(cls.tmp.name)/'l.so';pin=build(p,shared=True)['sha256'];cls.lib=NativeDirectLibrary(p,pin)
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def test_all_assertion_kinds_exact_packed_bits(self):
  for raw,cfg,island in ObservationTests().cases():
   with self.lib.prepare(raw,json.dumps(sidecar(cfg)['contract']),'step',pure_island=island) as p:
    schema=json.loads(p.artifacts()['packet-schema']);ismulti=cfg['format']=='glyph.verified-multi-control.scenarios.v1'
    for row in cfg['scenarios']:
     if ismulti:
      assertions={k:[] for k in cfg['components']};row['assertions']=assertions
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
    # Multiple scenarios with mixed pass/fail; evaluate 16 distinct packets
    # under the same immutable sidecar plan, preserving exact bit order.
    meta,packet,pin=NativePacketEncoder(schema).encode(cfg['scenarios'])
    size=p.observation_size(packet);out=(C.c_uint8*size)();off=56+len(schema['roots']) if ismulti else 116
    with p.prepare_assertions(meta) as a:
     self.assertGreater(a.count,0);self.assertEqual(a.sidecar_sha256(),hashlib.sha256(meta).hexdigest())
     bits=(C.c_uint8*(a.bit_bytes+1))();bits[-1]=174
     for i in range(16):
      pk=bytearray(packet);pk[off]^=i;pk=bytes(pk);pin=hashlib.sha256(pk).hexdigest()
      ok,old=p.run_compact(meta,pk,pin);report=json.loads(old['report'])
      passed,used,digest,stats=p.run_checked_observations_into(a,pk,pin,out,bits)
      self.assertEqual((passed,used,digest,bytes(out),bits[-1]),(ok,size,report['result_sha256'],old['result'],174))
      self.assertEqual((a.count,bytes(bits[:a.bit_bytes]).hex()),(report['assertion_count'],report['assertion_bits_le_hex']))
      self.assertEqual(list(stats[:len(report['diagnostics']['stats'])]),report['diagnostics']['stats'])
     with self.assertRaises(ValueError):p.run_checked_observations_into(a,pk,pin,out,(C.c_uint8*(a.bit_bytes-1))())
     alias=(C.c_uint8*a.bit_bytes).from_address(C.addressof(out));snapshot=bytes(out)
     with self.assertRaises(ValueError):p.run_checked_observations_into(a,pk,pin,out,alias)
     self.assertEqual(bytes(out),snapshot)
    with self.assertRaises(ValueError):p.run_checked_observations_into(a,pk,pin,out,bits)
    # zero assertions: null-length bit buffer, same compact true flag.
    for row in cfg['scenarios']:row['assertions']={k:[] for k in cfg['components']} if ismulti else []
    meta,packet,pin=NativePacketEncoder(schema).encode(cfg['scenarios'])
    with p.prepare_assertions(meta) as empty:
     self.assertEqual((empty.count,empty.bit_bytes),(0,0))
     self.assertTrue(p.run_checked_observations_into(empty,packet,pin,out,(C.c_uint8*0)())[0])
 def test_concurrent_reuse_without_state_cache(self):
  from concurrent.futures import ThreadPoolExecutor
  raw,cfg,island=next(ObservationTests().cases())
  contract=json.dumps(sidecar(cfg)['contract'])
  with self.lib.prepare(raw,contract,'step') as h,self.lib.prepare(raw,contract,'step') as other:
   schema=h.artifacts()['packet-schema'];meta,pkt,pin=NativePacketEncoder(schema).encode(cfg['scenarios']);size=h.observation_size(pkt)
   with h.prepare_assertions(meta) as a:
    def run(i):
     pk=bytearray(pkt);pk[58]^=i;pk=bytes(pk);pin=hashlib.sha256(pk).hexdigest()
     out=(C.c_uint8*size)();bits=(C.c_uint8*a.bit_bytes)()
     passed,n,digest,stats=other.run_checked_observations_into(a,pk,pin,out,bits)
     ok,r=h.run_compact(meta,pk,pin);report=json.loads(r['report'])
     self.assertEqual((passed,n,digest,bytes(out),bytes(bits).hex()),(ok,size,report['result_sha256'],r['result'],report['assertion_bits_le_hex']))
     return digest
    with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(run,range(32)))
    self.assertEqual(len(results),32)
 def test_reject_sidecar_source_and_horizon_mismatch(self):
  raw,cfg,island=next(ObservationTests().cases())
  with self.lib.prepare(raw,json.dumps(sidecar(cfg)['contract']),'step') as h:
   schema=h.artifacts()['packet-schema'];meta,pkt,pin=NativePacketEncoder(schema).encode(cfg['scenarios']);out=(C.c_uint8*h.observation_size(pkt))()
   with h.prepare_assertions(meta) as a:
    b=bytearray(pkt);old=int.from_bytes(b[40:48],'little');b[40:48]=(old+1).to_bytes(8,'little');b=bytes(b)
    self.assertEqual(h.observation_size(b),len(out))
    with self.assertRaises(ValueError):h.run_checked_observations_into(a,b,hashlib.sha256(b).hexdigest(),out,(C.c_uint8*a.bit_bytes)())
    with self.lib.prepare(raw+'\n\n',json.dumps(sidecar(cfg)['contract']),'step') as other:
     other_meta,other_pkt,other_pin=NativePacketEncoder(other.artifacts()['packet-schema']).encode(cfg['scenarios'])
     with self.assertRaises(ValueError):other.run_checked_observations_into(a,other_pkt,other_pin,out,(C.c_uint8*a.bit_bytes)())
   broken=json.loads(meta);broken['scenarios'][0]['assertions']['r']=[{'name':'bad','kind':'final','field':'missing','value':False}]
   with self.assertRaises(ValueError):h.prepare_assertions(json.dumps(broken))
   broken=json.loads(meta);broken['scenarios'][1]['name']=broken['scenarios'][0]['name']
   with self.assertRaises(ValueError):h.prepare_assertions(json.dumps(broken))
if __name__=='__main__':unittest.main()
