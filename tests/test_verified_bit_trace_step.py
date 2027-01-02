import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
from test_verified_bit_trace_wide import Run,Event

class StepLowering(unittest.TestCase):
    def test_full_width_shift_groups_literals_and_bdd_remainder(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);src=d/'source.glyph';out=d/'out'
            fs=','.join(f'b{j}:B' for j in range(63));inp=','.join(f'i{j}:B' for j in range(64))
            expr=[f'((s.b{(j+17)%63}!=x.i{(j+33)%64})!=s.b{(j+1)%63})' for j in range(63)]
            expr[5]='(s.b0&s.b1&x.i5)';expr[6]='(s.b2|x.i63|(!s.b3))';expr[7]='((s.b5&x.i0)|((!s.b5)&s.b6))';expr[8]='!x.i63'
            src.write_text(f'*S({fs},p:B)\n*I({inp})\n>step(s:S,x:I):S\n  _ >> S('+','.join(expr+['s.b0&(!s.b62)&x.i63'])+')\n')
            a=[str(src),'--function','step','--pulse','p','--project-field','b7','--direct-stream','--output',str(out)]
            self.assertEqual(main(a),0);self.assertEqual(main(a+['--verify']),0)
            cert=json.loads((out/'certificate.json').read_text());p=cert['plan'];q=p['step_lowering'];self.assertEqual(q['mode'],'canonical-affine-shift-mask-literal-v1');self.assertEqual(len(q['affine_outputs']),60)
            self.assertEqual([x['output'] for x in q['literal_predicates']],[5,6,63]);self.assertTrue(q['literal_predicates'][1]['invert']);self.assertEqual(q['fallback_outputs'],[7]);pos=p['trace']['projection']['source_state_positions']
            lib=C.CDLL(str(out/'trace.so'));r=lib.glyph_wide_trace_runs;s=lib.glyph_wide_trace_samples
            tail=[C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
            r.argtypes=[C.c_uint64,C.POINTER(Run)]+tail;s.argtypes=[C.c_uint64,C.POINTER(C.c_uint64)]+tail
            rng=random.Random(8601);buf=(Event*10000)();f=C.c_uint64();w=C.c_size_t()
            def step(x,u):
                bit=lambda v,j:v>>j&1
                y=sum((bit(x,(j+17)%63)^bit(u,(j+33)%64)^bit(x,(j+1)%63))<<j for j in range(63));p=bit(x,0)&(1-bit(x,62))&bit(u,63)
                mask=sum(1<<j for j in (5,6,7,8));y&=~mask
                y|=(bit(x,0)&bit(x,1)&bit(u,5))<<5;y|=(bit(x,2)|bit(u,63)|(1-bit(x,3)))<<6;y|=(bit(u,0) if bit(x,5) else bit(x,6))<<7;y|=(1-bit(u,63))<<8
                return y|(p<<63)
            for k in range(80):
                init=rng.getrandbits(64);runs=[(rng.randrange(1,75),rng.getrandbits(64)) for _ in range(k%10)];x=init;events=[];t=0
                for n,u in runs:
                    for _ in range(n):
                        x=step(x,u)
                        if x>>63:events.append((t,sum(((x>>j)&1)<<i for i,j in enumerate(pos))))
                        t+=1
                raw=[u for n,u in runs for _ in range(n)];arr=(C.c_uint64*len(raw))(*raw);rr=(Run*len(runs))(*(Run(n,u) for n,u in runs))
                for fn,arg in ((r,rr),(s,arr)):
                    self.assertEqual(fn(init,arg,len(arg),buf,len(buf),C.byref(f),C.byref(w)),0);self.assertEqual((f.value,[(z.tick,z.state) for z in buf[:w.value]]),(x,events))
            q['state_shift_groups'][0]['mask']^=1;(out/'certificate.json').write_text(json.dumps(cert));self.assertEqual(main(a+['--verify']),2)
