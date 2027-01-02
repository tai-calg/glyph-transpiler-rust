"""Independent exact proof reconstruction + fresh native source-to-answer."""
from __future__ import annotations
import copy,hashlib,json,random,shutil,struct,subprocess,tempfile,unittest
from pathlib import Path
from glyph.verified_native_multi_cli import build
from glyph.verified_aot_template_cli import build_template,compile_run
from glyph.verified_native_multi_verify import verify,split_artifact
from glyph.verified_aot_wire import MULTI_HEADER,MULTI_MAGIC

ROOT=Path(__file__).resolve().parents[1]
class NativeFrontendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20 and OpenSSL SHA required')
        cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name)
        cls.compiler=cls.root/'compiler';build(cls.compiler)
        cls.template=cls.root/'template';info=build_template('multi',cls.template);cls.pin=info['sha256']
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def invoke(self,source,spec,dest,pin=None):
        return subprocess.run([str(self.compiler),'--source',str(source),'--spec',str(spec),'--function','step','--template',str(self.template),'--template-sha256',pin or self.pin,'--output-dir',str(dest)],capture_output=True,text=True)
    def compare(self,source,spec,tag):
        raw=source.read_text();cfg=json.loads(spec.read_text());out=self.root/(tag+'-native');got=self.invoke(source,spec,out)
        self.assertIn(got.returncode,(0,1),got.stderr)
        cert=verify(raw,'step',cfg['components'],(out/'plan').read_bytes())
        self.assertTrue(cert['verified'])
        fused=json.loads((out/'verify.json').read_text())
        self.assertEqual(fused['verification_execution'],'fused-run')
        explicit=json.loads(subprocess.run([str(out/'program'),'--verify-plan'],check=True,capture_output=True,text=True).stdout)
        self.assertEqual(fused['plan_sha256'],explicit['plan_sha256'])
        self.assertTrue(explicit['verified_native_structure'])

        old=self.root/(tag+'-python');old.mkdir()
        paths={k:old/k for k in ('program','plan','certificate','packet','result','report')}
        ref=compile_run('multi',source,spec,'step',self.template,self.pin,paths)
        self.assertEqual(got.returncode,0 if ref['all_pass'] else 1)
        # Native and Python proof fingerprints intentionally differ. Every
        # typed input byte and every measured output byte after the proof
        # identity must be identical, not approximate.
        self.assertEqual((out/'packet').read_bytes()[32:],paths['packet'].read_bytes()[32:])
        self.assertEqual((out/'result').read_bytes()[32:],paths['result'].read_bytes()[32:])
        nr=json.loads((out/'report').read_text());pr=json.loads(paths['report'].read_text());self.assertEqual(nr['all_pass'],pr['all_pass'])
        for a,b in zip(nr['scenarios'],pr['scenarios']):
            self.assertEqual((a['name'],a['ticks'],a['last_state'],a['assertions']),(b['name'],b['ticks'],b['last_state'],b['assertions']))
            for k,v in b['observations'].items():
                av=copy.deepcopy(a['observations'][k])
                if 'queries' not in v and av.get('queries')=={}:av.pop('queries')
                self.assertEqual(av,v)
        return out
    def generated(self,n,tap):
        st=','.join(f'x{i}:B' for i in range(n))
        nxt=','.join([f's.x{i}' for i in range(1,n)]+[f'((s.x0!=s.x{tap})!=x.inject)!=x.mix'])
        raw='\n'.join([
            '+P=Red|Blue','+Q=Small|Medium|Large','*RA(mode:P,gate:B)','*RB(mode:Q,gate:B)','*CI(reset:B,hold:B)',
            '>fa(s:RA,x:CI):RA','  x.reset >> RA(Red,true)','  x.hold >> s','  s.mode==Red >> RA(Blue,false)','  _ >> RA(Red,true)',
            '>fb(s:RB,x:CI):RB','  x.reset >> RB(Small,false)','  x.hold >> s','  s.mode==Small >> RB(Medium,true)','  s.mode==Medium >> RB(Large,false)','  _ >> RB(Small,false)',
            '*D('+st+')','*DI(enable:B,inject:B,mix:B)','*Ext(inject:B,mix:B)',
            '>fd(s:D,x:DI):D','  x.enable >> D('+nxt+')','  _ >> s',
            '*Top(r:RA,k:RB,d:D,e:D)','*In(control:CI,ext:Ext)',
            '>step(s:Top,x:In):Top=Top(fa(s.r,x.control),fb(s.k,x.control),fd(s.d,DI(s.r.gate&!x.control.hold,x.ext.inject,s.k.gate|x.ext.mix)),fd(s.e,DI(s.k.gate,x.ext.mix,x.control.reset)))',''])
        comps={'r':{'backend':'finite','queries':[{'name':'pair','terms':[{'field':'mode','value':'Red'},{'field':'gate','value':True}]}]},'k':{'backend':'finite','queries':[]},'d':{'backend':'affine','queries':[{'name':'parity','fields':['x0',f'x{n-1}'],'value':True}]},'e':{'backend':'affine','queries':[{'name':'head','fields':['x0'],'value':False}]}}
        rng=random.Random(n*100+tap)
        scenarios=[]
        for i,ticks in enumerate((0,1,17,121,10000,100000)):
            state={'r':{'mode':rng.choice(('Red','Blue')),'gate':bool(rng.randrange(2))},'k':{'mode':rng.choice(('Small','Medium','Large')),'gate':bool(rng.randrange(2))},'d':{f'x{j}':bool(rng.randrange(2)) for j in range(n)},'e':{f'x{j}':bool(rng.randrange(2)) for j in range(n)}}
            initial={'control':{'reset':False,'hold':False},'ext':{'inject':False,'mix':True}}
            events=[]
            if ticks>3:
                events=[{'tick':0,'set':{'control':{'reset':True}}},{'tick':1,'set':{'control':{'reset':False,'hold':True},'ext':{'inject':True,'mix':False}}},{'tick':ticks//2,'set':{'control':{'hold':False}}}]
            assertions={'r':[],'k':[],'d':[],'e':[]}
            if i==0:assertions['r']=[{'name':'zero final','kind':'final','field':'mode','value':state['r']['mode']}]
            if i==1:assertions['e']=[{'name':'observed','kind':'query_eventually','query':'head'}]
            scenarios.append({'name':f's{i}','ticks':ticks,'initial_state':state,'initial_input':initial,'events':events,'assertions':assertions})
        return raw,{'format':'glyph.verified-multi-control.scenarios.v1','components':comps,'scenarios':scenarios}
    def test_existing_and_varied_sources(self):
        self.compare(ROOT/'examples/verified_multi_control.glyph',ROOT/'examples/verified_multi_control_scenarios.json','existing')
        for n in (3,7,13,31,63):
            raw,cfg=self.generated(n,n//2);source=self.root/f's{n}.glyph';spec=self.root/f's{n}.json';source.write_text(raw);spec.write_text(json.dumps(cfg))
            self.compare(source,spec,f'width{n}')
    def test_rejections_and_false_assertion(self):
        raw,cfg=self.generated(7,3);source=self.root/'neg.glyph';spec=self.root/'neg.json';source.write_text(raw);spec.write_text(json.dumps(cfg))
        out=self.root/'neg-known';p=self.invoke(source,spec,out);self.assertIn(p.returncode,(0,1),p.stderr)
        for i,bad in enumerate([
            raw.replace('s.x0!=s.x3','s.x0&s.x3'),  # nonlinear state product
            raw.replace('s.d,DI(s.r.gate','s.e,DI(s.r.gate'), # wrong old state
            raw.replace('s.r.gate&!x.control.hold','s.d.x0&!x.control.hold'), # feedback
            raw.replace('  _ >> s\n*Top','  _ >> RA(Red,true)\n*Top'), # wrong inactive branch type
            raw+'!effect(s:D):D\n',raw+'@X=1\n',raw.replace('  _ >> s\n*Top','  _ >> s\n  _ >> s\n*Top')
        ]):
            source.write_text(bad);dest=self.root/f'bad-src-{i}';p=self.invoke(source,spec,dest);self.assertEqual(p.returncode,2,(i,p.stdout,p.stderr));self.assertFalse(dest.exists())
        source.write_text(raw)
        for i,modify in enumerate(('patch','query','duplicate','type','empty')):
            bad=copy.deepcopy(cfg)
            if modify=='patch':bad['scenarios'][2]['events'][0]['set']={'ext':{'unknown':True}}
            elif modify=='query':bad['components']['d']['queries'][0]['fields']=['unknown']
            elif modify=='type':bad['scenarios'][0]['initial_state']['r']['gate']=1
            elif modify=='empty':bad['scenarios'][2]['events'][0]['set']={}
            text=json.dumps(bad)
            if modify=='duplicate':text=text.replace('"format":','"format":"invalid","format":',1)
            spec.write_text(text);dest=self.root/f'bad-cfg-{i}';p=self.invoke(source,spec,dest);self.assertEqual(p.returncode,2,(modify,p.stdout,p.stderr));self.assertFalse(dest.exists())
        spec.write_text(json.dumps(cfg));dest=self.root/'bad-pin';p=self.invoke(source,spec,dest,'0'*64);self.assertEqual(p.returncode,2);self.assertFalse(dest.exists())
        p=self.invoke(source,spec,out);self.assertEqual(p.returncode,2);self.assertTrue((out/'plan').is_file())
        # A packet/plan with syntactically correct, recomputed proof identity
        # but wrong GF(2) action must fail independent source verification.
        blob=(out/'plan').read_bytes();fp,sha,orig,w,d=split_artifact(blob);w=list(w);w[-1]^=1
        fn=b'step';contract=json.dumps(cfg['components'],sort_keys=True,separators=(',',':')).encode();u=lambda n:struct.pack('<Q',n);payload=struct.pack('<'+'Q'*(len(w)+len(d)),*w,*d)
        altered_fp=hashlib.sha256(b'glyph.native-standalone-multi.v1'+sha+u(len(fn))+fn+u(len(contract))+contract+u(len(w))+u(len(d))+payload).digest()
        altered=MULTI_HEADER.pack(MULTI_MAGIC,altered_fp,sha,orig,len(w),len(d))+payload
        with self.assertRaisesRegex(ValueError,'does not reconstruct'):verify(raw,'step',cfg['components'],altered)
        # False assertion is reported as 1; no assertion is silently skipped.
        cfg['scenarios'][0]['assertions']['r'][0]['value']='Blue' if cfg['scenarios'][0]['initial_state']['r']['mode']=='Red' else 'Red'
        spec.write_text(json.dumps(cfg));p=self.invoke(source,spec,self.root/'false-assert');self.assertEqual(p.returncode,1,p.stderr);self.assertFalse(json.loads((self.root/'false-assert'/'report').read_text())['all_pass'])
