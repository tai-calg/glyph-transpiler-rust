import json,random,subprocess,tempfile,unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,pack,unpack,_tree
from glyph.verified_bit_periodic import run_periodic,PERIODIC_FORMAT
from glyph.verified_bit_periodic_compiled import periodic_strategy,CompiledPeriodicSession
from glyph.verified_bit_hybrid_compiled import layout,compile_plan
from glyph.verified_bit_compile_cli import main
from glyph.verified_region import Unsupported
from glyph.pure_runtime import PureGlyphProgram

ROOT=Path(__file__).resolve().parents[1]
def model():return parse_compilation_model((ROOT/'examples/verified_mixed_alu_queue.glyph').read_text())
def config(p,items,bits):
    st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);names=['.'.join(p.cert['state_leaves'][j]) for j in bits]
    return {'format':PERIODIC_FORMAT,'observe':names,'scenarios':[{'name':str(i),'ticks':n,'initial_state':unpack(st,s),'period':[{'ticks':1,'input':unpack(it,u)} for u in pat],'assertions':[]} for i,(s,n,pat) in enumerate(items)]}

class HybridCompiled(unittest.TestCase):
    def test_complete_local_tables_support_and_rejection(self):
        p=prepare(model(),'step');self.assertEqual(periodic_strategy(p),'partitioned-hybrid')
        self.assertEqual((p.cert['state_width'],p.cert['input_width']),(47,41))
        shards,tables,cert=compile_plan(p);self.assertEqual(cert['total_table_rows'],2052)
        self.assertEqual([s.kind for s in shards],['translation','finite-table','finite-table','finite-table'])
        self.assertEqual([len(x) for x in tables.values()],[4,1024,1024])
        sw=p.cert['state_width']
        # Every local row, against direct BDD (different evaluation route).
        for i,t in tables.items():
            g=shards[i];pos=g.bits+tuple(sw+j for j in g.inputs)
            for k,v in enumerate(t):
                z=sum(((k>>j)&1)<<b for j,b in enumerate(pos))
                want=sum(p.manager.evaluate(p.roots[j],z)<<b for b,j in enumerate(g.bits))
                self.assertEqual(v,want)
        # Do not accept a fabricated split through a genuine state edge.
        bad=replace(p,orbits=p.orbits[:1]+((33,),tuple(range(34,40)))+p.orbits[2:])
        with self.assertRaises(Unsupported):layout(bad)
        with patch('glyph.verified_bit_hybrid_compiled.MAX_TOTAL_TABLE_ROWS',2000):
            with self.assertRaises(Unsupported):layout(p)

    def test_original_scalar_and_long_periodic_native(self):
        m=model();p=prepare(m,'step');st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);pure=PureGlyphProgram(m)
        rng=random.Random(481);allbits=tuple(range(47))
        short=[(rng.getrandbits(47),rng.randrange(0,70),[rng.getrandbits(41) for _ in range(rng.randrange(1,9))]) for _ in range(25)]
        long=[(rng.getrandbits(47),100000000-i,[rng.getrandbits(41) for _ in range(rng.randrange(3,16))]) for i in range(30)]
        c=config(p,short+long,allbits);ref=run_periodic(p,c);native=run_periodic(p,c,executor='compiled')
        self.assertEqual(ref['scenarios'],native['scenarios'])
        self.assertEqual(native['execution_plan']['mode'],'glyph_native_partitioned_periodic_v1')
        self.assertIsNone(native['boundary_orbit_steps'])
        for (s,n,pat),r in zip(short,ref['scenarios']):
            history=[s]
            for i in range(n):
                s=pack(st,pure.invoke('step',{'s':unpack(st,s),'x':unpack(it,pat[i%len(pat)])}).to_dict());history.append(s)
            self.assertEqual(r['last_state'],unpack(st,s))
            for j,name in enumerate(c['observe']):
                b=[v>>j&1 for v in history]
                self.assertEqual(r['observations'][name],{'count_true':sum(b),'first_true':next((k for k,v in enumerate(b) if v),None),'first_false':next((k for k,v in enumerate(b) if not v),None)})
        with CompiledPeriodicSession(p) as sess:
            for i,(s,n,pat) in enumerate(long):
                bits=tuple(j for j in allbits if rng.randrange(2))
                end,obs=sess.run(s,n,pat,bits);r=ref['scenarios'][len(short)+i]
                self.assertEqual(end,pack(st,r['last_state']))
                self.assertEqual(obs,{j:r['observations'][c['observe'][j]] for j in bits})
            end,obs=sess.run(2**47-1,0,[0],[]);self.assertEqual(end,2**47-1);self.assertEqual(obs,{})

    def test_standalone_certificate_rebuild_and_tamper(self):
        src=ROOT/'examples/verified_mixed_alu_queue.glyph';p=prepare(model(),'step')
        with tempfile.TemporaryDirectory() as d:
            dst=Path(d)/'out';args=[str(src),'--function','step','--output',str(dst)]
            self.assertEqual(main(args+['--periodic','--optimization','size']),0)
            self.assertEqual(main(args+['--verify']),0)
            c=json.loads((dst/'certificate.json').read_text());self.assertEqual(c['format'],'glyph.compiled-bit-periodic.v2')
            self.assertEqual(c['native_plan']['total_table_rows'],2052)
            s=123456789;pat=[1,2**34+7,2**32+9+2**35,2**38+17];n=99999997;bits=[0,31,32,33,39,40,46];mask=sum(1<<j for j in bits)
            r=subprocess.run([str(dst/'engine')],input=' '.join(map(str,[s,n,len(pat),mask,*pat]))+'\n',text=True,capture_output=True,check=True)
            with CompiledPeriodicSession(p) as sess:
                end,obs=sess.run(s,n,pat,bits)
            want=[end]
            for j in bits:want += [obs[j]['count_true'], -1 if obs[j]['first_true'] is None else obs[j]['first_true'], -1 if obs[j]['first_false'] is None else obs[j]['first_false']]
            self.assertEqual(list(map(int,r.stdout.split())),want)
            c['native_plan']['shards'][2]['table_sha256']='0'*64;(dst/'certificate.json').write_text(json.dumps(c))
            self.assertEqual(main(args+['--verify']),2)

    def test_unused_inputs_and_noncontiguous_state_projection(self):
        # Two feedback pairs are interleaved in global bit order; 20 input
        # bits exist but only two semantic support bits are needed.
        fields=','.join('x%d:B'%i for i in range(20))
        text=f'*State(a:B,c:B,b:B,d:B)\n*Input({fields})\n>step(s:State,x:Input):State\n  _ >> State((s.b!=x.x17),s.d,s.a,(s.c!=x.x3))\n'
        p=prepare(parse_compilation_model(text),'step');self.assertEqual(periodic_strategy(p),'partitioned-hybrid')
        g,t,c=compile_plan(p)
        self.assertEqual([(z.bits,z.inputs) for z in g],[((0,2),(17,)),((1,3),(3,))])
        r=random.Random(71);items=[(r.randrange(16),100000000-i,[r.getrandbits(20) for _ in range(7)]) for i in range(20)]
        cfg=config(p,items,tuple(range(4)));self.assertEqual(run_periodic(p,cfg)['scenarios'],run_periodic(p,cfg,executor='compiled')['scenarios'])
