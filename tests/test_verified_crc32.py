import json,random,unittest,zlib
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.verified_affine import prepare_affine,observe_affine
ROOT=Path(__file__).resolve().parents[1]
class CrcTests(unittest.TestCase):
    def test_real_standard_payloads_and_run_length(self):
        source=(ROOT/'examples/verified_crc32.glyph').read_text()
        config=json.loads((ROOT/'examples/verified_crc32_scenarios.json').read_text())
        p=prepare_affine(CompilationPipeline().compile_text(source).model,'step',config['queries'])
        rng=random.Random(561)
        for payload in [b'123456789',b'',bytes([0])*64,bytes([255])*64]+[rng.randbytes(rng.randrange(1,64)) for _ in range(20)]:
            bits=[bool(v>>j&1) for v in payload for j in range(8)]
            iv={'bit':bits[0] if bits else False};events=[(t,{'bit':b}) for t,b in enumerate(bits) if t and b!=bits[t-1]]
            r=observe_affine(p,{f'b{i}':True for i in range(32)},iv,len(bits),events)
            final=(~sum(1<<i for i in range(32) if r['last_state'][f'b{i}']))&0xffffffff
            self.assertEqual(final,zlib.crc32(payload))
