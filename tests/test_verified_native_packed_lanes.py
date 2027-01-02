"""Heterogeneous matrix lanes: exact scalar bit-walk and portable fallback."""
import shutil,subprocess,tempfile,unittest
from pathlib import Path

class PackedLaneTests(unittest.TestCase):
 def test_mixed_masks_offsets_and_widths(self):
  if not shutil.which('g++'):raise unittest.SkipTest('C++20 unavailable')
  source=Path(__file__).resolve().parents[1]/'glyph/resources/glyph_multi_resident_shared_v1.cpp'
  program=r'''
#include "SOURCE"
#include <random>
#include <iostream>
using namespace glyph_multi_shared_private;
static std::vector<U> make_plan(unsigned ns){
 std::vector<U> w{1,4,ns,1,16,1,1,8,ns,1};
 for(unsigned j=0;j<ns;j++)w.push_back(j);
 for(unsigned j=0;j<ns;j++)w.push_back(j);
 for(unsigned j=0;j<16;j++)w.push_back(1);
 for(unsigned j=0;j<ns;j++){w.push_back(1);w.push_back(0);}
 for(unsigned j=0;j<4;j++){
  w.insert(w.end(),{8,0,1,1,2,63,U(255^(1<<j))});
  for(unsigned k=0;k<ns*16;k++){w.push_back(0);w.push_back(j);}
 }
 return w;
}
int main(){
 std::mt19937_64 r(15142);unsigned tested=0,groups=0,partial=0;
 for(unsigned ns:{24u,96u}){
  auto w=make_plan(ns);Words reader{w.data(),w.size()};Plan p(reader);p.prepare_lanes();
  if(packed_width()>=4){
   if(!p.lane_width)return 5;
   if(ns==24&&(p.lane_tables.size()!=384||p.lane_tables.front().empty()))return 6;
   if(ns==96&&!p.lane_tables.empty())return 7;
   ShortBlock b;if(!prepare_short<false>(b,p,0,0,0,3))return 8;
   auto groups=pack_maps(p.nd,p.lane_width,[&](unsigned j){return std::pair<const Matrix*,U>{&b.matrices[j],b.offsets[j]};});
   if(groups.empty())return 9;
  }else if(p.lane_width||!p.lane_tables.empty())return 10;
 }

 for(unsigned n=1;n<=16;n++)for(unsigned k=0;k<400;k++){
  std::vector<Matrix> maps;std::vector<U> offsets;
  std::array<U,16> input{},expect{};
  for(unsigned j=0;j<n;j++){
   unsigned width=1+r()%64;U mask=width==64?NONE:(U(1)<<width)-1;input[j]=r()&mask;U off=r()&mask;offsets.push_back(off);
   // Mixed widths, masks, offsets, duplicate diagonals that cancel, and
   // occasional dense column matrices that must not enter packed groups.
   Matrix m{true,{}};
   if(k%3==0&&j%7==0){m.shift=false;m.words.resize(width);for(auto& v:m.words)v=r()&mask;}
   else for(int d:{-2,-1,0,1,2,2}){
    U valid=0;for(unsigned i=0;i<width;i++)if(int(i)+d>=0&&int(i)+d<int(width))valid|=U(1)<<i;
    m.words.push_back(63+d);m.words.push_back(r()&valid);
   }
   U v=off;
   if(m.shift){for(unsigned i=0;i<m.words.size();i+=2)for(unsigned bit=0;bit<width;bit++)if((input[j]&m.words[i+1])&(U(1)<<bit))v^=U(1)<<(int(bit)+int(m.words[i])-63);}
   else for(unsigned bit=0;bit<width;bit++)if(input[j]&(U(1)<<bit))v^=m.words[bit];
   expect[j]=v;maps.push_back(std::move(m));
  }
  auto get=[&](unsigned j){return std::pair<const Matrix*,U>{&maps[j],offsets[j]};};
  for(unsigned lanes:{0u,4u,8u}){
   if(lanes>packed_width())continue;
   auto pack=pack_maps(n,lanes,get);
   unsigned selected=0;for(auto& g:pack){++groups;selected+=g.width;for(unsigned i=g.start;i<g.start+g.width;i++)if(!maps[i].shift)return 2;}
   if(selected&&selected<n)++partial;
   auto actual=input;apply_packed(pack,n,actual.data(),get);if(actual!=expect)return 3;++tested;
  }
 }
 if(packed_width()>=4&&(!groups||!partial))return 4;
 std::cout<<tested<<" mixed map comparisons; "<<groups<<" packed groups; "<<partial<<" partial group cases\n";
}
'''.replace('SOURCE',str(source))
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'test.cpp';p.write_text(program);exe=Path(d)/'test'
   for flags in ([],['-DGLYPH_DISABLE_SHARED_SIMD']):
    subprocess.run(['g++','-std=c++20','-O3',*flags,str(p),'-o',str(exe)],check=True,timeout=180,capture_output=True)
    out=subprocess.check_output([str(exe)],text=True,timeout=60)
    self.assertIn('mixed map comparisons',out);print(out.strip(),flush=True)

if __name__=='__main__':unittest.main()
