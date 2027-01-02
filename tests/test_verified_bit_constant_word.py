import random,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,run,PACKED_FORMAT
from glyph.verified_bit_periodic import run_periodic,PACKED_PERIODIC_FORMAT
from glyph.verified_bit_blocks import FORMAT,run_blocks
from glyph.verified_bit_constant_word import discover
from glyph.verified_bit_hybrid_compiled import compile_plan

def scalar(s,u,w):
    return 0 if u&4 else (s+(-1 if u&2 else 1))&((1<<w)-1) if u&1 else s

class ConstantWord(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        src=Path(__file__).resolve().parents[1]/'examples/verified_constant_timer32.glyph'
        cls.src=src;cls.p=prepare(parse_compilation_model(src.read_text()),'step')
    def test_exact_cofactor(self):
        p=self.p;d=discover(p);self.assertEqual(len(d),1)
        g=tuple(range(32));self.assertEqual(d[g][0],(0,1,2))
        self.assertEqual(d[g][1]['operations'],('add','add','add','add','set','set','set','set'))
        self.assertEqual(d[g][1]['arguments'],(0,1,0,2**32-1,0,0,0,0))
        # Feedback register is not a constant modular word.
        src=self.src.with_name('verified_feedback_register24.glyph');self.assertFalse(discover(prepare(parse_compilation_model(src.read_text()),'step')))
    def test_short_all_controls_reference_native(self):
        p=self.p;names=['.'.join(x) for x in p.cert['state_leaves']];rng=random.Random(6601);rows=[];wanted=[]
        for i in range(64):
            s=rng.getrandbits(32) if i%3 else (2**32-1 if i%2 else 0);state=s
            blocks=[];history=[s]
            for j in range(i%6):
                n=rng.randrange(1,67);u=rng.randrange(8);v=rng.randrange(8)
                if j%2:
                    es=[[1,v]] if n>1 else [];blocks.append(dict(kind='events',ticks=n,initial_input_bits=u,events=es));inputs=[u]+[v]*(n-1)
                else:
                    blocks.append(dict(kind='periodic',ticks=n,period=[dict(ticks=3,input_bits=u),dict(ticks=1,input_bits=v)]));inputs=([u,u,u,v]*((n+3)//4))[:n]
                for val in inputs:state=scalar(state,val,32);history.append(state)
            rows.append(dict(name=str(i),initial_state_bits=s,blocks=blocks,assertions=[]))
            wanted.append((state,history))
        c=dict(format=FORMAT,observe=names,scenarios=rows)
        a=run_blocks(p,c);b=run_blocks(p,c,executor='compiled');self.assertEqual(a['scenarios'],b['scenarios'])
        from glyph.verified_bit_portfolio import _tree,pack
        st=_tree(p.cert['state_leaves'])
        for row,(state,history) in zip(a['scenarios'],wanted):
            self.assertEqual(pack(st,row['last_state']),state)
            for j,k in enumerate(names):
                bits=[s>>j&1 for s in history]
                self.assertEqual(row['observations'][k],dict(count_true=sum(bits),first_true=next((i for i,x in enumerate(bits) if x),None),first_false=next((i for i,x in enumerate(bits) if not x),None)))
    def test_long_and_no_orbit_budget(self):
        p=self.p;names=['.'.join(x) for x in p.cert['state_leaves']]
        c=dict(format=PACKED_FORMAT,observe=names,scenarios=[dict(name='x',ticks=100000000,initial_state_bits=0,initial_input_bits=1,events=[],assertions=[])])
        a=run(p,c);b=run(p,c,executor='compiled')
        self.assertEqual(a['scenarios'],b['scenarios']);self.assertEqual(a['orbit_steps'],0)
        self.assertEqual(a['scenarios'][0]['observations'][names[0]],dict(count_true=50000000,first_true=1,first_false=0))
        self.assertEqual(a['scenarios'][0]['observations'][names[31]],dict(count_true=0,first_true=None,first_false=0))
        d=dict(format=PACKED_PERIODIC_FORMAT,observe=names,scenarios=[dict(name=str(i),ticks=100000000-i,initial_state_bits=2**32-19,period=[dict(ticks=5,input_bits=1),dict(ticks=2,input_bits=3),dict(ticks=1,input_bits=i)],assertions=[]) for i in range(8)])
        a=run_periodic(p,d);b=run_periodic(p,d,executor='compiled')
        # source-derived per-scenario selected_engines differs only runtime plan at top.
        self.assertEqual([{k:v for k,v in r.items() if k!='selected_engines'} for r in a['scenarios']],[{k:v for k,v in r.items() if k!='selected_engines'} for r in b['scenarios']])
        self.assertEqual(a['boundary_orbit_steps'],0)
    def test_standalone_certificate(self):
        import tempfile,json,subprocess
        from glyph.verified_bit_compile_cli import main
        with tempfile.TemporaryDirectory() as d:
            for periodic in (False,True):
                out=Path(d)/str(periodic);args=[str(self.src),'--function','step','--output',str(out),'--optimization','size']+(['--periodic'] if periodic else [])
                self.assertEqual(main(args),0);self.assertEqual(main(args+['--verify']),0)
                p=out/'certificate.json';c=json.loads(p.read_text())
                self.assertEqual(c['format'],'glyph.compiled-bit-periodic.v5' if periodic else 'glyph.compiled-bit.v6')
                c['native_plan']['shards'][0]['arguments'][1]=2;p.write_text(json.dumps(c));self.assertEqual(main(args+['--verify']),2)
    def test_sparse_layout_arbitrary_constant_and_u64(self):
        for w,marker in ((24,True),(64,False)):
            d=37;reset=45;fields=[];terms=[];carry=None
            for i in range(w):
                x=f's.b{i}';bit=d>>i&1
                if carry is None:
                    term=f'(!{x})' if bit else x
                    carry=x if bit else None
                else:
                    term=f'({x}!=({carry}))'
                    if bit:term=f'(!({term}))'
                    carry=f'({x}{"|" if bit else "&"}({carry}))'
                fixed='x.reset' if reset>>i&1 else None
                expr=f'((!x.reset)&((x.en&{term})|((!x.en)&{x})))'
                if fixed:expr=f'({expr}|x.reset)'
                if marker and i==12:fields.append('mark:B');terms.append('x.en')
                fields.append(f'b{i}:B');terms.append(expr)
            src='*Reg('+','.join(fields)+')\n*In(en:B,reset:B)\n>step(s:Reg,x:In):Reg\n  _ >> Reg('+','.join(terms)+')'
            p=prepare(parse_compilation_model(src),'step');plans=discover(p)
            self.assertEqual(len(plans),1)
            g,info=next(iter(plans.items()));self.assertEqual(len(g),w);self.assertEqual(info[1]['arguments'],(0,37,45,45))
            names=['.'.join(x) for x in p.cert['state_leaves']]
            c=dict(format=PACKED_FORMAT,observe=names,scenarios=[dict(name='x',ticks=100000000,initial_state_bits=(1<<p.cert['state_width'])-1,initial_input_bits=1,events=[[101,2],[102,1]],assertions=[])])
            a=run(p,c);b=run(p,c,executor='compiled');self.assertEqual(a['scenarios'],b['scenarios'])
            from glyph.verified_bit_portfolio import _tree,pack
            from glyph.verified_bit_constant_word import project
            end=pack(_tree(p.cert['state_leaves']),a['scenarios'][0]['last_state'])
            self.assertEqual(project(end,g),(45+(100000000-102)*37)&((1<<w)-1))
            if not marker:self.assertEqual(a['orbit_steps'],0)
            else:self.assertLess(a['orbit_steps'],10)
