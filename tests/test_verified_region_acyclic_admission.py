"""Source-proved held-input cost admission; no history for acyclic regions."""
import hashlib,shutil,subprocess,tempfile,unittest
from pathlib import Path
from glyph.verified_region_plan_cli import compile_plan
from glyph.verified_region_packet import RegionInputEncoder

CASES=(
('dag',"""+Mode=Idle|Work|Done
*State(mode:Mode,a:u32,b:u32)
*Input(go:B,reset:B)
>step(s:State,x:Input):State
  x.reset >> State(Idle,0,0)
  s.mode==Idle&x.go >> State(Work,0,s.b)
  s.mode==Work&s.a>=10 >> State(Done,s.a,s.b)
  s.mode==Work&s.a<10 >> State(Work,s.a+1,s.b)
  _ >> s
""",'1111','Idle',{'a':0,'b':0},{'go':True,'reset':False}),
('cycle',"""+Mode=Even|Odd
*State(mode:Mode,a:u32,b:u32)
*Input(go:B)
>step(s:State,x:Input):State
  x.go&s.mode==Even >> State(Odd,s.a,s.b)
  x.go&s.mode==Odd >> State(Even,s.a,s.b)
  _ >> s
""",'10','Even',{'a':0,'b':0},{'go':True}),
('opposite',"""+Mode=Idle|Done
*State(mode:Mode,a:u32,b:u32)
*Input(go:B)
>step(s:State,x:Input):State
  x.go&s.mode==Idle&s.a<3 >> State(Idle,s.a+1,s.b)
  x.go&s.mode==Idle&s.a>=3 >> State(Idle,s.a-1,s.b)
  _ >> s
""",'10','Idle',{'a':0,'b':0},{'go':True}),
('relational',"""+Mode=Idle|Done
*State(mode:Mode,a:u32,b:u32)
*Input(go:B)
>step(s:State,x:Input):State
  x.go&s.mode==Idle&s.a<s.b >> State(Idle,s.a+1,s.b)
  _ >> s
""",'00','Idle',{'a':0,'b':10},{'go':True}),
)

class RegionAcyclicTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('g++'),'C++ compiler required')
    def test_graph_monotonicity_and_native_equivalence(self):
        cpp=r'''
#include <fstream>
#include <iterator>
#include <iostream>
#include "glyph_region_resident_v1.cpp"
int main(int argc,char**argv){
 if(argc!=4)return 1;
 std::ifstream in(argv[1],std::ios::binary);std::vector<char> b((std::istreambuf_iterator<char>(in)),{});
 if(b.size()<112||(b.size()-112)%8)return 2;
 std::vector<U> v((b.size()-112)/8);std::memcpy(v.data(),b.data()+112,b.size()-112);
 Words w{v.data(),v.size()};U dim=w.get();bool rel=dim>=256;if((rel?dim-256:dim)!=2)return 3;
 Plan<2> p(w,reinterpret_cast<const uint8_t*>(b.data()+8),rel);
 std::string expected(argv[2]);if(expected.size()!=p.NI)return 4;
 for(size_t j=0;j<p.NI;j++)if(bool(p.ACYCLIC_INPUT[j])!=(expected[j]=='1'))return 5;
 std::ifstream f(argv[3],std::ios::binary);std::vector<char> pk((std::istreambuf_iterator<char>(f)),{});
 Work a{200000000},c{200000000},d{200000000};
 auto x=p.run(pk.data(),pk.size(),0,a,nullptr);
 auto y=p.run(pk.data(),pk.size(),1,c,nullptr);
 auto z=p.run(pk.data(),pk.size(),4,d,nullptr);
 if(x!=y||x!=z)return 6;
 return 0;
}
'''
        resources=Path(__file__).resolve().parents[1]/'glyph'/'resources'
        with tempfile.TemporaryDirectory() as d:
            t=Path(d);(t/'check.cpp').write_text(cpp)
            subprocess.run(['g++','-std=c++20','-O2','-I',str(resources),str(t/'check.cpp'),'-o',str(t/'probe')],check=True,capture_output=True,timeout=180)
            for name,raw,admission,mode,counters,inp in CASES:
                with self.subTest(name=name):
                    p,plan,_=compile_plan(raw,'step',[])
                    enc=RegionInputEncoder(p)
                    pk=enc.encode_patches(mode,counters,inp,4096,[])
                    # The independent Python plan's fingerprint is embedded
                    # in its packet. The native probe validates that same
                    # proved table and compares all three exact engines.
                    (t/'plan').write_bytes(plan);(t/'packet').write_bytes(pk)
                    proc=subprocess.run([str(t/'probe'),str(t/'plan'),admission,str(t/'packet')],capture_output=True,text=True)
                    self.assertEqual(proc.returncode,0,proc.stderr)
