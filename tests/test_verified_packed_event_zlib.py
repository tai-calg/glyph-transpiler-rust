import base64,json,struct,tempfile,unittest,zlib
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program
from glyph.verified_trace_session_cli import run_manifest
ROOT=Path(__file__).resolve().parents[1]/'examples'
class PackedEventZlib(unittest.TestCase):
    def test_complete_output_equivalence(self):
        src=ROOT/'verified_mixed_crc_timer_debounce.glyph';fields=['crc.b15','control.timer.b31','control.deb.stable']
        raw=b''.join(struct.pack('<IQ',n,u) for n,u in [(100,19),(31,3),(33,19),(1000000,3)])
        cases={'cases':[dict(mode='packed-runs-base64',state=123,event_capacity=10,data=base64.b64encode(raw).decode()),dict(mode='runs',state=123,event_capacity=0,values=[])]}
        with Runtime() as rt,Program(rt,src,'step','control.deb.pulse',fields,'resident') as p:
            a=run_manifest(p,cases,ROOT,False,'json')['cases']
            b=run_manifest(p,cases,ROOT,False,'packed-base64')['cases']
            c=run_manifest(p,cases,ROOT,False,'packed-zlib-base64')['cases']
            for plain,binary,compressed in zip(a,b,c):
                self.assertEqual(plain['final_state'],compressed['final_state'])
                self.assertEqual(compressed['event_encoding'],'little-endian-u32-u64-zlib-v1')
                packed=zlib.decompress(base64.b64decode(compressed['events_base64'],validate=True))
                self.assertEqual(len(packed),compressed['written']*12)
                self.assertEqual(packed,base64.b64decode(binary['events_base64']))
                self.assertEqual(tuple(struct.iter_unpack('<IQ',packed)),plain['events'])
