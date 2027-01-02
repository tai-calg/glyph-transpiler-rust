import json,random,subprocess,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,run,_tree,unpack,pack
from glyph.verified_bit_compiled import CompiledBitSession,render
from glyph.verified_bit_compile_cli import main
from glyph.verified_region import Unsupported
from scripts.generate_verified_nested_alu import source

class CompiledBit(unittest.TestCase):
    def test_exact_whole_native_vs_reference_and_standalone(self):
        text=source(8,4);p=prepare(parse_compilation_model(text),'step')
        st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);paths=['.'.join(k) for k in p.cert['state_leaves']]
        rng=random.Random(234);rows=[];expected=[];config=[]
        with CompiledBitSession(p) as sess:
            for i in range(120):
                n=100000000 if i%3==0 else rng.randrange(0,500);s=rng.randrange(512);u=rng.randrange(2048);es=[(n//2,rng.randrange(2048))] if n>=2 else [];bits=tuple(j for j in range(9) if rng.randrange(2))
                data={'format':'glyph.verified-bit.scenarios.v1','observe':[paths[j] for j in bits],'scenarios':[{'name':'s','ticks':n,'initial_state':unpack(st,s),'initial_input':unpack(it,u),'events':[{'tick':t,'input':unpack(it,x)} for t,x in es],'assertions':[]}]}
                z=run(p,data,executor='reference')['scenarios'][0];want=pack(st,z['last_state']),{j:z['observations'][paths[j]] for j in bits}
                self.assertEqual(sess.run(s,u,n,es,bits),want)
                rows.append(' '.join(map(str,[s,u,n,len(es),sum(1<<j for j in bits),*(x for e in es for x in e)])))
                flat=[want[0]]
                for j in bits:
                    a=want[1][j];flat.extend((a['count_true'],-1 if a['first_true'] is None else a['first_true'],-1 if a['first_false'] is None else a['first_false']))
                expected.append(flat)
            with self.assertRaises(ValueError):sess.run(0,0,1,[(1,0)],(0,))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/'s.glyph';src.write_text(text);out=root/'out'
            args=[str(src),'--function','step','--output',str(out)]
            self.assertEqual(main(args),0);self.assertEqual(main(args+['--verify']),0)
            r=subprocess.run([str(out/'engine')],input='\n'.join(rows)+'\n',capture_output=True,text=True,check=True)
            self.assertEqual([list(map(int,x.split())) for x in r.stdout.splitlines()],expected)
            for bad in ('-1 0 0 0 0','0 0 1 1 1 1 0','0 0 100000001 0 1','0 0 10 0 1024','0 0 10 0'):
                self.assertEqual(subprocess.run([str(out/'engine')],input=bad,text=True,capture_output=True).returncode,2)
            import hashlib
            c=json.loads((out/'certificate.json').read_text());original=(out/'engine').read_bytes()
            (out/'engine').write_bytes(original+b'forged')
            bad={**c,'executable_sha256':hashlib.sha256(original+b'forged').hexdigest()}
            (out/'certificate.json').write_text(json.dumps(bad));self.assertEqual(main(args+['--verify']),2)
            (out/'engine').write_bytes(original);(out/'certificate.json').write_text(json.dumps(c))
            c['partition_certificate']['orbit_shards']=[]
            (out/'certificate.json').write_text(json.dumps(c));self.assertEqual(main(args+['--verify']),2)
    def test_reject_coupling_and_large_width(self):
        t=source(8,4).replace('x.marker)','!s.flag)')
        with self.assertRaises(Unsupported):render(prepare(parse_compilation_model(t),'step'))
        with self.assertRaises(Unsupported):render(prepare(parse_compilation_model(source(64)),'step'))

    def test_typed_compiled_and_resident_integration(self):
        from glyph.verified_bit_portfolio import BitSession
        p=prepare(parse_compilation_model(source(8,4)),'step')
        st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves'])
        c={'format':'glyph.verified-bit.scenarios.v1','observe':['word.p0.q0','flag'],'scenarios':[{'name':'long','ticks':100000000,'initial_state':unpack(st,169),'initial_input':unpack(it,13),'events':[{'tick':300,'input':unpack(it,1291)}],'assertions':[]}]}
        ref=run(p,c,executor='reference')
        g=run(p,c,executor='compiled');self.assertTrue(g['selected_engines']['whole_compiled']);self.assertEqual(g['scenarios'],ref['scenarios'])
        with BitSession(p,compiled=True) as s:
            g=s.run(c);self.assertTrue(g['selected_engines']['resident_compiled_reused']);self.assertEqual(g['build_ms'],0.)
            self.assertEqual(g['scenarios'],ref['scenarios'])

    def test_bitwise_and_uint64_boundary_compiled(self):
        from glyph.verified_alu_sim import final_vector,bit_stats
        for op,symbol in (('xor','!='),('and','&'),('or','|')):
            fields=','.join(f'q{i}:B' for i in range(4));expr=','.join(f'(s.word.q{i}{symbol}x.arg.q{i})' for i in range(4))
            text=f'*Word({fields})\n*State(word:Word,flag:B)\n*Input(arg:Word,marker:B)\n>step(s:State,x:Input):State\n  _ >> State(Word({expr}),(x.marker!=x.arg.q0))\n'
            p=prepare(parse_compilation_model(text),'step');self.assertEqual(p.alu.vectors[0]['operations'],(op,))
            with CompiledBitSession(p) as sess:
                for s in (0,5,15,31):
                    for u in (0,3,13,31):
                        n=100000000
                        want=final_vector(n,s&15,u&15,op,4)|((((u>>4)&1)^(u&1))<<4)
                        end,obs=sess.run(s,u,n,[],range(5));self.assertEqual(end,want)
                        for j in range(4):
                            c,on,off=bit_stats(n,s&15,u&15,j,op,4);b=s>>j&1
                            self.assertEqual(obs[j],{'count_true':c+b,'first_true':0 if b else on,'first_false':0 if not b else off})
        text=source(64).split('>step(')[0].replace('*State(word:Word,flag:B)','*State(word:Word)').replace('*Input(arg:Word,sel:B,keep:B,marker:B)','*Input(arg:Word)')+'>step(s:State,x:Input):State\n  _ >> State(aword(s.word,x.arg))\n'
        p=prepare(parse_compilation_model(text),'step');self.assertEqual(p.alu.vectors[0]['width'],64)
        with CompiledBitSession(p) as sess:
            for s,a in ((2**64-1,1),(2**64-1,2**64-1),(0,2**63),(2**63,0)):
                n=100000000;end,obs=sess.run(s,a,n,[],(0,31,63))
                self.assertEqual(end,(s+n*a)%(1<<64))
                for j in (0,31,63):
                    c,on,off=bit_stats(n,s,a,j,'add',64);b=s>>j&1
                    self.assertEqual(obs[j],{'count_true':c+b,'first_true':0 if b else on,'first_false':0 if not b else off})

    def test_size_optimization_independent_rebuild(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/'s.glyph';src.write_text(source(8,4));out=root/'out'
            args=[str(src),'--function','step','--output',str(out)]
            self.assertEqual(main(args+['--optimization','size']),0)
            self.assertEqual(main(args+['--verify']),0)
            self.assertEqual(main(args+['--verify','--optimization','speed']),2)
            self.assertEqual(subprocess.run([str(out/'engine')],input='0 1 100000000 0 1',text=True,capture_output=True,check=True).stdout,'0 50000000 1 0\n')
