import json,random,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,run,_tree,unpack,pack,FORMAT
from glyph.verified_region import Unsupported
from glyph.pure_runtime import PureGlyphProgram
from glyph.verified_sim_cli import main
from scripts.generate_verified_nested_alu import source

def mixed():
    return source(8,4).replace('*State(word:Word,flag:B)','*State(word:Word,flag:B,aux:B,ring:B)').replace('x.marker)','(s.aux!=x.marker),s.ring,s.flag)')

def config(p,rows):
    st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves'])
    paths=['.'.join(k) for k in p.cert['state_leaves']]
    ss=[]
    for i,(s,u,n,events) in enumerate(rows):
        ss.append({'name':str(i),'ticks':n,'initial_state':unpack(st,s),'initial_input':unpack(it,u),'events':[{'tick':t,'input':unpack(it,v)} for t,v in events],'assertions':[]})
    return {'format':FORMAT,'observe':paths,'scenarios':ss}

class BitPortfolio(unittest.TestCase):
    def test_mixed_independent_source_and_full_observer(self):
        m=parse_compilation_model(mixed());p=prepare(m,'step')
        self.assertEqual(len(p.alu.vectors),1)
        self.assertEqual(p.orbits,((8,9,10),))
        rng=random.Random(123);rows=[]
        for k in range(100):
            n=rng.randrange(0,80);events=[(1,rng.randrange(2048)),(n-1,rng.randrange(2048))] if n>2 else []
            rows.append((rng.randrange(2048),rng.randrange(2048),n,events))
        c=config(p,rows)
        result=run(p,c,executor='reference')
        native=run(p,c,executor='native')
        self.assertEqual(result['scenarios'],native['scenarios'])
        interpreter=PureGlyphProgram(m)
        st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves'])
        for (s,u,n,events),r in zip(rows,result['scenarios']):
            path=[s];es=dict(events)
            for t in range(n):
                u=es.get(t,u)
                actual=interpreter.invoke('step',{'s':unpack(st,s),'x':unpack(it,u)})
                s=pack(st,actual.to_dict());path.append(s)
            self.assertEqual(r['last_state'],unpack(st,s))
            for j,name in enumerate(c['observe']):
                values=[v>>j&1 for v in path]
                self.assertEqual(r['observations'][name],{'count_true':sum(values),'first_true':next((i for i,v in enumerate(values) if v),None),'first_false':next((i for i,v in enumerate(values) if not v),None)})
        # Long horizon mixed plan; exact short-period ring in same spec.
        z=run(p,config(p,[(0,1,100000000,[])]))
        self.assertLess(z['orbit_steps'],16)
        self.assertEqual(z['scenarios'][0]['observations']['word.p0.q0']['count_true'],50000000)
    def test_unconditional_single_operation_and_cross_dependency(self):
        text=source(8,4).split('>step(')[0]+'>step(s:State,x:Input):State\n  _ >> State(aword(s.word,x.arg),x.marker)\n'
        p=prepare(parse_compilation_model(text),'step');self.assertEqual(p.alu.vectors[0]['operations'],('add',))
        # State-coupled flag: do not decompose into an ALU and independent flag.
        cross=text.replace('x.marker)','s.word.p0.q0)')
        p=prepare(parse_compilation_model(cross),'step');self.assertIsNone(p.alu)
        self.assertEqual(p.orbits,(tuple(range(9)),))
        self.assertEqual(run(p,config(p,[(0,1,100000000,[])]))['scenarios'][0]['last_state']['flag'],True)
    def test_validation_assertions_and_existing_cli_integration(self):
        p=prepare(parse_compilation_model(mixed()),'step');c=config(p,[(0,1,10,[])])
        c['scenarios'][0]['assertions']=[{'name':'seen','kind':'eventually','field':'word.p0.q0','value':True},{'name':'final','kind':'final','field':'word.p0.q0','value':False}]
        self.assertTrue(run(p,c)['all_pass'])
        c['scenarios'][0]['assertions'][1]['value']=True
        self.assertFalse(run(p,c)['all_pass'])
        with tempfile.TemporaryDirectory() as d:
            f=Path(d);(f/'m.glyph').write_text(mixed());(f/'c.json').write_text(json.dumps(c))
            self.assertEqual(main([str(f/'m.glyph'),str(f/'c.json'),'--function','step','--output',str(f/'out.json')]),1)
            self.assertEqual(json.loads((f/'out.json').read_text())['format'],'glyph.verified-bit.results.v1')
        c['observe'].remove('word.p0.q0')
        with self.assertRaises(ValueError):run(p,c)
        c['observe'].append('bogus')
        with self.assertRaises(ValueError):run(p,c)
    def test_zero_initial_and_budget(self):
        p=prepare(parse_compilation_model(mixed()),'step')
        self.assertEqual(run(p,config(p,[(5,0,0,[])]))['scenarios'][0]['observations']['word.p0.q0'],{'count_true':1,'first_true':0,'first_false':None})
        from unittest.mock import patch
        with patch('glyph.verified_bit_portfolio.MAX_ORBIT',1):
            with self.assertRaises(Unsupported):run(p,config(p,[(0,1024,10,[])]))

    def test_direct_shannon_mux_same_complete_reference(self):
        from glyph.verified_rtl_source_bdd import _source
        def signature(c,unique):
            ids=[0,1]
            for v,l,h in c['reference_bdd_nodes']:
                key=v,ids[l],ids[h]
                if key not in unique:unique[key]=len(unique)+2
                ids.append(unique[key])
            return c['reference_bdd_order'],tuple(ids[i] for i in c['reference_bdd_roots'])
        # Intern exact shared tuples for all reachable canonical nodes;
        # no hash equality or sampled points substitute for equivalence.
        for w in (8,32,64):
            m=parse_compilation_model(source(w,4 if w==8 else 16))
            _,_,a,*_=_source(m,'step',direct_mux=False)
            _,_,b,*_=_source(m,'step',direct_mux=True)
            unique={};self.assertEqual(signature(a,unique),signature(b,unique))
            self.assertEqual(a['diagnostic_points'],b['diagnostic_points'])
            self.assertLessEqual(b['source_bdd_created_nodes'],a['source_bdd_created_nodes'])

    def test_resident_exact_repeated_distinct_configurations(self):
        from glyph.verified_bit_portfolio import BitSession
        p=prepare(parse_compilation_model(mixed()),'step')
        with BitSession(p,native=True) as sess:
            self.assertGreater(sess.setup_ms,0.)
            for s in (0,17,255):
                c=config(p,[(s,21,100000000,[(50000001,293)])])
                a=sess.run(c);b=run(p,c,executor='reference')
                self.assertTrue(a['selected_engines']['resident_native_reused'])
                self.assertEqual(a['build_ms'],0.)
                self.assertEqual(a['scenarios'],b['scenarios'])
        with self.assertRaises(RuntimeError):sess.run(c)

    def test_independent_partition_certificate_rejects_tampering(self):
        from glyph.verified_bit_portfolio import verify
        m=parse_compilation_model(mixed());p=prepare(m,'step')
        r=run(p,config(p,[(3,4,50,[])]))
        blob=json.loads(json.dumps(r));fresh=verify(m,blob['source_certificate'],blob['partition_certificate'])
        self.assertEqual(fresh.partition_certificate(),p.partition_certificate())
        blob['partition_certificate']['orbit_shards']=[[8],[9],[10]]
        with self.assertRaises(Unsupported):verify(m,blob['source_certificate'],blob['partition_certificate'])
        with self.assertRaises(Unsupported):verify(parse_compilation_model(source(8,4)),r['source_certificate'],r['partition_certificate'])
