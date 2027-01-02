// Explicit ahead-of-time prepared region executor (Linux/POSIX).
// Trusted compiler artifact + separately pinned native runtime. The
// original source proof is NOT recomputed here. No effectful host actions.
#include <algorithm>
#include <array>
#include <cerrno>
#include <cstdint>
#include <cstring>
#ifndef GLYPH_EMBEDDED_PLAN
#include <dlfcn.h>
#endif
#include <fcntl.h>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <limits>
#include <map>
#ifndef GLYPH_EMBEDDED_PLAN
#include <openssl/sha.h>
#endif
#include <stdexcept>
#include <string>
#include <unistd.h>
#include <vector>
#ifdef GLYPH_TRAILER_PLAN
#include "glyph_aot_trailer.hpp"
#endif
using U=uint64_t;
using Bytes=std::vector<unsigned char>;
constexpr U MAX_TICKS=100000000,MAX_EVENTS=100000,MAX_WORK=200000000;
constexpr size_t MAX_PACKET=64*1024*1024+4096,MAX_WORDS=200000,PLAN_HEADER=112;
constexpr U UNSET=std::numeric_limits<U>::max();
struct Reader{
 const unsigned char* p;size_t left;
 const unsigned char* take(size_t n){if(n>left)throw std::runtime_error("truncated bytes");auto q=p;p+=n;left-=n;return q;}
 template<class T>T get(){auto q=take(sizeof(T));T x=0;for(size_t j=0;j<sizeof(T);j++)x|=T(T(q[j])<<(j*8));return x;}
 void magic(const char* m){if(std::memcmp(take(8),m,8))throw std::runtime_error("wire magic");}
 void end()const{if(left)throw std::runtime_error("trailing bytes");}
};
Bytes read_file(const std::string& path,size_t maximum){
 std::ifstream f(path,std::ios::binary|std::ios::ate);if(!f)throw std::runtime_error("cannot open input");
 auto n=f.tellg();if(n<0||U(n)>maximum)throw std::runtime_error("input size");
 Bytes data(static_cast<size_t>(n));f.seekg(0);if(n&&!f.read(reinterpret_cast<char*>(data.data()),n))throw std::runtime_error("input changed/truncated");
 if(f.peek()!=EOF)throw std::runtime_error("input grew");return data;
}
std::string hex(const unsigned char* x,size_t n){static const char* digits="0123456789abcdef";std::string out;out.reserve(n*2);for(size_t j=0;j<n;j++){out+=digits[x[j]>>4];out+=digits[x[j]&15];}return out;}
#ifndef GLYPH_EMBEDDED_PLAN
std::string sha(const Bytes& data){std::array<unsigned char,32> d{};SHA256(data.data(),data.size(),d.data());return hex(d.data(),d.size());}
void verify_pin(const Bytes& b,const std::string& pin,const char* what){
 if(pin.size()!=64||pin.find_first_not_of("0123456789abcdef")!=std::string::npos||sha(b)!=pin)throw std::runtime_error(std::string(what)+" SHA256 mismatch");
}
#endif
void write_all(int fd,const unsigned char* data,size_t n){
 while(n){auto z=::write(fd,data,n);if(z<0&&errno==EINTR)continue;if(z<=0)throw std::runtime_error("file write failed");data+=z;n-=size_t(z);}
}
void atomic_new(const std::string& path,const Bytes& data){
 auto parent=std::filesystem::path(path).parent_path();if(parent.empty())parent=".";
 auto templ=(parent/".glyph-prepared-XXXXXX").string();std::vector<char> name(templ.begin(),templ.end());name.push_back(0);
 int fd=mkstemp(name.data());if(fd<0)throw std::runtime_error("cannot create private output");
 try {write_all(fd,data.data(),data.size());if(::close(fd)!=0){fd=-1;throw std::runtime_error("output close failed");}fd=-1;
   if(::link(name.data(),path.c_str())!=0)throw std::runtime_error("destination exists or cannot create output");::unlink(name.data());
 }catch(...){if(fd>=0)::close(fd);::unlink(name.data());throw;}
}
#ifndef GLYPH_EMBEDDED_PLAN
struct Library{
 void* handle=nullptr;
 explicit Library(const Bytes& bytes){
  char dir[]="/tmp/glyph-prepared-lib-XXXXXX";
  if(!mkdtemp(dir))throw std::runtime_error("cannot make private runtime directory");
  std::string file=std::string(dir)+"/runtime.so";
  int fd=-1;
  try{
   fd=::open(file.c_str(),O_WRONLY|O_CREAT|O_EXCL,0600);if(fd<0)throw std::runtime_error("cannot create private runtime");
   write_all(fd,bytes.data(),bytes.size());if(::close(fd)!=0){fd=-1;throw std::runtime_error("runtime close failed");}fd=-1;
   handle=dlopen(file.c_str(),RTLD_NOW|RTLD_LOCAL);
   if(!handle)throw std::runtime_error(std::string("native runtime load: ")+dlerror());
   ::unlink(file.c_str());::rmdir(dir);
  }catch(...){if(fd>=0)::close(fd);::unlink(file.c_str());::rmdir(dir);throw;}
 }
 ~Library(){if(handle)dlclose(handle);}
 template<class T>T symbol(const char* name){auto f=dlsym(handle,name);if(!f)throw std::runtime_error(std::string("missing native symbol ")+name);return reinterpret_cast<T>(f);}
};
#endif
struct Plan{
 std::array<unsigned char,32> fp{},source{},original{};
 std::vector<U> words,maxima;size_t counters,modes,queries,record;bool relational;
 explicit Plan(const Bytes& bytes){
  Reader in{bytes.data(),bytes.size()};in.magic("GLYMPLN1");
  std::memcpy(fp.data(),in.take(32),32);std::memcpy(source.data(),in.take(32),32);std::memcpy(original.data(),in.take(32),32);
  U n=in.get<U>();if(n<5||n>MAX_WORDS||in.left!=8*n)throw std::runtime_error("prepared plan word count");
  words.reserve(size_t(n));for(U j=0;j<n;j++)words.push_back(in.get<U>());in.end();
  U tag=words[0];relational=tag>=256;counters=size_t(relational?tag-256:tag);modes=words[1];queries=words[3];
  if(counters>4||!modes||modes>32||queries>32||!words[2]||words[2]>256||!words[4]||words[4]>16384)throw std::runtime_error("prepared dimensions");
  size_t pos=5;
  if(relational){if(words.size()<=pos||counters<2||!words[pos]||words[pos]>6)throw std::runtime_error("prepared relation dimensions");pos+=1+2*size_t(words[pos]);}
  if(pos+counters>words.size())throw std::runtime_error("prepared counter maxima");
  for(size_t j=0;j<counters;j++){U v=words[pos+j];if(v!=UINT8_MAX&&v!=UINT16_MAX&&v!=UINT32_MAX&&v!=UINT64_MAX)throw std::runtime_error("prepared unsigned type");maxima.push_back(v);}
  record=56+16*(modes+queries)+2+8*counters;
 }
 void check_fp(Reader& in)const{if(std::memcmp(in.take(32),fp.data(),32))throw std::runtime_error("fingerprint mismatch");}
 U item_horizon(Reader& in)const{
  auto m=in.take(8);bool compact=!std::memcmp(m,"GLYMRPT1",8);
  if(!compact&&std::memcmp(m,"GLYMREG1",8))throw std::runtime_error("input item magic");check_fp(in);
  U ticks=in.get<U>(),events=in.get<U>();
  if(ticks>MAX_TICKS||events>(compact?64:MAX_EVENTS)||in.left!=4+8*counters+10*events+(compact?8:0))throw std::runtime_error("input item bounds");
  in.take(in.left);return ticks;
 }
 std::vector<U> horizons(const Bytes& data,bool& batch)const{
  Reader in{data.data(),data.size()};if(in.left<56)throw std::runtime_error("short input");
  std::vector<U> h;batch=!std::memcmp(in.p,"GLYMBAI1",8);
  if(!batch){h.push_back(item_horizon(in));in.end();return h;}
  in.magic("GLYMBAI1");check_fp(in);U n=in.get<U>();if(!n||n>256)throw std::runtime_error("batch count");
  U total=0;for(U j=0;j<n;j++){U z=in.get<U>();if(z<56||z>1001000||z>64*1024*1024-total)throw std::runtime_error("batch item size");total+=z;Reader item{in.take(size_t(z)),size_t(z)};h.push_back(item_horizon(item));item.end();}
  in.end();return h;
 }
 void checked_record(Reader& in,U ticks)const{
  in.magic("GLYMRES1");check_fp(in);if(in.get<U>()!=ticks||in.get<U>()!=modes+queries)throw std::runtime_error("result identity");
  std::array<U,32> counts{};U sum=0;
  for(size_t j=0;j<modes+queries;j++){
   U c=in.get<U>(),f=in.get<U>();
   if(c>ticks+1||(c==0)!=(f==UNSET)||(c&&(f>ticks||c>ticks-f+1)))throw std::runtime_error("observation coverage");
   if(j<modes){counts[j]=c;sum+=c;}
  }
  auto m=in.get<uint16_t>();if(sum!=ticks+1||m>=modes||!counts[m])throw std::runtime_error("mode coverage");
  for(auto mx:maxima)if(in.get<U>()>mx)throw std::runtime_error("counter coverage");
  in.end();
 }
 void checked_output(const Bytes& data,const std::vector<U>& h,bool batch)const{
  Reader in{data.data(),data.size()};
  if(!batch){checked_record(in,h[0]);return;}
  in.magic("GLYMBAO1");check_fp(in);if(in.get<U>()!=h.size())throw std::runtime_error("batch result identity");
  for(U t:h){U len=in.get<U>();if(len!=record)throw std::runtime_error("batch result record length");Reader item{in.take(size_t(len)),size_t(len)};checked_record(item,t);}
  in.end();
 }
};
using Abi=unsigned(*)();
using Create=void*(*)(const U*,size_t,const uint8_t*,char*,size_t);
using Destroy=void(*)(void*);
using Run=int(*)(const void*,const char*,size_t,unsigned,U,char*,size_t,size_t*,U*,U*,size_t,char*,size_t);
struct Handle{void* p;Destroy destroy;~Handle(){if(p)destroy(p);}};
#ifdef GLYPH_EMBEDDED_PLAN
#ifndef GLYPH_TRAILER_PLAN
extern const unsigned char glyph_embedded_plan[];
extern const size_t glyph_embedded_plan_len;
extern const char glyph_embedded_plan_sha[];
extern const char glyph_embedded_runtime_sha[];
#endif
extern "C" unsigned glyph_region_resident_abi();
extern "C" void* glyph_region_create(const U*,size_t,const uint8_t*,char*,size_t);
extern "C" void glyph_region_destroy(void*);
extern "C" int glyph_region_run_detailed(const void*,const char*,size_t,unsigned,U,char*,size_t,size_t*,U*,U*,size_t,char*,size_t);
#ifdef GLYPH_SPECIALIZED_REGION
extern "C" int glyph_region_specialized_matches(const uint8_t*,const char*);
extern "C" int glyph_region_specialized_supports(const char*,size_t);
extern "C" int glyph_region_specialized_run_detailed(const void*,const char*,size_t,unsigned,U,char*,size_t,size_t*,U*,U*,size_t,char*,size_t);
#endif

#endif

int main(int argc,char** argv){
 try{
  if(argc==2&&std::string(argv[1])=="--help"){
#ifdef GLYPH_EMBEDDED_PLAN
   std::cout<<"glyph-compiled-region --input FILE --output NEW [--engine auto|drift|cycle|region|tick]\n";
#else
   std::cout<<"glyph-region-prepared --plan FILE --plan-sha256 HEX --runtime FILE --runtime-sha256 HEX --input FILE --output NEW [--engine auto|drift|cycle|region|tick]\n";
#endif
   return 0;}

#ifdef GLYPH_EMBEDDED_PLAN
  if(argc==2&&std::string(argv[1])=="--verify-plan"){
#ifdef GLYPH_TRAILER_PLAN
    auto embedded=glyph_trailer::load(PLAN_HEADER+8*MAX_WORDS);Plan p(embedded.plan);auto plan_pin=embedded.plan_pin;
#else
    if(glyph_embedded_plan_len>PLAN_HEADER+8*MAX_WORDS)throw std::runtime_error("embedded plan size");
    Bytes data(glyph_embedded_plan,glyph_embedded_plan+glyph_embedded_plan_len);Plan p(data);std::string plan_pin=glyph_embedded_plan_sha;
#endif
    if(glyph_region_resident_abi()!=1)throw std::runtime_error("linked native ABI");
    std::array<char,256> err{};Handle h{glyph_region_create(p.words.data(),p.words.size(),p.fp.data(),err.data(),err.size()),&glyph_region_destroy};
    if(!h.p)throw std::runtime_error(std::string("linked plan validation: ")+err.data());
#ifdef GLYPH_SPECIALIZED_REGION
    if(!glyph_region_specialized_matches(p.fp.data(),plan_pin.c_str()))throw std::runtime_error("specialized plan identity");
#endif

    std::cout<<"{\"verified_native_structure\":true,\"plan_sha256\":\""<<plan_pin<<"\",\"route\":\""<<(p.relational?"relational":"ordinary")<<"\"";
#ifdef GLYPH_SPECIALIZED_REGION
    std::cout<<",\"verified_specialized_identity\":true";
#endif
    std::cout<<"}\n";
    return 0;
  }
#endif
  std::map<std::string,std::string> flags;
  for(int j=1;j<argc;j+=2){
   if(j+1>=argc)throw std::runtime_error("missing argument");std::string k=argv[j];
#ifdef GLYPH_EMBEDDED_PLAN
   if(k!="--input"&&k!="--output"&&k!="--engine")throw std::runtime_error("unknown compiled flag");
#else
   if(k!="--plan"&&k!="--plan-sha256"&&k!="--runtime"&&k!="--runtime-sha256"&&k!="--input"&&k!="--output"&&k!="--engine")throw std::runtime_error("unknown flag");
#endif
   if(!flags.emplace(k,argv[j+1]).second)throw std::runtime_error("duplicate flag");
  }
#ifdef GLYPH_EMBEDDED_PLAN
  for(auto k:{"--input","--output"})if(!flags.count(k))throw std::runtime_error("missing required argument");
#else
  for(auto k:{"--plan","--plan-sha256","--runtime","--runtime-sha256","--input","--output"})if(!flags.count(k))throw std::runtime_error("missing required pinned argument");
#endif
  auto name=flags.count("--engine")?flags["--engine"]:"auto";
  std::map<std::string,unsigned> engines{{"tick",0},{"region",1},{"cycle",2},{"drift",3},{"auto",4}};
  if(!engines.count(name))throw std::runtime_error("unknown engine");
#ifdef GLYPH_EMBEDDED_PLAN
  // The compiled executable is the trusted build artifact. The linker
  // independently checked plan and object bytes before embedding them.
  // No runtime native loading or external plan argument is accepted.
#ifdef GLYPH_TRAILER_PLAN
  auto embedded=glyph_trailer::load(PLAN_HEADER+8*MAX_WORDS);Plan p(embedded.plan);
  std::string plan_pin=embedded.plan_pin,runtime_pin=embedded.template_pin,runtime_kind="packed-template";
#else
  if(glyph_embedded_plan_len>PLAN_HEADER+8*MAX_WORDS)throw std::runtime_error("embedded plan size");
  Bytes plan_bytes(glyph_embedded_plan,glyph_embedded_plan+glyph_embedded_plan_len);
  Plan p(plan_bytes);
  std::string plan_pin=glyph_embedded_plan_sha,runtime_pin=glyph_embedded_runtime_sha,runtime_kind="linked-object";
#endif
  auto input=read_file(flags["--input"],MAX_PACKET);bool batch=false;auto horizons=p.horizons(input,batch);
  if(glyph_region_resident_abi()!=1)throw std::runtime_error("linked native ABI");
  Create create=&glyph_region_create;Destroy destroy=&glyph_region_destroy;Run run=&glyph_region_run_detailed;

#else
  auto plan_bytes=read_file(flags["--plan"],PLAN_HEADER+8*MAX_WORDS);verify_pin(plan_bytes,flags["--plan-sha256"],"prepared plan");Plan p(plan_bytes);
  auto input=read_file(flags["--input"],MAX_PACKET);bool batch=false;auto horizons=p.horizons(input,batch);
  auto native=read_file(flags["--runtime"],64*1024*1024);verify_pin(native,flags["--runtime-sha256"],"native runtime");
  Library lib(native);if(lib.symbol<Abi>("glyph_region_resident_abi")()!=1)throw std::runtime_error("native ABI");
  auto create=lib.symbol<Create>("glyph_region_create");auto destroy=lib.symbol<Destroy>("glyph_region_destroy");auto run=lib.symbol<Run>("glyph_region_run_detailed");
  std::string plan_pin=flags["--plan-sha256"],runtime_pin=flags["--runtime-sha256"],runtime_kind="pinned-shared";
#endif

#ifdef GLYPH_SPECIALIZED_REGION
  if(!glyph_region_specialized_matches(p.fp.data(),plan_pin.c_str()))throw std::runtime_error("specialized plan identity");
  bool specialized=engines[name]==4&&glyph_region_specialized_supports(reinterpret_cast<const char*>(input.data()),input.size());
  if(specialized)run=&glyph_region_specialized_run_detailed;
#endif
  std::array<char,256> err{};Handle h{nullptr,destroy};
#ifdef GLYPH_SPECIALIZED_REGION
  // This immutable linked plan and the native structure were checked by
  // --verify-plan before publication. The source-specific object checks
  // its full embedded plan pin and fingerprint and needs no resident
  // plan construction. Generic fallback still validates every plan.
  if(!specialized)
#endif
  {
    h.p=create(p.words.data(),p.words.size(),p.fp.data(),err.data(),err.size());
    if(!h.p)throw std::runtime_error(std::string("native plan validation: ")+err.data());
  }
  size_t cap=batch?48+horizons.size()*(8+p.record):p.record;Bytes output(cap);
  size_t used=0;std::array<U,7> stats{};std::vector<U> rows(7*horizons.size());
  int rc=run(h.p,reinterpret_cast<const char*>(input.data()),input.size(),engines[name],MAX_WORK,reinterpret_cast<char*>(output.data()),cap,&used,stats.data(),rows.data(),rows.size(),err.data(),err.size());
  if(rc||used!=cap)throw std::runtime_error(std::string("native execution: ")+err.data());
  std::array<U,7> sum{};
  for(size_t j=0;j<horizons.size();j++){const U* r=rows.data()+7*j;if(r[0]!=horizons[j]||r[0]!=r[1]+r[2]+r[3]+r[4])throw std::runtime_error("item work accounting");
    for(size_t k=0;k<7;k++){if(r[k]>UNSET-sum[k])throw std::runtime_error("work accounting overflow");sum[k]+=r[k];}}
  if(sum!=stats||stats[5]>MAX_WORK)throw std::runtime_error("aggregate work accounting");
  p.checked_output(output,horizons,batch);atomic_new(flags["--output"],output);
  std::cout<<"{\"format\":\"glyph.region-prepared-result.v1\",\"route\":\""<<(p.relational?"relational":"ordinary")<<"\",\"plan_sha256\":\""<<plan_pin<<"\",\"runtime_sha256\":\""<<runtime_pin<<"\",\"runtime_kind\":\""<<runtime_kind<<"\",\"source_sha256\":\""<<hex(p.source.data(),32)<<"\",\"fingerprint_hex\":\""<<hex(p.fp.data(),32)<<"\",\"scenarios\":"<<horizons.size()<<",\"output_bytes\":"<<cap<<",\"stats_fields\":[\"logical\",\"jumps\",\"region_skipped\",\"exact_skipped\",\"drift_skipped\",\"charged\",\"drift_rejections\"],\"stats\":[";
  for(size_t k=0;k<7;k++){if(k)std::cout<<',';std::cout<<stats[k];}
  std::cout<<"],\"details\":[";for(size_t j=0;j<horizons.size();j++){if(j)std::cout<<',';std::cout<<'[';for(size_t k=0;k<7;k++){if(k)std::cout<<',';std::cout<<rows[7*j+k];}std::cout<<']';}std::cout<<"]";
#ifdef GLYPH_SPECIALIZED_REGION
  std::cout<<",\"execution_engine\":\""<<(specialized?"specialized":"generic")<<"\"";
#endif
  std::cout<<"}\n";
  return 0;
 }catch(const std::exception& e){std::cerr<<"glyph-region-prepared: "<<e.what()<<'\n';return 2;}
}
