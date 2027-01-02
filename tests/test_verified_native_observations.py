"""Binary observation route, structural/digest checks and independent oracles."""
import ctypes as C,hashlib,json,shutil,tempfile,unittest
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_direct_library import NativeDirectLibrary
from glyph.verified_native_packet_encoder import NativePacketEncoder
from test_verified_native_numeric_packet import numeric_items
from test_verified_native_packet import sidecar
from test_verified_native_region_frontend import generated
from test_verified_native_island import wrap
import test_verified_native_multi_frontend as fixture

class ObservationTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20 OpenSSL')
  cls.tmp=tempfile.TemporaryDirectory();p=Path(cls.tmp.name)/'lib.so';pin=build(p,shared=True)['sha256'];cls.lib=NativeDirectLibrary(p,pin)
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def cases(self):
  for n in (7,63):
   raw,cfg=fixture.NativeFrontendTests.generated(None,n,n//2);cfg['scenarios']=cfg['scenarios'][:4]
   yield raw,cfg,False
   yield wrap(raw,'Top'),cfg,True
  for n in (8,64):
   for rel in (False,True):
    raw,cfg=generated(n,rel,reverse=rel);cfg['scenarios']=cfg['scenarios'][:3];yield raw,cfg,False
  raw,cfg=generated(64,True);cfg['format']='glyph.verified-region.periodic.v1';cfg['scenarios']=cfg['scenarios'][:3]
  for i,s in enumerate(cfg['scenarios']):
   for k in ('ticks','initial_input','events'):s.pop(k)
   s['spans']=[dict(duration=3,input=dict(x='Run',enable=True)),dict(duration=2,input=dict(x='Hold',enable=False))];s['repeats']=1+i*100;s['assertions']=[]
  yield raw,cfg,False
  yield wrap(raw,'State',True),cfg,True
 def test_complete_binary_observations(self):
  for raw,cfg,island in self.cases():
   with self.subTest(format=cfg['format'],island=island):
    with self.lib.prepare(raw,json.dumps(sidecar(cfg)['contract']),'step',pure_island=island) as p:
     schema=p.artifacts()['packet-schema'];items,keep=numeric_items(schema,cfg['scenarios']);side,packet,pin=NativePacketEncoder(schema).encode(cfg['scenarios'])
     ref=p.run_compact(side,packet,pin)[1];data=ref['result'];rep=json.loads(ref['report'])
     size=p.observation_size(packet);self.assertEqual(size,len(data));dst=(C.c_uint8*(size+16))();dst[-1]=173
     for ip in (packet,(C.c_uint8*len(packet)).from_buffer_copy(packet)):
      used,digest,stats=p.run_observations_into(ip,pin,dst)
      self.assertEqual((used,digest,bytes(dst[:used]),dst[-1]),(size,hashlib.sha256(data).hexdigest(),data,173))
      self.assertEqual(list(stats[:len(rep['diagnostics']['stats'])]),rep['diagnostics']['stats']);self.assertTrue(all(x==0 for x in stats[len(rep['diagnostics']['stats']):]))
     # The same source and independently validated packet producer still exact.
     self.assertEqual(p.pack_numeric(items)['packet'],packet)
 def test_invalid_buffers_and_packet_shapes(self):
  raw,cfg=fixture.NativeFrontendTests.generated(None,63,31);cfg['scenarios']=cfg['scenarios'][2:4]
  with self.lib.prepare(raw,json.dumps(sidecar(cfg)['contract']),'step') as p:
   side,packet,pin=NativePacketEncoder(p.artifacts()['packet-schema']).encode(cfg['scenarios']);size=p.observation_size(packet);dst=(C.c_uint8*size)()
   with self.assertRaises(ValueError):p.run_observations_into(packet,'0'*64,dst)
   with self.assertRaises(ValueError):p.run_observations_into(packet,pin,(C.c_uint8*(size-1))())
   for truncated in (packet[:0],packet[:31],packet[:40],packet[:-1],packet+b'\0'):
    with self.assertRaises(ValueError):p.observation_size(truncated)
    with self.assertRaises(ValueError):p.run_observations_into(truncated,hashlib.sha256(truncated).hexdigest(),dst)
   # Malformed initial root index with correct SHA and correctly shaped packet.
   bad=bytearray(packet);bad[56]=255;bad=bytes(bad);self.assertEqual(p.observation_size(bad),size)
   with self.assertRaises(ValueError):p.run_observations_into(bad,hashlib.sha256(bad).hexdigest(),dst)
   # Output alias to input: reject before writing. Keep capacity big enough.
   buf=(C.c_uint8*max(len(packet),size))();C.memmove(buf,packet,len(packet))
   input_array=(C.c_uint8*len(packet)).from_address(C.addressof(buf));snapshot=bytes(buf)
   with self.assertRaises(ValueError):p.run_observations_into(input_array,pin,buf)
   self.assertEqual(bytes(buf),snapshot)
   # Cross-source fingerprint re-pinned by caller must not be accepted as same proof.
   bad=bytearray(packet);bad[0]^=1;bad=bytes(bad)
   with self.assertRaises(ValueError):p.run_observations_into(bad,hashlib.sha256(bad).hexdigest(),dst)
 def test_assertion_boundary_explicit_and_region_type(self):
  raw,cfg=generated(8,False);cfg['scenarios']=cfg['scenarios'][:1]
  # An explicitly impossible final state assertion: first get actual result,
  # then choose a different valid mode. Existing compact API MUST fail it.
  with self.lib.prepare(raw,json.dumps(sidecar(cfg)['contract']),'step') as p:
   schema=p.artifacts()['packet-schema'];side,packet,pin=NativePacketEncoder(schema).encode(cfg['scenarios'])
   original=p.run(side,packet,pin)[1]
   meta=json.loads(original['report']);sc=meta['scenarios'][0];sch=json.loads(schema)
   mode=sc['last_state'][sch['mode_field']];other=next(x for x in sch['modes'] if x!=mode)
   cfg['scenarios'][0]['assertions']=[{'name':'impossible','kind':'final','field':sch['mode_field'],'value':other}]
   side,packet,pin=NativePacketEncoder(schema).encode(cfg['scenarios'])
   ok,compact=p.run_compact(side,packet,pin);self.assertFalse(ok)
   self.assertEqual(json.loads(compact['report'])['assertion_count'],1)
   dst=(C.c_uint8*p.observation_size(packet))()
   used,sha,stats=p.run_observations_into(packet,pin,dst)
   self.assertEqual(bytes(dst[:used]),compact['result'])
   bad=bytearray(packet);bad[56:64]=b'GLYMRPT1';bad=bytes(bad)
   with self.assertRaises(ValueError):p.observation_size(bad)
   with self.assertRaises(ValueError):p.run_observations_into(bad,hashlib.sha256(bad).hexdigest(),dst)
   bad=bytearray(packet);bad[116:124]=(1<<63).to_bytes(8,'little');bad=bytes(bad)
   self.assertEqual(p.observation_size(bad),len(dst))
   with self.assertRaises(ValueError):p.run_observations_into(bad,hashlib.sha256(bad).hexdigest(),dst)
if __name__=='__main__':unittest.main()
