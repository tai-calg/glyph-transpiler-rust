// Native source-bound finite-root + affine execution. The included runtime
// checks packet/state/wire consistency; proof was performed by the compiler.
#include "glyph_multi_resident_v1.cpp"
#include <cerrno>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>
#include <unistd.h>
#include <fcntl.h>
using Blob=std::vector<unsigned char>;
#ifdef GLYPH_TRAILER_PLAN
#include "glyph_aot_trailer.hpp"
#else
extern "C" const unsigned char glyph_multi_embedded_plan[],glyph_multi_embedded_plan_end[];
extern "C" const char glyph_multi_embedded_pin[];
#endif
static Blob read_file(const std::string& path,size_t max){
 std::ifstream f(path,std::ios::binary|std::ios::ate);if(!f)throw std::runtime_error("input open");
 auto n=f.tellg();if(n<0||U(n)>max)throw std::runtime_error("input size");Blob b(static_cast<size_t>(n));
 f.seekg(0);if(n&&!f.read(reinterpret_cast<char*>(b.data()),n))throw std::runtime_error("input truncated");
 if(f.peek()!=EOF)throw std::runtime_error("input grew");return b;
}
static void atomic_new(const std::string& path,const Blob& data){
 auto parent=std::filesystem::path(path).parent_path();if(parent.empty())parent=".";
 auto pat=(parent/".glyph-multi-XXXXXX").string();std::vector<char> name(pat.begin(),pat.end());name.push_back(0);
 int fd=mkstemp(name.data());if(fd<0)throw std::runtime_error("output temporary");
 try{size_t i=0;while(i<data.size()){auto n=::write(fd,data.data()+i,data.size()-i);if(n<0&&errno==EINTR)continue;if(n<=0)throw std::runtime_error("output write");i+=size_t(n);}
 if(::close(fd)){fd=-1;throw std::runtime_error("output close");}fd=-1;
 if(::link(name.data(),path.c_str()))throw std::runtime_error("output exists or unavailable");
 ::unlink(name.data());}catch(...){if(fd>=0)::close(fd);::unlink(name.data());throw;}
}
struct Artifact {
 std::array<unsigned char,32> fp{};
 std::vector<U> words,desc;std::vector<std::pair<unsigned,unsigned>> coverage;std::string pin,kind;
 explicit Artifact(){
#ifdef GLYPH_TRAILER_PLAN
  auto packed=glyph_trailer::load(16200000);size_t len=packed.plan.size();const unsigned char* data=packed.plan.data();pin=packed.plan_pin;kind="packed-multi-template";
#else
  // Linker-provided array range, no input-supplied pointers.
  size_t len=reinterpret_cast<uintptr_t>(glyph_multi_embedded_plan_end)-reinterpret_cast<uintptr_t>(glyph_multi_embedded_plan);
  const unsigned char* data=glyph_multi_embedded_plan;pin=glyph_multi_embedded_pin;kind="linked-multi-object";
#endif
  if(len<120||len>16200000||std::memcmp(data,"GLYMMPL1",8))throw 1;
  std::memcpy(fp.data(),data+8,32);
  Bytes b{data,len,104};U n=b.get(),d=b.get();
  if(n<8||n>2000000||d>2048||b.n-b.i!=8*(n+d))throw 1;
  words.reserve(n);desc.reserve(d);for(U j=0;j<n;j++)words.push_back(b.get());for(U j=0;j<d;j++)desc.push_back(b.get());
  Words w{words.data(),words.size()};Plan p(w);Words c{desc.data(),desc.size()};unsigned index=0;
  for(unsigned j=0;j<p.nr;j++){
   unsigned nf=c.bound(2049);if(!nf)throw 1;
   for(unsigned k=0;k<nf;k++){unsigned size=c.bound(257);if(!size||size>p.no-index)throw 1;coverage.emplace_back(index,index+size);index+=size;}
   unsigned nq=c.bound(2049);if(nq>p.no-index)throw 1;index+=nq;
  }
  if(c.i!=c.n||index!=p.no)throw 1;
  // The source compiler determines the grouping. Independent structure
  // check: no duplicate observation and exactly one member of every field.
  std::vector<unsigned> hits(p.no);
  for(const auto& row:p.observed){
   std::fill(hits.begin(),hits.end(),0);for(unsigned v:row)if(++hits[v]!=1)throw 1;
   for(auto [a,z]:coverage){unsigned count=0;for(unsigned v=a;v<z;v++)count+=hits[v];if(count!=1)throw 1;}
  }
 }
 std::vector<U> horizons(const Blob& input,const Plan& p,bool jump)const{
  if(input.size()<40||std::memcmp(input.data(),fp.data(),32))throw 2;
  Bytes b{input.data(),input.size(),32};U batch=b.get(),total=0,events=0;if(!batch||batch>256)throw 2;
  std::vector<U> h;h.reserve(batch);
  for(U j=0;j<batch;j++){
   U t=b.get(),n=b.get();if(t>100000000||n>100000||t>(jump?25600000000ULL:200000000ULL)-total||n>200000-events)throw 2;
   total+=t;events+=n;h.push_back(t);
   U skip=2*p.nr+8*p.nd+p.eb+n*(4+p.nr+p.eb);
   if(skip>b.n-b.i)throw 2;b.i+=skip;
  }
  if(b.i!=b.n)throw 2;return h;
 }
 void verify_result(const Blob& out,const Plan& p,const std::vector<U>& h)const{
  if(out.size()!=40+8*p.ow*h.size()||std::memcmp(out.data(),fp.data(),32))throw 3;
  Bytes b{out.data(),out.size(),32};if(b.get()!=h.size())throw 3;
  for(U t:h){
   if(b.get()!=t)throw 3;
   for(unsigned j=0;j<p.nr;j++)if(b.get()>=p.rs[j])throw 3;
   for(const auto& child:p.children)if(b.get()&~child.mask)throw 3;
   std::vector<U> counts(p.no);
   for(unsigned j=0;j<p.no;j++){U n=b.get(),f=b.get();if(n>t+1||(!n)!=(f==NONE)||(f!=NONE&&f>t))throw 3;counts[j]=n;}
   for(auto [a,z]:coverage){U sum=0;for(unsigned j=a;j<z;j++)sum+=counts[j];if(sum!=t+1)throw 3;}
   for(const auto& child:p.children)for(size_t j=0;j<child.queries.size();j++){
    U hit=b.get(),miss=b.get();if(std::min(hit,miss)!=0||hit==miss||(hit!=NONE&&hit>t)||(miss!=NONE&&miss>t))throw 3;
   }
  }
  if(b.i!=b.n)throw 3;
 }
};
int main(int argc,char** argv){
 try{
  Artifact a;Words w{a.words.data(),a.words.size()};Plan p(w);
  if(argc==2&&std::string(argv[1])=="--verify-plan"){
   std::cout<<"{\"verified_native_structure\":true,\"plan_sha256\":\""<<a.pin<<"\"}\n";return 0;
  }
  std::string input,output,engine="jump";bool got_engine=false;
  for(int i=1;i<argc;i+=2){if(i+1==argc)throw 2;std::string arg=argv[i];if(arg=="--input"&&input.empty())input=argv[i+1];else if(arg=="--output"&&output.empty())output=argv[i+1];else if(arg=="--engine"&&!got_engine){got_engine=true;engine=argv[i+1];}else throw 2;}
  if(input.empty()||output.empty()||(engine!="jump"&&engine!="tick"))throw 2;
  Blob packet=read_file(input,4000000);bool jump=engine=="jump";auto h=a.horizons(packet,p,jump);
  Blob result(40+8*p.ow*h.size());U stats[4]{};
  int rc=glyph_multi_run_stats(jump,a.words.data(),a.words.size(),a.fp.data(),packet.data(),packet.size(),result.data(),result.size(),stats,200000000);
  if(rc)throw rc;a.verify_result(result,p,h);
  U total=0;for(U t:h)total+=t;
  if(stats[0]!=total||stats[1]>total||stats[2]!=total-stats[1]||stats[3]<stats[1]||stats[3]>200000000)throw 3;
  atomic_new(output,result);
  std::cout<<"{\"plan_sha256\":\""<<a.pin<<"\",\"stats\":["<<stats[0]<<","<<stats[1]<<","<<stats[2]<<","<<stats[3]<<"],\"runtime_kind\":\""<<a.kind<<"\"}\n";return 0;
 }catch(int n){std::cerr<<"glyph-multi-prepared: native validation "<<n<<"\n";return 2;}
 catch(const std::exception& e){std::cerr<<"glyph-multi-prepared: "<<e.what()<<"\n";return 2;}
}
