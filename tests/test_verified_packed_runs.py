import base64,struct,unittest,zlib
from pathlib import Path
from glyph.verified_trace_session import Batch
from glyph.verified_trace_session_cli import parse_case
class PackedRuns(unittest.TestCase):
    def test_exact_native_bytes_and_limits(self):
        for bits in (8,16,32,64):
            for runs in ([],[(1,1)],[(17,(1<<bits)-1),(1000,0)],[(100_000_000,0)]):
                data=b''.join(struct.pack('<IQ',*x) for x in runs)
                expected=Batch.runs(bits,runs);actual=Batch.packed_runs(bits,data)
                self.assertEqual((actual.mode,actual.bits,actual.n,actual.ticks,actual.data),(expected.mode,expected.bits,expected.n,expected.ticks,expected.data))
                for mode,payload in [('packed-runs-base64',data),('packed-runs-zlib-base64',zlib.compress(data))]:
                    _,b,_=parse_case(dict(mode=mode,state=0,event_capacity=0,data=base64.b64encode(payload).decode()),bits,Path('.'))
                    self.assertEqual(b,expected)
        for bad in (b'\x01',struct.pack('<IQ',0,0),struct.pack('<IQ',100_000_001,0),struct.pack('<IQ',1,256)):
            with self.assertRaises(ValueError):Batch.packed_runs(8,bad)
        for bad in (b'abc',zlib.compress(b'')+b'junk',zlib.compress(b'123')[:-1]):
            with self.assertRaises(ValueError):parse_case(dict(mode='packed-runs-zlib-base64',state=0,event_capacity=0,data=base64.b64encode(bad).decode()),8,Path('.'))
