import random,unittest,struct
from glyph.verified_trace_session import EventBuffer
class EventUnpackFast(unittest.TestCase):
    def test_exact_and_no_stale_data(self):
        r=random.Random(128);b=EventBuffer(5000);rows=[(r.getrandbits(32),r.getrandbits(64)) for _ in range(5000)]
        with self.assertRaises(ValueError):b.events()
        for i,(t,s) in enumerate(rows):b._data[i].tick=t;b._data[i].state=s
        for n in (0,1,31,4999,5000,2):
            b._written=n
            self.assertEqual(b.events(),tuple(rows[:n]))
            self.assertEqual(b.packed_events(),b''.join(struct.pack('<IQ',*v) for v in rows[:n]))
        for count in (-1,5001,True,None):
            b._written=count
            with self.assertRaises(ValueError):b.events()
            with self.assertRaises(ValueError):b.packed_events()
