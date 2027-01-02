"""Prove the transferred representation equals fresh projection parsing."""
import ctypes
import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from test_verified_native_island import wrap
from test_verified_native_region_frontend import generated
import test_verified_native_multi_frontend as multi_fixture

CHECK = r'''
#define GLYPH_NATIVE_REGION_LIBRARY
#include "glyph_native_region_frontend.cpp"
#include "glyph_native_island.hpp"
static bool same_expr(const E& a,const E& b){
 if(a.kind!=b.kind||a.text!=b.text||a.args.size()!=b.args.size())return false;
 for(size_t i=0;i<a.args.size();++i)if(!same_expr(a.args[i],b.args[i]))return false;
 return true;
}
static bool same_model(const Model& a,const Model& b){
 if(a.globals!=b.globals||a.variants!=b.variants||a.types.size()!=b.types.size()||a.functions.size()!=b.functions.size())return false;
 for(auto& [name,t]:a.types){
  auto i=b.types.find(name);if(i==b.types.end())return false;auto& u=i->second;
  if(t.sum!=u.sum||t.variants!=u.variants||t.fields!=u.fields)return false;
 }
 for(auto& [name,f]:a.functions){
  auto i=b.functions.find(name);if(i==b.functions.end())return false;auto& g=i->second;
  if(f.params!=g.params||f.result!=g.result||f.branches.size()!=g.branches.size())return false;
  for(size_t j=0;j<f.branches.size();++j){
   auto& x=f.branches[j];auto& y=g.branches[j];
   if(bool(x.guard)!=bool(y.guard))return false;
   if(x.guard&&!same_expr(*x.guard,*y.guard))return false;
   if(!same_expr(x.value,y.value))return false;
  }
 }
 return true;
}
extern "C" int glyph_check_projection(const char* source,size_t size,int numeric){
 NativeIsland p;
 try{p=native_island(S(source,size),"step",numeric,true);}catch(...){return 1;}
 // A projection accepted by the original whole-source validation must
 // equal what the old second parse constructs, even if proof later rejects.
 try{Model reference;reference.parse(p.source,numeric);return p.model&&same_model(*p.model,reference)?0:2;}
 catch(...){return 3;}
}

'''

class IslandProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():
            raise unittest.SkipTest('C++/OpenSSL')
        cls.tmp = tempfile.TemporaryDirectory()
        path = Path(cls.tmp.name)
        source = path / 'check.cpp'
        so = path / 'check.so'
        source.write_text(CHECK)
        resources = Path(__file__).resolve().parents[1] / 'glyph/resources'
        subprocess.run(['g++','-std=c++20','-O2','-Wno-deprecated-declarations','-fPIC','-shared','-I',str(resources),str(source),'-lcrypto','-o',str(so)],check=True,capture_output=True,timeout=180)
        cls.lib = ctypes.CDLL(str(so))
        cls.check = cls.lib.glyph_check_projection
        cls.check.argtypes = [ctypes.c_char_p,ctypes.c_size_t,ctypes.c_int]
        cls.check.restype = ctypes.c_int

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def verify(self, raw, numeric):
        b=raw.encode()
        return self.check(b,len(b),numeric)

    def test_exact_ast_projection_for_both_grammars(self):
        cases=[]
        for w in (8,16,32,64):
            for rel in (False,True):
                raw,_=generated(w,rel)
                cases.append((wrap(raw,'State',ext=rel),1))
        for w in (3,7,63):
            for tap in (1,min(3,w-1)):
                raw,_=multi_fixture.NativeFrontendTests.generated(None,w,tap)
                cases.append((wrap(raw,'Top'),0))
        rng=random.Random(208)
        for s,num in cases:
            self.assertEqual(self.verify(s,num),0)
            # Unselected valid numeric and Boolean types remain outside the
            # closure, while ill-typed original code cannot be ignored.
            self.assertEqual(self.verify(s+'\n*UnusedCell(z:u32)\n>unused(q:UnusedCell):UnusedCell=q\n',num),0)
            self.assertEqual(self.verify(s+'\n+Unused=UnusedA|UnusedB\n',num),0)
            self.assertEqual(self.verify(s+'\n*UnusedCell(z:Missing)\n',num),1)
            for _ in range(101):
                at=rng.randrange(len(s))
                t=s[:at]+rng.choice('x!=0_ )|')+s[at+1:]
                # 0 = projection equal to fresh parse; 1 = original rejected.
                # 2/3 = AST mismatch / fresh parse rejecting a reused node.
                self.assertIn(self.verify(t,num),(0,1))

if __name__=='__main__':unittest.main()
