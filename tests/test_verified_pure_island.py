import copy,random,tempfile,unittest,shutil
from pathlib import Path
from glyph.verified_pure_island import extract,prepare_multi_island,verify_multi_island
from glyph.verified_region import Unsupported
from glyph.verified_multi_control import observe_multi
from glyph.verified_multi_resident import MultiResidentSession,build
from test_verified_multi_control import source,specs,reference
def full(n):
    return "system ControllerService\n  entry cycle\n  sink actuate\n\n"+source(n)+'''
*Receipt(state:Top)
!actuate(s:Top):Receipt
>cycle(s:Top,x:Input):Receipt=actuate(step(s,x))
*Monitor(ready:B)
?ready(*Monitor)=@A ready
'''
class PureIslandTests(unittest.TestCase):
    def test_closed_ast_and_original_runtime_equivalence(self):
        src=full(7);i,p,cert=prepare_multi_island(src,'step',specs(7))
        self.assertIn('actuate',src);self.assertNotIn('actuate',i.source)
        self.assertTrue(i.original_model.specs);self.assertTrue(i.original_model.systems);self.assertFalse(i.model.specs);self.assertFalse(i.model.systems)
        self.assertEqual(verify_multi_island(src,'step',specs(7),cert)[1].certificate(),p.certificate())
        bad=copy.deepcopy(cert);bad['island']['selected_declarations'].append('cycle')
        with self.assertRaises(Unsupported):verify_multi_island(src,'step',specs(7),bad)
        with self.assertRaises(Unsupported):verify_multi_island(src+'# source changed\n','step',specs(7),cert)
        rng=random.Random(146)
        with tempfile.TemporaryDirectory() as d:
            native=build(Path(d)/'r.so') if shutil.which('g++') else None
            items=[]
            for k in range(30):
                s={'a':{'phase':rng.choice(('Even','Odd')),'gate':bool(rng.getrandbits(1))},'b':{'phase':rng.choice(('First','Second','Third')),'gate':bool(rng.getrandbits(1))},'data':{f'a{i}':bool(rng.getrandbits(1)) for i in range(7)}}
                def u():return {'control':{'reset':bool(rng.getrandbits(1)),'hold':bool(rng.getrandbits(1))},'ext':{'inject':bool(rng.getrandbits(1)),'mix':bool(rng.getrandbits(1))}}
                item=(s,u(),100,[(j,u()) for j in range(1,100,17)]);items.append(item)
                got=observe_multi(p,*item);self.assertEqual((got['last_state'],got['observations']),reference(i.original_model,*item))
            if native:
                rows,_=MultiResidentSession(p,native).run_items(items)
                self.assertEqual([(r['last_state'],r['observations']) for r in rows],[reference(i.original_model,*x) for x in items])
    def test_effect_reachable_and_non_boolean_original_rejected(self):
        src=full(7)
        with self.assertRaises(Unsupported):extract(src,'cycle')
        bad=src.replace('>cycle(s:Top,x:Input):Receipt=actuate(step(s,x))','>cycle(s:Top,x:Input):Top=actuate(step(s,x)).state')
        with self.assertRaises(Unsupported):extract(bad,'cycle')
        root=Path(__file__).resolve().parents[1]
        for filename,entry in [('controller.glyph','run'),('system_controller.glyph','cycle'),('system_controller.glyph','decide')]:
            with self.assertRaises(Unsupported):extract((root/'examples'/filename).read_text(),entry)
    def test_certificate_cli_whole_system_source(self):
        import json,sys,subprocess
        with tempfile.TemporaryDirectory() as d:
            q=Path(d);raw=q/'system.glyph';raw.write_text(full(7));sp=q/'components.json';sp.write_text(json.dumps({'components':specs(7)}));cert=q/'proof.json';island=q/'island.glyph'
            cmd=[sys.executable,'-m','glyph.verified_pure_island',str(raw),'--function','step','--components',str(sp)]
            subprocess.run(cmd+['--certificate',str(cert),'--island-source',str(island)],check=True,capture_output=True)
            subprocess.run(cmd+['--verify',str(cert)],check=True,capture_output=True)
            self.assertNotIn('actuate',island.read_text())
            raw.write_text(raw.read_text()+'# changed\n')
            self.assertNotEqual(subprocess.run(cmd+['--verify',str(cert)],capture_output=True).returncode,0)
    def test_exhaustive_small_original_and_island_and_inactive_effect(self):
        from glyph.pure_runtime import PureGlyphProgram,VariantValue
        from itertools import product
        n=3;src=full(n);i,p,_=prepare_multi_island(src,'step',specs(n))
        a=PureGlyphProgram(i.original_model);b=PureGlyphProgram(i.model)
        count=0
        for ap,ag,bp,bg,bits in product(('Even','Odd'),(False,True),('First','Second','Third'),(False,True),range(8)):
            st={'a':{'phase':VariantValue('A',ap),'gate':ag},'b':{'phase':VariantValue('BPhase',bp),'gate':bg},'data':{f'a{j}':bool(bits>>j&1) for j in range(n)}}
            for r,h,x,y in product((False,True),repeat=4):
                u={'control':{'reset':r,'hold':h},'ext':{'inject':x,'mix':y}}
                args={'s':st,'x':u};self.assertEqual(a.invoke('step',args),b.invoke('step',args));count+=1
        self.assertEqual(count,3072)
        # An effectful branch must never be silently discarded just because
        # a guard appears false. No host effect is run by this verifier.
        danger=src.replace('  sink actuate','  sink actuate\n  sink hidden').replace('>step(s:Top,x:Input):Top\n  _ >>','!hidden(s:Top):Top\n>step(s:Top,x:Input):Top\n  false >> hidden(s)\n  _ >>')
        with self.assertRaisesRegex(Unsupported,'effect'):extract(danger,'step')
