import random,unittest
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,run,_tree,pack,unpack,verify,FORMAT
from glyph.pure_runtime import PureGlyphProgram
from glyph.verified_region import Unsupported
from scripts.generate_verified_nested_alu import source

def cases(p,rows):
    st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);paths=['.'.join(k) for k in p.cert['state_leaves']]
    return {'format':FORMAT,'observe':paths,'scenarios':[{'name':str(i),'ticks':n,'initial_state':unpack(st,s),'initial_input':unpack(it,u),'events':[{'tick':t,'input':unpack(it,v)} for t,v in events],'assertions':[]} for i,(s,u,n,events) in enumerate(rows)]}

def hidden():
    return source(8,4).split('>step(')[0]+'>choose(s:Word,x:Input):Word\n  x.keep >> s\n  x.sel >> sword(s,x.arg)\n  _ >> aword(s,x.arg)\n>step(s:State,x:Input):State\n  _ >> State(choose(s.word,x),x.marker)\n'

class SemanticDispatch(unittest.TestCase):
    def exact_scalar(self,m,p,rows):
        st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);c=cases(p,rows);r=run(p,c,executor='reference')
        pure=PureGlyphProgram(m)
        for (s,u,n,events),z in zip(rows,r['scenarios']):
            history=[s];es=dict(events)
            for t in range(n):
                u=es.get(t,u);s=pack(st,pure.invoke('step',{'s':unpack(st,s),'x':unpack(it,u)}).to_dict());history.append(s)
            self.assertEqual(z['last_state'],unpack(st,s))
            for i,name in enumerate(c['observe']):
                b=[s>>i&1 for s in history]
                self.assertEqual(z['observations'][name],{'count_true':sum(b),'first_true':next((k for k,v in enumerate(b) if v),None),'first_false':next((k for k,v in enumerate(b) if not v),None)})
        return r
    def test_state_dependent_controller_exact_orbit(self):
        m=parse_compilation_model('*State(flag:B,latched:B)\n*Input(start:B,reset:B)\n>step(s:State,x:Input):State\n  x.reset >> State(false,false)\n  s.flag >> State(!x.start,true)\n  _ >> State(x.start,s.latched)\n')
        with self.assertRaises(Unsupported):prepare(m,'step',semantic_dispatch=False)
        p=prepare(m,'step');self.assertIsNone(p.alu);self.assertEqual(p.orbits,((0,1),))
        self.assertIn(0,p.cert['guard_support'])
        rnd=random.Random(52);rows=[(rnd.randrange(4),rnd.randrange(4),35,[(7,rnd.randrange(4)),(20,rnd.randrange(4))]) for _ in range(30)]
        self.exact_scalar(m,p,rows)
        z=run(p,cases(p,[(0,1,100000000,[])]));self.assertLess(z['orbit_steps'],10)
        self.assertEqual(verify(m,z['source_certificate'],z['partition_certificate']).partition_certificate(),p.partition_certificate())
    def test_hidden_helper_control_discovery_and_state_coupled_rejection(self):
        m=parse_compilation_model(hidden());old=prepare(m,'step',semantic_dispatch=False);self.assertIsNone(old.alu)
        p=prepare(m,'step');self.assertEqual(p.alu.vectors[0]['operations'],('add','sub','hold','hold'))
        self.assertEqual(p.alu.vectors[0]['controls'],(8,9))
        rnd=random.Random(43);rows=[(rnd.randrange(512),rnd.randrange(2048),50,[(10,rnd.randrange(2048))]) for _ in range(30)]
        ref=self.exact_scalar(m,p,rows)
        self.assertEqual(ref['scenarios'],run(p,cases(p,rows),executor='compiled')['scenarios'])
        cross=hidden().replace('_ >> State(choose(s.word,x),x.marker)','s.flag >> State(aword(s.word,x.arg),x.marker)\n  _ >> State(sword(s.word,x.arg),x.marker)')
        m=parse_compilation_model(cross);p=prepare(m,'step')
        self.assertIsNone(p.alu);self.assertEqual(p.orbits,(tuple(range(9)),))
        self.exact_scalar(m,p,rows)
    def test_multiple_distinct_control_words(self):
        text=hidden().split('>step(')[0]+'*Dual(a:Word,b:Word)\n*DualInput(a:Input,b:Input)\n>step(s:Dual,x:DualInput):Dual\n  _ >> Dual(choose(s.a,x.a),choose(s.b,x.b))\n'
        m=parse_compilation_model(text);p=prepare(m,'step')
        self.assertEqual(len(p.alu.vectors),2);self.assertEqual(p.orbits,())
        self.assertEqual({tuple(v['controls']) for v in p.alu.vectors},{(8,9),(19,20)})
        rnd=random.Random(77);rows=[(rnd.randrange(65536),rnd.randrange(1<<22),55,[(11,rnd.randrange(1<<22)),(30,rnd.randrange(1<<22))]) for _ in range(25)]
        ref=self.exact_scalar(m,p,rows)
        self.assertEqual(ref['scenarios'],run(p,cases(p,rows),executor='compiled')['scenarios'])

    def test_transaction_queue_actual_model(self):
        from pathlib import Path
        from glyph.verified_bit_periodic import run_periodic,PERIODIC_FORMAT
        m=parse_compilation_model((Path(__file__).resolve().parents[1]/'examples/verified_transaction_queue.glyph').read_text())
        p=prepare(m,'step');self.assertIsNone(p.alu)
        st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves'])
        rng=random.Random(14);rows=[(rng.randrange(128),rng.randrange(8),70,[(15,rng.randrange(8)),(40,rng.randrange(8))]) for _ in range(30)]
        self.exact_scalar(m,p,rows)
        s=0;pattern=(1,1,3,2,0,1,2);n=100000000
        c={'format':PERIODIC_FORMAT,'observe':['accepted','drop','ack','phase'],'scenarios':[{'name':'queue','ticks':n,'initial_state':unpack(st,s),'period':[{'ticks':1,'input':unpack(it,u)} for u in pattern],'assertions':[]}]}
        r=run_periodic(p,c);self.assertLess(r['boundary_orbit_steps'],1000)
        self.assertEqual(r['scenarios'][0]['ticks'],n)

    def test_native_complete_transaction_queue(self):
        from pathlib import Path
        from glyph.verified_bit_periodic import run_periodic,PERIODIC_FORMAT
        from glyph.verified_bit_periodic_compiled import CompiledPeriodicSession,periodic_strategy
        from glyph.verified_bit_compile_cli import main
        import tempfile,subprocess
        text=(Path(__file__).resolve().parents[1]/'examples/verified_transaction_queue.glyph').read_text()
        p=prepare(parse_compilation_model(text),'step');self.assertEqual(periodic_strategy(p),'finite-table')
        st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);obs=['.'.join(x) for x in p.cert['state_leaves']]
        rng=random.Random(261);c={'format':PERIODIC_FORMAT,'observe':obs,'scenarios':[]};rows=[]
        for i in range(70):
            s=rng.randrange(128);n=100000000-i if i%3==0 else rng.randrange(150);pat=[rng.randrange(8) for _ in range(rng.randrange(1,15))]
            c['scenarios'].append({'name':str(i),'ticks':n,'initial_state':unpack(st,s),'period':[{'ticks':1,'input':unpack(it,u)} for u in pat],'assertions':[]})
            rows.append((s,n,pat))
        a=run_periodic(p,c);b=run_periodic(p,c,executor='compiled')
        self.assertEqual(a['scenarios'],b['scenarios'])
        with CompiledPeriodicSession(p) as native:
            for (s,n,pat),r in zip(rows,a['scenarios']):
                end,o=native.run(s,n,pat,range(7));self.assertEqual(end,pack(st,r['last_state']))
                self.assertEqual(o,{j:r['observations'][k] for j,k in enumerate(obs)})
        with tempfile.TemporaryDirectory() as d:
            f=Path(d);(f/'m.glyph').write_text(text);out=f/'out';args=[str(f/'m.glyph'),'--function','step','--output',str(out)]
            self.assertEqual(main(args+['--periodic','--optimization','size']),0)
            self.assertEqual(main(args+['--verify']),0)
            line='0 100000000 3 127 1 3 2\n'
            r=subprocess.run([str(out/'engine')],input=line,text=True,capture_output=True,check=True)
            self.assertEqual(len(r.stdout.split()),22)

    def test_complete_native_finite_table_every_assignment(self):
        from pathlib import Path
        from glyph.verified_bit_periodic_compiled import CompiledPeriodicSession
        m=parse_compilation_model((Path(__file__).resolve().parents[1]/'examples/verified_transaction_queue.glyph').read_text())
        p=prepare(m,'step');st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);pure=PureGlyphProgram(m)
        with CompiledPeriodicSession(p) as native:
            for s in range(128):
                for u in range(8):
                    expected=pack(st,pure.invoke('step',{'s':unpack(st,s),'x':unpack(it,u)}).to_dict())
                    end,obs=native.run(s,1,[u],range(7));self.assertEqual(end,expected)
                    for j in range(7):
                        a,b=s>>j&1,expected>>j&1
                        self.assertEqual(obs[j],{'count_true':a+b,'first_true':0 if a else 1 if b else None,'first_false':0 if not a else 1 if not b else None})
