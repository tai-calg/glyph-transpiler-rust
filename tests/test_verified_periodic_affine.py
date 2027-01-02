import random,unittest
from glyph.compilation import CompilationPipeline
from glyph.verified_affine import prepare_affine,observe_affine,apply,jump,pack,unpack
from glyph.verified_periodic_affine import observe_periodic_affine,specialize,jump_cached,Unsupported
from test_verified_affine import bank_source,bank_queries
class PeriodicAffineTests(unittest.TestCase):
    def test_random_periodic_schedule_against_child_tick(self):
        p=prepare_affine(CompilationPipeline().compile_text(bank_source(5)).model,'step',bank_queries(5))
        rng=random.Random(1283)
        def iv():return {k:bool(rng.getrandbits(1)) for k,_ in p.input.fields}
        for i in range(120):
            mu=rng.randrange(8);lam=rng.randrange(1,12);n=rng.randrange(300)
            pre=[iv() for _ in range(mu)];cyc=[iv() for _ in range(lam)]
            x={k:bool(rng.getrandbits(1)) for k,_ in p.state.fields}
            seq=[pre[k] if k<mu else cyc[(k-mu)%lam] for k in range(max(1,n))]
            got=observe_periodic_affine(p,x,pre,cyc,n)
            expected=observe_affine(p,x,seq[0],n,[(k,seq[k]) for k in range(1,n) if seq[k]!=seq[k-1]],engine='tick')
            self.assertEqual((got.last_state,got.queries),(expected['last_state'],expected['queries']))
    def test_long_horizon_exact_absence_and_final_partial_phase(self):
        p=prepare_affine(CompilationPipeline().compile_text(bank_source(31)).model,'step',bank_queries(31))
        x={k:False for k,_ in p.state.fields};x['a0']=x['b0']=True
        pre=[{'reset':False,'enable':True,'inject':True}]
        cyc=[{'reset':False,'enable':True,'inject':False},{'reset':False,'enable':False,'inject':True},{'reset':False,'enable':True,'inject':True}]
        n=100_000_000
        got=observe_periodic_affine(p,x,pre,cyc,n)
        self.assertEqual(got.queries['equal_head'],{'first_hit':0,'first_miss':None})
        self.assertEqual(got.queries['flag_zero'],{'first_hit':0,'first_miss':None})
        self.assertGreater(got.diagnostic['verified_absence_rows'],0)
        self.assertLessEqual(got.diagnostic['checked_periods'],64)
        prev=observe_periodic_affine(p,x,pre,cyc,n-1)
        last=cyc[(n-1-len(pre))%len(cyc)]
        actual=observe_affine(p,prev.last_state,last,1,[],engine='tick')['last_state']
        self.assertEqual(got.last_state,actual)
    def test_late_witness_across_phases_and_input_validation(self):
        n=31;src=bank_source(n);m=CompilationPipeline().compile_text(src).model
        p=prepare_affine(m,'step',[{'name':'late','fields':['a0'],'value':True}])
        x={k:False for k,_ in p.state.fields};x['a30']=True
        cyc=[{'reset':False,'enable':False,'inject':False},{'reset':False,'enable':True,'inject':False}]
        for t,first in ((0,None),(1,None),(59,None),(60,60),(100000000,60)):
            got=observe_periodic_affine(p,x,[],cyc,t)
            self.assertEqual(got.queries['late']['first_hit'],first)
            if t>32:self.assertTrue(got.diagnostic['collapsed_period'])
        with self.assertRaises(Unsupported):observe_periodic_affine(p,x,[],[],3)
        with self.assertRaises(ValueError):observe_periodic_affine(p,x,[],[{'enable':True}],0)
        for u in (0,1,2,7):
            z=pack(p.state,x);mat=specialize(p,u);want=apply(p.columns[p.mode(u)],p.augmented(z,u))
            self.assertEqual(unpack(p.state,apply(mat,z|(1<<len(p.state.fields)))),unpack(p.state,want))
    def test_shared_power_cache_exact_for_distinct_states(self):
        p=prepare_affine(CompilationPipeline().compile_text(bank_source(9)).model,'step',bank_queries(9))
        mat=specialize(p,2);cache={};rng=random.Random(777)
        for i in range(36):
            z=(1<<len(p.state.fields))|rng.randrange(1<<len(p.state.fields));n=rng.randrange(100000001)
            self.assertEqual(jump_cached(mat,z,n,cache),jump(mat,z,n))
        self.assertEqual(len(cache),1)
