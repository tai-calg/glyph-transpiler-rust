"""Canonical full plan byte encoding, independent of the machine byte order."""
import ctypes as C, random, shutil, subprocess, tempfile, unittest
from pathlib import Path

CPP=r"""
#define GLYPH_NATIVE_PROOF_LIBRARY
#include "glyph_native_multi_frontend.cpp"
extern "C" int materialize(const U* w,size_t n,const U* d,size_t m,unsigned char* out,size_t len) {
 try {
  Words words(w,w+n),desc(d,d+m); B prefix=bytes("odd-prefix!");
  B explicit_out=prefix;for(U x:words)put(explicit_out,x);for(U x:desc)put(explicit_out,x);
  B native=prefix,portable=prefix;
  append_words(native,words);append_words(native,desc);
  append_words(portable,words,true);append_words(portable,desc,true);
  need(native==explicit_out&&portable==explicit_out&&native.size()==len,"full canonical bytes");
  memcpy(out,native.data(),native.size());return 0;
 }catch(...){return 2;}
}
"""
@unittest.skipUnless(shutil.which("g++"),"g++ required")
class MaterializationTests(unittest.TestCase):
 def test_canonical_full_byte_stream(self):
  with tempfile.TemporaryDirectory() as tmp:
   d=Path(tmp);cpp=d/"materialize.cpp";cpp.write_text(CPP);so=d/"materialize.so"
   resources=Path(__file__).resolve().parents[1]/"glyph"/"resources"
   subprocess.run(["g++","-std=c++20","-O2","-fPIC","-shared","-Wno-deprecated-declarations","-I",str(resources),str(cpp),"-lcrypto","-o",str(so)],check=True,capture_output=True,timeout=180)
   l=C.CDLL(str(so));f=l.materialize
   f.argtypes=[C.POINTER(C.c_uint64),C.c_size_t,C.POINTER(C.c_uint64),C.c_size_t,C.c_void_p,C.c_size_t]
   f.restype=C.c_int
   rng=random.Random(243)
   for n in (0,1,511,512,513,16384,200000):
    for m in (0,1,513):
     w=[rng.getrandbits(64) for _ in range(n)];de=[rng.getrandbits(64) for _ in range(m)]
     wa=(C.c_uint64*max(n,1))(*w);da=(C.c_uint64*max(m,1))(*de)
     expected=b"odd-prefix!"+b"".join(x.to_bytes(8,"little") for x in w+de)
     buf=C.create_string_buffer(len(expected))
     self.assertEqual(f(wa,n,da,m,buf,len(expected)),0)
     self.assertEqual(buf.raw,expected)
