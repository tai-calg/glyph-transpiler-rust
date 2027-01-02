import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,TraceCapacityError
from glyph.verified_resident_trace_cli import main
ROOT=Path(__file__).resolve().parents[1]/'examples'
def tick(s,u):
    q=s&0xffffffff;stable=s>>32&1;k=s>>33&31;a=u&7;b=u>>3&3
    if a&4:q=0
    elif a&1:q=(q+(-1 if a&2 else 1))&0xffffffff
    p=0
    if b&2:stable=k=0
    elif b==stable:k=0
    else:
        k+=1
        if k==32:stable=b;k=0;p=1
    return q|(stable<<32)|(k<<33)|(p<<38)
class ResidentMixed(unittest.TestCase):
    def test_timer_and_finite_pulse_complete_events_and_projection(self):
        src=ROOT/'verified_debounce_timer_composite.glyph';rng=random.Random(119)
        with Runtime() as rt,tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            for fields in (['deb.stable'],['deb.stable','timer.b31']):
                with Program(rt,src,'step','deb.pulse',fields,'dual') as p:
                    self.assertEqual(p.resident_proof['plan']['mode'],'resident-mixed-trace-v1')
                    self.assertEqual(p._plan_bytes[:8],b'GLYRES02')
                    self.assertEqual(sum('modular_proof' in g for g in p.resident_proof['plan']['groups']),1)
                    pos=p.projection['source_state_positions']
                    for n in (0,1,31,32,63,1025,8193):
                        xs=[rng.randrange(32) for _ in range(n)]
                        if n>32:xs[1:33]=[9]*32
                        st=rng.getrandbits(39);s=st;ev=[]
                        for j,u in enumerate(xs):
                            s=tick(s,u)
                            if s>>38:ev.append((j,sum(((s>>k)&1)<<i for i,k in enumerate(pos))))
                        b=Batch.samples(8,xs);runs=Batch.runs(8,[(1,u) for u in xs])
                        for engine in ('resident','compiled'):
                            for a in (b,runs):
                                buf=EventBuffer(n+1);z=p.execute_into(st,a,buf,engine);self.assertEqual((z.final_state,buf.events()),(s,tuple(ev)))
                    # Large packed and periodic: compare to independently compiled exact path.
                    for b in (Batch.runs(8,[(100_000_000,9)]),Batch.periodic(8,bytes([1,9,9,9]),2500)):
                        a,c=EventBuffer(100),EventBuffer(100)
                        s=123;v=p.execute_into(s,b,a,'resident');w=p.execute_into(s,b,c,'compiled')
                        self.assertEqual((v.final_state,a.events()),(w.final_state,c.events()))
                    lib,ctx,blob=p._engines['resident'];data=bytearray(p._plan_bytes);off=24+32*data[11];data[off]=2
                    other=(C.c_uint64*((lib.glyph_resident_context_size()+7)//8))()
                    self.assertEqual(lib.glyph_resident_init(other,C.create_string_buffer(bytes(data)),len(data)),1)
                out=d/('plan'+str(len(fields)));args=[str(src),'--function','step','--pulse','deb.pulse','--output',str(out)]
                for field in fields:args+=['--project-field',field]
                self.assertEqual(main(args),0);self.assertEqual(main(args+['--verify']),0)
                self.assertEqual(json.loads((out/'certificate.json').read_text())['format'],'glyph.resident-mixed-trace.v1')
