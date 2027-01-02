import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
from test_verified_bit_trace_wide import Run,Event

def lfsr_source(w=32):
    fields=','.join(f'b{i}:B' for i in range(w));pred='&'.join(f's.b{i}' if 0x1234abcd>>i&1 else f'!s.b{i}' for i in range(w))
    expr=['(((s.b31!=s.b21)!=s.b1)!=s.b0)']+[f's.b{i}' for i in range(w-1)]
    return f'*S({fields},p:B)\n*I(marker:B)\n>step(s:S,x:I):S\n  _ >> S('+','.join(expr+[f'x.marker&({pred})'])+')\n'

def step(x):return ((x<<1)&0xffffffff)|((x>>31^x>>21^x>>1^x)&1)
def jump(x,n):
    # Independent column-map exponentiation on the LFSR word, not the
    # renderer's row powers or event basis.
    m=[step(1<<j) for j in range(32)]
    def apply(cols,x):
        r=0
        for j in range(32):
            if x>>j&1:r^=cols[j]
        return r
    while n:
        if n&1:x=apply(m,x)
        m=[apply(m,c) for c in m];n>>=1
    return x

class AffineTrace(unittest.TestCase):
    def setup_source(self,d,source,payload):
        src=d/'source.glyph';src.write_text(source);out=d/'out';a=[str(src),'--function','step','--pulse','p','--project-field',payload,'--auto-stream','--output',str(out)]
        self.assertEqual(main(a),0);self.assertEqual(main(a+['--verify']),0)
        cert=json.loads((out/'certificate.json').read_text());p=cert['plan'];self.assertEqual(p['selected'],'affine-zero-pulse');self.assertEqual(p['mode'],'pulse-cone-auto-stream-v11')
        lib=C.CDLL(str(out/'trace.so'));r=lib.glyph_wide_trace_runs;s=lib.glyph_wide_trace_samples
        tail=[C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
        r.argtypes=[C.c_uint64,C.POINTER(Run)]+tail;s.argtypes=[C.c_uint64,C.POINTER(C.c_uint8)]+tail
        return r,s,p,cert,a,out
    def test_lfsr_gated_nonlinear_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);r,s,p,cert,a,out=self.setup_source(d,lfsr_source(),'b0')
            self.assertEqual([x['eligible'] for x in p['engine_plan']['affine']['input_cases']],[True,False])
            f=C.c_uint64();w=C.c_size_t();buf=(Event*10000)();rng=random.Random(8301)
            def check(i,runs,raw=True):
                q=i&0xffffffff;flag=i>>32;tick=0;expected=[]
                for n,u in runs:
                    if not u:
                        q=jump(q,n);flag=0;tick+=n
                    else:
                        for _ in range(n):
                            flag=int(q==0x1234abcd);q=step(q)
                            if flag:expected.append((tick,q|(1<<32)))
                            tick+=1
                rr=(Run*len(runs))(*(Run(n,u) for n,u in runs));self.assertEqual(r(i,rr,len(rr),buf,len(buf),C.byref(f),C.byref(w)),0)
                self.assertEqual(f.value,q|(flag<<32));self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],expected)
                if raw:
                    samples=[u for n,u in runs for _ in range(n)];x=(C.c_uint8*len(samples))(*samples)
                    self.assertEqual(s(i,x,len(x),buf,len(buf),C.byref(f),C.byref(w)),0);self.assertEqual(f.value,q|(flag<<32));self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],expected)
            for i in range(24):check(rng.getrandbits(33),[(100000000,0)],False)
            for i in range(20):check(rng.getrandbits(33),[(rng.randrange(1,1500),rng.randrange(2)) for _ in range(i%7)])
            check(0x1234abcd,[(10000,1),(80000000,0),(10000,1),(19980000,0)],False)
            # Starting at an observed pulse and then gated-off data path.
            check(0x1234abcd,[(1,1),(100000,0),(1,1)])
            af=cert['plan']['engine_plan']['affine'];af['source_matrices'][0][0]^=1;(out/'certificate.json').write_text(json.dumps(cert));self.assertEqual(main(a+['--verify']),2)
    def test_nonconstant_pulse_basis_and_dense_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);fields=','.join(f'b{i}:B' for i in range(20))
            # Two disjoint ten-bit rotation banks. Pulse is old b0; payload
            # in bank2 forces both banks into projection. Bank1 zero makes
            # every pulse zero despite a nonconstant pulse BDD.
            expr=[f's.b{(j//10)*10+(j+1)%10}' for j in range(20)]
            # Widen cone past finite trace eligibility via coupled parity
            # output on both banks, with an invariant x=y family.
            source=f'*S({fields},p:B)\n*I(x:B)\n>step(s:S,x:I):S\n  _ >> S('+','.join(expr+['(s.b0!=s.b10)'])+')\n'
            r,s,p,cert,a,out=self.setup_source(d,source,'b0');self.assertTrue(all(x['eligible'] for x in p['engine_plan']['affine']['input_cases']))
            f=C.c_uint64();w=C.c_size_t();buf=(Event*20000)();rr=(Run*1)(Run(100000000,0))
            # Equal initial banks, but nonzero states: parity proof excludes events.
            for word in (1,3,13,511,1023):
                initial=word|(word<<10)|(1<<20)
                self.assertEqual(r(initial,rr,1,None,0,C.byref(f),C.byref(w)),0);self.assertEqual((f.value,w.value),(initial&((1<<20)-1),0))
            # Unequal banks must replay exactly, not silently skip any event.
            count=14000;rr=(Run*1)(Run(count,0));positions=p['trace']['projection']['source_state_positions']
            x=1;y=0;ev=[];pulse=0
            for i in range(count):
                pulse=(x^y)&1;x=(x>>1)|((x&1)<<9);y=(y>>1)|((y&1)<<9)
                if pulse:
                    val=x|(y<<10)|(1<<20);ev.append((i,sum(((val>>j)&1)<<k for k,j in enumerate(positions))))
            self.assertEqual(r(1,rr,1,buf,len(buf),C.byref(f),C.byref(w)),0);self.assertEqual(f.value,x|(y<<10)|(pulse<<20));self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],ev)
