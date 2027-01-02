"""Bitset wire proof covers all power-of-two external domains and old-state values."""
import copy,json,shutil,subprocess,tempfile,unittest
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_multi_verify import verify
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_multi_control import prepare_multi,run_multi
import test_verified_native_multi_frontend as fixture

def domain(bits,complex_leaf=False):
    raw,cfg=fixture.NativeFrontendTests.generated(None,7,3)
    raw=raw.replace('*Ext(inject:B,mix:B)','*Ext('+','.join(f'in{j}:B' for j in range(bits))+')') if bits else raw.replace('*Ext(inject:B,mix:B)\n','')
    if not bits:raw=raw.replace('*In(control:CI,ext:Ext)','*In(control:CI)')
    fold='false' if not bits else 'x.ext.in0'
    for j in range(1,bits):fold=f'({fold}!=x.ext.in{j})'
    last='true' if not bits else f'!x.ext.in{bits-1}'
    lines=raw.splitlines()
    for j,ln in enumerate(lines):
        if ln.startswith('>step('):
            lines[j]=f'>step(s:Top,x:In):Top=Top(fa(s.r,x.control),fb(s.k,x.control),fd(s.d,DI(s.r.gate&!s.k.gate,{fold},s.k.gate|{last})),fd(s.e,DI(s.k.gate,s.r.gate=={last},s.r.gate!=s.k.gate)))'
    raw='\n'.join(lines)+'\n'
    if complex_leaf:raw=raw.replace('RA(Red,true)','RA(RA(Red,true).mode,true)')
    for i,s in enumerate(cfg['scenarios']):
        if bits:s['initial_input']['ext']={f'in{j}':bool((i+j)&1) for j in range(bits)}
        else:s['initial_input'].pop('ext')
        for k,event in enumerate(s['events']):
            if 'ext' in event['set']:
                if bits:event['set']['ext']={f'in{j}':bool((k+j+1)&1) for j in range(bits)}
                else:event['set'].pop('ext')
    cfg['scenarios']=cfg['scenarios'][:4]
    return raw,cfg

class WireTruthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20/OpenSSL')
        cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name);cls.compiler=cls.root/'compiler';build(cls.compiler)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def compare(self,bits,complex_leaf=False):
        raw,cfg=domain(bits,complex_leaf);name=f'{bits}-{complex_leaf}';source=self.root/(name+'.glyph');source.write_text(raw);spec=self.root/(name+'.json');spec.write_text(json.dumps(cfg));out=self.root/name
        p=subprocess.run([str(self.compiler),'--source',str(source),'--function','step','--spec',str(spec),'--output-dir',str(out)],capture_output=True,text=True)
        self.assertIn(p.returncode,(0,1),p.stderr)
        self.assertTrue(verify(raw,'step',cfg['components'],(out/'plan').read_bytes())['verified'])
        ref=run_multi(prepare_multi(parse_compilation_model(raw,'<wire independent>'),'step',cfg['components']),cfg)
        r=json.loads((out/'report').read_text());self.assertEqual(r['all_pass'],ref['all_pass'])
        for a,b in zip(r['scenarios'],ref['scenarios']):
            for k in ('name','ticks','last_state','assertions'):self.assertEqual(a[k],b[k])
            for k,v in b['observations'].items():
                av=copy.deepcopy(a['observations'][k])
                if 'queries' not in v and av.get('queries')=={}:av.pop('queries')
                self.assertEqual(av,json.loads(json.dumps(v)))
    def test_full_external_bitset_domain(self):
        for n in (0,1,5,6,7,8):self.compare(n)
    def test_non_scalar_leaf_shape_fallback(self):
        self.compare(2,True)
if __name__=='__main__':unittest.main()
