import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
class Run(C.Structure):_fields_=[('ticks',C.c_uint32),('input',C.c_uint64)]
class Event(C.Structure):_fields_=[('tick',C.c_uint32),('state',C.c_uint64)]

def fixture(w,k,d,target,nonlow=False):
    fields=','.join(f'b{i}:B' for i in range(w));expr=[]
    for i in range(w):
        carry='false'
        for j in range(i):
            x=f's.b{j}'
            carry=f'({x}|{carry})' if (d>>j)&1 else f'({x}&{carry})'
        bit=f'(s.b{i}!={carry})'
        if d>>i&1:bit=f'!{bit}'
        expr.append(f'(!x.reset)&((x.enable&{bit})|(!x.enable&s.b{i}))')
    indexes=[1] if nonlow else range(k)
    pred='&'.join(('' if target>>j&1 else '!')+f's.b{j}' for j in indexes)
    return f'*State({fields},pulse:B)\n*Input(enable:B,reset:B,all:B,test:B)\n>step(s:State,x:Input):State\n  _ >> State('+','.join(expr+[f'x.all|(x.test&({pred}))'])+')\n'

def independent(init,runs,w,k,d,target,positions):
    M=(1<<w)-1;small=(1<<k)-1;word=init&M;p=init>>w&1;tick=0;events=[]
    def emit(q,t):events.append((t,sum(((q|(1<<w))>>j&1)<<i for i,j in enumerate(positions))))
    for n,u in runs:
        # For huge held-input intervals use an independently enumerated
        # low-bit cycle, not modular inverse or gcd. The test caps k here.
        en=u&1;reset=u&2;all_=u&4;test=u&8
        if n>20000 and not reset and en and k<=16 and not all_:
            low=word&small;seen=set();hits=[];j=0
            while low not in seen:
                seen.add(low)
                if test and low==target:hits.append(j)
                low=(low+d)&small;j+=1
            # modular addition is a bijection so there is no transient.
            assert low==word&small
            for base in range(0,n,j):
                for h in hits:
                    if base+h<n:emit((word+(base+h+1)*d)&M,tick+base+h)
            p=int(bool(test and ((word+(n-1)*d)&small)==target));word=(word+n*d)&M;tick+=n
        else:
            for _ in range(n):
                p=int(bool(all_ or (test and word&small==target)))
                word=0 if reset else (word+d)&M if en else word
                if p:emit(word,tick)
                tick+=1
    return word|(p<<w),events

class WideTrace(unittest.TestCase):
    def test_cofactor_congruences_and_payload(self):
        rng=random.Random(7701)
        # Odd/even/nonunit/zero, partial equality and full 63-bit word.
        for w,k,d,target in [(8,4,3,15),(32,16,3,65535),(32,8,12,255),(32,8,12,252),(32,8,256,0),(32,8,0,0),(63,63,1,2**63-1)]:
            with tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp);source=p/'input.glyph';source.write_text(fixture(w,k,d,target));out=p/'out'
                args=[str(source),'--function','step','--pulse','pulse','--project-field','b0','--wide-pulse','--output',str(out)]
                self.assertEqual(main(args),0);self.assertEqual(main(args+['--verify']),0)
                c=json.loads((out/'certificate.json').read_text());positions=c['plan']['trace']['projection']['source_state_positions']
                self.assertEqual(c['plan']['trace']['word_state_positions'],list(range(len(c['plan']['trace']['word_state_positions']))));self.assertGreaterEqual(len(c['plan']['trace']['word_state_positions']),k)
                self.assertEqual(c['plan']['event_payload_bits'],k+1)
                lib=C.CDLL(str(out/'trace.so'));run=lib.glyph_wide_trace_runs;raw=lib.glyph_wide_trace_samples
                run.argtypes=[C.c_uint64,C.POINTER(Run),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
                raw.argtypes=[C.c_uint64,C.POINTER(C.c_uint8),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
                buf=(Event*500000)();fin=C.c_uint64();got=C.c_size_t()
                def check(init,runs,raw_test=True):
                    exp,events=independent(init,runs,w,k,d,target,positions)
                    a=(Run*len(runs))(*(Run(n,u) for n,u in runs))
                    self.assertEqual(run(init,a,len(a),buf,len(buf),C.byref(fin),C.byref(got)),0)
                    self.assertEqual(fin.value,exp);self.assertEqual([(z.tick,z.state) for z in buf[:got.value]],events)
                    if raw_test:
                        samples=[u for n,u in runs for _ in range(n)];a=(C.c_uint8*len(samples))(*samples)
                        self.assertEqual(raw(init,a,len(a),buf,len(buf),C.byref(fin),C.byref(got)),0)
                        self.assertEqual(fin.value,exp);self.assertEqual([(z.tick,z.state) for z in buf[:got.value]],events)
                check((1<<(w+1))-1,[])
                for i in range(35):
                    init=rng.getrandbits(w+1);runs=[(rng.randrange(1,250),rng.randrange(16)) for _ in range(i%10)]
                    check(init,runs)
                for init in (0,target,(1<<w)-1,(1<<w)-2):
                    check(init,[(9,10),(1,9),(4,9),(6,4),(7,0)])
                # Up to 100M samples, only the k=16 case has sufficiently
                # rare pulses for this fixed output buffer.
                if k==16:
                    check(target,[(100000000,9)],False)
                if w==63:
                    # One pulse at 19 then wrap; no other pulse in 100M.
                    init=(1<<63)-20;a=(Run*1)(Run(100000000,9))
                    self.assertEqual(run(init,a,1,buf,len(buf),C.byref(fin),C.byref(got)),0)
                    self.assertEqual((fin.value,got.value),(99999980,1))
                    self.assertEqual((buf[0].tick,buf[0].state),(19,1<<63))
                # Always mode, capacity insufficient, and malformed later run: metadata unchanged.
                a=(Run*1)(Run(8,4));fin.value=123;got.value=456
                self.assertEqual(run(0,a,1,buf,2,C.byref(fin),C.byref(got)),2)
                self.assertEqual((fin.value,got.value),(123,456))
                a=(Run*2)(Run(1,4),Run(0,0))
                self.assertEqual(run(0,a,2,buf,len(buf),C.byref(fin),C.byref(got)),1)
                self.assertEqual((fin.value,got.value),(123,456))
                a=(C.c_uint8*2)(4,16)
                self.assertEqual(raw(0,a,2,buf,len(buf),C.byref(fin),C.byref(got)),1)
                self.assertEqual((fin.value,got.value),(123,456))
                c['plan']['trace']['input_cases'][0]['inverse']=123
                (out/'certificate.json').write_text(json.dumps(c));self.assertEqual(main(args+['--verify']),2)
    def test_nonprefix_and_own_pulse_dependency_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            for i,s in enumerate((fixture(8,4,3,15,nonlow=True),fixture(8,4,3,15).replace('x.all|','s.pulse|'))):
                src=p/f'bad{i}.glyph';src.write_text(s)
                self.assertEqual(main([str(src),'--function','step','--pulse','pulse','--project-field','b0','--wide-pulse','--output',str(p/f'bad{i}')]),2)
