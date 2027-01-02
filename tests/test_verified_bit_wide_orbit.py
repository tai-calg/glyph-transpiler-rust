import random,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,run,PACKED_FORMAT
from glyph.verified_bit_blocks import FORMAT,run_blocks,parse_blocks
from glyph.verified_bit_block_native import CompiledBlockSession
from glyph.verified_bit_hybrid_compiled import layout,compile_plan
from glyph.verified_region import Unsupported

class WideOrbit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        src=Path(__file__).resolve().parents[1]/'examples/verified_feedback_register24.glyph'
        cls.p=prepare(parse_compilation_model(src.read_text()),'step')
    def test_wide_source_graph(self):
        p=self.p
        self.assertEqual(tuple(map(len,p.orbits)),(24,))
        with self.assertRaises(Unsupported):layout(p)
        for mode in ('events','periodic'):
            groups,_,cert=compile_plan(p,mode=mode,wide_orbits=True)
            self.assertEqual(groups[0].kind,'bdd-orbit');self.assertEqual(len(cert['wide_graphs']),1)
            nodes,roots=cert['wide_graphs']['0'];rng=random.Random(64)
            for _ in range(1000):
                s=rng.getrandbits(24);u=rng.randrange(16);v=s|(u<<24)
                def ev(r):
                    while r>=2:
                        j,l,h=nodes[r-2];r=h if v>>j&1 else l
                    return r
                self.assertEqual(tuple(map(ev,roots)),tuple(p.manager.evaluate(r,v) for r in p.roots))
    def test_short_random_and_long_cycles(self):
        p=self.p;rng=random.Random(6401);names=['.'.join(x) for x in p.cert['state_leaves']];rows=[];expanded=[]
        for i in range(48):
            state=rng.getrandbits(24);blocks=[];timeline=[]
            for j in range(i%5):
                n=rng.randrange(1,84);u=rng.randrange(16);v=rng.randrange(16)
                if j%2==0:
                    blocks.append(dict(kind='periodic',ticks=n,period=[dict(ticks=2,input_bits=u),dict(ticks=1,input_bits=v)]));timeline.extend(([u,u,v]*((n+2)//3))[:n])
                else:
                    es=[[1,v]] if n>1 else [];blocks.append(dict(kind='events',ticks=n,initial_input_bits=u,events=es));timeline.extend([u]+[v]*(n-1))
            rows.append(dict(name=str(i),initial_state_bits=state,blocks=blocks,assertions=[]))
            expanded.append(dict(name=str(i),ticks=len(timeline),initial_state_bits=state,initial_input_bits=timeline[0] if timeline else 0,events=[[j,v] for j,v in enumerate(timeline) if j and v!=timeline[j-1]],assertions=[]))
        b=dict(format=FORMAT,observe=names,scenarios=rows)
        ref=run(p,dict(format=PACKED_FORMAT,observe=names,scenarios=expanded),executor='reference')['scenarios']
        with CompiledBlockSession(p) as native:
            r=native.run(b)
            self.assertEqual([{k:v for k,v in x.items() if k!='blocks'} for x in r['scenarios']],ref)
            self.assertTrue(all(x['mode'].endswith('_wide_v2') for x in r['execution_plans'].values()))
            # Long boundary cycle with preperiod, partial final period, event
            # coalescing and changed held mode. Load guarantees short reachability.
            b['scenarios']=[dict(name='long',initial_state_bits=9473,blocks=[
                dict(kind='periodic',ticks=50000003,period=[dict(ticks=4,input_bits=1),dict(ticks=1,input_bits=14),dict(ticks=7,input_bits=9)]),
                dict(kind='events',ticks=49999997,initial_input_bits=0,events=[[3,2],[100,6],[1000000,4],[49999990,1]])],assertions=[])]
            self.assertEqual(native.run(b)['scenarios'],run_blocks(p,b,executor='reference')['scenarios'])
    def test_budget_exhaustion_is_not_approximation(self):
        # A non-power-of-two counter (skip state all ones) has a >32k orbit
        # and is not a modular translation.
        n=18
        fields=','.join(f'b{i}:B' for i in range(n))
        terms=['(s.b0!=x.en)']+[f'(s.b{i}!=(x.en&'+ '&'.join(f's.b{j}' for j in range(i))+'))' for i in range(1,n)]
        guard='((!s.b0)&'+'&'.join(f's.b{j}' for j in range(1,n))+')'
        terms=[f'({t}&(!{guard}))' for t in terms]
        src=f'*Reg({fields})\n*In(en:B)\n>step(s:Reg,x:In):Reg\n  _ >> Reg('+','.join(terms)+')'
        p=prepare(parse_compilation_model(src),'step')
        self.assertEqual(tuple(map(len,p.orbits)),(18,))
        with CompiledBlockSession(p,('events',)) as native:
            b=dict(format=FORMAT,observe=['b0'],scenarios=[dict(name='x',initial_state_bits=0,blocks=[dict(kind='events',ticks=100000,initial_input_bits=1,events=[])],assertions=[])])
            # Source field names are b0...; if not, adapt exact layout.
            b['observe']=['.'.join(p.cert['state_leaves'][0])]
            with self.assertRaises(Unsupported):native.run(b)
            b['scenarios'][0]['blocks'][0]['ticks']=63
            self.assertEqual(native.run(b)['scenarios'],run_blocks(p,b,executor='reference')['scenarios'])
    def test_direct_compiled_and_standalone_audit(self):
        import json,tempfile,subprocess
        from glyph.verified_bit_compile_cli import main as compile_main
        from glyph.verified_bit_periodic import run_periodic,PACKED_PERIODIC_FORMAT
        p=self.p;src=Path(__file__).resolve().parents[1]/'examples/verified_feedback_register24.glyph'
        names=['.'.join(x) for x in p.cert['state_leaves']]
        c=dict(format=PACKED_FORMAT,observe=names,scenarios=[dict(name='x',ticks=100000000,initial_state_bits=71,initial_input_bits=0,events=[[31,14],[200,1],[230,0]],assertions=[])])
        a=run(p,c,executor='reference');b=run(p,c,executor='compiled');self.assertEqual(a['scenarios'],b['scenarios'])
        self.assertEqual(b['execution_plan']['mode'],'glyph_native_partitioned_events_wide_v2')
        d=dict(format=PACKED_PERIODIC_FORMAT,observe=names,scenarios=[dict(name='x',ticks=100000000,initial_state_bits=71,period=[dict(ticks=3,input_bits=1),dict(ticks=1,input_bits=14),dict(ticks=2,input_bits=9)],assertions=[])])
        a=run_periodic(p,d,executor='reference');b=run_periodic(p,d,executor='compiled');self.assertEqual(a['scenarios'],b['scenarios'])
        self.assertEqual(b['execution_plan']['mode'],'glyph_native_partitioned_periodic_wide_v2')
        with tempfile.TemporaryDirectory() as tmp:
            for periodic in (False,True):
                out=Path(tmp)/('p' if periodic else 'e')
                args=[str(src),'--function','step','--output',str(out),'--optimization','size']+(['--periodic'] if periodic else [])
                self.assertEqual(compile_main(args),0);self.assertEqual(compile_main(args+['--verify']),0)
                cpath=out/'certificate.json';cert=json.loads(cpath.read_text())
                self.assertEqual(cert['format'],'glyph.compiled-bit-periodic.v4' if periodic else 'glyph.compiled-bit.v5')
                graph=cert['native_plan']['wide_graphs']['0'];graph[1][0]^=1;cpath.write_text(json.dumps(cert))
                self.assertEqual(compile_main(args+['--verify']),2)
