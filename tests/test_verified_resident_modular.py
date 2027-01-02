import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,TraceCapacityError
from glyph.verified_resident_trace_cli import main
from test_verified_bit_trace_wide import fixture,independent
from test_verified_bit_trace_wide_variable import reference as variable_ref
ROOT=Path(__file__).resolve().parents[1]/'examples'
class ModularResident(unittest.TestCase):
    def test_variable_and_constant_sources_exact(self):
        rng=random.Random(106)
        with Runtime() as r,tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);constant=d/'const.glyph';constant.write_text(fixture(32,16,3,65535))
            original=(ROOT/'verified_wide_variable_pulse32.glyph').read_text()
            # Reset cofactors: source set to input or zero, not merely hold.
            pred='&'.join('s.word.p0.q'+str(i) for i in range(16));part='Part('+','.join('false' for _ in range(16))+')'
            old=f'x.keep >> State(s.word,(x.marker&({pred})))'
            new=f'(x.keep&x.sel) >> State(x.arg,(x.marker&({pred})))\n  x.keep >> State(Word({part},{part}),(x.marker&({pred})))'
            self.assertIn(old,original);reset=d/'reset.glyph';reset.write_text(original.replace(old,new))
            specs=[
                (constant,'b0',4,False,lambda x,r,pos:independent(x,r,32,16,3,65535,pos)),
                (ROOT/'verified_wide_variable_pulse32.glyph','word.p0.q0',35,True,lambda x,r,pos:variable_ref(x,r,32,16,65535,pos)),
                (reset,'word.p0.q0',35,True,lambda x,r,pos:variable_ref(x,r,32,16,65535,pos,True))]
            for idx,(src,payload,iw,variable,reference) in enumerate(specs):
                with self.subTest(source=src.name),Program(r,src,'step','pulse',[payload],'dual') as p:
                    self.assertEqual(p.resident_proof['plan']['mode'],'resident-modular-trace-v1')
                    self.assertEqual(p.resident_proof['plan']['variable'],variable);self.assertEqual(p.input_bits,iw)
                    pos=p.projection['source_state_positions']
                    def check(init,runs,raw=True):
                        expected=reference(init,runs,pos)
                        b=Batch.runs(p.sample_bits,runs)
                        for e in ('resident','compiled'):
                            buf=EventBuffer(100000);out=p.execute_into(init,b,buf,e);self.assertEqual((out.final_state,buf.events()),(expected[0],tuple(expected[1])))
                            if raw:
                                x=[u for n,u in runs for _ in range(n)];rb=Batch.samples(p.sample_bits,x);out=p.execute_into(init,rb,buf,e);self.assertEqual((out.final_state,buf.events()),(expected[0],tuple(expected[1])))
                    for j in range(30):check(rng.getrandbits(33),[(rng.randrange(1,200),rng.getrandbits(iw)) for _ in range(j%8)])
                    control=1<<34 if variable else 8
                    for d0 in (0,1,2,3,4,65535):
                        u=(control|d0) if variable else (control|1)
                        # Dense event case (zero delta and matching word)
                        # limited; long test on unmatched starting word.
                        if d0==0 and variable:check(0,[(100000000,u)],False)
                        else:check(65534,[(100000000,u)],False)
                    xs=[0,1,2,3]*25;pat=Batch.samples(p.sample_bits,[0,1,2,3]);period=Batch.periodic(p.sample_bits,pat.data,25)
                    expected=reference(17,[(1,u) for u in xs],pos)
                    for e in ('resident','compiled'):
                        buf=EventBuffer(1000);out=p.execute_into(17,period,buf,e);self.assertEqual((out.final_state,buf.events()),(expected[0],tuple(expected[1])))
                    # Independent source-plan reconstruction and tamper.
                    out=d/f'plan-{idx}';a=[str(src),'--function','step','--pulse','pulse','--project-field',payload,'--output',str(out)]
                    self.assertEqual(main(a),0);self.assertEqual(main(a+['--verify']),0)
                    binary=out/'plan.bin';oldb=binary.read_bytes();binary.write_bytes(oldb[:-1]+bytes([oldb[-1]^1]));self.assertEqual(main(a+['--verify']),2)

    def test_native_header_tamper_capacity_and_invalid_tail(self):
        with Runtime() as r,Program(r,ROOT/'verified_wide_variable_pulse32.glyph','step','pulse',['word.p0.q0']) as p:
            l,c,b=p._engines['resident'];raw=p._plan_bytes
            for offset in (8+8*4+7,88,88+8*5):
                bad=bytearray(raw);bad[offset]=255
                other=(C.c_uint64*((l.glyph_resident_context_size()+7)//8))()
                blob=C.create_string_buffer(bytes(bad))
                self.assertEqual(l.glyph_resident_init(other,blob,len(bad)),1)
            # Held word at matching low prefix and marker set creates every
            # event; cap failure is transactional at public ABI level.
            st=65535;u=(1<<34)|(1<<33)|123
            b=Batch.runs(p.sample_bits,[(100_000_000,u)])
            buf=EventBuffer(0)
            with self.assertRaises(TraceCapacityError):p.execute_into(st,b,buf)
            with self.assertRaises(ValueError):buf.events()
            bad=Batch.samples(p.sample_bits,[1,2,(1<<35)]);buf=EventBuffer(10)
            with self.assertRaises(ValueError):p.execute_into(st,bad,buf)
            with self.assertRaises(ValueError):buf.events()

    def test_reused_semantic_candidate_equals_independent_discovery(self):
        from glyph.assembly_frontend import parse_compilation_model
        from glyph.verified_bit_portfolio import prepare
        from glyph.verified_bit_trace_wide_variable import prove_variable
        src=ROOT/'verified_wide_variable_pulse32.glyph';m=parse_compilation_model(src.read_text(),str(src));p=prepare(m,'step')
        self.assertTrue(p.semantic_vectors)
        self.assertFalse(p.alu) # pulse links word into a larger orbit group
        a=prove_variable(p,'pulse',['word.p0.q0'])
        b=prove_variable(p,'pulse',['word.p0.q0'],reuse_proved=True)
        self.assertEqual(a,b)

    def test_dense_exact_hold_reset_and_generic_predicates(self):
        rng=random.Random(109)
        original=(ROOT/'verified_wide_variable_pulse32.glyph').read_text()
        pred='&'.join('s.word.p0.q'+str(i) for i in range(16))
        one='s.word.p0.q0'
        part='Part('+','.join('false' for _ in range(16))+')'
        with Runtime() as r,tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            for mode in ('hold','reset','different_predicate'):
                src=original.replace(pred,one)
                if mode=='reset':
                    src=src.replace(f'x.keep >> State(s.word,(x.marker&({one})))',
                       f'(x.keep&x.sel) >> State(x.arg,(x.marker&({one})))\n  x.keep >> State(Word({part},{part}),(x.marker&({one})))')
                elif mode=='different_predicate':
                    # Different pulse cofactors by control: dense generic path.
                    src=src.replace(f'x.keep >> State(s.word,(x.marker&({one})))',
                                    'x.keep >> State(s.word,x.marker)')
                f=d/(mode+'.glyph');f.write_text(src)
                with Program(r,f,'step','pulse',['word.p0.q0'],'dual') as p:
                    self.assertEqual(p.resident_proof['plan']['mode'],'resident-modular-trace-v1')
                    samples=[rng.getrandbits(35) for _ in range(16008)]
                    samples[1023:1032]=[0,1,2,3,1<<34,(1<<34)|1,(1<<33)|(1<<34), (1<<32)|(1<<34)|2,0]
                    rb=Batch.samples(64,samples)
                    a,b=EventBuffer(len(samples)),EventBuffer(len(samples))
                    s=rng.getrandbits(33)
                    x=p.execute_into(s,rb,a,'resident');y=p.execute_into(s,rb,b,'compiled')
                    self.assertEqual((x.final_state,a.events()),(y.final_state,b.events()))
                    self.assertGreater(len(a.events()),1000)
                    if mode!='different_predicate':
                        ref=variable_ref(s,[(1,u) for u in samples],32,1,1,p.projection['source_state_positions'],mode=='reset')
                        self.assertEqual((x.final_state,a.events()),(ref[0],tuple(ref[1])))
                    with self.assertRaises(ValueError):
                        p.execute_into(s,Batch.samples(64,samples+[1<<35]),a,'resident')
                    with self.assertRaises(TraceCapacityError):
                        p.execute_into(s,rb,EventBuffer(2),'resident')
