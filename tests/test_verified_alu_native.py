import random,shutil,unittest
from glyph.verified_alu_native import NativeStats
from glyph.verified_alu_sim import modular_stats,prepare,run
from glyph.assembly_frontend import parse_compilation_model
from scripts.generate_verified_nested_alu import source
@unittest.skipUnless(shutil.which('cc'),'native compiler required')
class NativeStatsTests(unittest.TestCase):
    def test_exact_native_boundary_and_random(self):
        rng=random.Random(109)
        with NativeStats() as n:
            for _ in range(1000):
                args=(rng.randrange(1,100000001),rng.getrandbits(64),rng.getrandbits(64),rng.randrange(64))
                self.assertEqual(n.stats(*args),modular_stats(*args))
            with self.assertRaises(ValueError):n.stats(100000001,0,1,0)
            p=prepare(parse_compilation_model(source(32)),'step')
            a=run(p,123456789,7,100000000,[(50000000,(1<<32)|19)],(0,7,15,23,31,32))
            b=run(p,123456789,7,100000000,[(50000000,(1<<32)|19)],(0,7,15,23,31,32),stats_engine=n.stats)
            batch=run(p,123456789,7,100000000,[(50000000,(1<<32)|19)],(0,7,15,23,31,32),stats_engine=n.stats,batch_stats_engine=n.batch)
            self.assertEqual(batch,b)
            self.assertEqual(a['last_state_bits'],b['last_state_bits'])
            self.assertEqual(a['observations'],b['observations'])
