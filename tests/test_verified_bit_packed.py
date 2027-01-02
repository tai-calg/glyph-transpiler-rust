import copy,random,unittest
from test_verified_bit_hybrid_events import cfg,mixed_model
from glyph.verified_bit_portfolio import prepare,run,PACKED_FORMAT
from glyph.verified_bit_periodic import run_periodic,PERIODIC_FORMAT,PACKED_PERIODIC_FORMAT

class PackedBits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p=prepare(mixed_model(),'step')
    def test_events_equivalence(self):
        p=self.p;rng=random.Random(19)
        rows=[(rng.getrandbits(47),rng.getrandbits(41),n,[(t,rng.getrandbits(41)) for t in range(1,min(n,10))]) for n in (0,1,2,8,9,10,17,1000,100000000)]
        typed=cfg(p,rows,tuple(range(47)))
        packed={'format':PACKED_FORMAT,'observe':typed['observe'],'scenarios':[{'name':str(j),'ticks':n,'initial_state_bits':s,'initial_input_bits':u,'events':[list(e) for e in es],'assertions':[]} for j,(s,u,n,es) in enumerate(rows)]}
        ref=run(p,typed,executor='reference')['scenarios']
        self.assertEqual(run(p,packed,executor='reference')['scenarios'],ref)
        self.assertEqual(run(p,packed,executor='compiled')['scenarios'],ref)
        for k,v in [('initial_state_bits',1<<47),('initial_state_bits',True),('initial_input_bits',-1),('initial_input_bits',1<<41),('events',[[1,True]]),('events',[[True,0]]),('events',[[1,0],[1,0]]),('events',[{'tick':1,'input':0}])]:
            bad=copy.deepcopy(packed);bad['scenarios'][-1][k]=v
            with self.assertRaises(ValueError):run(p,bad)
    def test_periodic_equivalence(self):
        p=self.p;rows=[(123,3,100000000,[])];t=cfg(p,rows,(0,31,32,39,46))
        s=t['scenarios'][0];u=s.pop('initial_input');s.pop('events');s['period']=[{'ticks':3,'input':u}];t['format']=PERIODIC_FORMAT
        c={'format':PACKED_PERIODIC_FORMAT,'observe':t['observe'],'scenarios':[{'name':'0','ticks':100000000,'initial_state_bits':123,'period':[{'ticks':3,'input_bits':3}],'assertions':[]}]}
        self.assertEqual(run_periodic(p,c,executor='compiled')['scenarios'],run_periodic(p,t,executor='reference')['scenarios'])
        for v in (True,-1,1<<41,1.0):
            bad=copy.deepcopy(c);bad['scenarios'][0]['period'][0]['input_bits']=v
            with self.assertRaises(ValueError):run_periodic(p,bad)
    def test_auto_crossover_and_failure(self):
        from unittest.mock import patch
        from glyph.verified_region import Unsupported
        p=self.p
        c={'format':PACKED_FORMAT,'observe':['.'.join(p.cert['state_leaves'][0])],'scenarios':[{'name':'x','ticks':10000,'initial_state_bits':123,'initial_input_bits':3,'events':[[i,3] for i in range(1,7000)],'assertions':[]}]}
        z=run(p,c);self.assertTrue(z['selected_engines']['hybrid_auto_selected']);self.assertTrue(z['selected_engines']['whole_compiled'])
        # Compare with explicit reference, including all output observations.
        r=run(p,c,executor='reference');self.assertEqual(z['scenarios'],r['scenarios'])
        with patch('glyph.verified_bit_compiled.CompiledBitSession.__enter__',side_effect=Unsupported('compiler unavailable')):
            a=run(p,c)
            self.assertEqual(a['scenarios'],r['scenarios']);self.assertFalse(a['selected_engines']['whole_compiled'])
            self.assertIn('compiler unavailable',a['selected_engines']['hybrid_auto_fallback'])
        c['scenarios'][0]['events']=[];self.assertFalse(run(p,c)['selected_engines']['whole_compiled'])
