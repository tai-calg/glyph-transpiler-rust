import random,tempfile,unittest
from pathlib import Path
from dataclasses import FrozenInstanceError
from unittest.mock import patch
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,TraceCapacityError
from glyph.verified_region import Unsupported
from test_verified_bit_trace_joint_affine import crc,TARGET,jump
from test_verified_bit_trace_finite_final import ref as queue_ref
from test_verified_bit_trace_wide_variable import reference as variable_ref

ROOT=Path(__file__).resolve().parents[1]/'examples'
class SessionTest(unittest.TestCase):
    def test_shared_runtime_source_snapshot_and_all_inputs(self):
        rng=random.Random(101)
        with Runtime() as r,tempfile.TemporaryDirectory() as td:
            d=Path(td);src=d/'crc.glyph';src.write_bytes((ROOT/'verified_gated_crc32_byte.glyph').read_bytes())
            with Program(r,src,'step','p',['b0'],'dual') as p:
                lib=r._lib;self.assertIsNotNone(lib)
                self.assertTrue(p.resident_proof['source']['cross_checked_at_prepare'])
                src.write_text('detached original source snapshot')
                def example(x,runs):
                    y=x;events=[];t=0
                    for n,u in runs:
                        for _ in range(n):
                            p=int(bool(u&256 and (y&0xffffffff)==TARGET));y=crc(y&0xffffffff,u&255)|(p<<32)
                            if p:events.append((t,y))
                            t+=1
                    return y,tuple(events)
                for k in range(12):
                    init=TARGET if k==0 else rng.getrandbits(33);runs=[(1,256),(3,0)] if k==0 else [(rng.randrange(1,15),rng.getrandbits(9)) for _ in range(k)]
                    data=[u for n,u in runs for _ in range(n)];expected=example(init,runs)
                    for b in (Batch.runs(p.sample_bits,runs),Batch.samples(p.sample_bits,data),Batch.periodic(p.sample_bits,Batch.samples(p.sample_bits,data).data,1 if data else 0)):
                        for e in ('resident','compiled',None):
                            buf=EventBuffer(1000);out=p.execute_into(init,b,buf,e)
                            self.assertEqual((out.final_state,buf.events()),expected)
                long=Batch.runs(p.sample_bits,[(100_000_000,0)]);buf=EventBuffer(0)
                for e in ('resident','compiled'):
                    self.assertEqual(p.execute_into(123,long,buf,e).final_state,jump(123,0,100_000_000))
                sample=Batch.samples(p.sample_bits,[0,7,255,3]*2000)
                profile=p.calibrate(123,sample,0,3);self.assertEqual(p.selected(sample),profile['selected'])
                self.assertEqual(p.selected(Batch.runs(p.sample_bits,[])),'resident')
                self.assertEqual(len(profile['samples_ms']['resident']),3)
                self.assertEqual(p.execute_into(123,sample,buf).engine,profile['selected'])
            with Program(r,ROOT/'verified_debounce_queue_composite.glyph','step','deb.pulse',['deb.stable']) as q:
                self.assertIs(r._lib,lib);self.assertEqual(q.preferred,'resident');self.assertEqual(set(q._engines),{'resident'})
                runs=[(100,1),(20,0),(40,4)]
                b=Batch.runs(q.sample_bits,runs);buf=EventBuffer(1000)
                out=q.execute_into(0,b,buf);f,events=queue_ref(0,runs);self.assertEqual((out.final_state,buf.events()),(f,tuple(events)))
            with self.assertRaises(ValueError):q.execute_into(0,b,buf)
    def test_fallback_and_invalid_source_no_fallback(self):
        # A nonlinear feedback word cannot be represented by resident affine
        # or modular tables. The exact compiled direct BDD fallback remains.
        with Runtime() as r,tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/'nonlinear.glyph';fs=','.join(f'b{i}:B' for i in range(24))
            eq='&'.join(f's.b{i}' if i%2 else f'!s.b{i}' for i in range(24))
            src.write_text(f'*S({fs},p:B)\n*I(x:B)\n>step(s:S,x:I):S\n  _ >> S('+','.join(['((s.b23!=s.b22)|(s.b10&s.b11))']+[f's.b{i}' for i in range(23)]+[f'x.x&({eq})'])+')\n')
            with Program(r,src,'step','p',['b0']) as p:
                self.assertEqual(p.preferred,'compiled');self.assertIsNotNone(p.resident_rejection)
                self.assertIsNone(r._lib);self.assertEqual(p.compiled_proof['selected'],'direct-canonical-bdd')
                x=0xaaaaaa;initial=x;events=[];values=[1,0,1]*50
                for i,u in enumerate(values):
                    pulse=int(bool(u and x==0xaaaaaa));x=((x<<1)&0xffffff)|(((x>>23&1)^(x>>22&1))|((x>>10&1)&(x>>11&1)))
                    if pulse:events.append((i,x|(1<<24)))
                b=Batch.samples(p.sample_bits,values);buf=EventBuffer(1000);out=p.execute_into(initial,b,buf)
                self.assertEqual(out.final_state,x|(pulse<<24))
                pos=p.projection['source_state_positions'];self.assertEqual(buf.events(),tuple((t,sum(((s>>k)&1)<<j for j,k in enumerate(pos))) for t,s in events))
            with self.assertRaises(Unsupported):Program(r,src,'step','p',['b0'],'resident')
            with patch('glyph.verified_trace_session.compiled_render',side_effect=AssertionError('illegal fallback')):
                with self.assertRaises(ValueError):
                    Program(r,ROOT/'verified_gated_crc32_byte.glyph','step','p',['missing'])
            with patch('glyph.verified_trace_session.cross_check_roots',side_effect=ValueError('independent mismatch')):
                with self.assertRaisesRegex(ValueError,'independent mismatch'):
                    Program(r,ROOT/'verified_gated_crc32_byte.glyph','step','p',['b0'])
    def test_capacity_mask_and_immutability(self):
        with Runtime() as r,Program(r,ROOT/'verified_gated_crc32_byte.glyph','step','p',['b0'],'dual') as p:
            x=TARGET;batch=Batch.samples(p.sample_bits,[256]);buf=EventBuffer(1)
            for engine in ('resident','compiled'):
                out=p.execute_into(x,batch,buf,engine);self.assertEqual(out.written,1)
                self.assertEqual(buf.events(),((0,crc(TARGET,0)|(1<<32)),))
                with self.assertRaises(TraceCapacityError):p.execute_into(x,batch,EventBuffer(0),engine)
                invalid=Batch.samples(p.sample_bits,[0,512])
                with self.assertRaises(ValueError):p.execute_into(x,invalid,buf,engine)
                with self.assertRaises(ValueError):buf.events()
                invalid=Batch.raw(8,b'\0')
                with self.assertRaises(ValueError):p.execute_into(x,invalid,buf,engine)
                with self.assertRaises(ValueError):p.execute_into(-1,batch,buf,engine)
            with self.assertRaises(FrozenInstanceError):batch.n=2
            with self.assertRaises(AttributeError):buf.capacity=100
            with self.assertRaises(AttributeError):p.sample_bits=8
            with self.assertRaises(ValueError):Batch.runs(16,[(0,0)])
            with self.assertRaises(ValueError):Batch.periodic(16,b'\0\0',100_000_000,1)
            with self.assertRaises(ValueError):Batch.raw(16,b'\0')
            r.close()
            with self.assertRaises(ValueError):p.execute_into(x,batch,buf)
