// Generated from a source-verified region plan. Only numeric literals and
// verified action/query operators are emitted. This is not machine-code proof.
#include <array>
#include <vector>
#include <span>
#include <cstdint>
#include <cstddef>
#include <cstring>
#include <stdexcept>
#include <algorithm>
#include <limits>
#include <utility>
namespace glyph_region_specialized_private {
@ARITHMETIC@
@CONSTANTS@
struct Update{unsigned op;U v;};
struct D{unsigned mode;std::array<Update,N>u;unsigned axis;U bound;};
@SELECT@
@MATCH@
@INTERVAL@
constexpr U MAX_WORK=200000000,MAX_TICKS=100000000,MAX_EVENTS=100000;
constexpr size_t MAX_PACKET=64*1024*1024+4096;
using Row=std::array<U,7>;
struct Reader{
 std::span<const uint8_t>b;size_t i=0;
 size_t left()const{return b.size()-i;}
 std::span<const uint8_t> take(size_t n){if(n>left())throw std::runtime_error("truncated specialized packet");auto z=b.subspan(i,n);i+=n;return z;}
 U get(unsigned n){auto z=take(n);U x=0;for(unsigned j=0;j<n;j++)x|=U(z[j])<<(8*j);return x;}
 void magic(const char*m){auto z=take(8);if(std::memcmp(z.data(),m,8))throw std::runtime_error("specialized packet identity");}
 void fingerprint(){auto z=take(32);if(std::memcmp(z.data(),FP.data(),32))throw std::runtime_error("specialized fingerprint");}
 void end()const{if(left())throw std::runtime_error("specialized trailing input");}
};
void put(std::vector<uint8_t>&b,U v,unsigned n=8){for(unsigned j=0;j<n;j++)b.push_back(v>>(8*j));}
void magic(std::vector<uint8_t>&b,const char*m){b.insert(b.end(),m,m+8);}
V one(const D&a,const V&x){V y{};for(unsigned j=0;j<N;j++){auto u=a.u[j];y[j]=u.op==1?u.v:u.op==2?x[j]+u.v:u.op==3?x[j]-u.v:x[j];}return y;}
template<unsigned From,D a,unsigned Fixed,class Add>
inline void leaf(unsigned iv,unsigned&m,V&x,U&t,U end,Add&add){
 U rem=end-t,n=1;V y=one(a,x);bool analytic=false;
 if constexpr(a.mode!=From){
   if constexpr(Fixed==1)n=rem;
   else if constexpr(Fixed==0){D b=select(iv,a.mode,y);if(b.mode==a.mode&&one(b,y)==y)n=rem;}
 }
 else if(y==x)n=rem;
 else if constexpr(a.axis<N){
  bool can=true;for(unsigned j=0;j<N;j++)if(a.u[j].op==1&&y[j]!=x[j])can=false;
  if(can){constexpr auto j=a.axis;constexpr auto u=a.u[j];U q=(u.op==2?a.bound-x[j]:x[j]-a.bound)/u.v;n=q<rem-1?q+1:rem;
   W z=W(x[j])+(u.op==2?W(n)*u.v:-W(n)*u.v);if(z<0||z>MAX[j])throw std::runtime_error("specialized interval bound");y[j]=U(z);analytic=true;}
 }
 add(a.mode,n,t+1);
 @OBSERVE@
 m=a.mode;x=y;t+=n;
}
@DISPATCH@
std::vector<uint8_t> simulate(Reader&r,U&work,U cap,Row& detail){
 r.magic("GLYMREG1");r.fingerprint();
 U ticks=r.get(8),events=r.get(8);unsigned m=r.get(2),iv=r.get(2);V x{};for(auto&v:x)v=r.get(8);
 if(ticks>MAX_TICKS||events>MAX_EVENTS||m>=NM||iv>=NI||r.left()!=events*10)throw std::runtime_error("specialized input bounds");
 for(unsigned j=0;j<N;j++)if(x[j]>MAX[j])throw std::runtime_error("specialized initial counter bound");
 std::array<U,OBS>count{},first;first.fill(NONE);
 auto add=[&](size_t j,U n,U f){if(n){count[j]+=n;first[j]=std::min(first[j],f);}};
 add(m,1,0);for(size_t q=0;q<NQ;q++)if(match(q,m,x))add(NM+q,1,0);
 U start_work=work,t=0;auto advance=[&](U end){
  while(t<end){if(work>=cap)throw std::runtime_error("work budget");++work;dispatch(iv,m,x,t,end,add);}
 };
 U prev=NONE;for(U j=0;j<events;j++){U at=r.get(8);unsigned v=r.get(2);if(at>=ticks||(prev!=NONE&&at<=prev)||v>=NI)throw std::runtime_error("specialized event order");
  // An explicitly repeated input value is not a state-transition boundary.
  if(v!=iv){advance(at);iv=v;}prev=at;
 }
 advance(ticks);r.end();
 U jumps=work-start_work;if(jumps>ticks)throw std::runtime_error("specialized work accounting");
 detail={ticks,jumps,ticks-jumps,0,0,jumps,0};
 std::vector<uint8_t>o;o.reserve(56+16*OBS+2+8*N);magic(o,"GLYMRES1");o.insert(o.end(),FP.begin(),FP.end());put(o,ticks);put(o,OBS);
 for(size_t j=0;j<OBS;j++){put(o,count[j]);put(o,first[j]);}put(o,m,2);for(auto v:x)put(o,v);return o;
}
// Match the resident auto engine's bounded prefix probe locations.
// If any exact periodic prefix might benefit from its outer period proof,
// use the resident engine for the entire packet. A candidate is sufficient
// to fall back (we do not need to prove the full number of repetitions).
bool ordinary_without_periodic_candidate(Reader r){
 r.magic("GLYMREG1");r.fingerprint();
 U ticks=r.get(8),events=r.get(8);unsigned mode=r.get(2),iv=r.get(2);
 r.take(8*N);
 if(ticks>MAX_TICKS||events>MAX_EVENTS||mode>=NM||iv>=NI||r.left()!=events*10)return false;
 if(events<127)return true;
 auto eb=r.take(size_t(events)*10);
 struct Span{U duration;unsigned input;bool operator==(const Span&)const=default;};
 U consumed=0,begin=0,window=128;
 // The generic engine probes once initially, and after at most eight
 // exponentially growing fallback windows if no earlier candidate.
 for(unsigned attempt=0;attempt<=8&&events-consumed>=127&&begin<ticks;attempt++){
  Reader probe{eb.subspan(size_t(consumed)*10)};
  Reader first_event=probe;
  bool zero_initial=begin==0&&consumed==0&&first_event.get(8)==0;
  if(!zero_initial){
   std::array<Span,128> first{};
   U start=begin;unsigned value=iv;U remaining=events-consumed;
   for(size_t j=0;j<first.size();j++){
    U end=ticks;unsigned next=value;
    if(j<remaining){end=probe.get(8);next=probe.get(2);
     if(end>=ticks||end<=start||next>=NI)return false;}
    if(end<=start)return false;
    first[j]={end-start,value};start=end;value=next;
   }
   for(size_t p=1;p<=64&&p*4<=remaining+1;p++){
    bool same=true;for(size_t j=p;j<first.size();j++)if(first[j]!=first[j%p]){same=false;break;}
    if(same)return false;
   }
  }
  if(attempt==8)break;
  U next_count=std::min(events,consumed+window);
  if(next_count<=consumed)return false;
  Reader last{eb.subspan(size_t(next_count-1)*10)};
  U next_begin=last.get(8);unsigned next_input=last.get(2);
  if(next_begin>=ticks||next_begin<begin||next_input>=NI)return false;
  begin=next_begin;iv=next_input;consumed=next_count;
  window=std::min<U>(4096,window*2);
 }
 return true;
}
void message(char* out,size_t n,const char* msg){if(!out||!n)return;size_t k=std::min(n-1,std::strlen(msg));std::memcpy(out,msg,k);out[k]=0;}
} // namespace
extern "C" int glyph_region_specialized_matches(const uint8_t* fp,const char* plan_sha){
 using namespace glyph_region_specialized_private;
 return fp&&plan_sha&&!std::memcmp(fp,FP.data(),32)&&!std::strcmp(plan_sha,PLAN_SHA);
}
extern "C" int glyph_region_specialized_supports(const char* packet,size_t bytes){
 using namespace glyph_region_specialized_private;
 // Only dispatch ordinary input. The prepared runner has already checked
 // packet shape and horizon; malformed/compact input always uses generic.
 if(!packet||bytes<56||bytes>MAX_PACKET)return 0;
 try{
  Reader r{std::span<const uint8_t>(reinterpret_cast<const uint8_t*>(packet),bytes)};
  if(!std::memcmp(packet,"GLYMREG1",8))return ordinary_without_periodic_candidate(r);
  r.magic("GLYMBAI1");r.fingerprint();U n=r.get(8);if(!n||n>256)return 0;
  for(U j=0;j<n;j++){U len=r.get(8);if(len<56||len>r.left())return 0;Reader item{r.take(size_t(len))};if(!ordinary_without_periodic_candidate(item))return 0;}
  r.end();return 1;
 }catch(...){return 0;}
}
extern "C" int glyph_region_specialized_run_detailed(const void*,const char* packet,size_t bytes,unsigned engine,
 uint64_t cap,char* result,size_t result_cap,size_t* used,uint64_t* stats,uint64_t* detail,size_t detail_words,char* error,size_t error_len){
 using namespace glyph_region_specialized_private;
 if(used)*used=0;if(stats)std::fill(stats,stats+7,0);
 if(detail&&detail_words<=256*7)std::fill(detail,detail+detail_words,0);
 try{
  if(!packet||!result||!used||!stats||!detail||!detail_words||detail_words%7||detail_words>256*7||
     bytes<56||bytes>MAX_PACKET||!cap||cap>MAX_WORK||engine!=4)throw std::runtime_error("specialized execution parameters");
  if(!glyph_region_specialized_supports(packet,bytes))throw std::runtime_error("specialized packet requires resident fallback");
  Reader r{std::span<const uint8_t>(reinterpret_cast<const uint8_t*>(packet),bytes)};
  U work=0;std::vector<uint8_t>o;std::vector<Row> rows;
  bool batch=!std::memcmp(packet,"GLYMBAI1",8);
  if(batch){
   r.magic("GLYMBAI1");r.fingerprint();U n=r.get(8);if(!n||n>256||detail_words!=7*n)throw std::runtime_error("specialized batch bounds");
   rows.resize(n);magic(o,"GLYMBAO1");o.insert(o.end(),FP.begin(),FP.end());put(o,n);
   for(U j=0;j<n;j++){U len=r.get(8);if(len<56||len>r.left())throw std::runtime_error("specialized item length");Reader item{r.take(size_t(len))};auto v=simulate(item,work,cap,rows[j]);put(o,v.size());o.insert(o.end(),v.begin(),v.end());}
   r.end();
  }else{
   if(detail_words!=7)throw std::runtime_error("specialized single detail size");
   rows.resize(1);o=simulate(r,work,cap,rows[0]);
  }
  if(o.size()>result_cap)throw std::runtime_error("specialized output capacity");
  Row agg{};for(const auto& row:rows)for(size_t j=0;j<7;j++)agg[j]+=row[j];
  if(agg[0]!=agg[1]+agg[2]||agg[5]!=work)throw std::runtime_error("specialized aggregate work accounting");
  std::memcpy(result,o.data(),o.size());*used=o.size();std::copy(agg.begin(),agg.end(),stats);
  for(size_t i=0;i<rows.size();i++)std::copy(rows[i].begin(),rows[i].end(),detail+7*i);
  return 0;
 }catch(const std::exception& e){message(error,error_len,e.what());return 1;}catch(...){message(error,error_len,"specialized execution failure");return 1;}
}
