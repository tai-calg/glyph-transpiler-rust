import json,random,subprocess,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,run,_tree,pack,unpack,FORMAT,BitSession
from glyph.verified_bit_compiled import CompiledBitSession
from glyph.verified_bit_hybrid_events import event_strategy
from glyph.verified_bit_compile_cli import main as compile_main
from glyph.pure_runtime import PureGlyphProgram
from glyph.verified_region import Unsupported
ROOT=Path(__file__).resolve().parents[1]

def cfg(p,rows,bits):
    st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);names=['.'.join(p.cert['state_leaves'][j]) for j in bits]
    return {'format':FORMAT,'observe':names,'scenarios':[{'name':str(i),'ticks':n,'initial_state':unpack(st,s),'initial_input':unpack(it,u),'events':[{'tick':t,'input':unpack(it,v)} for t,v in es],'assertions':[]} for i,(s,u,n,es) in enumerate(rows)]}
def mixed_model():return parse_compilation_model((ROOT/'examples/verified_mixed_alu_queue.glyph').read_text())
class HybridEvents(unittest.TestCase):
    def test_mixed_random_and_long_irregular(self):
        m=mixed_model();p=prepare(m,'step');self.assertEqual(event_strategy(p),'partitioned-hybrid-events')
        st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);rng=random.Random(95);bits=tuple(range(47));pure=PureGlyphProgram(m)
        rows=[]
        for i in range(20):
            n=rng.randrange(0,75);ticks=sorted(rng.sample(range(1,n),min(max(n-1,0),6)))
            rows.append((rng.getrandbits(47),rng.getrandbits(41),n,[(t,rng.getrandbits(41)) for t in ticks]))
        for i in range(30):
            n=100000000-i;ticks=sorted(rng.sample(range(1,n),13))
            rows.append((rng.getrandbits(47),rng.getrandbits(41),n,[(t,rng.getrandbits(41)) for t in ticks]))
        config=cfg(p,rows,bits);ref=run(p,config,executor='reference');z=run(p,config,executor='compiled')
        self.assertEqual(ref['scenarios'],z['scenarios']);self.assertEqual(z['execution_plan']['mode'],'glyph_native_partitioned_events_v2')
        self.assertIsNone(z['orbit_steps'])
        for (s,u,n,es),r in zip(rows[:20],ref['scenarios']):
            history=[s];events=dict(es)
            for t in range(n):
                u=events.get(t,u);s=pack(st,pure.invoke('step',{'s':unpack(st,s),'x':unpack(it,u)}).to_dict());history.append(s)
            self.assertEqual(r['last_state'],unpack(st,s))
            for j,k in enumerate(config['observe']):
                x=[v>>j&1 for v in history]
                self.assertEqual(r['observations'][k],{'count_true':sum(x),'first_true':next((i for i,b in enumerate(x) if b),None),'first_false':next((i for i,b in enumerate(x) if not b),None)})
        # Dense changes with many irrelevant or identical local inputs.
        s,u=123456789,0x12345678;es=[(t,(u^(t<<35))&((1<<41)-1)) for t in range(1,2000)]
        dense=cfg(p,[(s,u,2001,es)],(0,7,31,32,33,39,40,46))
        with BitSession(p,compiled=True) as sess:
            a=sess.run(dense);b=run(p,dense,executor='reference')
            self.assertEqual(a['scenarios'],b['scenarios']);self.assertTrue(a['selected_engines']['resident_compiled_reused'])
            d=a['execution_diagnostics'];self.assertEqual(d['modular_spans'],1);self.assertEqual(d['modular_events_coalesced'],len(es));self.assertEqual(d['finite_spans']+d['finite_events_coalesced'],3*(len(es)+1))
    def test_event_native_nontranslation_and_local_projection(self):
        # Existing modular bitwise word with an independent state-dependent
        # two-bit controller; event operations all handled analytically.
        text='*Word(a:B,b:B,c:B,d:B)\n*State(word:Word,mode:B,held:B)\n*Input(arg:Word,req:B,done:B,spare:B)\n>step(s:State,x:Input):State\n  _ >> State(Word((s.word.a!=x.arg.a),(s.word.b!=x.arg.b),(s.word.c!=x.arg.c),(s.word.d!=x.arg.d)),(s.held!=x.req),((s.mode|s.held)&(!x.done)))\n'
        p=prepare(parse_compilation_model(text),'step')
        self.assertIsNotNone(p.alu);self.assertEqual(p.alu.vectors[0]['operations'],('xor',));self.assertEqual(event_strategy(p),'partitioned-hybrid-events')
        rng=random.Random(12);rows=[(rng.randrange(64),rng.randrange(128),100000000-i,[(1,rng.randrange(128)),(7,rng.randrange(128)),(90000000,rng.randrange(128))]) for i in range(30)]
        c=cfg(p,rows,tuple(range(6)));self.assertEqual(run(p,c)['scenarios'],run(p,c,executor='compiled')['scenarios'])
    def test_standalone_mixed_event_compile_audit(self):
        src=ROOT/'examples/verified_mixed_alu_queue.glyph';p=prepare(mixed_model(),'step')
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'out';args=[str(src),'--function','step','--output',str(out)]
            self.assertEqual(compile_main(args+['--optimization','size']),0);self.assertEqual(compile_main(args+['--verify']),0)
            cert=json.loads((out/'certificate.json').read_text());self.assertEqual(cert['format'],'glyph.compiled-bit.v3');self.assertEqual(cert['native_plan']['total_table_rows'],2052)
            s,u,n=123456789,3,100000000;events=[(11,2**35|7),(20,2**32|9),(99999997,2**38|17)];bits=(0,31,33,39,40,46)
            line=[s,u,n,len(events),sum(1<<j for j in bits),*(v for e in events for v in e)]
            r=subprocess.run([str(out/'engine')],input=' '.join(map(str,line))+'\n',text=True,capture_output=True,check=True)
            with CompiledBitSession(p) as sess:
                end,obs=sess.run(s,u,n,events,bits)
            want=[end]
            for j in bits:
                o=obs[j];want.extend([o['count_true'],-1 if o['first_true'] is None else o['first_true'],-1 if o['first_false'] is None else o['first_false']])
            self.assertEqual(list(map(int,r.stdout.split())),want)
            cert['native_plan']['max_orbit_work']=99999999;(out/'certificate.json').write_text(json.dumps(cert))
            self.assertEqual(compile_main(args+['--verify']),2)
    def test_no_false_event_rejection_queue(self):
        p=prepare(parse_compilation_model((ROOT/'examples/verified_transaction_queue.glyph').read_text()),'step')
        c=cfg(p,[(0,1,100000000,[(1,3),(20,2),(1000000,1)])],tuple(range(7)))
        z=run(p,c,executor='compiled');self.assertEqual(z['scenarios'],run(p,c,executor='reference')['scenarios'])
        with CompiledBitSession(p) as sess:
            with self.assertRaises(ValueError):sess.run(0,0,10,[(5,1),(5,2)],[0])
            self.assertEqual(sess.run(127,7,0,[],[]),(127,{}))
