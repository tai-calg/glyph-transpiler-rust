import random,unittest
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_alu_sim import prepare,run,modular_stats,bit_stats,final_vector
from scripts.generate_verified_nested_alu import source
from glyph.verified_region import Unsupported

class ALUSim(unittest.TestCase):
    def test_floor_sums_and_all_operations_against_explicit(self):
        rnd=random.Random(44)
        for _ in range(2000):
            w=rnd.randrange(3,10);s=rnd.randrange(1<<w);a=rnd.randrange(1<<w);j=rnd.randrange(w);n=rnd.randrange(1,200)
            for op in ('add','sub','hold','xor','and','or','input','zero'):
                x=s;ls=[]
                for t in range(1,n+1):
                    x=final_vector(1,x,a,op,w);ls.append(x>>j&1)
                want=sum(ls),next((i+1 for i,v in enumerate(ls) if v),None),next((i+1 for i,v in enumerate(ls) if not v),None)
                self.assertEqual(bit_stats(n,s,a,j,op,w),want)
                self.assertEqual(final_vector(n,s,a,op,w),x)
    def test_typed_source_all_bits_event_boundaries(self):
        m=parse_compilation_model(source(8,4));p=prepare(m,'step');rnd=random.Random(91)
        for _ in range(50):
            state=rnd.randrange(512);inp=rnd.randrange(2048);ticks=rnd.randrange(1,100);events=[(ticks//2,rnd.randrange(2048))] if ticks>1 else []
            z=run(p,state,inp,ticks,events);seen=[state];x=state;ivals=dict(events)
            for t in range(ticks):
                if t in ivals:inp=ivals[t]
                x=sum(p.manager.evaluate(root,x|(inp<<9))<<i for i,root in enumerate(p.roots));seen.append(x)
            self.assertEqual(z['last_state_bits'],x)
            for i,r in z['observations'].items():
                bits=[s>>i&1 for s in seen]
                self.assertEqual(r,{'count_true':sum(bits),'first_true':next((t for t,b in enumerate(bits) if b),None),'first_false':next((t for t,b in enumerate(bits) if not b),None)})
        self.assertEqual(run(p,3,4,0)['observations'][0]['count_true'],1)
        with self.assertRaises(ValueError):run(p,0,0,10,[(5,0),(5,1)])
        with self.assertRaises(Unsupported):prepare(parse_compilation_model(source(8,4,True)),'step')

    def test_memoized_independent_concrete_diagnostics_same_certificate(self):
        from glyph.verified_rtl_source_bdd import _source
        m=parse_compilation_model(source(32));a,b,c,*_=_source(m,'step',memo_diagnostics=False)
        x,y,z,*_=_source(m,'step',memo_diagnostics=True)
        self.assertEqual((a,b,c),(x,y,z))
        p=prepare(m,'step')
        with self.assertRaises(Unsupported):run(p,0,0,1,stats_engine=lambda *x:(1,1,None))
