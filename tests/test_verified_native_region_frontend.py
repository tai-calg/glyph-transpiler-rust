"""Full independent Python source proof plus native input/output equivalence."""
import copy,hashlib,json,random,shutil,struct,subprocess,tempfile,unittest
from pathlib import Path
from glyph.verified_native_region_cli import build,verify
from glyph.verified_aot_template_cli import build_template,compile_run
from glyph.verified_aot_wire import REGION_HEADER,REGION_MAGIC

ROOT=Path(__file__).resolve().parents[1]
def strip_fingerprints(blob):
    # Only framed identity fields differ; every remaining byte is compared.
    b=bytearray(blob);b[8:40]=bytes(32);n=struct.unpack_from('<Q',b,40)[0];pos=48
    for _ in range(n):
        length=struct.unpack_from('<Q',b,pos)[0];pos+=8
        assert length>=40 and pos+length<=len(b)
        b[pos+8:pos+40]=bytes(32);pos+=length
    assert pos==len(b);return bytes(b)

def generated(width,rel,reverse=False):
    maxv=(1<<width)-1
    s=f'''+Mode=Idle|Work|Done
+Signal=Hold|Run|Reset
*State(mode:Mode,a:u{width},b:u{width},c:u{width})
*Input(x:Signal,enable:B)
>step(s:State,i:Input):State
  i.x==Reset >> State(Idle,0,1,{maxv})
  s.mode==Idle&i.x==Run >> State(Work,0,1,{maxv})
'''
    if rel:
        cond='s.b>s.a' if reverse else 's.a<s.b'
        s+=f'  s.mode==Work&{cond}&s.b<s.c&i.enable >> State(Work,s.a+1,s.b+1,s.c)\n'
        s+='  s.mode==Work&s.c<s.a&s.a<s.b&s.b<=s.c >> State(Done,s.a+1,s.b,s.c)\n' # infeasible; arithmetic not reachable
    else:
        s+=f'  s.mode==Work&5>s.a&i.enable >> State(Work,s.a+1,s.b,s.c)\n'
    s+=f'  s.mode==Work&s.a>0&!i.enable >> State(Work,s.a-1,s.b,s.c)\n  s.a=={maxv} >> State(Done,s.a,s.b,s.c)\n  _ >> s\n'
    q=[dict(name='middle',mode='Work',terms=[dict(field='a',op='>=',value=3),dict(field='b',op='!=',value=0)]),dict(name='boundary',mode=None,terms=[dict(field='c',op='=',value=maxv)])]
    rng=random.Random(width+rel);cases=[]
    inp=dict(x='Run',enable=True)
    for j,h in enumerate((0,1,16,110,10000,100000)):
        initial=dict(mode=['Idle','Work','Done'][j%3],a=maxv if j==2 else rng.randrange(7),b=maxv-1 if j==4 else rng.randrange(7),c=maxv)
        ev=[] if h<4 else [dict(tick=0,set=dict(x='Reset')),dict(tick=1,set=dict(x='Run')),dict(tick=2,set=dict(enable=False)),dict(tick=h//2,set=dict(enable=True))]
        aa=[dict(name='count',kind='query_eventually',query='boundary')]
        if h==0:aa.append(dict(name='zero',kind='final',field='a',value=initial['a']))
        cases.append(dict(name=f's{j}',ticks=h,initial_state=initial,initial_input=inp,events=ev,assertions=aa))
    return s,dict(format='glyph.verified-region.scenarios.v1',queries=q,scenarios=cases)

class NativeRegionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20 OpenSSL')
        cls.temp=tempfile.TemporaryDirectory();cls.root=Path(cls.temp.name)
        cls.compiler=cls.root/'compiler';build(cls.compiler)
        cls.template=cls.root/'template';cls.pin=build_template('region',cls.template)['sha256']
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()
    def invoke(self,source,spec,out,pin=None):
        return subprocess.run([str(self.compiler),'--source',str(source),'--spec',str(spec),'--function','step','--template',str(self.template),'--template-sha256',pin or self.pin,'--output-dir',str(out)],capture_output=True,text=True)
    def compare(self,raw,cfg,tag):
        s=self.root/(tag+'.glyph');s.write_text(raw);c=self.root/(tag+'.json');c.write_text(json.dumps(cfg));out=self.root/(tag+'-native')
        p=self.invoke(s,c,out);self.assertIn(p.returncode,(0,1),p.stderr)
        _,cert=verify(raw,'step',cfg.get('queries',[]),(out/'plan').read_bytes());self.assertTrue(cert['verified'])
        fused=json.loads((out/'verify.json').read_text())
        self.assertEqual(fused['verification_execution'],'fused-run')
        explicit=json.loads(subprocess.run([str(out/'program'),'--verify-plan'],check=True,capture_output=True,text=True).stdout)
        self.assertEqual(fused['plan_sha256'],explicit['plan_sha256'])
        self.assertTrue(explicit['verified_native_structure'])

        old=self.root/(tag+'-old');old.mkdir();paths={k:old/k for k in ('program','plan','certificate','packet','result','report')}
        ref=compile_run('region',s,c,'step',self.template,self.pin,paths)
        for k in ('packet','result'):self.assertEqual(strip_fingerprints((out/k).read_bytes()),strip_fingerprints(paths[k].read_bytes()))
        nr=json.loads((out/'report').read_text());pr=json.loads(paths['report'].read_text());self.assertEqual(nr['all_pass'],pr['all_pass'])
        self.assertEqual(p.returncode,0 if ref['all_pass'] else 1)
        for a,b in zip(nr['scenarios'],pr['scenarios']):
            for k in ('name','ticks','last_state','counts','first_tick','assertions'):self.assertEqual(a[k],b[k])
            self.assertEqual(a['queries'],b.get('queries',{}))
        return out
    def test_native_independent_ordinary_and_order(self):
        for width in (8,16,32,64):
            for rel in (False,True):
                raw,cfg=generated(width,rel,reverse=width%32==0)
                self.compare(raw,cfg,f'w{width}r{rel}')
        raw,cfg=generated(64,True);cfg['format']='glyph.verified-region.periodic.v1'
        for i,s in enumerate(cfg['scenarios']):
            s.pop('ticks');s.pop('events');s.pop('initial_input');s['spans']=[dict(duration=3,input=dict(x='Run',enable=True)),dict(duration=2,input=dict(x='Hold',enable=False))];s['repeats']=1 if i<3 else 10_000_000;s['assertions']=[]
        self.compare(raw,cfg,'periodic')
        raw='+Mode=Idle|Done\n*State(mode:Mode)\n*Input(go:B)\n>step(s:State,x:Input):State\n  x.go >> State(Done)\n  _ >> s\n'
        cfg=dict(format='glyph.verified-region.scenarios.v1',scenarios=[dict(name='no counters',ticks=10,initial_state=dict(mode='Idle'),initial_input=dict(go=False),events=[dict(tick=3,set=dict(go=True))],assertions=[dict(name='done',kind='eventually',mode='Done')])])
        self.compare(raw,cfg,'no-counters')
    def test_rejection_and_tamper(self):
        raw,cfg=generated(32,False);s=self.root/'bad.glyph';c=self.root/'bad.json';c.write_text(json.dumps(cfg));s.write_text(raw)
        out=self.root/'valid';p=self.invoke(s,c,out);self.assertIn(p.returncode,(0,1),p.stderr)
        for i,bad in enumerate([raw.replace('5>s.a','s.a>=0'),raw.replace('s.a-1','s.b-1'),raw.replace('s.a-1','s.a-4294967296'),raw.replace('s.a+1','s.a+s.b'),raw+'!effect(s:State):State\n',raw.replace('  _ >> s','  _ >> s\n  _ >> s'),raw.replace('s.a>0','s.a>=0')]):
            s.write_text(bad);dest=self.root/f'source-bad-{i}';p=self.invoke(s,c,dest);self.assertEqual(p.returncode,2,(i,p.stdout,p.stderr));self.assertFalse(dest.exists())
        s.write_text(raw)
        for i in range(4):
            bad=copy.deepcopy(cfg)
            if i==0:bad['scenarios'][0]['initial_state']['a']=2**32
            if i==1:bad['scenarios'][2]['events'][0]['set']={'unknown':True}
            if i==2:bad['queries'][0]['terms'][0]['value']=2**32
            if i==3:bad['scenarios'][2]['events'][1]['tick']=0
            c.write_text(json.dumps(bad));dest=self.root/f'config-bad-{i}';p=self.invoke(s,c,dest);self.assertEqual(p.returncode,2,p.stderr);self.assertFalse(dest.exists())
        c.write_text(json.dumps(cfg));self.assertEqual(self.invoke(s,c,self.root/'bad-pin','0'*64).returncode,2)
        self.assertEqual(self.invoke(s,c,out).returncode,2)
        blob=(out/'plan').read_bytes();magic,fp,sha,orig,n=REGION_HEADER.unpack_from(blob);words=bytearray(blob[REGION_HEADER.size:]);words[-8]^=1
        q=json.dumps(cfg['queries'],sort_keys=True,separators=(',',':')).encode();u=lambda x:struct.pack('<Q',x)
        fp=hashlib.sha256(b'glyph.native-standalone-region.v1'+sha+u(4)+b'step'+u(len(q))+q+u(n)+words).digest();alt=REGION_HEADER.pack(magic,fp,sha,orig,n)+words
        with self.assertRaisesRegex(ValueError,'words differ'):verify(raw,'step',cfg['queries'],alt)
        cfg['scenarios'][0]['assertions'].append(dict(name='false',kind='final',field='a',value=(cfg['scenarios'][0]['initial_state']['a']+1)));c.write_text(json.dumps(cfg));p=self.invoke(s,c,self.root/'false');self.assertEqual(p.returncode,1,p.stderr)
