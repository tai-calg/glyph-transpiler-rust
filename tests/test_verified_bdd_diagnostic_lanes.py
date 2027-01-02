import random,unittest
from glyph.verified_rtl_source_bdd import Manager,diagnostic_lanes
from glyph.verified_region import Unsupported

class DiagnosticLanes(unittest.TestCase):
    def test_random_bdds_and_tamper(self):
        rng=random.Random(113)
        for width in range(1,13):
            order=list(range(width));rng.shuffle(order);m=Manager(order)
            nodes=[0,1]+[m.variable(j) for j in range(width)]
            for _ in range(80):
                a,b=rng.choices(nodes,k=2)
                nodes.append(m.apply(rng.choice([6,8,14]),a,b))
            roots=tuple(rng.choices(nodes,k=15))
            used=set();todo=list(roots)
            while todo:
                n=todo.pop()
                if n<2 or n in used:continue
                used.add(n);_,l,h=m.nodes[n];todo.extend([l,h])
            for count in (0,1,63,64,65,257):
                xs=[rng.getrandbits(width) for _ in range(count)]
                expected=[sum(m.evaluate(n,z)<<j for j,n in enumerate(roots)) for z in xs]
                diagnostic_lanes(m,roots,xs,expected,used)
                if expected:
                    expected[-1]^=1<<rng.randrange(len(roots))
                    with self.assertRaises(Unsupported):diagnostic_lanes(m,roots,xs,expected,used)
                    expected[-1]=-1
                    with self.assertRaises(AssertionError):diagnostic_lanes(m,roots,xs,expected,used)

    def test_independent_plane_tamper_detected(self):
        from unittest.mock import patch
        from pathlib import Path
        from glyph.assembly_frontend import parse_compilation_model
        from glyph.verified_boolean_diagnostics import ConcreteLanes
        from glyph.verified_rtl_source_bdd import compare_packed_diagnostics
        from glyph.verified_bit_portfolio import prepare
        src=Path(__file__).resolve().parents[1]/'examples/verified_debounce_queue_composite.glyph'
        model=parse_compilation_model(src.read_text(),str(src))
        p=prepare(model,'step');sw=p.cert['state_width'];iw=p.cert['input_width']
        rng=random.Random(114);xs=[rng.getrandbits(sw+iw) for _ in range(257)]
        used=set();todo=list(p.roots)
        while todo:
            n=todo.pop()
            if n<2 or n in used:continue
            used.add(n);_,l,h=p.manager.nodes[n];todo.extend([l,h])
        gold=compare_packed_diagnostics(model,'step',sw,iw,p.manager,p.roots,xs,used)
        scalar=ConcreteLanes(model,xs).results('step',sw,iw)
        self.assertEqual(gold,tuple(sum(((v>>j)&1)<<i for i,v in enumerate(scalar)) for j in range(sw)))
        bad=list(gold);bad[-1]^=1<<256
        with patch.object(ConcreteLanes,'planes',return_value=tuple(bad)):
            with self.assertRaises(Unsupported):compare_packed_diagnostics(model,'step',sw,iw,p.manager,p.roots,xs,used)
