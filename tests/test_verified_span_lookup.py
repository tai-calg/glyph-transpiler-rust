"""Independent algebraic check of complete held-span byte lookup transforms."""
from pathlib import Path
import shutil, subprocess, tempfile, unittest
class SpanLookupTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('g++'),'C++ compiler required')
    def test_affine_basis_and_random_states(self):
        src=r'''
#include <array>
#include <memory>
#include <vector>
#include <cstdint>
#include <bit>
#include <random>
using U=uint64_t;
struct Affine {std::array<U,64> cols{};U off=0;};
static U linear(const Affine& a,U z){U r=0;for(unsigned j=0;j<64;j++)if(z&(U(1)<<j))r^=a.cols[j];return r;}
#include "glyph_multi_span_lookup.hpp"
int main(){
 std::mt19937_64 rng(220);
 for(unsigned w:{1u,3u,8u,9u,31u,63u,64u}){
  U mask=w==64?~U(0):(U(1)<<w)-1;
  Affine a;a.off=rng()&mask;for(unsigned k=0;k<w;k++)a.cols[k]=rng()&mask;
  std::vector<Affine> p{a};
  for(unsigned k=1;k<10;k++){
   Affine b;const auto& prev=p.back();for(unsigned j=0;j<w;j++)b.cols[j]=linear(prev,prev.cols[j]);
   b.off=linear(prev,prev.off)^prev.off;p.push_back(b);
  }
  for(unsigned n:{128u,129u,255u,256u,511u,999u,1023u}){
   SpanLookup t;t.build(p,n,w);if(!t.ready)return 1;
   for(unsigned j=0;j<w+65;j++){
    U x=j==0?0:j<=w?U(1)<<(j-1):rng()&mask;
    U want=x;for(unsigned k=0;k<n;k++)want=linear(a,want)^a.off;
    if(t.apply(x)!=want)return 2;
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
