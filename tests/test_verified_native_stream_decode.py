"""Independent boundary checks for the bounded compact event decoder."""
import shutil,subprocess,tempfile,unittest
from pathlib import Path
class StreamDecodeTests(unittest.TestCase):
 def test_max_indices_and_truncation(self):
  if not shutil.which('g++'):raise unittest.SkipTest('C++20 unavailable')
  source=Path(__file__).resolve().parents[1]/'glyph/resources/glyph_multi_resident_v1.cpp'
  program=r'''
#include "SOURCE"
using namespace glyph_multi_private;
static void put(std::vector<unsigned char>& b,U v,unsigned n=8){for(unsigned j=0;j<n;j++)b.push_back(v>>(8*j));}
int main(){
 for(bool external:{false,true}){
  unsigned nr=external?1:2,ni=external?1:65536,ne=external?256:1,eb=external?1:0,ow=1+nr+1+2;
  std::vector<U>w{nr,1,1,ni,ne,1,eb,ow};
  for(unsigned i=0;i<nr;i++)w.push_back(1);
  for(unsigned i=0;i<nr;i++)w.push_back(external?1:256);
  for(unsigned i=0;i<nr;i++)w.push_back(0);
  for(unsigned i=0;i<ni;i++)w.push_back(0);
  for(unsigned i=0;i<ni*ne;i++)w.push_back(1);
  w.insert(w.end(),{1,0,64,0,1,1,2,63,NONE});
  for(unsigned e=0;e<ne;e++){w.push_back(0);w.push_back(e);}
  std::array<unsigned char,32> fp{};std::vector<unsigned char> p(fp.begin(),fp.end());put(p,1);put(p,2);put(p,2);
  for(unsigned i=0;i<nr;i++)put(p,0,1);put(p,0x123456789abcdef0ULL);
  auto snapshot=[&](bool high){for(unsigned i=0;i<nr;i++)put(p,!external&&high?255:0,1);if(external)put(p,high?255:0,1);};
  snapshot(true);put(p,0,4);snapshot(false);put(p,1,4);snapshot(true);
  std::vector<unsigned char> expected(fp.begin(),fp.end());put(expected,1);put(expected,2);
  for(unsigned i=0;i<nr;i++)put(expected,0);
  put(expected,0x123456789abcdef0ULL^(external?255:0));put(expected,3);put(expected,0);
  auto h=glyph_multi_prepared_create(w.data(),w.size(),fp.data());if(!h)return 1;
  auto run=[&](const std::vector<unsigned char>& q,bool good){
    std::vector<unsigned char> a(expected.size()),b(expected.size());std::array<U,4> sa{},sb{};
    int ra=glyph_multi_run_stats(1,w.data(),w.size(),fp.data(),q.data(),q.size(),a.data(),a.size(),sa.data(),200000000);
    int rb=glyph_multi_prepared_run(h,q.data(),q.size(),b.data(),b.size(),sb.data(),200000000);
    return good?ra==0&&rb==0&&a==expected&&a==b&&sa==sb:ra!=0&&rb!=0;
  };
  if(!run(p,true))return 2;
  // Truncation at every byte and repeated/non-increasing event timestamp.
  for(unsigned len=0;len<p.size();len++){auto q=p;q.resize(len);if(!run(q,false))return 3;}
  auto bad=p;unsigned t=bad.size()-nr-eb-4;bad[t]=0;if(!run(bad,false))return 4;
  bad=p;bad.push_back(0);if(!run(bad,false))return 5;
  glyph_multi_prepared_destroy(h);
 }
}
'''.replace('SOURCE',str(source))
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'test.cpp';p.write_text('#define GLYPH_NATIVE_LINK_ISOLATE\n'+program);exe=Path(d)/'test'
   subprocess.run(['g++','-std=c++20','-O3',str(p),'-o',str(exe)],check=True,timeout=180,capture_output=True)
   subprocess.run([str(exe)],check=True,timeout=90)
if __name__=='__main__':unittest.main()
