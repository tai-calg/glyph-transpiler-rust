import base64,ctypes as C,struct,unittest
from glyph.verified_trace_session import EventBuffer,Event
class PackedEvents(unittest.TestCase):
    def test_portable_and_no_padding(self):
        for n in (0,1,2,63,1025):
            b=EventBuffer(n+1)
            C.memset(b._data,0xa7,C.sizeof(b._data))
            expected=[]
            for i in range(n):
                t=(i*209323)%2**32;s=(i*1192342347687+11)%(2**64)
                b._data[i].tick=t;b._data[i].state=s;expected.append((t,s))
            with self.assertRaises(ValueError):b.packed_events()
            b._written=n;data=b.packed_events()
            self.assertEqual(len(data),12*n)
            self.assertEqual(data,b''.join(struct.pack('<IQ',*z) for z in expected))
            self.assertEqual(list(struct.iter_unpack('<IQ',data)),expected)

    def test_manifest_format_and_full_event_values(self):
        from pathlib import Path
        from glyph.verified_trace_session import Runtime,Program
        from glyph.verified_trace_session_cli import run_manifest
        src=Path(__file__).resolve().parents[1]/'examples/verified_wide_variable_pulse32.glyph'
        with Runtime() as r,Program(r,src,'step','pulse',['word.p0.q0']) as p:
            m=dict(cases=[dict(mode='runs',state=17,event_capacity=5000,values=[[100_000_000,(1<<34)|3]])])
            a=run_manifest(p,m,src.parent,False)['cases'][0]
            b=run_manifest(p,m,src.parent,False,'packed-base64')['cases'][0]
            decoded=tuple(struct.iter_unpack('<IQ',base64.b64decode(b['events_base64'],validate=True)))
            self.assertEqual((b['final_state'],b['written'],decoded),(a['final_state'],a['written'],a['events']))
            self.assertEqual(b['event_encoding'],'little-endian-u32-u64-v1')
