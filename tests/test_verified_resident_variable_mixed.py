import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,TraceCapacityError
from glyph.verified_resident_trace_cli import main
from test_verified_bit_trace_finite_final import qstep
ROOT=Path(__file__).resolve().parents[1]/'examples'
def tick(s,u,reset=False):
    w=s&0xffffffff;x=u&0xffffffff;sel=u>>32&1;keep=u>>33&1
    if keep:
        if reset:w=x if sel else 0
    else:w=(w+(-x if sel else x))&0xffffffff
    return w|((u>>34&1)<<32)|(qstep(s>>33&127,u>>35&7)<<33)|(qstep(s>>40&127,u>>38&7)<<40)
class VariableMixed(unittest.TestCase):
    def test_variable_and_finite_exact(self):
        raw=(ROOT/'verified_mixed_alu_queue.glyph').read_text()
        reset=raw.replace('x.keep >> State(s.word,x.marker)','(x.keep&x.sel) >> State(x.arg,x.marker)\n  x.keep >> State(Word(Part('+','.join('false' for _ in range(16))+'),Part('+','.join('false' for _ in range(16))+')),x.marker)')
        rng=random.Random(120)
        with Runtime() as rt,tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            for i,source in enumerate((raw,reset)):
                f=d/f'{i}.glyph';f.write_text(source)
                for pulse,pb in [('q0.ack',36),('alu.flag',32)]:
                    fields=['alu.word.p1.q15','q1.busy']
                    with Program(rt,f,'step',pulse,fields,'resident') as p:
                        self.assertEqual(p._plan_bytes[:8],b'GLYRES03')
                        self.assertEqual(p.resident_proof['plan']['mode'],'resident-variable-mixed-trace-v1')
                        pos=p.projection['source_state_positions']
                        for n in (0,1,63,64,1025,8193):
                            xs=[rng.getrandbits(41) for _ in range(n)]
                            st=rng.getrandbits(47);s=st;ev=[]
                            for j,u in enumerate(xs):
                                s=tick(s,u,bool(i))
                                if s>>pb&1:ev.append((j,sum(((s>>k)&1)<<k0 for k0,k in enumerate(pos))))
                            for b in (Batch.samples(64,xs),Batch.runs(64,[(1,u) for u in xs])):
                                for engine in ('resident',):
                                    buf=EventBuffer(n+1);v=p.execute_into(st,b,buf,engine);self.assertEqual((v.final_state,buf.events()),(s,tuple(ev)))
                        long=Batch.runs(64,[(99_999_900,17|(4<<35)|(4<<38)),(100,(1<<34)|(3<<35)|(3<<38)|19)])
                        # First held interval resets queues, no events. Word
                        # increment is exact modulo 2^32; independently tick tail.
                        s=(17*99_999_900)&0xffffffff;ev=[]
                        for j in range(100):
                            s=tick(s,(1<<34)|(3<<35)|(3<<38)|19,bool(i))
                            if s>>pb&1:ev.append((99_999_900+j,sum(((s>>k)&1)<<k0 for k0,k in enumerate(pos))))
                        buf=EventBuffer(128);v=p.execute_into(0,long,buf,'resident')
                        self.assertEqual((v.final_state,buf.events()),(s,tuple(ev)))
                        lib,ctx,blob=p._engines['resident'];data=bytearray(p._plan_bytes);off=24+32*data[11]
                        other=(C.c_uint64*((lib.glyph_resident_context_size()+7)//8))()
                        for index,bit in ((off+4,1),(off+8,5)):
                            bad=bytearray(data);bad[index]=bit
                            self.assertEqual(lib.glyph_resident_init(other,C.create_string_buffer(bytes(bad)),len(bad)),1)
                    out=d/f'out-{i}-{pb}';args=[str(f),'--function','step','--pulse',pulse,'--output',str(out)]
                    for field in fields:args+=['--project-field',field]
                    self.assertEqual(main(args),0);self.assertEqual(main(args+['--verify']),0)
                    self.assertEqual(json.loads((out/'certificate.json').read_text())['format'],'glyph.resident-variable-mixed-trace.v1')
