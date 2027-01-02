import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
from test_verified_bit_trace_wide import Run,Event
M=2**32-1
def source(root,k,target):
    s=(root/'verified_saturating_timer32.glyph').read_text()
    s=s.replace('b31:B)','b31:B,pulse:B)',1).replace('*Input(enable:B,down:B,reset:B)','*Input(enable:B,down:B,reset:B,all:B,test:B)')
    pred='&'.join(('' if target>>j&1 else '!')+f's.b{j}' for j in range(k))
    return s.rstrip()[:-1]+f',x.all|(x.test&({pred}))' + ')\n'
def ref(init,runs,k,target,positions):
    x=init&M;p=init>>32&1;t=0;events=[]
    for n,u in runs:
        for _ in range(n):
            p=int(bool(u&8 or u&16 and (x&((1<<k)-1))==target))
            x=0 if u&4 else max(0,min(M,x+(-1 if u&2 else 1))) if u&1 else x
            if p:events.append((t,sum((((x|(1<<32))>>j)&1)<<i for i,j in enumerate(positions))))
            t+=1
    return x|(p<<32),events

class WideSaturation(unittest.TestCase):
    def test_clipped_prefix_and_plateau(self):
        root=Path(__file__).resolve().parents[1]/'examples';rng=random.Random(7804)
        for k,target in [(8,255),(8,0),(32,M-1),(32,M)]:
            with tempfile.TemporaryDirectory() as tmp:
                d=Path(tmp);src=d/'source.glyph';src.write_text(source(root,k,target))
                out=d/'out';a=[str(src),'--function','step','--pulse','pulse','--project-field','b0','--wide-pulse','--output',str(out)]
                self.assertEqual(main(a),0);self.assertEqual(main(a+['--verify']),0)
                c=json.loads((out/'certificate.json').read_text())
                self.assertEqual(c['plan']['mode'],'pulse-cone-wide-congruence-stream-v2')
                self.assertIn('sat',[x['operation'] for x in c['plan']['trace']['input_cases']])
                positions=c['plan']['trace']['projection']['source_state_positions']
                lib=C.CDLL(str(out/'trace.so'));r=lib.glyph_wide_trace_runs;s=lib.glyph_wide_trace_samples
                r.argtypes=[C.c_uint64,C.POINTER(Run),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
                s.argtypes=[C.c_uint64,C.POINTER(C.c_uint8),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
                buf=(Event*100000)();f=C.c_uint64();w=C.c_size_t()
                def check(init,runs):
                    exp,events=ref(init,runs,k,target,positions);a=(Run*len(runs))(*(Run(n,u) for n,u in runs))
                    self.assertEqual(r(init,a,len(a),buf,len(buf),C.byref(f),C.byref(w)),0)
                    self.assertEqual(f.value,exp);self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],events)
                    samples=[u for n,u in runs for _ in range(n)];a=(C.c_uint8*len(samples))(*samples)
                    self.assertEqual(s(init,a,len(a),buf,len(buf),C.byref(f),C.byref(w)),0)
                    self.assertEqual(f.value,exp);self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],events)
                for init in [0,1,255,M-1,M-2,M,M|(1<<32)]:check(init,[(33,17),(67,19),(23,20),(7,24),(70,17)])
                for i in range(70):
                    init=rng.choice([rng.getrandbits(33),M-rng.randrange(100),rng.randrange(100)])
                    check(init,[(rng.randrange(1,300),rng.randrange(32)) for _ in range(i%10)])
                a=(Run*1)(Run(100000000,17))
                if k==32 and target==M-1:
                    self.assertEqual(r(M-2,a,1,buf,len(buf),C.byref(f),C.byref(w)),0)
                    self.assertEqual((f.value,w.value,buf[0].tick,buf[0].state),(M,1,1,M|(1<<32)))
                if k==32 and target==M:
                    f.value=123;w.value=456
                    self.assertEqual(r(M-2,a,1,buf,16,C.byref(f),C.byref(w)),2);self.assertEqual((f.value,w.value),(123,456))
