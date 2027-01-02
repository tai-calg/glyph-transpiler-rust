import ctypes as C,itertools,json,random,subprocess,tempfile,unittest
from pathlib import Path
from scripts.debounce_fixture import source,tick_ref,runs_ref,pack_runs
from glyph.verified_bit_trace_cli import main
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare
from glyph.verified_bit_trace import render

class Run(C.Structure):_fields_=[('ticks',C.c_uint32),('input',C.c_uint8)]
class Event(C.Structure):_fields_=[('tick',C.c_uint32),('state',C.c_uint32)]
class Engine:
    def __init__(self,folder,d):
        self.d=d;self.pulse=1+max(1,(d-1).bit_length())
        src=folder/'input.glyph';src.write_text(source(d));self.out=folder/'out'
        assert main([str(src),'--function','step','--pulse','pulse','--output',str(self.out)])==0
        self.lib=C.CDLL(str(self.out/'trace.so'));self.runs=self.lib.glyph_trace_runs;self.raw=self.lib.glyph_trace_samples;self.runs_scratch=self.lib.glyph_trace_runs_scratch;self.raw_scratch=self.lib.glyph_trace_samples_scratch
        for fn,t in ((self.runs,Run),(self.raw,C.c_uint8),(self.runs_scratch,Run),(self.raw_scratch,C.c_uint8)):
            fn.argtypes=[C.c_uint32,C.POINTER(t),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint32),C.POINTER(C.c_size_t)]
            fn.restype=C.c_int
        self.buf=(Event*1024)();self.f=C.c_uint32();self.w=C.c_size_t()
    def replay(self,data,s,k,raw=False,scratch=False):
        fn=(self.raw_scratch if scratch else self.raw) if raw else (self.runs_scratch if scratch else self.runs)
        arr=(C.c_uint8*len(data))(*data) if raw else (Run*len(data))(*(Run(n,u) for n,u in data))
        rc=fn(s|k<<1,arr,len(data),self.buf,len(self.buf),C.byref(self.f),C.byref(self.w))
        if rc:raise RuntimeError(rc)
        self.last_pulse=self.f.value>>self.pulse&1
        states=[(e.tick,e.state&1) for e in self.buf[:self.w.value]]
        assert all(e.state>>self.pulse&1 for e in self.buf[:self.w.value])
        return self.f.value&1,(self.f.value&((1<<self.pulse)-1))>>1,states
class Trace(unittest.TestCase):
    def test_debounce_exhaustive_raw_and_runs(self):
        total=0;ended_low_with_events=0
        for d in (1,2,3,5,32):
            with tempfile.TemporaryDirectory() as tmp:
                e=Engine(Path(tmp),d)
                for n in range(11):
                    for stream in itertools.product(range(3),repeat=n):
                        ref=tick_ref(d,stream);runs=pack_runs(stream)
                        self.assertEqual(runs_ref(d,runs),ref)
                        self.assertEqual(e.replay(stream,0,0,True),ref)
                        self.assertEqual(e.replay(runs,0,0),ref)
                        self.assertEqual(e.replay(runs,0,0,scratch=True),ref)
                        self.assertEqual(e.replay(stream,0,0,True,True),ref)
                        self.assertEqual(e.last_pulse,bool(ref[2] and ref[2][-1][0]==n-1))
                        total+=1;ended_low_with_events+=bool(ref[0]==0 and ref[2])
                for s in (0,1):
                    for k in range(d):
                        v=1-s
                        for stream in ([v],[v]*(d-k),[v]*(d-k)+[2]+[1]*d,[v]*(d-k-1)+[2,v],[v]*(d-k)+[s]*d,[s,v]):
                            ref=tick_ref(d,stream,s,k)
                            self.assertEqual(e.replay(stream,s,k,True),ref)
                            self.assertEqual(e.replay(pack_runs(stream),s,k),ref)
        self.assertEqual(total,442865)
        self.assertEqual(ended_low_with_events,103357)
    def test_long_trace_certificate_and_transaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);e=Engine(d,32);args=[str(d/'input.glyph'),'--function','step','--pulse','pulse','--output',str(e.out)]
            self.assertEqual(main(args+['--verify']),0)
            runs=[(20000000,1),(1,2),(20000000,1),(30000000,0),(29999999,1)]
            self.assertEqual(e.replay(runs,0,0),runs_ref(32,runs))
            s=C.c_uint32(932);n=C.c_size_t(543);out=(Event*1)(Event(123,456))
            a=(Run*2)(Run(100,1),Run(100,0))
            self.assertEqual(e.runs(0,a,2,out,1,C.byref(s),C.byref(n)),2)
            self.assertEqual((s.value,n.value,out[0].tick,out[0].state),(932,543,123,456))
            self.assertEqual(e.runs_scratch(0,a,2,out,1,C.byref(s),C.byref(n)),2)
            self.assertEqual((s.value,n.value),(932,543))
            self.assertEqual((out[0].tick,out[0].state),(31,1|1<<e.pulse))
            out[0]=Event(123,456)
            a[1].input=4
            self.assertEqual(e.runs(0,a,2,out,1,C.byref(s),C.byref(n)),1)
            self.assertEqual((s.value,n.value,out[0].tick,out[0].state),(932,543,123,456))
            # Empty input and no pulses must not write event buffer.
            self.assertEqual(e.runs(0,None,0,None,0,C.byref(s),C.byref(n)),0)
            self.assertEqual((s.value,n.value),(0,0))
            q=e.out/'certificate.json';c=json.loads(q.read_text());c['plan']['pulse_bit']+=1;q.write_text(json.dumps(c))
            self.assertEqual(main(args+['--verify']),2)
            obj=e.out/'trace.o'
            subprocess.run(['cc','-std=c11','-Os','-ffreestanding','-c',str(e.out/'trace.c'),'-o',str(obj)],check=True)
            self.assertFalse(subprocess.run(['nm','-u',str(obj)],capture_output=True,text=True,check=True).stdout.strip())
    def test_arbitrary_pulse_not_only_debounce(self):
        # Repeated pulses at consecutive ticks and loop with pulses; every
        # post-state must be emitted, including event at tick zero.
        src='*S(p:B,q:B)\n*I(x:B)\n>step(s:S,x:I):S\n  _ >> S((s.q|x.x),!s.q)\n'
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);p=d/'sample.glyph';p.write_text(src);out=d/'out'
            self.assertEqual(main([str(p),'--function','step','--pulse','p','--output',str(out)]),0)
            lib=C.CDLL(str(out/'trace.so'));fn=lib.glyph_trace_runs
            fn.argtypes=[C.c_uint32,C.POINTER(Run),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint32),C.POINTER(C.c_size_t)]
            f=C.c_uint32();w=C.c_size_t();buf=(Event*1024)();rng=random.Random(72)
            for _ in range(200):
                state=rng.randrange(4);runs=[(rng.randrange(1,30),rng.randrange(2)) for _ in range(8)]
                x=state;expected=[];tick=0
                for n,u in runs:
                    for i in range(n):
                        q=x>>1;x=(q|u)|(1-q)<<1
                        if x&1:expected.append((tick,x))
                        tick+=1
                a=(Run*len(runs))(*(Run(n,u) for n,u in runs))
                self.assertEqual(fn(state,a,len(runs),buf,len(buf),C.byref(f),C.byref(w)),0)
                self.assertEqual(f.value,x);self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],expected)

    def test_random_finite_graphs_independent_truth_table(self):
        rng=random.Random(72007)
        for trial in range(5):
            table=[rng.randrange(16) for _ in range(64)]
            # Entirely independent randomly generated explicit truth table;
            # don't derive expected outcomes from Glyph's BDD or its emitter.
            fields=['pulse','q0','q1','q2'];inputs=['x0','x1']
            if trial==0:table=[x&~1 for x in table] # no possible pulse
            if trial==1:table=[(1 if not z&2 else 0)|2 for z in range(64)] # at most one pulse
            src='*S('+','.join(f'{f}:B' for f in fields)+')\n*I(x0:B,x1:B)\n>step(s:S,x:I):S\n'
            for z,out in enumerate(table):
                clauses=[('' if z>>i&1 else '!')+'s.'+f for i,f in enumerate(fields)]+[('' if z>>(i+4)&1 else '!')+'x.'+f for i,f in enumerate(inputs)]
                src+='  ('+'&'.join(clauses)+') >> S('+','.join('true' if out>>i&1 else 'false' for i in range(4))+')\n'
            src+='  _ >> S(false,false,false,false)\n'
            with tempfile.TemporaryDirectory() as tmp:
                d=Path(tmp);p=d/'random.glyph';p.write_text(src);out=d/'out'
                self.assertEqual(main([str(p),'--function','step','--pulse','pulse','--output',str(out)]),0)
                c=json.loads((out/'certificate.json').read_text())
                self.assertEqual(c["plan"]["pulse"],"pulse")
                if trial==0:self.assertEqual(c['plan']['min_pulse_spacing'],0)
                if trial==1:self.assertEqual(c['plan']['min_pulse_spacing'],100_000_000)
                lib=C.CDLL(str(out/'trace.so'));functions=[lib.glyph_trace_runs,lib.glyph_trace_runs_scratch,lib.glyph_trace_samples,lib.glyph_trace_samples_scratch]
                for i,fn in enumerate(functions):
                    fn.argtypes=[C.c_uint32,C.POINTER(C.c_uint8 if i>=2 else Run),C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint32),C.POINTER(C.c_size_t)]
                    fn.restype=C.c_int
                f=C.c_uint32();w=C.c_size_t();buf=(Event*1024)()
                for s in range(16):
                    for _ in range(20):
                        runs=[(rng.randrange(1,40),rng.randrange(4)) for _ in range(8)]
                        stream=[u for n,u in runs for _ in range(n)];x=s;expected=[]
                        for t,u in enumerate(stream):
                            x=table[(u<<4)|x]
                            if x&1:expected.append((t,x))
                        a=(Run*len(runs))(*(Run(n,u) for n,u in runs));b=(C.c_uint8*len(stream))(*stream)
                        for i,fn in enumerate(functions):
                            self.assertEqual(fn(s,b if i>=2 else a,len(stream) if i>=2 else len(runs),buf,len(expected),C.byref(f),C.byref(w)),0)
                            self.assertEqual(f.value,x);self.assertEqual([(z.tick,z.state) for z in buf[:w.value]],expected)
                            if expected:
                                f.value=777;w.value=888
                                self.assertEqual(fn(s,b if i>=2 else a,len(stream) if i>=2 else len(runs),buf,len(expected)-1,C.byref(f),C.byref(w)),2)
                                self.assertEqual((f.value,w.value),(777,888))
