import copy,random,unittest
from test_verified_bit_hybrid_events import mixed_model,cfg
from glyph.verified_bit_portfolio import prepare,run,PACKED_FORMAT
from glyph.verified_bit_blocks import run_blocks,FORMAT
class Blocks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.p=prepare(mixed_model(),'step')
    def test_expanded_boundaries(self):
        p=self.p;rng=random.Random(612);names=['.'.join(x) for x in p.cert['state_leaves']]
        rows=[];ss=[]
        for i in range(24):
            s=rng.getrandbits(47);blocks=[];timeline=[]
            for j in range(i%7):
                n=rng.randrange(1,35);u=rng.getrandbits(41);v=rng.getrandbits(41)
                if j%2==0:
                    blocks.append({'kind':'periodic','ticks':n,'period':[{'ticks':2,'input_bits':u},{'ticks':1,'input_bits':v}]})
                    timeline.extend(([u,u,v]*((n+2)//3))[:n])
                else:
                    es=[[1,v]] if n>1 else [];blocks.append({'kind':'events','ticks':n,'initial_input_bits':u,'events':es});timeline.extend([u]+[v]*(n-1))
            checks=[{'name':'found','field':names[0],'kind':'eventually','value':True}]
            ss.append(dict(name=str(i),initial_state_bits=s,blocks=blocks,assertions=checks))
            rows.append(dict(name=str(i),ticks=len(timeline),initial_state_bits=s,initial_input_bits=timeline[0] if timeline else 0,events=[[j,v] for j,v in enumerate(timeline) if j and v!=timeline[j-1]],assertions=checks))
        b={'format':FORMAT,'observe':names,'scenarios':ss};a={'format':PACKED_FORMAT,'observe':names,'scenarios':rows}
        ref=run(p,a,executor='reference')['scenarios']
        for mode in ('auto','compiled'):
            z=run_blocks(p,b,executor=mode);self.assertEqual([{k:v for k,v in r.items() if k!='blocks'} for r in z['scenarios']],ref)
    def test_long_and_strict_admission(self):
        p=self.p;names=['.'.join(x) for x in p.cert['state_leaves']]
        b={'format':FORMAT,'observe':names,'scenarios':[{'name':'x','initial_state_bits':0,'blocks':[{'kind':'periodic','ticks':50000001,'period':[{'ticks':1,'input_bits':3},{'ticks':1,'input_bits':2}]},{'kind':'events','ticks':49999999,'initial_input_bits':7,'events':[[2,3]]}],'assertions':[]}]}
        a=run_blocks(p,b);c=run_blocks(p,b,executor='compiled')
        self.assertEqual(a['scenarios'],c['scenarios'])
        self.assertEqual(set(c['execution_plans']),{'events','periodic'})
        for k,v in [('ticks',0),('ticks',True),('ticks',50000002),('period',[{'ticks':1,'input_bits':1<<41}]),('period',[{'ticks':1,'input_bits':False}])]:
            bad=copy.deepcopy(b);bad['scenarios'][0]['blocks'][0][k]=v
            with self.assertRaises(ValueError):run_blocks(p,bad)
        bad=copy.deepcopy(b);bad['scenarios'][0]['blocks'][1]['events']=[[49999999,0]]
        with self.assertRaises(ValueError):run_blocks(p,bad)
    def test_cli_and_budget(self):
        import json,tempfile
        from pathlib import Path
        from unittest.mock import patch
        from glyph.verified_sim_cli import main
        from glyph.verified_region import Unsupported
        src=Path(__file__).resolve().parents[1]/'examples/verified_mixed_alu_queue.glyph'
        b={'format':FORMAT,'observe':['.'.join(self.p.cert['state_leaves'][0])],'scenarios':[{'name':'x','initial_state_bits':0,'blocks':[{'kind':'periodic','ticks':100,'period':[{'ticks':1,'input_bits':7}]},{'kind':'events','ticks':400,'initial_input_bits':1,'events':[]}],'assertions':[]}]}
        with tempfile.TemporaryDirectory() as d:
            inp=Path(d)/'cfg.json';out=Path(d)/'result.json';inp.write_text(json.dumps(b))
            self.assertEqual(main([str(src),str(inp),'--function','step','--output',str(out),'--bit-executor','compiled']),0)
            self.assertEqual(json.loads(out.read_text())['scenarios'],run_blocks(self.p,b)['scenarios'])
        with patch('glyph.verified_bit_blocks.MAX_NATIVE_WORK',5):
            with self.assertRaises(Unsupported):run_blocks(self.p,b,executor='compiled')
        with patch('glyph.verified_bit_blocks.MAX_ORBIT_WORK',1):
            with self.assertRaises(Unsupported):run_blocks(self.p,b,executor='reference')
    def test_native_resident_legacy_and_mixed(self):
        from glyph.verified_bit_block_native import CompiledBlockSession
        from glyph.verified_bit_periodic_compiled import periodic_strategy
        from glyph.verified_bit_hybrid_events import event_strategy
        from glyph.assembly_frontend import parse_compilation_model
        from pathlib import Path
        source=Path(__file__).resolve().parents[1]/'examples/verified_nested_alu32.glyph'
        # Confirm that both legacy engines can be linked, not just the hybrid path.
        for p in (self.p,prepare(parse_compilation_model(source.read_text()),'step')):
            names=['.'.join(x) for x in p.cert['state_leaves']]
            b={'format':FORMAT,'observe':names,'scenarios':[{'name':'x','initial_state_bits':0,'blocks':[{'kind':'periodic','ticks':13333,'period':[{'ticks':1,'input_bits':3},{'ticks':1,'input_bits':2}]},{'kind':'events','ticks':15,'initial_input_bits':7,'events':[[2,3]]}],'assertions':[]},{'name':'empty','initial_state_bits':1,'blocks':[],'assertions':[]}]}
            ref=run_blocks(p,b)
            with CompiledBlockSession(p) as session:
                self.assertEqual(session.run(b)['scenarios'],ref['scenarios'])
                b['scenarios'][0]['initial_state_bits']=5
                self.assertEqual(session.run(b)['scenarios'],run_blocks(p,b)['scenarios'])
                self.assertTrue(session.run(b)['resident_reused'])
            with self.assertRaises(ValueError):session.run(b)
        # Empty batch schedules do not need either engine.
        b={'format':FORMAT,'observe':[],'scenarios':[{'name':'empty','initial_state_bits':1,'blocks':[],'assertions':[]}]}
        self.assertEqual(run_blocks(self.p,b,executor='compiled')['scenarios'],run_blocks(self.p,b)['scenarios'])
    def test_native_raw_invalid_words(self):
        import ctypes
        from glyph.verified_bit_block_native import CompiledBlockSession,U
        with CompiledBlockSession(self.p) as session:
            for words in ([0,1,0,1], [1,3,0,0], [1,2,1,1,0], [0,2,0,1,2,0], [2,1,0,0], [0,0,0,0]):
                data=(U*len(words))(*words);out=(U*(3*session.sw))();final=U()
                self.assertNotEqual(session.fn(0,1,data,len(words),ctypes.byref(final),out),0)
