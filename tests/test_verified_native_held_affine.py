"""Direct held Boolean product and independent finite/affine components."""
import copy
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_multi_control import prepare_multi,run_multi
from glyph.verified_native_auto_verify import resolve,verify as verify_auto
from glyph.verified_native_direct_cli import build
from glyph.verified_native_multi_verify import verify as verify_multi
import test_verified_native_multi_frontend as fixture

def make(width,empty=False,constructor=False,dependent=False):
    raw,cfg=fixture.NativeFrontendTests.generated(None,width,width//2)
    raw=raw.replace('*In(control:CI,ext:Ext)','*In(control:CI,drive:DI)')
    direct='fd(s.d,x.drive),fd(s.e,x.drive)'
    expanded='fd(s.d,DI(x.drive.enable,x.drive.inject,x.drive.mix)),fd(s.e,DI(x.drive.enable,x.drive.inject,x.drive.mix))'
    mixed='fd(s.d,DI(s.r.gate&x.drive.enable,x.drive.inject,x.drive.mix)),fd(s.e,x.drive)'
    raw=raw[:raw.index('>step')]+'>step(s:Top,x:In):Top=Top(fa(s.r,x.control),fb(s.k,x.control),'+(mixed if dependent else expanded if constructor else direct)+')\n'
    for row in cfg['scenarios']:
        u=row['initial_input'];old=u.pop('ext');u['drive']={'enable':True,**old}
        for e in row['events']:
            x=e['set'];old=x.pop('ext',{});x['drive']={'enable':bool(e['tick']%2),**old}
    if empty:
        for k in ('d','e'):
            cfg['components'][k]['queries']=[]
        for row in cfg['scenarios']:
            row['assertions']['d']=[];row['assertions']['e']=[]
    return raw,cfg

def auto(cfg):
    return {'format':'glyph.verified-auto.scenarios.v1','observations':{'components':{k:{'queries':v['queries']} for k,v in cfg['components'].items()}},'scenarios':cfg['scenarios']}

class HeldAffineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++ OpenSSL')
        cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name)
        cls.compiler=cls.root/'compiler';build(cls.compiler,jobs=4)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def call(self,raw,cfg,tag,expected=None):
        d=self.root/tag;s=d.with_suffix('.glyph');q=d.with_suffix('.json')
        s.write_text(raw);q.write_text(json.dumps(cfg))
        proc=subprocess.run([str(self.compiler),'--source',str(s),'--spec',str(q),'--function','step','--output-dir',str(d)],capture_output=True,text=True)
        if expected is not None:self.assertEqual(proc.returncode,expected,proc.stderr)
        else:self.assertIn(proc.returncode,(0,1),proc.stderr)
        if proc.returncode==2:self.assertFalse(d.exists());return None
        return d
    def check_reference(self,raw,cfg,output):
        independent=verify_multi(raw,'step',cfg['components'],(output/'plan').read_bytes())
        self.assertTrue(independent['verified'])
        model=parse_compilation_model(raw,'<direct held independent>')
        result=run_multi(prepare_multi(model,'step',cfg['components']),cfg)
        report=json.loads((output/'report').read_text())
        self.assertEqual(result['all_pass'],report['all_pass'])
        for a,b in zip(report['scenarios'],result['scenarios']):
            for k in ('name','ticks','last_state','assertions'):self.assertEqual(a[k],b[k])
            for k,v in b['observations'].items():
                av=copy.deepcopy(a['observations'][k])
                if 'queries' not in v and av.get('queries')=={}:av.pop('queries')
                self.assertEqual(av,json.loads(json.dumps(v)))
    def test_independent_direct_and_auto_across_widths(self):
        for width in (3,7,13,31,63):
            raw,cfg=make(width,empty=width>=13)
            requested=auto(cfg);resolved,contract=resolve(raw,'step',requested)
            self.assertEqual(resolved,cfg)
            a=self.call(raw,cfg,f'explicit-{width}');b=self.call(raw,requested,f'auto-{width}')
            self.assertEqual(json.loads((b/'resolved-contract').read_text()),contract)
            self.assertTrue(verify_auto(raw,'step',requested,contract,(b/'plan').read_bytes())['verified'])
            for k in ('plan','packet','result','report'):self.assertEqual((a/k).read_bytes(),(b/k).read_bytes())
            self.check_reference(raw,cfg,a)
            expanded,_=make(width,empty=width>=13,constructor=True)
            x=self.call(expanded,cfg,f'constructor-{width}')
            self.check_reference(expanded,cfg,x)
            self.assertEqual((a/'result').read_bytes()[32:],(x/'result').read_bytes()[32:])
            self.assertEqual(json.loads((a/'report').read_text())['scenarios'],json.loads((x/'report').read_text())['scenarios'])
    def test_mixed_and_rejection(self):
        raw,cfg=make(13,dependent=True);a=self.call(raw,auto(cfg),'mixed')
        self.check_reference(raw,cfg,a)
        raw,cfg=make(13);bad=auto(cfg);bad['observations']['components']['d']['queries'].append({'name':'wrong','terms':[{'field':'x0','value':True},{'field':'x1','value':False}]})
        self.call(raw,bad,'wrong-mixed-query',expected=2)
        self.call(raw.replace('s.x0!=s.x6','s.x0&s.x6'),auto(cfg),'nonaffine',expected=2)
        self.call(raw.replace('*In(control:CI,drive:DI)','*In(control:CI,drive:DI,unused:Ext)'),auto(cfg),'unused-input',expected=2)

if __name__=='__main__':unittest.main()
