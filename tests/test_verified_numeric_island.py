import json,random,unittest,tempfile,sys,subprocess,copy
from pathlib import Path
from glyph.verified_pure_island import prepare_region_island,verify_region_island,extract
from glyph.verified_region import observe,Unsupported
from glyph.pure_runtime import PureGlyphProgram,VariantValue
def whole():
    root=Path(__file__).resolve().parents[1]
    return 'system CounterService\n  entry cycle\n  sink actuate\n\n'+(root/'examples/verified_drift_work_pause.glyph').read_text()+'''
*Receipt(state:State)
!actuate(s:State):Receipt
>cycle(s:State,x:Input):Receipt=actuate(step(s,x))
*Monitor(ready:B)
?ready(*Monitor)=@A ready
'''
class NumericIslandTests(unittest.TestCase):
    def test_original_step_semantics_and_region_observations(self):
        src=whole();queries=[{'name':'seen','mode':'Work','terms':[{'field':'total','op':'>=','value':100}]}]
        i,p,cert=prepare_region_island(src,'step',queries)
        self.assertEqual(verify_region_island(src,'step',queries,cert)[1].certificate(),p.certificate())
        original=PureGlyphProgram(i.original_model);standalone=PureGlyphProgram(i.model);rng=random.Random(147)
        for j in range(1000):
            s={'mode':VariantValue('Mode',rng.choice(p.modes)),'total':rng.choice([0,99,100,49999999,50000000,2**32-1]),'phase':rng.choice([0,2,3,4,5,2**32-1])}
            u={k:bool(rng.getrandbits(1)) for k in ('reset','start','enable')}
            self.assertEqual(original.invoke('step',{'s':s,'x':u}),standalone.invoke('step',{'s':s,'x':u}))
        for tick in (0,1,101,1000,100000000):
            u={'reset':False,'start':True,'enable':True};st={'total':0,'phase':0}
            a=observe(p,'Idle',st,u,tick,[],engine='drift',diagnostic=True)
            if tick<=1000:
                b=observe(p,'Idle',st,u,tick,[],engine='tick');self.assertEqual({k:v for k,v in a.items() if k!='diagnostic'},b)
            else:
                self.assertEqual(sum(a['counts'].values()),tick+1);self.assertEqual(a['last_state']['total'],50000000);self.assertGreater(a['diagnostic']['drift_skipped_ticks'],1000000)
        with self.assertRaises(Unsupported):extract(src,'cycle',numeric=True)
        bad=copy.deepcopy(cert);bad['region']['maxima']=[1,1]
        with self.assertRaises(Unsupported):verify_region_island(src,'step',queries,bad)
    def test_region_cli(self):
        with tempfile.TemporaryDirectory() as d:
            q=Path(d);src=q/'whole.glyph';src.write_text(whole());cert=q/'proof.json';island=q/'island.glyph'
            cmd=[sys.executable,'-m','glyph.verified_pure_island',str(src),'--function','step','--backend','region']
            subprocess.run(cmd+['--certificate',str(cert),'--island-source',str(island)],check=True,capture_output=True)
            subprocess.run(cmd+['--verify',str(cert)],check=True,capture_output=True)
