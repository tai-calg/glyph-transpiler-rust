import random,tempfile,json,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,run,PACKED_FORMAT,_tree,pack
from glyph.verified_bit_periodic import run_periodic,PACKED_PERIODIC_FORMAT
from glyph.verified_bit_blocks import run_blocks,FORMAT,initial
from glyph.verified_bit_saturating_word import discover,periodic_reference,clamp
from glyph.verified_bit_constant_word import discover as modular_discover

class Saturating(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src=Path(__file__).resolve().parents[1]/'examples/verified_saturating_timer32.glyph'
        cls.p=prepare(parse_compilation_model(cls.src.read_text()),'step')
    def test_proof_and_independent_math(self):
        p=self.p;g=tuple(range(32));d=discover(p);self.assertFalse(modular_discover(p))
        self.assertEqual(d[g][1]['arguments'],(0,1,0,-1,0,0,0,0))
        self.assertEqual(d[g][1]['operations'],('sat','sat','sat','sat','set','set','set','set'))
        # Exhaustively compare many short synthetic clamp compositions against
        # scalar execution, not the same formula or generated C.
        rng=random.Random(6701);g=tuple(range(4));M=15
        for _ in range(1500):
            s=rng.randrange(16);n=rng.randrange(0,123)
            ops=tuple(rng.choice(('set','sat','sat','sat')) for _ in range(4));args=tuple(rng.randrange(16) if op=='set' else rng.randrange(-18,19) for op in ops)
            pat=[rng.randrange(4) for _ in range(rng.randrange(1,8))]
            info=((0,1),{'operations':ops,'arguments':args});stats=initial(s,g)
            z=periodic_reference(g,info,s,n,pat,g,stats);hist=[s]
            for k in range(n):
                u=pat[k%len(pat)];s=args[u] if ops[u]=='set' else max(0,min(M,s+args[u]));hist.append(s)
            self.assertEqual(z,s)
            for j in g:
                v=[s>>j&1 for s in hist]
                self.assertEqual(stats[j],dict(count_true=sum(v),first_true=next((i for i,x in enumerate(v) if x),None),first_false=next((i for i,x in enumerate(v) if not x),None)))
    def test_source_short_native_and_long(self):
        p=self.p;names=['.'.join(x) for x in p.cert['state_leaves']];rng=random.Random(6705);rows=[];wanted=[];M=2**32-1
        for i in range(48):
            s=rng.choice((0,1,M-3,M,M//2));state=s;history=[s];blocks=[]
            for j in range(i%6):
                n=rng.randrange(1,61);u=rng.randrange(8);v=rng.randrange(8)
                if j%2:
                    es=[[1,v]] if n>1 else [];blocks.append(dict(kind='events',ticks=n,initial_input_bits=u,events=es));inputs=[u]+[v]*(n-1)
                else:
                    blocks.append(dict(kind='periodic',ticks=n,period=[dict(ticks=3,input_bits=u),dict(ticks=1,input_bits=v)]));inputs=([u,u,u,v]*((n+3)//4))[:n]
                for x in inputs:
                    state=0 if x&4 else max(0,min(M,state+(-1 if x&2 else 1))) if x&1 else state
                    history.append(state)
            rows.append(dict(name=str(i),initial_state_bits=s,blocks=blocks,assertions=[]));wanted.append((state,history))
        c=dict(format=FORMAT,observe=names,scenarios=rows);a=run_blocks(p,c);b=run_blocks(p,c,executor='compiled');self.assertEqual(a['scenarios'],b['scenarios'])
        for r,(state,hist) in zip(a['scenarios'],wanted):
            self.assertEqual(pack(_tree(p.cert['state_leaves']),r['last_state']),state)
            for j,k in enumerate(names):
                v=[s>>j&1 for s in hist]
                self.assertEqual(r['observations'][k],dict(count_true=sum(v),first_true=next((i for i,x in enumerate(v) if x),None),first_false=next((i for i,x in enumerate(v) if not x),None)))
        for init_state,u,end in ((M-123,1,M),(31,3,0),(123,4,0)):
            c=dict(format=PACKED_FORMAT,observe=names,scenarios=[dict(name='x',ticks=100000000,initial_state_bits=init_state,initial_input_bits=u,events=[],assertions=[])])
            a=run(p,c);b=run(p,c,executor='compiled')
            self.assertEqual(a['scenarios'],b['scenarios']);self.assertEqual(a['orbit_steps'],0)
            self.assertEqual(pack(_tree(p.cert['state_leaves']),b['scenarios'][0]['last_state']),end)
        c=dict(format=PACKED_PERIODIC_FORMAT,observe=names,scenarios=[dict(name=str(i),ticks=100000000-i,initial_state_bits=state,period=[dict(ticks=2,input_bits=1),dict(ticks=3,input_bits=i)],assertions=[]) for i in range(8) for state in (M-5,17)])
        # Make names unique for two initial states
        for i,r in enumerate(c['scenarios']):r['name']=str(i)
        a=run_periodic(p,c);b=run_periodic(p,c,executor='compiled')
        self.assertEqual([{k:v for k,v in r.items() if k!='selected_engines'} for r in a['scenarios']],[{k:v for k,v in r.items() if k!='selected_engines'} for r in b['scenarios']])
    def test_artifact_independent_rebuild_and_tamper(self):
        from glyph.verified_bit_compile_cli import main
        with tempfile.TemporaryDirectory() as d:
            for periodic in (False,True):
                out=Path(d)/str(periodic);args=[str(self.src),'--function','step','--output',str(out),'--optimization','size']+(['--periodic'] if periodic else [])
                self.assertEqual(main(args),0);self.assertEqual(main(args+['--verify']),0)
                cp=out/'certificate.json';c=json.loads(cp.read_text())
                self.assertEqual(c['format'],'glyph.compiled-bit-periodic.v6' if periodic else 'glyph.compiled-bit.v7')
                c['native_plan']['shards'][0]['arguments'][3]=-2;cp.write_text(json.dumps(c));self.assertEqual(main(args+['--verify']),2)
    def test_signed_nonunit_and_wide_unsigned_boundaries(self):
        # Construct a natural exact saturating constant circuit from Boolean
        # ripple addition and final overflow bits. Width64 validates bit63.
        for w,d,minus in ((24,37,19),(64,1,1)):
            fields=','.join(f'b{i}:B' for i in range(w));terms=[]
            def signed_term(delta):
                mod=delta&((1<<w)-1);carry=None;ys=[]
                for i in range(w):
                    x=f's.b{i}';a=mod>>i&1
                    if carry is None:
                        y=f'(!{x})' if a else x;carry=x if a else None
                    else:
                        y=f'({x}!=({carry}))';y=f'(!({y}))' if a else y
                        carry=f'({x}{"|" if a else "&"}({carry}))'
                    ys.append(y)
                return [f'({y}|({carry}))' if delta>0 else f'({y}&({carry}))' for y in ys]
            inc,dec=signed_term(d),signed_term(-minus)
            for i in range(w):
                expr=f'((!x.reset)&((x.enable&((x.down&{dec[i]})|((!x.down)&{inc[i]})))|((!x.enable)&s.b{i})))'
                if (45>>i)&1:expr=f'({expr}|x.reset)'
                terms.append(expr)
            src=f'*Reg({fields})\n*Input(enable:B,down:B,reset:B)\n>step(s:Reg,x:Input):Reg\n  _ >> Reg('+','.join(terms)+')'
            p=prepare(parse_compilation_model(src),'step')
            info=next(iter(discover(p).values()))
            self.assertEqual(info[1]['arguments'],(0,d,0,-minus,45,45,45,45))
            names=['.'.join(x) for x in p.cert['state_leaves']]
            M=(1<<w)-1
            c=dict(format=PACKED_PERIODIC_FORMAT,observe=names,scenarios=[dict(name='up',ticks=100000000,initial_state_bits=M-9,period=[dict(ticks=3,input_bits=1),dict(ticks=1,input_bits=3)],assertions=[]),dict(name='down',ticks=100000000,initial_state_bits=9,period=[dict(ticks=1,input_bits=1),dict(ticks=3,input_bits=3)],assertions=[]),dict(name='reset',ticks=99999999,initial_state_bits=M-2,period=[dict(ticks=1,input_bits=7),dict(ticks=2,input_bits=1)],assertions=[])])
            a=run_periodic(p,c);b=run_periodic(p,c,executor='compiled')
            self.assertEqual([{k:v for k,v in r.items() if k!='selected_engines'} for r in a['scenarios']],[{k:v for k,v in r.items() if k!='selected_engines'} for r in b['scenarios']])
            self.assertEqual(pack(_tree(p.cert['state_leaves']),a['scenarios'][0]['last_state']),M-minus)
            # negative net delta: down with d=37,minus=19 gives 37-57<0.
            self.assertEqual(pack(_tree(p.cert['state_leaves']),a['scenarios'][1]['last_state']),0)
