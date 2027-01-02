import ctypes as C,random,struct,tempfile,unittest,base64,zlib
from dataclasses import replace
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,TraceCapacityError
from glyph.verified_trace_session_cli import parse_case
ROOT=Path(__file__).resolve().parents[1]/'examples'
class PackedWire(unittest.TestCase):
    def test_all_resident_kinds_and_exact_horizon(self):
        rng=random.Random(131)
        with Runtime() as rt:
            for name,pulse,fields,magic in [
                ('verified_debounce_queue_composite.glyph','deb.pulse',['deb.stable'],b'GLYRES01'),
                ('verified_mixed_crc_timer_debounce.glyph','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable'],b'GLYRES04'),
                ('verified_wide_variable_pulse32.glyph','pulse',['word.p0.q0'],b'GLYMOD01'),
                ('verified_gated_crc32_byte.glyph','p',['b0'],b'GLYRAF01'),
            ]:
                with Program(rt,ROOT/name,'step',pulse,fields,'resident') as p:
                    self.assertEqual(p._plan_bytes[:8],magic)
                    state=rng.getrandbits(p.state_bits)
                    for n in (0,1,77):
                        rows=[(rng.randrange(1,70),rng.getrandbits(p.input_bits)) for _ in range(n)]
                        raw=b''.join(struct.pack('<IQ',*r) for r in rows)
                        native=Batch.runs(p.sample_bits,rows)
                        wire=Batch.packed_wire_runs(p.sample_bits,raw)
                        self.assertIs(wire.data,raw)
                        self.assertEqual(wire.ticks,native.ticks)
                        buf=EventBuffer(native.ticks+1)
                        a=p.execute_into(state,native,buf);gold=(a.final_state,buf.events())
                        b=p.execute_into(state,wire,buf);self.assertEqual((b.final_state,buf.events()),gold)
                        for mode,payload in [('packed-runs-base64',raw),('packed-runs-zlib-base64',zlib.compress(raw))]:
                            _,w,_=parse_case(dict(mode=mode,state=state,event_capacity=0,data=base64.b64encode(payload).decode()),p.sample_bits,Path('.'),direct_wire=True)
                            self.assertEqual(w,wire)
                        # Incorrect actual length metadata, even if forged via
                        # dataclass construction, cannot publish a result.
                        with self.assertRaises(ValueError):p.execute_into(state,replace(wire,ticks=wire.ticks+1),buf)
                        with self.assertRaises(ValueError):buf.events()
                        if n:
                            with self.assertRaises(ValueError):p.execute_into(state,replace(wire,ticks=wire.ticks-1),buf)
                            with self.assertRaises(ValueError):buf.packed_events()
                    # Direct public native entry rejects incomplete bytes
                    # and leaves caller-visible final/written unchanged.
                    lib,ctx,_=p._engines['resident'];fn=lib.glyph_resident_packed_runs
                    fn.argtypes=[C.c_void_p,C.c_uint64,C.c_void_p,C.c_size_t,C.c_uint32,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)];fn.restype=C.c_int
                    f=C.c_uint64(123);w=C.c_size_t(123)
                    self.assertEqual(fn(ctx,state,C.c_char_p(b'x'),1,1,None,0,C.byref(f),C.byref(w)),1)
                    self.assertEqual((f.value,w.value),(123,123))
    def test_compiled_fallback_uses_validated_native_conversion(self):
        with Runtime() as rt,Program(rt,ROOT/'verified_debounce_queue_composite.glyph','step','deb.pulse',['deb.stable'],'dual') as p:
            rows=[(10,0),(17,1),(50,3),(11,2)]
            raw=b''.join(struct.pack('<IQ',*r) for r in rows)
            wire=Batch.packed_wire_runs(p.sample_bits,raw);native=Batch.runs(p.sample_bits,rows);buf=EventBuffer(100)
            expected=p.execute_into(0,native,buf,'resident').final_state,buf.events()
            self.assertEqual((p.execute_into(0,wire,buf,'compiled').final_state,buf.events()),expected)
            with self.assertRaises(ValueError):p.execute_into(0,replace(wire,ticks=wire.ticks+1),buf,'compiled')
            with self.assertRaises(ValueError):buf.events()
