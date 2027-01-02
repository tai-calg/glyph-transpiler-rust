"""Within-source proof reuse and exact runtime transition sharing."""
import copy,json,random,shutil,subprocess,tempfile,unittest
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_multi_verify import verify
from glyph.verified_multi_control import prepare_multi,run_multi
from glyph.assembly_frontend import parse_compilation_model
import test_verified_native_multi_frontend as fixture

class NativeReuseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20/OpenSSL')
        cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name);cls.compiler=cls.root/'compiler';build(cls.compiler)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def test_shared_and_unshared_transitions(self):
        raw,cfg=fixture.NativeFrontendTests.generated(None,7,3)
        raw=raw.replace('*Top(r:RA,k:RB,d:D,e:D)','*Top(r:RA,k:RB,d:D,e:D,r2:RA,d2:D,d3:D,d4:D)')
        lines=raw.splitlines()
        for j,line in enumerate(lines):
            if line.startswith('>step('):
                lines[j]=line[:-1]+',fa(s.r2,x.control),fd(s.d2,DI(s.r.gate&!x.control.hold,x.ext.inject,s.k.gate|x.ext.mix)),fd(s.d3,DI(s.k.gate,x.ext.mix,x.control.reset)),fd(s.d4,DI(s.r2.gate,!x.ext.inject,s.k.gate)))'
        raw='\n'.join(lines)+'\n'
        for k,base in [('r2','r'),('d2','d'),('d3','e'),('d4','d')]:cfg['components'][k]=copy.deepcopy(cfg['components'][base])
        cfg['components']['d2']['queries']=[{'name':'other','fields':['x1','x3','x6'],'value':False}]
        rng=random.Random(184)
        cfg['scenarios']=cfg['scenarios'][:4]
        for i,s in enumerate(cfg['scenarios']):
            s['initial_state']['r2']={'mode':'Blue','gate':bool(i&1)}
            for k in ('d2','d3','d4'):s['initial_state'][k]={f'x{j}':bool(rng.getrandbits(1)) for j in range(7)}
            for k in ('r2','d2','d3','d4'):s['assertions'][k]=[]
        dense=copy.deepcopy(cfg['scenarios'][3]);dense['name']='crowded';dense['ticks']=8192;dense['events']=[]
        for i,t in enumerate(range(0,8192,4)):
            dense['events'].append({'tick':t,'set':{'control':{'reset':i%17==0,'hold':i%7==0},'ext':{'inject':bool(i&1),'mix':bool(i&2)}}})
        cfg['scenarios'].append(dense)
        long=copy.deepcopy(cfg['scenarios'][3]);long['name']='long';long['ticks']=100_000;long['events']=[];cfg['scenarios'].append(long)
        s=self.root/'source.glyph';s.write_text(raw);q=self.root/'spec.json';q.write_text(json.dumps(cfg));out=self.root/'out'
        p=subprocess.run([str(self.compiler),'--source',str(s),'--spec',str(q),'--function','step','--output-dir',str(out)],capture_output=True,text=True)
        self.assertIn(p.returncode,(0,1),p.stderr)
        self.assertTrue(verify(raw,'step',cfg['components'],(out/'plan').read_bytes())['verified'])
        ref=run_multi(prepare_multi(parse_compilation_model(raw,'<reuse independent>'),'step',cfg['components']),cfg)
        r=json.loads((out/'report').read_text());self.assertEqual(r['all_pass'],ref['all_pass'])
        for a,b in zip(r['scenarios'],ref['scenarios']):
            for k in ('name','ticks','last_state','assertions'):self.assertEqual(a[k],b[k])
            for k,v in b['observations'].items():
                av=copy.deepcopy(a['observations'][k])
                if 'queries' not in v and av.get('queries')=={}:av.pop('queries')
                self.assertEqual(av,json.loads(json.dumps(v)))
        cert=json.loads((out/'certificate').read_text())
        self.assertEqual(cert['runtime_portfolio'],'exact-shared-affine')
        self.assertGreater(cert['reused_finite_rows'],0)
        self.assertEqual(cert['reused_affine_input_modes'],32) # five instances, 8 modes each, first proof once
        # Two of five have identical wiring; d4 differs, d/e differ.
        self.assertGreater(cert['reused_wire_action_rows'],0)
        self.assertLess(cert['reused_wire_action_rows'],4*96*16)
    def test_unshared_uses_unchanged_baseline(self):
        raw,cfg=fixture.NativeFrontendTests.generated(None,7,3);cfg['scenarios']=cfg['scenarios'][:4]
        source=self.root/'no-sharing.glyph';source.write_text(raw);spec=self.root/'no-sharing.json';spec.write_text(json.dumps(cfg));out=self.root/'no-sharing'
        p=subprocess.run([str(self.compiler),'--source',str(source),'--spec',str(spec),'--function','step','--output-dir',str(out)],capture_output=True,text=True)
        self.assertIn(p.returncode,(0,1),p.stderr)
        cert=json.loads((out/'certificate').read_text())
        self.assertEqual(cert['reused_affine_input_modes'],8)
        self.assertEqual(cert['reused_wire_action_rows'],0)
        self.assertEqual(cert['runtime_portfolio'],'unchanged-baseline-affine')
        self.assertTrue(verify(raw,'step',cfg['components'],(out/'plan').read_bytes())['verified'])
if __name__=='__main__':unittest.main()
