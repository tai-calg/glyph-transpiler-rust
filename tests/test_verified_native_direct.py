"""Linked runtime namespace isolation and independent source/reference checks."""
import copy,json,shutil,subprocess,tempfile,unittest
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_region_cli import verify as verify_region
from glyph.verified_native_multi_verify import verify as verify_multi
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_multi_control import prepare_multi,run_multi
from glyph.verified_sim_cli import batch
from test_verified_native_region_frontend import generated
import test_verified_native_multi_frontend as multi_fixture

class DirectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20 OpenSSL')
        cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name);cls.compiler=cls.root/'compiler';build(cls.compiler)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def invoke(self,raw,cfg,tag,expected=None):
        s=self.root/(tag+'.glyph');c=self.root/(tag+'.json');out=self.root/tag;s.write_text(raw);c.write_text(json.dumps(cfg))
        r=subprocess.run([str(self.compiler),'--source',str(s),'--spec',str(c),'--function','step','--output-dir',str(out)],capture_output=True,text=True)
        if expected is not None:self.assertEqual(r.returncode,expected,r.stderr)
        else:self.assertIn(r.returncode,(0,1),r.stderr)
        if r.returncode==2:self.assertFalse(out.exists());return None,None
        self.assertFalse((out/'program').exists())
        report=json.loads((out/'report').read_text());self.assertEqual(r.returncode,0 if report['all_pass'] else 1);return out,report
    def test_regions_and_multi_independent(self):
        for rel in (False,True):
            raw,cfg=generated(32,rel);cfg['scenarios']=cfg['scenarios'][:4]
            out,r=self.invoke(raw,cfg,'region'+str(rel))
            p,v=verify_region(raw,'step',cfg['queries'],(out/'plan').read_bytes());self.assertTrue(v['verified'])
            ref=batch(p,cfg,None,None,'tick',reference=True)
            for a,b in zip(r['scenarios'],ref['scenarios']):
                for k in ('name','ticks','counts','first_tick','last_state','queries','assertions'):self.assertEqual(a[k],b[k])
            self.assertEqual(r['route'],'relational-region' if rel else 'unsigned-region')
        raw,cfg=multi_fixture.NativeFrontendTests.generated(None,3,1);cfg['scenarios']=cfg['scenarios'][:4]
        out,r=self.invoke(raw,cfg,'multi')
        self.assertTrue(verify_multi(raw,'step',cfg['components'],(out/'plan').read_bytes())['verified'])
        ref=run_multi(prepare_multi(parse_compilation_model(raw,'<independent>'),'step',cfg['components']),cfg)
        for a,b in zip(r['scenarios'],ref['scenarios']):
            for k in ('name','ticks','last_state','assertions'):self.assertEqual(a[k],b[k])
            for k,v in b['observations'].items():
                av=copy.deepcopy(a['observations'][k])
                if 'queries' not in v and av.get('queries')=={}:av.pop('queries')
                self.assertEqual(av,json.loads(json.dumps(v)))
        self.assertEqual(r['route'],'finite-affine')
    def test_no_publication_on_invalid(self):
        raw,cfg=generated(32,False)
        self.invoke(raw.replace('5>s.a','s.a>=0'),cfg,'overflow',2)
        cfg['format']='unknown';self.invoke(raw,cfg,'format',2)
        raw,cfg=multi_fixture.NativeFrontendTests.generated(None,7,3);self.invoke(raw.replace('s.x0!=s.x3','s.x0&s.x3'),cfg,'nonaffine',2)
