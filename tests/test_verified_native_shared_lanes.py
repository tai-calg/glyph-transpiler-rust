"""Exercise exact lane maps independent of the packet pipeline and runtime dispatch."""
import pathlib,shutil,subprocess,tempfile,unittest
from pathlib import Path

class SharedLaneTests(unittest.TestCase):
    def test_mask_shift_lane_equivalence(self):
        if not shutil.which('g++'):raise unittest.SkipTest('C++20 unavailable')
        source=Path(__file__).resolve().parents[1]/'glyph/resources/glyph_multi_resident_shared_v1.cpp'
        # Independent scalar reference walks each set input bit and places
        # it at the corresponding output position. Include all degenerate
        # counts and endpoints; every lane starts with an independent word.
        program=r'''
#include "SOURCE"
#include <random>
#include <iostream>
using namespace glyph_multi_shared_private;
int main(){
 std::mt19937_64 rng(8866);unsigned tests=0;
 std::vector<LaneApply> candidates{lane_scalar};
 #ifdef GLYPH_SHARED_SIMD
 if(__builtin_cpu_supports("avx2"))candidates.push_back(lane_avx2);
 if(__builtin_cpu_supports("avx512f")&&__builtin_cpu_supports("avx2"))candidates.push_back(lane_avx512);
 #endif
 for(unsigned width:{1u,7u,31u,32u,63u,64u})for(unsigned n=0;n<=16;n++)for(unsigned rep=0;rep<200;rep++){
  U mask=width==64?NONE:(U(1)<<width)-1,off=rng()&mask;
  Matrix m{true,{}};
  for(unsigned k=0;k<12;k++){
   int d=int(rng()%(2*width-1))-int(width-1);
   U allowed=0;for(unsigned i=0;i<width;i++)if(int(i)+d>=0&&int(i)+d<int(width))allowed|=U(1)<<i;
   m.words.push_back(63+d);m.words.push_back(rng()&allowed);
  }
  U input[16],expect[16];for(unsigned i=0;i<16;i++){input[i]=rng()&mask;expect[i]=input[i];if(i>=n)continue;U v=off;
   for(unsigned k=0;k<m.words.size();k+=2)for(unsigned bit=0;bit<width;bit++)if((input[i]&m.words[k+1])&(U(1)<<bit))v^=U(1)<<(int(bit)+int(m.words[k])-63);
   expect[i]=v;
  }
  for(auto fn:candidates){U actual[16];memcpy(actual,input,sizeof(input));fn(m,off,actual,n);if(memcmp(actual,expect,sizeof(actual)))return 1;++tests;}
 }
 std::cout<<tests<<" independent lane comparisons; "<<candidates.size()<<" implementations\n";
}
'''.replace('SOURCE',str(source))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'test.cpp';p.write_text(program);exe=Path(d)/'test'
            for flags in ([],['-DGLYPH_DISABLE_SHARED_SIMD']):
                subprocess.run(['g++','-std=c++20','-O3',*flags,str(p),'-o',str(exe)],check=True,timeout=180,capture_output=True)
                out=subprocess.check_output([str(exe)],text=True,timeout=60)
                self.assertIn('independent lane comparisons',out)
                print(out.strip(),flush=True)

if __name__=='__main__':unittest.main()
