"""Source-derived wire schema allows first packet construction without executing JSON."""
import copy,hashlib,json,shutil,tempfile,unittest
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_direct_library import NativeDirectLibrary
from glyph.verified_native_packet_encoder import NativePacketEncoder
from test_verified_native_region_frontend import generated
from test_verified_native_island import wrap
from test_verified_native_packet import sidecar
import test_verified_native_multi_frontend as fixture

class EncoderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20 OpenSSL')
        cls.temp=tempfile.TemporaryDirectory();p=Path(cls.temp.name)/'direct.so';pin=build(p,shared=True)['sha256'];cls.lib=NativeDirectLibrary(p,pin)
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()
    def compare(self,raw,cfg,island=False):
        contract=sidecar(cfg)['contract']
        with self.lib.prepare(raw,json.dumps(contract),'step',pure_island=island) as p:
            # Crucially encode first, before the JSON scenario has ever executed.
            encoder=NativePacketEncoder(p.artifacts()['packet-schema'])
            side,packet,pin=encoder.encode(cfg['scenarios'])
            self.assertEqual(pin,hashlib.sha256(packet).hexdigest())
            ok,a=p.run(side,packet,pin)
            expected,b=self.lib.run(raw,json.dumps(cfg),'step',pure_island=island)
            self.assertEqual(ok,expected)
            for f in ('plan','packet','result','report'):self.assertEqual(a[f],b[f],f)
            self.assertEqual(encoder.encode(cfg['scenarios']),(side,packet,pin))
            return encoder
    def test_regions_and_multi_exact(self):
        for rel in (False,True):
            raw,cfg=generated(64,rel,reverse=rel);cfg['scenarios']=cfg['scenarios'][:4]
            self.compare(raw,cfg)
            if rel:self.compare(wrap(raw,'State',True),cfg,True)
        raw,cfg=generated(64,True);cfg['format']='glyph.verified-region.periodic.v1';cfg['scenarios']=cfg['scenarios'][:4]
        for i,s in enumerate(cfg['scenarios']):
            for k in ('ticks','initial_input','events'):s.pop(k)
            s['spans']=[dict(duration=3,input=dict(x='Run',enable=True)),dict(duration=2,input=dict(x='Hold',enable=False))];s['repeats']=1+i*100;s['assertions']=[]
        self.compare(raw,cfg)
        raw,cfg=fixture.NativeFrontendTests.generated(None,63,31);cfg['scenarios']=cfg['scenarios'][:4]
        self.compare(raw,cfg)
        self.compare(wrap(raw,'Top'),cfg,True)
        raw='+Mode=Idle|Done\n*State(mode:Mode)\n*Input(go:B)\n>step(s:State,x:Input):State\n  x.go >> State(Done)\n  _ >> s\n'
        cfg=dict(format='glyph.verified-region.scenarios.v1',scenarios=[dict(name='zero',ticks=10,initial_state=dict(mode='Idle'),initial_input=dict(go=False),events=[dict(tick=3,set=dict(go=True))],assertions=[])])
        self.compare(raw,cfg)
    def test_type_and_order_rejection(self):
        raw,cfg=fixture.NativeFrontendTests.generated(None,7,3);cfg['scenarios']=cfg['scenarios'][2:4]
        encoder=self.compare(raw,cfg)
        for edit in (lambda s:s['initial_state']['d'].__setitem__('x0',1),
                     lambda s:s['initial_input']['control'].__setitem__('reset',1),
                     lambda s:s['events'][0]['set']['control'].__setitem__('reset',1),
                     lambda s:s['events'][0]['set'].__setitem__('unknown',{'x':True}),
                     lambda s:s['events'][1].__setitem__('tick',0),
                     lambda s:s['events'][0].__setitem__('tick',True)):
            bad=copy.deepcopy(cfg['scenarios']);edit(bad[0])
            with self.assertRaises(ValueError):encoder.encode(bad)
        self.assertEqual(encoder.encode(cfg['scenarios']),encoder.encode(cfg['scenarios']))
        raw,cfg=generated(8,False);cfg['scenarios']=cfg['scenarios'][2:4];e=self.compare(raw,cfg)
        for edit in (lambda s:s['initial_state'].__setitem__('a',256),
                     lambda s:s['initial_input'].__setitem__('x','Unknown'),
                     lambda s:s['events'][1].__setitem__('tick',0)):
            bad=copy.deepcopy(cfg['scenarios']);edit(bad[0])
            with self.assertRaises(ValueError):e.encode(bad)
if __name__=='__main__':unittest.main()
