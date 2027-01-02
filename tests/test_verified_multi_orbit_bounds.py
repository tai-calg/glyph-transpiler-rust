"""Bounded orbit stack storage: exact 2..256-state cycles and transients."""
import json,random,shutil,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_multi_control import prepare_multi,run_multi
from glyph.verified_multi_resident import MultiResidentSession,build
from glyph.verified_multi_native import MultiNativeSession
def make(w,sat):
 rng=random.Random(217+w+sat)
 fields=','.join(f'x{i}:B' for i in range(w));inc=','.join(['!s.x0']+[f'(s.x{i}!=('+ '&'.join(f's.x{k}' for k in range(i))+'))' for i in range(1,w)])
 guard='  '+'&'.join(f's.x{i}' for i in range(w))+' >> s\n' if sat else ''
 raw=f'''*Root({fields})
*RI(hold:B,reset:B)
>fr(s:Root,x:RI):Root
  x.reset >> Root({','.join(['false']*w)})
  x.hold >> s
{guard}  _ >> Root({inc})
*D(x0:B,x1:B,x2:B)
*DI(go:B)
>fd(s:D,x:DI):D
  x.go >> D(s.x1,s.x2,s.x0!=s.x1)
  _ >> s
*Top(r:Root,d:D)
*In(c:RI)
>step(s:Top,x:In):Top=Top(fr(s.r,x.c),fd(s.d,DI(s.r.x0)))
'''
 components={'r':{'backend':'finite','queries':[]},'d':{'backend':'affine','queries':[{'name':'head','fields':['x0'],'value':True}]}}
 rows=[]
 for i,t in enumerate((0,1,1023,1024,10000,100000,100000000)):
  base={'hold':False,'reset':False};ev=[]
  if i in (4,5,6):ev=[{'tick':t//4,'set':{'c':{'hold':True}}},{'tick':t//2,'set':{'c':{'hold':False}}},{'tick':t-1,'set':{'c':{'reset':True}}}]
  rows.append({'name':str(i),'ticks':t,'initial_state':{'r':{f'x{k}':bool(rng.randrange(2)) for k in range(w)},'d':{f'x{k}':bool(rng.randrange(2)) for k in range(3)}},'initial_input':{'c':base},'events':ev,'assertions':{'r':[],'d':[]}})
 cfg={'format':'glyph.verified-multi-control.scenarios.v1','components':components,'scenarios':rows}
 auto={'format':'glyph.verified-auto.scenarios.v1','observations':{'components':{k:{'queries':v['queries']} for k,v in components.items()}},'scenarios':rows}
 return raw,cfg

@unittest.skipUnless(shutil.which('g++'),'g++ required')
class OrbitBoundsTests(unittest.TestCase):
    def test_all_finite_domains_and_saturating_transient(self):
        with tempfile.TemporaryDirectory() as d:
            lib=build(Path(d)/'runtime.so')
            for w in (1,2,4,8):
                for sat in (False,True):
                    with self.subTest(w=w,saturating=sat):
                        raw,cfg=make(w,sat);p=prepare_multi(parse_compilation_model(raw,'<orbit bounds>'),'step',cfg['components'])
                        want=run_multi(p,cfg)
                        got,_=MultiResidentSession(p,lib).run_scenarios(cfg['scenarios'])
                        for a,b in zip(want['scenarios'],got):
                            self.assertEqual(a['last_state'],b['last_state'])
                            self.assertEqual(a['observations'],b['observations'])
                        short=cfg['scenarios'][:-1]
                        with MultiNativeSession(p) as slow:
                            tick,_=slow.run_scenarios(short)
                        self.assertEqual([(r['last_state'],r['observations']) for r in tick],[(r['last_state'],r['observations']) for r in got[:-1]])
