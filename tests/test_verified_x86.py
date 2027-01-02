import platform,random,shutil,subprocess,tempfile,unittest,json,sys
from pathlib import Path
from glyph.verified_x86 import prove,verify,decode_matrix,assembly,linked_symbol_bytes,machine_artifact,verify_artifact,kernel_columns,emit_baseline
from glyph.verified_affine import apply
class X86Proof(unittest.TestCase):
    def test_decoder_equivalence_and_tamper(self):
        rng=random.Random(710)
        for _ in range(100):
            n=rng.randrange(1,11);cols=tuple(rng.randrange(1<<n) for _ in range(n))
            code,cert=prove(cols,n);self.assertLessEqual(len(code),len(emit_baseline(cols,n)));self.assertEqual(decode_matrix(code)[:n],cols);self.assertTrue(all(v==0 for v in decode_matrix(code)[n:]))
            self.assertEqual(verify(cols,n,code),cert)
            with self.assertRaises(ValueError):verify(cols,n,code+b'\x90')
        code,_=prove((2,4,8,1),4)
        bad=bytearray(code);bad[0]=0x90
        with self.assertRaises(ValueError):verify((2,4,8,1),4,bytes(bad))
        with self.assertRaises(ValueError):verify((2,4,8,0),4,code)
    @unittest.skipUnless(platform.machine()=='x86_64' and shutil.which('g++') and shutil.which('nm'),'x86-64 toolchain required')
    def test_actual_linked_machine_bytes_and_runtime(self):
        cols=tuple((1<<((i+3)%63))^(1<<((i+7)%63)) for i in range(63));code,cert=prove(cols,63)
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);asm=r/'k.S';asm.write_text(assembly('glyph_kernel',code));cpp=r/'driver.cpp';exe=r/'driver'
            cpp.write_text('''#include <cstdint>
#include <cstdio>
extern "C" uint64_t glyph_kernel(uint64_t);
int main(){unsigned long long x;while(scanf("%llx",&x)==1)printf("%016llx\\n",(unsigned long long)glyph_kernel(x));}
''')
            subprocess.run(['g++','-O2',str(cpp),str(asm),'-o',str(exe)],check=True,capture_output=True)
            actual=linked_symbol_bytes(exe,'glyph_kernel');self.assertEqual(actual,code);self.assertEqual(verify(cols,63,actual),cert)
            rng=random.Random(19);samples=[0,*(1<<i for i in range(64)),*[rng.getrandbits(64) for _ in range(1000)]]
            output=subprocess.check_output([str(exe)],input=''.join(f'{x:x}\n' for x in samples),text=True)
            self.assertEqual([int(v,16) for v in output.splitlines()],[apply(cols,x&((1<<63)-1)) for x in samples])

    @unittest.skipUnless(platform.machine()=='x86_64' and shutil.which('g++') and shutil.which('nm'),'x86-64 toolchain required')
    def test_source_bound_cli_and_linked_verification(self):
        root=Path(__file__).resolve().parents[1]
        source=root/'examples/verified_affine_wide_bank.glyph'
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);asm=r/'k.S';cert=r/'cert.json';cpp=r/'main.cpp';exe=r/'app'
            cmd=[sys.executable,'-m','glyph.verified_x86_cli',str(source),'--function','step']
            subprocess.run([*cmd,'--mode','2','--kernel','input-offset','--assembly',str(asm),'--certificate',str(cert)],check=True,capture_output=True)
            cpp.write_text('#include <cstdint>\nextern "C" uint64_t glyph_x86_kernel(uint64_t);\nint main(){return glyph_x86_kernel(0)!=0;}\n')
            subprocess.run(['g++','-O2',str(cpp),str(asm),'-o',str(exe)],check=True,capture_output=True)
            subprocess.run([*cmd,'--verify',str(cert),'--linked',str(exe)],check=True,capture_output=True)
            obj=json.loads(cert.read_text());obj['constant_offset_not_in_kernel']^=1;bad=r/'bad.json';bad.write_text(json.dumps(obj))
            self.assertEqual(subprocess.run([*cmd,'--verify',str(bad)],capture_output=True).returncode,2)
