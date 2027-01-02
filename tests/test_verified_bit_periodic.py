import random,unittest,json,tempfile
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,_tree,pack,unpack
from glyph.verified_bit_periodic import run_periodic,PERIODIC_FORMAT
from glyph.pure_runtime import PureGlyphProgram
from glyph.verified_region import Unsupported
from glyph.verified_sim_cli import main
from scripts.generate_verified_nested_alu import source

def make(p,rows):
    st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);paths=['.'.join(x) for x in p.cert['state_leaves']]
    return {'format':PERIODIC_FORMAT,'observe':paths,'scenarios':[{'name':str(i),'ticks':n,'initial_state':unpack(st,s),'period':[{'ticks':d,'input':unpack(it,u)} for d,u in pattern],'assertions':[]} for i,(s,n,pattern) in enumerate(rows)]}

class PeriodicBit(unittest.TestCase):
    def test_random_mixed_translation_and_boundary_orbits(self):
        text=source(8,4).replace('*State(word:Word,flag:B)','*State(word:Word,flag:B,aux:B,ring:B)').replace('x.marker)','(s.aux!=x.marker),s.ring,s.flag)')
        m=parse_compilation_model(text);p=prepare(m,'step');st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);rng=random.Random(614)
        rows=[(rng.randrange(2048),rng.randrange(0,150),[(rng.randrange(1,4),rng.randrange(2048)) for _ in range(rng.randrange(1,6))]) for _ in range(80)]
        config=make(p,rows);ref=run_periodic(p,config,executor='reference');native=run_periodic(p,config,executor='native')
        self.assertEqual(ref['scenarios'],native['scenarios'])
        pure=PureGlyphProgram(m)
        for (s,n,pattern),r in zip(rows,ref['scenarios']):
            pat=[u for k,u in pattern for _ in range(k)];history=[s]
            for t in range(n):
                s=pack(st,pure.invoke('step',{'s':unpack(st,s),'x':unpack(it,pat[t%len(pat)])}).to_dict());history.append(s)
            self.assertEqual(r['last_state'],unpack(st,s))
            for j,name in enumerate(config['observe']):
                vals=[x>>j&1 for x in history]
                self.assertEqual(r['observations'][name],{'count_true':sum(vals),'first_true':next((i for i,v in enumerate(vals) if v),None),'first_false':next((i for i,v in enumerate(vals) if not v),None)})
    def test_long_period_and_tail_exact(self):
        p=prepare(parse_compilation_model(source(8,4)),'step')
        # 3-phase +1,+2,-1 gives D=2 each period. The low bit post-step
        # values 1,1,0 repeat, with initial low bit zero.
        c=make(p,[(0,100000000,[(1,1),(1,2),(1,257)])])
        a=run_periodic(p,c,executor='reference');b=run_periodic(p,c,executor='native')
        self.assertEqual(a['scenarios'],b['scenarios']);r=a['scenarios'][0]
        self.assertEqual(r['observations']['word.p0.q0'],{'count_true':66666667,'first_true':1,'first_false':0})
        self.assertEqual(pack(_tree(p.cert['state_leaves']),r['last_state']),(33333333*2+1)%256)
        self.assertLess(a['boundary_orbit_steps'],20)
    def test_nontranslation_routes_to_exact_orbit(self):
        fields=','.join(f'q{i}:B' for i in range(4));expr=','.join(f'(s.word.q{i}!=x.arg.q{i})' for i in range(4))
        text=f'*Word({fields})\n*State(word:Word)\n*Input(arg:Word)\n>step(s:State,x:Input):State\n  _ >> State(Word({expr}))\n'
        p=prepare(parse_compilation_model(text),'step');z=run_periodic(p,make(p,[(0,100000000,[(1,1),(1,2)])]))
        r=z['scenarios'][0];self.assertEqual(r['selected_engines']['translation_vectors'],[])
        self.assertEqual(r['selected_engines']['boundary_orbits'],[(0,1,2,3)])
        self.assertEqual(r['observations']['word.q0']['count_true'],50000000)
        self.assertLess(z['boundary_orbit_steps'],8)
        with self.assertRaises(Unsupported):run_periodic(p,make(p,[(0,100000000,[(1,1),(1,2)])]),executor='native')
    def test_cli_validation_and_unobserved_assertion(self):
        text=source(8,4);p=prepare(parse_compilation_model(text),'step');c=make(p,[(0,10,[(1,1)])])
        c['scenarios'][0]['assertions']=[{'name':'never','kind':'never','field':'word.p0.q0','value':True}]
        with tempfile.TemporaryDirectory() as d:
            f=Path(d);(f/'m.glyph').write_text(text);(f/'c.json').write_text(json.dumps(c))
            self.assertEqual(main([str(f/'m.glyph'),str(f/'c.json'),'--function','step','--output',str(f/'out.json')]),1)
            self.assertEqual(json.loads((f/'out.json').read_text())['format'],'glyph.verified-bit-periodic.results.v1')
        c['observe'].remove('word.p0.q0')
        with self.assertRaises(ValueError):run_periodic(p,c)
        c['observe'].append('word.p0.q0');c['scenarios'][0]['period'][0]['ticks']=4097
        with self.assertRaises(ValueError):run_periodic(p,c)

    def test_compiled_periodic_stream_and_64bit_exact(self):
        import subprocess
        from glyph.verified_bit_periodic_compiled import CompiledPeriodicSession
        from glyph.verified_bit_compile_cli import main as compile_main
        text=source(8,4);p=prepare(parse_compilation_model(text),'step');rng=random.Random(51)
        rows=[(rng.randrange(512),100000000-i if i%3==0 else rng.randrange(0,150),[(rng.randrange(1,4),rng.randrange(2048)) for _ in range(rng.randrange(1,7))]) for i in range(90)]
        config=make(p,rows);a=run_periodic(p,config,executor='reference');b=run_periodic(p,config,executor='compiled')
        self.assertEqual(a['scenarios'],b['scenarios'])
        st=_tree(p.cert['state_leaves']);paths=config['observe'];lines=[];want=[]
        with CompiledPeriodicSession(p) as native:
            for (s,n,period),r in zip(rows,a['scenarios']):
                pat=[u for d,u in period for _ in range(d)];end,obs=native.run(s,n,pat,range(9));self.assertEqual(end,pack(st,r['last_state']))
                self.assertEqual(obs,{j:r['observations'][k] for j,k in enumerate(paths)})
                lines.append(' '.join(map(str,[s,n,len(pat),511,*pat])))
                flat=[end]
                for j in range(9):
                    x=obs[j];flat.extend([x['count_true'],-1 if x['first_true'] is None else x['first_true'],-1 if x['first_false'] is None else x['first_false']])
                want.append(' '.join(map(str,flat)))
        with tempfile.TemporaryDirectory() as d:
            f=Path(d);(f/'m.glyph').write_text(text);out=f/'out';args=[str(f/'m.glyph'),'--function','step','--output',str(out)]
            self.assertEqual(compile_main(args+['--periodic','--optimization','size']),0)
            self.assertEqual(compile_main(args+['--verify']),0)
            r=subprocess.run([str(out/'engine')],input='\n'.join(lines)+'\n',capture_output=True,text=True,check=True)
            self.assertEqual(r.stdout.splitlines(),want)
        text=source(64).split('>step(')[0].replace('*State(word:Word,flag:B)','*State(word:Word)').replace('*Input(arg:Word,sel:B,keep:B,marker:B)','*Input(arg:Word)')+'>step(s:State,x:Input):State\n  _ >> State(aword(s.word,x.arg))\n'
        p=prepare(parse_compilation_model(text),'step');i=make(p,[(2**64-1,100000000,[(1,2**64-1),(1,7),(1,2**63)])])
        i['observe']=[i['observe'][j] for j in (0,31,63)]
        self.assertEqual(run_periodic(p,i,executor='reference')['scenarios'],run_periodic(p,i,executor='compiled')['scenarios'])
