"""Independent no-wrap masked-shift equivalence, including negative shifts."""
from pathlib import Path
import shutil, subprocess, tempfile, unittest
class CompactRotateTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('g++'),'C++ compiler required')
    def test_masked_shift_rotation_equivalence(self):
        src=r'''
#include <array>
#include <bit>
#include <cstdint>
#include <vector>
#include <unordered_map>
#include <algorithm>
#include <random>
using U=uint64_t;
#include "glyph_multi_input_quotient.hpp"
int main(){
 std::mt19937_64 rng(223);
 for(unsigned w:{1u,3u,8u,9u,31u,63u,64u}){
  U mask=w==64?~U(0):(U(1)<<w)-1;
  for(int delta=-63;delta<=63;delta++){
   U m=0;for(unsigned j=0;j<w;j++)if(int(j)+delta>=0&&int(j)+delta<int(w))m|=U(1)<<j;
   FastShift f;f.off=rng()&mask;f.mask[0]=m&rng();f.rotate[0]=delta;
   f.mask[1]=m&rng();f.rotate[1]=delta;f.mask[2]=mask&rng();f.rotate[2]=0;
   for(unsigned j=0;j<w+64;j++){
    U x=j<w?U(1)<<j:rng()&mask;U a=x&f.mask[0],b=x&f.mask[1];
    U want=f.off^(delta>=0?a<<delta:a>>-delta)^(delta>=0?b<<delta:b>>-delta)^(x&f.mask[2]);
    if(f.apply(x)!=want)return 1;
   }
  }
 }
}
'''
        resources=Path(__file__).resolve().parents[1]/'glyph'/'resources'
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'test.cpp').write_text(src)
            subprocess.run(['g++','-std=c++20','-O3','-I',str(resources),str(p/'test.cpp'),'-o',str(p/'test')],check=True,capture_output=True)
            subprocess.run([str(p/'test')],check=True,capture_output=True,timeout=60)
