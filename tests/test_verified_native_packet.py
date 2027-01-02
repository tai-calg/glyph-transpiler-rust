"""Pinned binary scenario ingress; exact full result, independent proof and rejection."""
import copy,hashlib,json,shutil,struct,subprocess,tempfile,unittest
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_region_cli import verify as verify_region
from glyph.verified_native_multi_verify import verify as verify_multi
from glyph.verified_native_island_verify import verify as verify_island
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_multi_control import prepare_multi,run_multi
from glyph.verified_sim_cli import batch
from test_verified_native_region_frontend import generated
from test_verified_native_island import wrap
import test_verified_native_multi_frontend as fixture

def sidecar(cfg):
    return dict(format='glyph.verified-native-packet.scenarios.v1',
                contract={k:copy.deepcopy(v) for k,v in cfg.items() if k!='scenarios'},
                scenarios=[dict(name=s['name'],ticks=s['ticks'] if 'ticks' in s else sum(x['duration'] for x in s['spans'])*s['repeats'],assertions=copy.deepcopy(s['assertions'])) for s in cfg['scenarios']])

class PacketTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20 OpenSSL')
        cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name);cls.compiler=cls.root/'compiler';build(cls.compiler)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def call(self,raw,cfg,tag,packet=None,pin=None,island=False,expected=None):
        src=self.root/(tag+'.glyph');src.write_text(raw)
        spec=self.root/(tag+'.json');spec.write_text(json.dumps(cfg))
        dest=self.root/tag
        args=[str(self.compiler),'--source',str(src),'--spec',str(spec),'--function','step','--output-dir',str(dest)]
        if packet is not None:
            p=self.root/(tag+'.packet');p.write_bytes(packet)
            args+=['--packet',str(p),'--packet-sha256',pin if pin is not None else hashlib.sha256(packet).hexdigest()]
        if island:args+=['--pure-island','yes']
        r=subprocess.run(args,capture_output=True,text=True)
        if expected is not None:self.assertEqual(r.returncode,expected,r.stderr)
        else:self.assertIn(r.returncode,(0,1),r.stderr)
        if r.returncode==2:self.assertFalse(dest.exists());return None
        return dest
    def compare(self,raw,cfg,tag,island=False):
        a=self.call(raw,cfg,tag+'-json',island=island)
        p=(a/'packet').read_bytes();s=sidecar(cfg)
        b=self.call(raw,s,tag+'-binary',p,island=island)
        for f in ('plan','packet','result','report'):self.assertEqual((a/f).read_bytes(),(b/f).read_bytes(),(tag,f))
        cert=json.loads((b/'certificate').read_text());self.assertEqual(cert['binary_input_verified_sha256'],hashlib.sha256(p).hexdigest())
        self.assertEqual(cert['packet_sidecar_sha256'],hashlib.sha256((self.root/(tag+'-binary.json')).read_bytes()).hexdigest())
        if island:
            self.assertTrue(verify_island(raw,'step',cfg,(b/'island-source').read_text(),(b/'plan').read_bytes())['verified'])
            raw=(b/'island-source').read_text()
        elif cfg['format']=='glyph.verified-multi-control.scenarios.v1':
            self.assertTrue(verify_multi(raw,'step',cfg['components'],(b/'plan').read_bytes())['verified'])
        else:
            self.assertTrue(verify_region(raw,'step',cfg.get('queries',[]),(b/'plan').read_bytes())[1]['verified'])
        r=json.loads((b/'report').read_text())
        if cfg['format']=='glyph.verified-multi-control.scenarios.v1':
            ref=run_multi(prepare_multi(parse_compilation_model(raw,'<packet independent>'),'step',cfg['components']),cfg)
            for x,y in zip(r['scenarios'],ref['scenarios']):
                for k in ('name','ticks','last_state','assertions'):self.assertEqual(x[k],y[k])
                for k,v in y['observations'].items():
                    u=copy.deepcopy(x['observations'][k])
                    if 'queries' not in v and u.get('queries')=={}:u.pop('queries')
                    self.assertEqual(u,json.loads(json.dumps(v)))
        elif not island:
            ordinary=copy.deepcopy(cfg)
            if cfg['format']=='glyph.verified-region.periodic.v1':
                ordinary['format']='glyph.verified-region.scenarios.v1'
                for sc in ordinary['scenarios']:
                    spans=sc.pop('spans')*sc.pop('repeats');sc['initial_input']=spans[0]['input'];sc['events']=[];tick=spans[0]['duration']
                    for span in spans[1:]:
                        sc['events'].append(dict(tick=tick,set=span['input']));tick+=span['duration']
                    sc['ticks']=tick
            ref=batch(verify_region(raw,'step',cfg.get('queries',[]),(b/'plan').read_bytes())[0],ordinary,None,None,'tick',reference=True)
            for x,y in zip(r['scenarios'],ref['scenarios']):
                for k in ('name','ticks','counts','first_tick','last_state','assertions'):self.assertEqual(x[k],y[k])
                self.assertEqual(x['queries'],y.get('queries',{}))
        return p,s
    def test_all_routes_and_original_source(self):
        for rel in (False,True):
            raw,cfg=generated(32,rel);cfg['scenarios']=cfg['scenarios'][:4]
            self.compare(raw,cfg,'region-'+str(rel))
        raw,cfg=generated(64,True);cfg['format']='glyph.verified-region.periodic.v1';cfg['scenarios']=cfg['scenarios'][:4]
        for i,s in enumerate(cfg['scenarios']):
            for k in ('ticks','events','initial_input'):s.pop(k)
            s['spans']=[dict(duration=3,input=dict(x='Run',enable=True)),dict(duration=2,input=dict(x='Hold',enable=False))];s['repeats']=1+i*8;s['assertions']=[]
        self.compare(raw,cfg,'periodic')
        self.compare(wrap(raw,'State',True),cfg,'island-region',True)
        raw,cfg=fixture.NativeFrontendTests.generated(None,7,3);cfg['scenarios']=cfg['scenarios'][:4]
        self.compare(raw,cfg,'multi')
        self.compare(wrap(raw,'Top'),cfg,'island-multi',True)
        raw='+Mode=Idle|Done\n*State(mode:Mode)\n*Input(go:B)\n>step(s:State,x:Input):State\n  x.go >> State(Done)\n  _ >> s\n'
        cfg=dict(format='glyph.verified-region.scenarios.v1',scenarios=[dict(name='no counters',ticks=10,initial_state=dict(mode='Idle'),initial_input=dict(go=False),events=[dict(tick=3,set=dict(go=True))],assertions=[])])
        self.compare(raw,cfg,'no-counter-no-queries')
    def test_malformed_repin_and_wrong_metadata(self):
        raw,cfg=generated(8,False);cfg['scenarios']=cfg['scenarios'][2:4]
        p,s=self.compare(raw,cfg,'reject-base')
        def reject(packet,side=s,pin=None,tag='bad'):
            reject.counter+=1
            self.call(raw,side,tag+'-'+str(reject.counter),packet,pin,expected=2)
        reject.counter=0
        reject(p,pin='0'*64)
        reject(p[:-1]);reject(p+b'\0')
        for offset in (0,8,56,64,104): # batch magic/fp, inner magic/fp, initial mode
            b=bytearray(p);b[offset]^=255;reject(bytes(b))
        # First region item: 56 byte inner header, 4 bytes mode/input, 3 counters.
        b=bytearray(p);struct.pack_into('<Q',b,116,256);reject(bytes(b)) # u8 initial counter
        b=bytearray(p);struct.pack_into('<Q',b,140,16);reject(bytes(b)) # event tick >= horizon
        b=bytearray(p);struct.pack_into('<Q',b,150,0);reject(bytes(b)) # duplicate event tick
        for change in ('ticks','duplicates','unknown-assertion','contract'):
            q=copy.deepcopy(s)
            if change=='ticks':q['scenarios'][0]['ticks']+=1
            elif change=='duplicates':q['scenarios'][1]['name']=q['scenarios'][0]['name']
            elif change=='unknown-assertion':q['scenarios'][0]['assertions']=[dict(name='bad',kind='query_eventually',query='unknown')]
            else:q['contract']['queries'][0]['terms'][0]['value']+=1
            reject(p,q)
        raw,cfg=generated(8,False);cfg['format']='glyph.verified-region.periodic.v1';cfg['scenarios']=cfg['scenarios'][:1]
        sc=cfg['scenarios'][0]
        for k in ('ticks','events','initial_input'):sc.pop(k)
        sc['spans']=[dict(duration=3,input=dict(x='Run',enable=True)),dict(duration=2,input=dict(x='Hold',enable=False))];sc['repeats']=8;sc['assertions']=[]
        p,s=self.compare(raw,cfg,'periodic-reject-base')
        b=bytearray(p);struct.pack_into('<Q',b,140,9);reject(bytes(b),s) # repeat/horizon disagreement
        b=bytearray(p);struct.pack_into('<Q',b,148,0);reject(bytes(b),s) # zero-length span
        raw,cfg=fixture.NativeFrontendTests.generated(None,7,3);cfg['scenarios']=cfg['scenarios'][2:4]
        p,s=self.compare(raw,cfg,'multi-reject-base')
        reject(p+b'\0',s);reject(p[:-1],s);reject(p,s,'f'*64)
        b=bytearray(p);b[56]=255;reject(bytes(b),s) # root state index
        b=bytearray(p);struct.pack_into('<Q',b,58,1<<63);reject(bytes(b),s) # affine width
        # With two finite and two affine children, initial snapshot begins at byte 74.
        b=bytearray(p);b[74]=255;reject(bytes(b),s)
        # First event is at byte 77; force it beyond the scenario horizon.
        b=bytearray(p);struct.pack_into('<I',b,77,0xffffffff);reject(bytes(b),s)
if __name__=='__main__':unittest.main()
