import ctypes as C,json,random,tempfile,unittest
from pathlib import Path
from glyph.verified_bit_trace_composed_cli import main
from test_verified_bit_trace_wide import Run,Event
from test_verified_bit_trace_joint_affine import crc,TARGET
class Columns(unittest.TestCase):
    def test_crc_recovers_one_standard_1024_byte_table(self):
        src=Path(__file__).resolve().parents[1]/'examples/verified_gated_crc32_byte.glyph'
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);out=d/'out';a=[str(src),'--function','step','--pulse','p','--project-field','b0','--direct-stream','--output',str(out)]
            self.assertEqual(main(a),0);self.assertEqual(main(a+['--verify']),0)
            c=json.loads((out/'certificate.json').read_text());p=c['plan'];t=p['step_lowering']['column_table_lowering'];self.assertEqual(t['mode'],'factored-dense-columns-v1');self.assertEqual(t['table_bytes'],1024);self.assertEqual(len(t['chunks']),1)
            chunk=t['chunks'][0];self.assertEqual(chunk['entries'],256);self.assertEqual(chunk['entry_bits'],32)
            self.assertEqual([x['source_variables'] for x in chunk['columns']],[[j,33+j] for j in range(8)])
            self.assertEqual([x['output_mask'] for x in chunk['columns']],[crc(0,1<<j) for j in range(8)]);self.assertEqual(t['sparse_state_groups'],[dict(shift=-8,mask=0xffffff00)])
            lib=C.CDLL(str(out/'trace.so'));r=lib.glyph_wide_trace_runs;s=lib.glyph_wide_trace_samples
            tail=[C.c_size_t,C.POINTER(Event),C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
            r.argtypes=[C.c_uint64,C.POINTER(Run)]+tail;s.argtypes=[C.c_uint64,C.POINTER(C.c_uint16)]+tail
            f=C.c_uint64();w=C.c_size_t();buf=(Event*1000)();rng=random.Random(8701)
            for i in range(256):
                init=(TARGET if i%7==0 else rng.getrandbits(32))|(rng.randrange(2)<<32);xs=[256|i]+[rng.getrandbits(9) for _ in range(i%37)];q=init&0xffffffff;flag=init>>32;ev=[]
                for j,u in enumerate(xs):flag=int(bool(u&256 and q==TARGET));q=crc(q,u&255);ev.extend([(j,q|(1<<32))] if flag else [])
                rr=(Run*len(xs))(*(Run(1,u) for u in xs));raw=(C.c_uint16*len(xs))(*xs)
                for fn,z in ((r,rr),(s,raw)):
                    self.assertEqual(fn(init,z,len(z),buf,len(buf),C.byref(f),C.byref(w)),0);self.assertEqual((f.value,[(v.tick,v.state) for v in buf[:w.value]]),(q|(flag<<32),ev))
            chunk['columns'][0]['source_variables'][1]^=1;(out/'certificate.json').write_text(json.dumps(c));self.assertEqual(main(a+['--verify']),2)
