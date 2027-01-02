import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
from test_verified_bit_trace_wide import Run,Event,fixture,independent
from test_verified_bit_trace_wide_variable import reference as variable_reference
from test_verified_bit_trace_finite_final import ref as queue_reference

class Auto(unittest.TestCase):
    def test_common_abi_all_proof_routes(self):
        root=Path(__file__).resolve().parents[1]/'examples'
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);const=d/'constant.glyph';const.write_text(fixture(32,16,3,65535))
            lfsr=d/'lfsr.glyph';fs=','.join(f'b{i}:B' for i in range(24));eq='&'.join(f's.b{i}' if i%2 else f'!s.b{i}' for i in range(24))
            lfsr.write_text(f'*S({fs},p:B)\n*I(x:B)\n>step(s:S,x:I):S\n  _ >> S('+','.join(['((s.b23!=s.b22)|(s.b10&s.b11))']+[f's.b{i}' for i in range(23)]+[f'x.x&({eq})'])+')\n')
            def lfsr_ref(init,runs,positions):
                x=init&0xffffff;p=init>>24;events=[];tick=0
                for n,u in runs:
                    for _ in range(n):
                        p=int(u and x==0xaaaaaa);x=((x<<1)&0xffffff)|(((x>>23&1)^(x>>22&1))|((x>>10&1)&(x>>11&1)))
                        if p:events.append((tick,sum((((x|(p<<24))>>j)&1)<<i for i,j in enumerate(positions))))
                        tick+=1
                return x|(p<<24),events
            specs=[('finite-cone',root/'verified_debounce_queue_composite.glyph','deb.pulse','deb.stable',14,5,lambda i,r,p:queue_reference(i,r)),
                ('wide-constant-congruence',const,'pulse','b0',33,4,lambda i,r,p:independent(i,r,32,16,3,65535,p)),
                ('wide-variable-congruence',root/'verified_wide_variable_pulse32.glyph','pulse','word.p0.q0',33,35,lambda i,r,p:variable_reference(i,r,32,16,65535,p)),
                ('direct-canonical-bdd',lfsr,'p','b0',25,1,lfsr_ref)]
            rng=random.Random(8201)
            for idx,(name,src,pulse,payload,sw,iw,ref) in enumerate(specs):
                with self.subTest(engine=name):
                    out=d/f'engine{idx}';a=[str(src),'--function','step','--pulse',pulse,'--project-field',payload,'--output',str(out),'--auto-stream']
                    self.assertEqual(main(a),0);self.assertEqual(main(a+['--verify']),0)
                    self.assertEqual(main([v for v in a if v!='--auto-stream']+['--verify']),0)
                    c=json.loads((out/'certificate.json').read_text());plan=c['plan'];self.assertEqual(plan['selected'],name);self.assertEqual(len(plan['attempts']),idx+1+2*int(idx==3))
                    self.assertEqual(plan['event_abi'],'uint32-tick/uint64-payload-v1');positions=plan['trace']['projection']['source_state_positions']
                    self.assertEqual(plan['trace'],plan['engine_plan']['trace'])
                    lib=C.CDLL(str(out/'trace.so'));r=lib.glyph_wide_trace_runs;s=lib.glyph_wide_trace_samples
                    typ={8:C.c_uint8,16:C.c_uint16,32:C.c_uint32,64:C.c_uint64}[plan['source_sample_bits']]
                    tail=[C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
                    r.argtypes=[C.c_uint64,C.POINTER(Run)]+tail;s.argtypes=[C.c_uint64,C.POINTER(typ)]+tail
                    f=C.c_uint64();w=C.c_size_t();buf=(Event*20000)()
                    def check(i,runs,raw=True):
                        exp,events=ref(i,runs,positions);arr=(Run*len(runs))(*(Run(n,u) for n,u in runs))
                        self.assertEqual(r(i,arr,len(arr),buf,len(buf),C.byref(f),C.byref(w)),0)
                        self.assertEqual((f.value,[(z.tick,z.state) for z in buf[:w.value]]),(exp,events))
                        if raw:
                            seq=[u for n,u in runs for _ in range(n)];x=(typ*len(seq))(*seq)
                            self.assertEqual(s(i,x,len(x),buf,len(buf),C.byref(f),C.byref(w)),0)
                            self.assertEqual((f.value,[(z.tick,z.state) for z in buf[:w.value]]),(exp,events))
                    check((1<<sw)-1,[])
                    for j in range(40):check(rng.getrandbits(sw),[(rng.randrange(1,1000),rng.getrandbits(iw)) for _ in range(j%8)])
                    if name=='finite-cone':check(1,[(70000000,9),(30000000,17)],False)
                    elif name=='wide-constant-congruence':check(65534,[(100000000,9)],False)
                    elif name=='wide-variable-congruence':check(65534,[(100000000,(1<<34)|3)],False)
                    else:check(0xaaaaaa,[(140000,1)])
                    f.value=123;w.value=456;bad=(Run*1)(Run(1,1<<iw))
                    self.assertEqual(r(0,bad,1,buf,len(buf),C.byref(f),C.byref(w)),1);self.assertEqual((f.value,w.value),(123,456))
                    c['plan']['selected']='fake';(out/'certificate.json').write_text(json.dumps(c));self.assertEqual(main(a+['--verify']),2)
    def test_invalid_source_does_not_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);src=d/'bad.glyph';src.write_text('*S(p:B,q:B)\n*I(x:B)\n>step(s:S,x:I):S\n  _ >> S(x.x,s.q)\n')
            p=[str(src),'--function','step','--pulse','p','--output',str(d/'out'),'--auto-stream']
            self.assertEqual(main(p+['--project-field','no_such_leaf']),2)
            self.assertEqual(main(p+['--project-field','q','--direct-stream']),2)
            self.assertFalse((d/'out').exists())
