import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
from test_verified_bit_trace_wide import Run,Event

def reference(init,runs,w,k,target,positions,set_mode=False):
    mask=(1<<w)-1;low=(1<<k)-1;x=init&mask;p=init>>w&1;t=0;events=[]
    def ev(t,x):events.append((t,sum((((x|(1<<w))>>j)&1)<<i for i,j in enumerate(positions))))
    for n,u in runs:
        a=u&mask;sel=u>>w&1;keep=u>>(w+1)&1;marker=u>>(w+2)&1
        if n>20000 and not keep:
            d=-a if sel else a;seen=set();y=x&low;hits=[];period=0
            while y not in seen:
                seen.add(y)
                if marker and y==target:hits.append(period)
                y=(y+d)&low;period+=1
            assert y==(x&low)
            for base in range(0,n,period):
                for j in hits:
                    if base+j<n:ev(t+base+j,(x+(base+j+1)*d)&mask)
            p=int(bool(marker and ((x+(n-1)*d)&low)==target));x=(x+n*d)&mask;t+=n
        else:
            for _ in range(n):
                p=int(bool(marker and x&low==target))
                if keep:
                    if set_mode:x=a if sel else 0
                else:x=(x+(-a if sel else a))&mask
                if p:ev(t,x)
                t+=1
    return x|(p<<w),events
class VariableWide(unittest.TestCase):
    def test_dynamic_inverse_and_reset_cofactors(self):
        root=Path(__file__).resolve().parents[1]/'examples';orig=(root/'verified_wide_variable_pulse32.glyph').read_text()
        rng=random.Random(7901)
        for set_mode in (False,True):
            with tempfile.TemporaryDirectory() as tmp:
                d=Path(tmp);src=d/'source.glyph';s=orig
                if set_mode:
                    pred='&'.join('s.word.p0.q'+str(i) for i in range(16))
                    part='Part('+','.join('false' for _ in range(16))+')'
                    old=f'x.keep >> State(s.word,(x.marker&({pred})))'
                    new=f'(x.keep&x.sel) >> State(x.arg,(x.marker&({pred})))\n  x.keep >> State(Word({part},{part}),(x.marker&({pred})))'
                    self.assertIn(old,s);s=s.replace(old,new)
                src.write_text(s);out=d/'out'
                args=[str(src),'--function','step','--pulse','pulse','--project-field','word.p0.q0','--wide-variable','--output',str(out)]
                self.assertEqual(main(args),0);self.assertEqual(main(args+['--verify']),0)
                cert=json.loads((out/'certificate.json').read_text());positions=cert['plan']['trace']['projection']['source_state_positions']
                self.assertEqual(cert['plan']['mode'],'pulse-cone-wide-variable-congruence-v1');self.assertEqual(cert['plan']['trace']['operand_input_positions'],list(range(32)))
                if set_mode:self.assertIn('input',cert['plan']['trace']['source_vector_proof']['operations'])
                lib=C.CDLL(str(out/'trace.so'));run=lib.glyph_wide_trace_runs;raw=lib.glyph_wide_trace_samples
                run.argtypes=[C.c_uint64,C.POINTER(Run),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
                raw.argtypes=[C.c_uint64,C.POINTER(C.c_uint64),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
                f=C.c_uint64();w=C.c_size_t();buf=(Event*200000)()
                def check(init,runs,raw_test=True):
                    exp,events=reference(init,runs,32,16,65535,positions,set_mode)
                    rr=(Run*len(runs))(*(Run(n,u) for n,u in runs))
                    self.assertEqual(run(init,rr,len(rr),buf,len(buf),C.byref(f),C.byref(w)),0)
                    self.assertEqual(f.value,exp);self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],events)
                    if raw_test:
                        samples=[u for n,u in runs for _ in range(n)];a=(C.c_uint64*len(samples))(*samples)
                        self.assertEqual(raw(init,a,len(a),buf,len(buf),C.byref(f),C.byref(w)),0)
                        self.assertEqual(f.value,exp);self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],events)
                check((1<<33)-1,[])
                for i in range(100):
                    init=rng.getrandbits(33)
                    runs=[(rng.randrange(1,200),rng.getrandbits(35)) for _ in range(i%11)]
                    check(init,runs)
                for a in (0,1,2,3,4,255,65536,2**31,2**32-1,0xdeadbeef):
                    for op in (0,1,2,3):
                        check(65535,[(7,(1<<34)|(op<<32)|a),(9,(1<<34)|(op<<32)|a),(32,(1<<34)|(op<<32)|a)])
                for a in (1,3,12,0xdeadbeef):
                    check(33,[(100000000,(1<<34)|a)],False)
                    check(34,[(100000000,(1<<34)|(1<<32)|a)],False)
                # Even step from even low state cannot meet odd target.
                check(0,[(100000000,(1<<34)|2)],False)
                # Capacity and invalid upper input bits leave metadata unchanged.
                arr=(Run*1)(Run(20,(1<<34)|0));f.value=123;w.value=456
                self.assertEqual(run(65535,arr,1,buf,1,C.byref(f),C.byref(w)),2)
                self.assertEqual((f.value,w.value),(123,456))
                arr=(C.c_uint64*2)(0,1<<35)
                self.assertEqual(raw(0,arr,2,buf,len(buf),C.byref(f),C.byref(w)),1)
                self.assertEqual((f.value,w.value),(123,456))
                cert['plan']['trace']['source_vector_proof']['operations'][0]='sub';(out/'certificate.json').write_text(json.dumps(cert))
                self.assertEqual(main(args+['--verify']),2)
