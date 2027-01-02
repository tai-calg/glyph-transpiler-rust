import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,TraceCapacityError
from glyph.verified_resident_trace_cli import main
ROOT=Path(__file__).resolve().parents[1]/'examples'
def crc(s,u):
    return (s>>1)^(0xA001 if (s^u)&1 else 0)
def tick(s,u):
    q=crc(s&65535,u&1);timer=s>>16&0xffffffff;stable=s>>48&1;k=s>>49&31
    a=u>>1&7;b=u>>4&3
    if a&4:timer=0
    elif a&1:timer=(timer+(-1 if a&2 else 1))&0xffffffff
    p=0
    if b&2:stable=k=0
    elif b==stable:k=0
    else:
        k+=1
        if k==32:stable=b;k=0;p=1
    return q|(timer<<16)|(stable<<48)|(k<<49)|(p<<54)
def period_crc(s,pat,n,tail):
    # Independent algebra built from explicit CRC recurrence; no generated plan.
    def one(x):
        for u in pat:x=crc(x,u&1)
        return x
    b=one(0);a=[one(1<<j)^b for j in range(16)]
    def apply(cols,x):
        y=0
        for j,col in enumerate(cols):
            if x>>j&1:y^=col
        return y
    while n:
        if n&1:s=apply(a,s)^b
        n>>=1
        b=apply(a,b)^b;a=[apply(a,c) for c in a]
    for u in pat[:tail]:s=crc(s,u&1)
    return s
class AffineMixed(unittest.TestCase):
    def test_independent_full_state_events_and_periods(self):
        src=ROOT/'verified_mixed_crc_timer_debounce.glyph';rng=random.Random(122)
        fields=['crc.b15','control.timer.b31','control.deb.stable']
        with Runtime() as rt,Program(rt,src,'step','control.deb.pulse',fields,'resident') as p:
            self.assertEqual(p._plan_bytes[:8],b'GLYRES04')
            groups=p.resident_proof['plan']['groups'];self.assertEqual(sum('affine_proof' in g for g in groups),1);self.assertEqual(sum('modular_proof' in g for g in groups),1)
            for n in (0,1,31,63,64,1025,8193):
                xs=[rng.randrange(64) for _ in range(n)]
                if n>32:xs[1:33]=[19]*32
                st=rng.getrandbits(55);s=st;ev=[]
                for j,u in enumerate(xs):
                    s=tick(s,u)
                    if s>>54:ev.append((j,s))
                for b in (Batch.samples(8,xs),Batch.runs(8,[(1,u) for u in xs])):
                    buf=EventBuffer(n+1);v=p.execute_into(st,b,buf)
                    self.assertEqual((v.final_state,buf.events()),(s,tuple(ev)))
            for pat,reps,tail,stable,k,ev in [
                ([19],100000000,0,1,0,((31,period_crc(123,[19],32,0)|(32<<16)|(1<<48)|(1<<54)),)),
                ([3,19,19,19],25000000,0,0,3,()),
                ([3,19,19,19],24999999,3,0,2,()),
            ]:
                b=Batch.periodic(8,bytes(pat),reps,tail);buf=EventBuffer(10);v=p.execute_into(123,b,buf)
                expected=period_crc(123,pat,reps,tail)|(b.ticks<<16)|(stable<<48)|(k<<49)
                self.assertEqual((v.final_state,buf.events()),(expected,ev))
            # Long held span is not periodic-specific.
            b=Batch.runs(8,[(100000000,19)]);buf=EventBuffer(1);v=p.execute_into(123,b,buf)
            self.assertEqual(v.final_state,period_crc(123,[19],100000000,0)|(100000000<<16)|(1<<48))
            self.assertEqual(buf.events(),((31,period_crc(123,[19],32,0)|(32<<16)|(1<<48)|(1<<54)),))
            # Corrupt a valid-width column at power 1; recurrence checker rejects.
            lib,ctx,blob=p._engines['resident'];bad=bytearray(p._plan_bytes);g=groups[0];off=24+32*bad[11]+2*g['word_offset']
            k=off+8*(1+len(g['input_bits'])+2*len(g['state_bits']))
            bad[k]^=1;other=(C.c_uint64*((lib.glyph_resident_context_size()+7)//8))()
            self.assertEqual(lib.glyph_resident_init(other,C.create_string_buffer(bytes(bad)),len(bad)),1)
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'p';args=[str(src),'--function','step','--pulse','control.deb.pulse','--output',str(out)]
            for field in fields:args+=['--project-field',field]
            self.assertEqual(main(args),0);self.assertEqual(main(args+['--verify']),0)
            self.assertEqual(json.loads((out/'certificate.json').read_text())['format'],'glyph.resident-affine-mixed-trace.v1')
