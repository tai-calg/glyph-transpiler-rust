import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
from test_verified_bit_trace_wide import Run,Event

class Direct(unittest.TestCase):
    def test_coupled_cycle_and_direct_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);src=d/'coupled.glyph'
            src.write_text('*S(p:B,q:B,r:B)\n*I(a:B,b:B)\n>step(s:S,x:I):S\n  _ >> S((s.q&x.a),(s.p!=s.r),((!s.r)&x.b))\n')
            out=d/'out';a=[str(src),'--function','step','--pulse','p','--project-field','r','--direct-stream','--output',str(out)]
            self.assertEqual(main(a),0);self.assertEqual(main(a+['--verify']),0)
            c=json.loads((out/'certificate.json').read_text());positions=c['plan']['trace']['projection']['source_state_positions']
            self.assertEqual(c['plan']['mode'],'pulse-cone-direct-bdd-stream-v3')
            lib=C.CDLL(str(out/'trace.so'));r=lib.glyph_wide_trace_runs;s=lib.glyph_wide_trace_samples
            r.argtypes=[C.c_uint64,C.POINTER(Run),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
            s.argtypes=[C.c_uint64,C.POINTER(C.c_uint8),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
            buf=(Event*100000)();f=C.c_uint64();w=C.c_size_t();rng=random.Random(8101)
            def check(init,runs,raw=True):
                x=init;events=[];t=0
                for n,u in runs:
                    for _ in range(n):
                        p=x&1;q=x>>1&1;rr=x>>2&1
                        x=(q&(u&1))|((p^rr)<<1)|(((1-rr)&(u>>1))<<2)
                        if x&1:events.append((t,sum((x>>j&1)<<i for i,j in enumerate(positions))))
                        t+=1
                a=(Run*len(runs))(*(Run(n,u) for n,u in runs));self.assertEqual(r(init,a,len(a),buf,len(buf),C.byref(f),C.byref(w)),0)
                self.assertEqual(f.value,x);self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],events)
                if raw:
                    samples=[u for n,u in runs for _ in range(n)];a=(C.c_uint8*len(samples))(*samples)
                    self.assertEqual(s(init,a,len(a),buf,len(buf),C.byref(f),C.byref(w)),0)
                    self.assertEqual(f.value,x);self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],events)
            check(7,[])
            for i in range(8):
                for u in range(4):check(i,[(1027,u),(10001,u^1),(937,u)])
            for i in range(80):check(rng.randrange(8),[(rng.randrange(1,500),rng.randrange(4)) for _ in range(i%10)])
            # Full-state fixed point, no event in 100M ticks (zero capacity).
            a=(Run*1)(Run(100000000,0))
            self.assertEqual(r(7,a,1,None,0,C.byref(f),C.byref(w)),0);self.assertEqual((f.value,w.value),(0,0))
            a=(Run*1)(Run(100000000,3));f.value=123;w.value=456
            self.assertEqual(r(1,a,1,buf,1,C.byref(f),C.byref(w)),2);self.assertEqual((f.value,w.value),(123,456))
            a=(C.c_uint8*2)(3,4);self.assertEqual(s(1,a,2,buf,len(buf),C.byref(f),C.byref(w)),1);self.assertEqual((f.value,w.value),(123,456))
            c['plan']['trace']['bdd_digest']='0'*64;(out/'certificate.json').write_text(json.dumps(c))
            self.assertEqual(main([str(src),'--function','step','--pulse','p','--output',str(out),'--verify']),2)
    def test_wide_long_cycle_no_invented_repeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);src=d/'lfsr.glyph';fields=','.join(f'b{i}:B' for i in range(24))
            # 24-bit nonlinear-ish shift/xor, event depends all old bits.
            eq='&'.join(f's.b{i}' if i%2 else f'!s.b{i}' for i in range(24))
            shifts=['(s.b23!=s.b22)']+[f's.b{i}' for i in range(23)]
            src.write_text(f'*S({fields},p:B)\n*I(x:B)\n>step(s:S,x:I):S\n  _ >> S('+','.join(shifts+[f'x.x&({eq})'])+')\n')
            out=d/'out';a=[str(src),'--function','step','--pulse','p','--project-field','b0','--direct-stream','--output',str(out)]
            self.assertEqual(main(a),0);self.assertEqual(main(a+['--verify']),0)
            lib=C.CDLL(str(out/'trace.so'));fn=lib.glyph_wide_trace_runs
            fn.argtypes=[C.c_uint64,C.POINTER(Run),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
            buf=(Event*1000)();f=C.c_uint64();w=C.c_size_t()
            for initial in (1,0x123456,0xaaaaaa):
                q=initial;events=[];p=0;ticks=140000
                for t in range(ticks):
                    p=int(q==0xaaaaaa);q=((q<<1)&0xffffff)|((q>>23&1)^(q>>22&1))
                    if p:events.append((t,q|(1<<24)))
                a=(Run*1)(Run(ticks,1))
                self.assertEqual(fn(initial,a,1,buf,len(buf),C.byref(f),C.byref(w)),0)
                self.assertEqual(f.value,q|(p<<24));self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],events)
