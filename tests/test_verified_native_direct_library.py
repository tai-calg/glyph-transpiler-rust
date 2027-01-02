"""Public C ABI / wrapper does exactly the CLI proof and result in memory."""
import copy,ctypes as C,hashlib,json,shutil,subprocess,tempfile,unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_direct_library import NativeDirectLibrary
from glyph.verified_native_multi_verify import verify as verify_multi
from glyph.verified_native_region_cli import verify as verify_region
from glyph.verified_native_island_verify import verify as verify_island
from test_verified_native_packet import sidecar
from test_verified_native_auto import auto
from glyph.verified_native_auto_verify import verify as verify_auto
from test_verified_native_island import wrap
from test_verified_native_region_frontend import generated
import test_verified_native_multi_frontend as fixture

class DirectLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20 OpenSSL')
        cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name);cls.compiler=cls.root/'compiler';cls.shared=cls.root/'direct.so'
        build(cls.compiler);pin=build(cls.shared,shared=True)['sha256'];cls.lib=NativeDirectLibrary(cls.shared,pin)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def compare(self,raw,cfg,name,island=False):
        s=self.root/(name+'.glyph');c=self.root/(name+'.json');s.write_text(raw);j=json.dumps(cfg);c.write_text(j)
        out=self.root/name;args=[str(self.compiler),'--source',str(s),'--spec',str(c),'--function','step','--output-dir',str(out)]
        if island:args+=['--pure-island','yes']
        r=subprocess.run(args,capture_output=True,text=True);self.assertIn(r.returncode,(0,1),r.stderr)
        expected={p.name:p.read_bytes() for p in out.iterdir()}
        ok,art=self.lib.run(raw,j,'step',pure_island=island)
        self.assertEqual(ok,r.returncode==0);self.assertEqual(art,expected)
        packet=art['packet'];pin=hashlib.sha256(packet).hexdigest();meta=json.dumps(sidecar(cfg))
        bp,bout=self.lib.run(raw,meta,'step',pure_island=island,packet=packet,packet_sha256=pin)
        self.assertEqual(bp,ok)
        for k in ('plan','packet','result','report'):self.assertEqual(bout[k],expected[k])
        cert=json.loads(bout['certificate']);self.assertEqual(cert['binary_input_verified_sha256'],pin)
        if island:self.assertTrue(verify_island(raw,'step',cfg,art['island-source'].decode(),art['plan'])['verified'])
        elif cfg['format']=='glyph.verified-multi-control.scenarios.v1':self.assertTrue(verify_multi(raw,'step',cfg['components'],art['plan'])['verified'])
        else:self.assertTrue(verify_region(raw,'step',cfg.get('queries',[]),art['plan'])[1]['verified'])
        return raw,meta,packet,pin,bout
    def test_exact_routes_and_concurrent_calls(self):
        inputs=[]
        for rel in (False,True):
            raw,cfg=generated(32,rel);cfg['scenarios']=cfg['scenarios'][:4]
            inputs.append(self.compare(raw,cfg,'region-'+str(rel)))
        raw,cfg=fixture.NativeFrontendTests.generated(None,7,3);cfg['scenarios']=cfg['scenarios'][:4]
        inputs.append(self.compare(raw,cfg,'multi'))
        w=self.compare(wrap(raw,'Top'),cfg,'island-multi',True)
        def run(k):
            raw,meta,packet,pin,expected=inputs[k%len(inputs)]
            return self.lib.run(raw,meta,'step',packet=packet,packet_sha256=pin)[1]==expected
        with ThreadPoolExecutor(max_workers=4) as x:self.assertTrue(all(x.map(run,range(48))))
        raw,meta,packet,pin,expected=w
        self.assertEqual(self.lib.run(raw,meta,'step',pure_island=True,packet=packet,packet_sha256=pin)[1],expected)
        with self.assertRaises(ValueError):self.lib.run(raw,meta,'step',packet=packet,packet_sha256=pin)
    def test_auto_and_periodic(self):
        raw,cfg=generated(16,True);s=cfg['scenarios'][0]
        cfg['format']='glyph.verified-region.periodic.v1'
        cfg['scenarios']=[dict(name='periodic',initial_state=s['initial_state'],spans=[dict(duration=3,input=s['initial_input'])],repeats=77,assertions=[])]
        self.compare(raw,cfg,'periodic')
        requested=auto(cfg);raw=wrap(raw,'State');source=self.root/'auto.glyph';source.write_text(raw)
        spec=self.root/'auto.json';spec.write_text(json.dumps(requested));out=self.root/'auto'
        p=subprocess.run([str(self.compiler),'--source',str(source),'--spec',str(spec),'--function','step','--pure-island','yes','--output-dir',str(out)],capture_output=True,text=True)
        self.assertIn(p.returncode,(0,1),p.stderr)
        ok,art=self.lib.run(raw,spec.read_bytes(),'step',pure_island=True)
        self.assertEqual(art,{p.name:p.read_bytes() for p in out.iterdir()})
        self.assertTrue(verify_auto(raw,'step',requested,json.loads(art['resolved-contract']),art['plan'],projected=art['island-source'].decode())['verified'])
        self.assertTrue(ok)
    def test_bad_input_and_return_contract(self):
        with self.assertRaises(ValueError):NativeDirectLibrary(self.shared,'0'*64)
        raw,cfg=generated(32,False);cfg['scenarios']=cfg['scenarios'][:1]
        src,meta,packet,pin,_=self.compare(raw,cfg,'valid')
        with self.assertRaises(ValueError):self.lib.run(src,meta,'step',packet=packet,packet_sha256='0'*64)
        with self.assertRaises(ValueError):self.lib.run(src,meta,'step',packet=packet+b'\0',packet_sha256=hashlib.sha256(packet+b'\0').hexdigest())
        with self.assertRaises(ValueError):self.lib.run(src,'{}','step')
        with self.assertRaises(TypeError):self.lib.run(src,meta,'step',packet=packet,packet_sha256=None)
        # A false assertion is not a malformed input and has complete artifacts.
        cfg['scenarios'][0]['assertions']=[dict(name='false',kind='final',field='mode',value='Work')]
        passed,result=self.lib.run(raw,json.dumps(cfg),'step');self.assertFalse(passed);self.assertFalse(json.loads(result['report'])['all_pass'])
        native=self.lib.lib;h=C.c_void_p();err=C.create_string_buffer(120)
        rc=native.glyph_native_direct_run_v1(b'',0,b'',0,b'step',4,128,None,0,None,0,C.byref(h),err,len(err))
        self.assertEqual(rc,2);self.assertFalse(h.value)
        self.assertIn(b'flags',err.value)
if __name__=='__main__':unittest.main()
