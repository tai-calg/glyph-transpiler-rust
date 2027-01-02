"""Dense repeated and irregular short spans: exact compressed observations."""
import copy,random,shutil,tempfile,unittest
from pathlib import Path
from glyph.verified_multi_plan_cli import compile_plan
from glyph.verified_multi_resident import MultiResidentSession,build
from glyph.verified_multi_native import MultiNativeSession
from test_verified_multi_control import source,specs

@unittest.skipUnless(shutil.which('g++'),'g++ required')
class ShortBlockTests(unittest.TestCase):
    def test_repeated_short_spans_and_unresolved_witnesses(self):
        rng=random.Random(173)
        with tempfile.TemporaryDirectory() as d:
            lib=build(Path(d)/'runtime.so')
            for n in (3,7,63):
                raw=source(n);sp=specs(n)
                if n==7:
                    raw=raw.replace('data:Data)','data:Data,replica:Data)').replace('x.ext.mix)))','x.ext.mix)),data_step(s.replica,Drive(s.b.gate,s.a.gate,x.control.reset,x.ext.mix)))')
                    sp['replica']=copy.deepcopy(sp['data'])
                if n==3:raw=raw.replace('x.ext.inject,x.ext.mix','x.ext.inject|s.b.gate,x.ext.mix!=x.control.reset')
                l,_,_=compile_plan(raw,'step',sp)
                def inp(j):return dict(control=dict(reset=j%17==0,hold=j%7==0),ext=dict(inject=bool(j&1),mix=bool(j&2)))
                rows=[]
                for k,period in enumerate((3,10,64,None)):
                    st={'a':{'phase':rng.choice(('Even','Odd')),'gate':bool(rng.getrandbits(1))},'b':{'phase':rng.choice(('First','Second','Third')),'gate':bool(rng.getrandbits(1))},'data':{f'a{j}':bool(rng.getrandbits(1)) for j in range(n)}}
                    if n==7:st['replica']={f'a{j}':bool(rng.getrandbits(1)) for j in range(n)}
                    ev=[];tick=0
                    for j in range(3500):
                        ev.append(dict(tick=tick,set=inp(j if j%7 else max(0,j-1))))
                        tick+=period if period else rng.randrange(1,72)
                    rows.append(dict(name=str(k),initial_state=st,initial_input=inp(0),ticks=tick,events=ev,assertions={key:[] for key in sp}))
                fast=MultiResidentSession(l.plan,lib);slow=MultiResidentSession(l.plan,lib,jump=False)
                a,_=fast.run_scenarios(rows);b,_=slow.run_scenarios(rows)
                self.assertEqual(a,b)
                with MultiNativeSession(l.plan) as oracle:c,_=oracle.run_scenarios(rows)
                self.assertEqual(a,c)
                self.assertEqual(fast.last_stats['logical_ticks'],sum(r['ticks'] for r in rows))
                self.assertGreater(fast.last_stats['skipped_ticks'],0)
            # Freeze parity with permanently held controller; unresolved
            # witnesses must not be manufactured by the short block cache.
            raw=source(7);sp=specs(7);l,_,_=compile_plan(raw,'step',sp)
            st={'a':{'phase':'Even','gate':False},'b':{'phase':'First','gate':False},'data':{f'a{j}':False for j in range(7)}}
            u=dict(control=dict(reset=False,hold=True),ext=dict(inject=False,mix=False))
            sc=dict(name='unresolved',initial_state=st,initial_input=u,ticks=11000,events=[dict(tick=j*10,set={**u,'ext':dict(inject=bool(j&1),mix=False)}) for j in range(1100)],assertions={key:[] for key in sp})
            fast=MultiResidentSession(l.plan,lib);slow=MultiResidentSession(l.plan,lib,jump=False)
            self.assertEqual(fast.run_scenarios([sc]),slow.run_scenarios([sc]))
            self.assertEqual(fast.last_stats['skipped_ticks'],0)
