"""No backend hints in requested observation contract; independent AST inference."""
import copy,json,shutil,subprocess,tempfile,unittest,hashlib
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_auto_verify import verify,resolve
from test_verified_native_region_frontend import generated
from test_verified_native_island import wrap
import test_verified_native_multi_frontend as fixture

def auto(explicit):
    if 'components' in explicit:
        obs={'components':{k:{'queries':v['queries']} for k,v in explicit['components'].items()}}
    else:obs={'queries':explicit.get('queries',[])}
    return {'format':'glyph.verified-auto.scenarios.v1','observations':obs,'scenarios':explicit['scenarios']}

class AutoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20/OpenSSL')
        cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name);cls.compiler=cls.root/'compiler';build(cls.compiler)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def invoke(self,raw,spec,tag,island=False,expected=None):
        s=self.root/(tag+'.glyph');s.write_text(raw);q=self.root/(tag+'.json');q.write_text(json.dumps(spec));out=self.root/tag
        args=[str(self.compiler),'--source',str(s),'--function','step','--spec',str(q),'--output-dir',str(out)]
        if island:args+=['--pure-island','yes']
        p=subprocess.run(args,capture_output=True,text=True)
        if expected is not None:self.assertEqual(p.returncode,expected,p.stderr)
        else:self.assertIn(p.returncode,(0,1),p.stderr)
        if p.returncode==2:self.assertFalse(out.exists());return None
        return out
    def compare(self,raw,explicit,tag,island=False):
        request=auto(explicit);a=self.invoke(raw,request,tag,island=island);b=self.invoke(raw,explicit,tag+'-explicit',island=island)
        contract=json.loads((a/'resolved-contract').read_text());projection=(a/'island-source').read_text() if island else None
        v=verify(raw,'step',request,contract,(a/'plan').read_bytes(),projected=projection);self.assertTrue(v['verified'])
        for f in ('plan','packet','result'):self.assertEqual((a/f).read_bytes(),(b/f).read_bytes(),f)
        cert=json.loads((a/'certificate').read_text());self.assertEqual(cert['resolved_observation_contract'],contract);self.assertEqual(cert['requested_spec_sha256'],hashlib.sha256(json.dumps(request).encode()).hexdigest())
        self.assertEqual(json.loads((a/'report').read_text()),json.loads((b/'report').read_text()))
        bad=copy.deepcopy(contract);bad['format']='wrong'
        with self.assertRaisesRegex(ValueError,'resolved contract'):verify(raw,'step',request,bad,(a/'plan').read_bytes(),projected=projection)
    def test_automatic_all_engines(self):
        for w in (8,32,64):
            for rel in (False,True):
                raw,cfg=generated(w,rel);cfg['scenarios']=cfg['scenarios'][:4]
                self.compare(raw,cfg,f'region-{w}-{rel}')
                if w==64:self.compare(wrap(raw,'State'),cfg,f'island-region-{rel}',True)
        raw,cfg=fixture.NativeFrontendTests.generated(None,7,3);cfg['scenarios']=cfg['scenarios'][:4]
        self.compare(raw,cfg,'multi');self.compare(wrap(raw,'Top'),cfg,'island-multi',True)
        # Compact repeated input: the same observation contract, no new
        # backend label or implicit trajectory approximation.
        raw,cfg=generated(16,False)
        first=cfg['scenarios'][0];period={'format':'glyph.verified-region.periodic.v1','queries':cfg['queries'],'scenarios':[{'name':'period','initial_state':first['initial_state'],'spans':[{'duration':5,'input':first['initial_input']}],'repeats':200,'assertions':[]}]}
        self.compare(raw,period,'periodic')
    def test_no_guessing_or_degraded_proof(self):
        r,cfg=generated(32,False);cfg['scenarios']=cfg['scenarios'][:2];q=auto(cfg)
        bad=copy.deepcopy(q);bad['observations']={'components':{}}
        self.invoke(r,bad,'wrong-observation',expected=2)
        bad=copy.deepcopy(q);bad['scenarios'][1]['spans']=[]
        self.invoke(r,bad,'mixed',expected=2)
        self.invoke(r.replace('5>s.a','s.a>=0'),q,'overflow',expected=2)
        r,cfg=fixture.NativeFrontendTests.generated(None,7,3);cfg['scenarios']=cfg['scenarios'][:2];q=auto(cfg)
        bad=copy.deepcopy(q);k=next(iter(bad['observations']['components']));bad['observations']['components'][k]['backend']='finite'
        self.invoke(r,bad,'hint',expected=2)
        self.invoke(r.replace('s.x0!=s.x3','s.x0&s.x3'),q,'nonaffine',expected=2)
if __name__=='__main__':unittest.main()
