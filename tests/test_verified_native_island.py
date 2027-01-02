"""Full original source projection, independent closure and exact plan binding."""
import copy,hashlib,json,shutil,struct,subprocess,tempfile,unittest
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_island_verify import verify
from test_verified_native_region_frontend import generated
import test_verified_native_multi_frontend as multi_fixture

def wrap(raw,state,ext=False):
    input_type="In" if state=="Top" else "Input"
    return ('system Whole\n  entry cycle\n  sink emit\n'+('  source supply\n' if ext else '')+'\n'+raw+
            f'\n*Receipt(value:{state})\n!emit(s:{state}):Receipt\n'+
            (f'ext supply(s:{state}):{input_type}\n' if ext else '')+
            f'>cycle(s:{state},x:{input_type}):Receipt=emit(step(s,{"supply(s)" if ext else "x"}))\n'
            '*Monitor(flag:B)\n?monitor(*Monitor)=@A flag\n')

def normalize_region(b):
    out=bytearray(b);out[8:40]=bytes(32);n=struct.unpack_from('<Q',out,40)[0];pos=48
    for _ in range(n):
        length=struct.unpack_from('<Q',out,pos)[0];pos+=8
        out[pos+8:pos+40]=bytes(32);pos+=length
    assert pos==len(out);return bytes(out)

class NativeIslandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20/OpenSSL')
        cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name);cls.compiler=cls.root/'compiler';build(cls.compiler)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def invoke(self,raw,cfg,tag,pure=True,fn='step',expected=None):
        source=self.root/(tag+'.glyph');source.write_text(raw);spec=self.root/(tag+'.json');spec.write_text(json.dumps(cfg))
        dest=self.root/tag;args=[str(self.compiler),'--source',str(source),'--spec',str(spec),'--function',fn,'--output-dir',str(dest)]
        if pure:args+=['--pure-island','yes']
        r=subprocess.run(args,capture_output=True,text=True)
        if expected is not None:self.assertEqual(r.returncode,expected,r.stderr)
        else:self.assertIn(r.returncode,(0,1),r.stderr)
        if r.returncode==2:self.assertFalse(dest.exists());return None
        return dest
    def compare(self,raw,cfg,name,state,numeric,ext=False):
        original=wrap(raw,state,ext);dest=self.invoke(original,cfg,name);island=(dest/'island-source').read_text();plan=(dest/'plan').read_bytes()
        v=verify(original,'step',cfg,island,plan);self.assertTrue(v['verified'])
        self.assertNotIn('cycle',v['selected_declarations']);self.assertNotIn('Receipt',v['selected_declarations'])
        relative=self.invoke(island,cfg,name+'-standalone',pure=False)
        for file in ('packet','result'):
            a=(dest/file).read_bytes();b=(relative/file).read_bytes()
            self.assertEqual(normalize_region(a) if numeric else a[32:],normalize_region(b) if numeric else b[32:])
        a=json.loads((dest/'report').read_text());b=json.loads((relative/'report').read_text())
        self.assertEqual(a['scenarios'],b['scenarios']);self.assertEqual(a['diagnostics'],b['diagnostics'])
        cert=json.loads((dest/'certificate').read_text());self.assertEqual(cert['selected_declarations'],v['selected_declarations'])
        self.assertEqual(cert['original_raw_sha256'],hashlib.sha256(original.encode()).hexdigest())
        self.assertEqual(cert['source_sha256'],hashlib.sha256(island.encode()).hexdigest())
        # Even a harmless excluded declaration change invalidates the
        # source binding; new proof must be derived under the new identity.
        changed=original.replace('Monitor','OtherMonitor')
        with self.assertRaisesRegex(ValueError,'binding'):verify(changed,'step',cfg,island,plan)
        with self.assertRaises(ValueError):verify(original,'step',cfg,island+'\n*Fake(x:B)\n',plan)
        changed_dest=self.invoke(changed,cfg,name+'-changed')
        self.assertNotEqual((changed_dest/'plan').read_bytes(),plan)
        self.assertTrue(verify(changed,'step',cfg,(changed_dest/'island-source').read_text(),(changed_dest/'plan').read_bytes())['verified'])
    def test_original_source_closures(self):
        for w in (8,32,64):
            for rel in (False,True):
                raw,cfg=generated(w,rel,reverse=rel);cfg['scenarios']=cfg['scenarios'][:4]
                self.compare(raw,cfg,f'region-{w}-{rel}','State',True,ext=rel)
        raw,cfg=multi_fixture.NativeFrontendTests.generated(None,7,3);cfg['scenarios']=cfg['scenarios'][:4]
        self.compare(raw,cfg,'multi','Top',False)
    def test_closed_scope_reject(self):
        raw,cfg=generated(32,False);cfg['scenarios']=cfg['scenarios'][:2];whole=wrap(raw,'State')
        self.invoke(whole,cfg,'not-opted',pure=False,expected=2)
        for i,bad in enumerate([
            whole.replace('sink emit','sink missing'),
            whole.replace('!emit(s:State):Receipt','ext emit(s:State):Receipt'),
            whole.replace('  sink emit\n',''),
            whole.replace('@A flag','@A nope'),
            whole.replace('!emit(s:State):Receipt','!emit(s:State):Receipt=Receipt(s)'),
            whole.replace('  sink emit','  arbitrary Foo'),
            whole+'\n*Bad(i:Missing)\n',
            whole+'\n>bad(s:State,x:Input):State=Unknown(s)\n',
            whole+'\n>bad(s:State,x:Input):State=true\n',
            whole+'\n*Monitor(flag:B)\n',
            whole+'\n# hidden macro?\n',
            whole.replace('>step(s:State,i:Input):State','>step(s:State,i:Input):State\n  i.enable >> foreign(s)')+'\n!foreign(s:State):State\n',
            whole.replace('>step(s:State,i:Input):State','>step(s:State,i:Input):State\n  i.enable >> different(s,i)')+'\n>different(s:State,i:Input):State=step(s,i)\n',
            whole.replace('?monitor(*Monitor)=@A flag','?monitor(*Monitor)=@A !flag')
        ]):
            self.invoke(bad,cfg,'reject-'+str(i),expected=2)
        # Selecting an effectful real system entry is forbidden.
        self.invoke(whole,cfg,'entry-effect',fn='cycle',expected=2)
if __name__=='__main__':unittest.main()
