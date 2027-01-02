import itertools,random,tempfile,unittest,json
from pathlib import Path
from glyph.verified_resident_symbolic import Algebra,affine,cube,neg
from glyph.verified_resident_trace_cli import main
from glyph.verified_region import Unsupported

def truth(a,z):
    if a.kind=='affine':return bool(((a.mask&z).bit_count()&1)^a.value)
    return ((z&a.mask)==a.value)^a.inv
class SymbolicProof(unittest.TestCase):
    def test_algebra_exact_or_explicitly_unsupported(self):
        rng=random.Random(9701);values=[affine(),affine(0,1)]
        for j in range(8):values+=[affine(1<<j),affine(1<<j,1)]
        for j in range(30):
            m=rng.randrange(256);values.extend((affine(m,rng.randrange(2)),cube(m,rng.randrange(256)&m,bool(j&1))))
        a=Algebra();count=0
        for x,y in itertools.product(values,values):
            for fn,op in ((a.xor,lambda x,y:x^y),(a.mul,lambda x,y:x and y),(a.either,lambda x,y:x or y)):
                try:r=fn(x,y)
                except Unsupported:continue
                count+=1
                for z in range(256):self.assertEqual(truth(r,z),op(truth(x,z),truth(y,z)))
        self.assertGreater(count,1000)
    def test_symbolic_and_bdd_bytes_agree_and_source_bound(self):
        root=Path(__file__).resolve().parents[1]/'examples'
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            for name in ('verified_gated_crc32_byte.glyph','verified_gated_lfsr32.glyph'):
                s=d/name;s.write_bytes((root/name).read_bytes());a=[str(s),'--function','step','--pulse','p','--project-field','b0'];sym=d/f'{name}.sym';bdd=d/f'{name}.bdd'
                self.assertEqual(main(a+['--output',str(sym)]),0);self.assertEqual(main(a+['--bdd-source','--output',str(bdd)]),0);self.assertEqual((sym/'plan.bin').read_bytes(),(bdd/'plan.bin').read_bytes())
                self.assertEqual(main(a+['--output',str(sym),'--verify']),0);self.assertEqual(main(a+['--output',str(bdd),'--verify']),0)
                cert=json.loads((sym/'certificate.json').read_text());self.assertEqual(cert['format'],'glyph.resident-symbolic-affine-trace.v2')
                self.assertEqual(main(a+['--output',str(sym),'--verify','--bdd-source']),2)
                s.write_text(s.read_text()+'\n');self.assertEqual(main(a+['--output',str(sym),'--verify']),2)

    def test_dual_root_check_preparation_and_strict_rebuild(self):
        from glyph.assembly_frontend import parse_compilation_model
        from glyph.verified_resident_symbolic import prepare,cross_check_roots
        root=Path(__file__).resolve().parents[1]/'examples';src=root/'verified_gated_crc32_byte.glyph'
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);a=[str(src),'--function','step','--pulse','p','--project-field','b0'];plain=d/'plain';dual=d/'dual'
            self.assertEqual(main(a+['--output',str(plain)]),0);self.assertEqual(main(a+['--output',str(dual),'--cross-check']),0)
            self.assertEqual((plain/'plan.bin').read_bytes(),(dual/'plan.bin').read_bytes());c=json.loads((dual/'certificate.json').read_text());self.assertIs(c['source_certificate']['cross_checked_at_prepare'],True)
            self.assertEqual(main(a+['--output',str(dual),'--verify']),0);self.assertEqual(main(a+['--output',str(dual),'--verify','--full-bdd-rebuild']),0)
            raw=src.read_bytes();m=parse_compilation_model(raw.decode(),str(src));_,_,sc,_=prepare(m,'step','p',['b0'],raw)
            self.assertTrue(cross_check_roots(m,'step',sc));sc['output_forms'][0]['mask']^=1
            with self.assertRaises(ValueError):cross_check_roots(m,'step',sc)
            bad=root/'verified_debounce_queue_composite.glyph';self.assertEqual(main([str(bad),'--function','step','--pulse','deb.pulse','--project-field','deb.stable','--cross-check','--output',str(d/'bad')]),2)
