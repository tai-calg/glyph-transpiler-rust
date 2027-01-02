// Experimental bounded joint-root runtime. Independent of Glyph source.
#include <array>
#include <bit>
#include <cstdint>
#include <cstddef>
#include <cstring>
#include <vector>
#include <span>
#include <stdexcept>
#include <algorithm>
#include <unordered_map>
#include <mutex>
#include <memory>
#include <type_traits>
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__)) && !defined(GLYPH_DISABLE_SHARED_SIMD)
#include <immintrin.h>
#define GLYPH_SHARED_SIMD 1
#endif
namespace glyph_multi_shared_private {
using U=uint64_t;
constexpr U NONE=~U(0);
struct Words{
 const U* p;size_t n,i=0;
 U get(){if(i>=n)throw 1;return p[i++];}
 unsigned bound(U lim){U v=get();if(v>=lim)throw 1;return unsigned(v);}
};
struct Bytes{
 const unsigned char* p;size_t n,i=0;
 U get(unsigned k=8){if(k>n-i)throw 2;
  if constexpr(std::endian::native==std::endian::little){
   if(k==8){U z;std::memcpy(&z,p+i,8);i+=8;return z;}
   if(k==4){uint32_t z;std::memcpy(&z,p+i,4);i+=4;return z;}
   if(k==1)return p[i++];
   if(!k)return 0;
  }
  U z=0;for(unsigned j=0;j<k;j++)z|=U(p[i++])<<(j*8);return z;}
};
struct Out{
 unsigned char* p;size_t n,i=0;
 void put(U v){if(n-i<8)throw 3;
  if constexpr(std::endian::native==std::endian::little){std::memcpy(p+i,&v,8);i+=8;}
  else for(unsigned j=0;j<8;j++)p[i++]=v>>(j*8);}
};
struct Matrix{bool shift;std::vector<U> words;};
#include "glyph_multi_packed_lanes.hpp"
struct Action{unsigned mode;U off;};
struct Child{unsigned width;U mask;U signature=0;std::vector<std::pair<U,bool>> queries;std::vector<Matrix> matrices;std::vector<Action> actions;};
#include "glyph_multi_input_quotient.hpp"
struct Plan{
 unsigned nr,nd,ns,ni,ne,no,eb,ow;std::vector<unsigned> rs,is,states,next,valid;
 std::vector<std::vector<unsigned>> observed;std::vector<Child> children;std::array<unsigned,16> power_class{},run_end{};bool has_shared=false,has_lane_group=false;
 std::vector<unsigned> canonical_inputs;std::vector<bool> exact_hold;std::vector<FastShift> fast_shift;
 unsigned lane_width=0;std::vector<PackedSet> lane_tables;
 explicit Plan(Words& w){
  nr=w.bound(9);nd=w.bound(17);ns=w.bound(257);ni=w.bound(65537);ne=w.bound(257);no=w.bound(2049);eb=w.bound(2);ow=w.bound(16385);
  if((nr?no==0:(ns!=1||ni!=1||no!=0))||!nd||!ns||!ni||!ne||ns*ni>65536||ns*ne>65536||ni*ne>65536||(ne&(ne-1))||eb!=unsigned(ne>1))throw 1;
  unsigned rprod=1,iprod=1;
  for(unsigned j=0;j<nr;j++){unsigned v=w.bound(257);if(!v||rprod>ns/v)throw 1;rprod*=v;rs.push_back(v);}
  for(unsigned j=0;j<nr;j++){unsigned v=w.bound(257);if(!v||iprod>ni/v)throw 1;iprod*=v;is.push_back(v);}
  if(rprod!=ns||iprod!=ni)throw 1;
  for(unsigned x=0;x<ns;x++)for(unsigned j=0;j<nr;j++)states.push_back(w.bound(rs[j]));
  for(unsigned j=0;j<ns*ni;j++)next.push_back(w.bound(ns));
  for(unsigned j=0;j<ni*ne;j++)valid.push_back(w.bound(2));
  for(unsigned x=0;x<ns;x++){unsigned k=w.bound(no+1);std::vector<unsigned> a;for(unsigned j=0;j<k;j++)a.push_back(w.bound(no));observed.push_back(std::move(a));}
  unsigned countq=0;
  for(unsigned j=0;j<nd;j++){
   Child c;c.width=w.bound(65);if(!c.width)throw 1;c.mask=c.width==64?NONE:((U(1)<<c.width)-1);
   unsigned nq=w.bound(4097),nm=w.bound(65537);if(!nm)throw 1;countq+=nq;
   for(unsigned k=0;k<nq;k++){U mask=w.get();bool val=w.bound(2);if(mask&~c.mask)throw 1;c.queries.emplace_back(mask,val);}
   for(unsigned k=0;k<nm;k++){
    Matrix m;m.shift=w.bound(2);unsigned cnt=w.bound(129);if((m.shift&&(cnt%2||cnt>24))||(!m.shift&&cnt!=c.width))throw 1;
    for(unsigned i=0;i<cnt;i++)m.words.push_back(w.get());
    if(m.shift){for(unsigned i=0;i<cnt;i+=2){U d=m.words[i],mask=m.words[i+1];if(d>126||(mask&~c.mask))throw 1;
     if(d>=63){unsigned s=d-63;if(s&&mask>>(64-s))throw 1;if((mask<<s)&~c.mask)throw 1;}
     else {unsigned s=63-d;if(mask&((U(1)<<s)-1))throw 1;}}}
    else for(U x:m.words)if(x&~c.mask)throw 1;
    c.matrices.push_back(std::move(m));
   }
   for(unsigned k=0;k<ns*ne;k++){unsigned mode=w.bound(nm);U off=w.get();if(off&~c.mask)throw 1;c.actions.push_back({mode,off});}
   children.push_back(std::move(c));
  }
  if(w.i!=w.n||ow!=1+nr+nd+2*no+2*countq)throw 1;
  canonical_inputs=zero_root_input_quotient(*this);exact_hold=zero_root_identity(*this);fast_shift=zero_root_compact_actions(*this);
  // The common one-child runtime never scans transform identities.
  // For multi-child plans, hash only as a candidate index; compare all
  // actual matrices and actions before sharing, even on a collision.
  if(nd<=1)return;
  for(auto& c:children){
   auto mix=[&](U x){c.signature=(c.signature^x)*0x9e3779b97f4a7c15ULL+0x517cc1b727220a95ULL;};
   mix(c.width);mix(c.matrices.size());
   for(auto& m:c.matrices){mix(m.shift);mix(m.words.size());for(U x:m.words)mix(x);}
   for(auto& a:c.actions){mix(a.mode);mix(a.off);}
  }
  for(unsigned j=0;j<nd;++j){
   unsigned cls=j;auto& a=children[j];
   for(unsigned k=0;k<j;++k){
    auto& b=children[k];if(a.signature!=b.signature||a.width!=b.width||a.matrices.size()!=b.matrices.size()||a.actions.size()!=b.actions.size())continue;
    bool same=true;
    for(size_t i=0;i<a.matrices.size()&&same;++i)if(a.matrices[i].shift!=b.matrices[i].shift||a.matrices[i].words!=b.matrices[i].words)same=false;
    for(size_t i=0;i<a.actions.size()&&same;++i)if(a.actions[i].mode!=b.actions[i].mode||a.actions[i].off!=b.actions[i].off)same=false;
    if(same){cls=power_class[k];has_shared=true;break;}
   }
   power_class[j]=cls;
  }
  for(unsigned j=0;j<nd;){unsigned k=j+1;while(k<nd&&power_class[k]==power_class[j])++k;run_end[j]=k;has_lane_group|=k-j>=4;j=k;}
 }
 // Only prepared handles pay this bounded structural preparation cost.
 void prepare_lanes(){
  if(nd<4||has_lane_group)return;lane_width=packed_width();if(!lane_width)return;
  if(ns*ne>1024)return;
  lane_tables.resize(ns*ne);bool any=false;
  for(unsigned k=0;k<ns*ne;k++){lane_tables[k]=pack_maps(nd,lane_width,[&](unsigned j){auto& c=children[j];auto a=c.actions[k];return std::pair<const Matrix*,U>{&c.matrices[a.mode],a.off};});any|=!lane_tables[k].empty();}
  if(!any)lane_tables.clear();
 }
 unsigned index(Bytes& b,const std::vector<unsigned>& sizes)const{unsigned r=0;for(auto n:sizes){U v=b.get(1);if(v>=n)throw 2;r=r*n+unsigned(v);}return r;}
 std::pair<unsigned,unsigned> input(Bytes& b)const{unsigned k=index(b,is);U e=b.get(eb);if(e>=ne||!valid[k*ne+e])throw 2;return {k,unsigned(e)};}
};
static U apply(const Matrix& m,U z){
 U out=0;
 if(m.shift){for(size_t j=0;j<m.words.size();j+=2){
   unsigned d=m.words[j];U v=z&m.words[j+1];out^=d>=63?v<<(d-63):v>>(63-d);
 }}else while(z){unsigned j=std::countr_zero(z);out^=m.words[j];z&=z-1;}
 return out;
}
// A contiguous class is established by exact matrix/action equality in Plan.
// Every SIMD lane has independent state; bitwise shift, mask, XOR and offset
// are exactly the scalar map. Remainders use the scalar map unchanged.
using LaneApply=void(*)(const Matrix&,U,U*,unsigned);
static void lane_scalar(const Matrix& m,U off,U* z,unsigned n){for(unsigned j=0;j<n;++j)z[j]=apply(m,z[j])^off;}
#ifdef GLYPH_SHARED_SIMD
__attribute__((target("avx2"))) static void lane_avx2(const Matrix& m,U off,U* z,unsigned n){
 unsigned j=0;
 for(;j+4<=n;j+=4){
  auto v=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(z+j));
  auto a=_mm256_set1_epi64x(off);
  for(size_t k=0;k<m.words.size();k+=2){unsigned d=m.words[k];auto q=_mm256_and_si256(v,_mm256_set1_epi64x(m.words[k+1]));auto c=_mm_cvtsi64_si128(d>=63?d-63:63-d);a=_mm256_xor_si256(a,d>=63?_mm256_sll_epi64(q,c):_mm256_srl_epi64(q,c));}
  _mm256_storeu_si256(reinterpret_cast<__m256i*>(z+j),a);
 }
 lane_scalar(m,off,z+j,n-j);
}
__attribute__((target("avx512f,avx2"))) static void lane_avx512(const Matrix& m,U off,U* z,unsigned n){
 unsigned j=0;
 for(;j+8<=n;j+=8){
  auto v=_mm512_loadu_si512(z+j),a=_mm512_set1_epi64(off);
  for(size_t k=0;k<m.words.size();k+=2){unsigned d=m.words[k];auto q=_mm512_and_si512(v,_mm512_set1_epi64(m.words[k+1]));auto c=_mm_cvtsi64_si128(d>=63?d-63:63-d);a=_mm512_xor_si512(a,d>=63?_mm512_sll_epi64(q,c):_mm512_srl_epi64(q,c));}
  _mm512_storeu_si512(z+j,a);
 }
 lane_avx2(m,off,z+j,n-j);
}
#endif
static LaneApply select_lane(const Plan& p){
#ifdef GLYPH_SHARED_SIMD
 if(p.has_lane_group){if(__builtin_cpu_supports("avx512f")&&__builtin_cpu_supports("avx2"))return lane_avx512;if(__builtin_cpu_supports("avx2"))return lane_avx2;}
#endif
 return nullptr;
}
template<class Get> static void apply_packed(const PackedSet& groups,unsigned nd,U* z,Get get){
 unsigned at=0;auto& groups_ref=groups;
 auto scalar=[&](unsigned j){auto [m,o]=get(j);z[j]=apply(*m,z[j])^o;};
 for(const auto& g:groups_ref){
  for(;at<g.start;at++)scalar(at);
#ifdef GLYPH_SHARED_SIMD
  if(g.width==8)packed_apply8(g,z+at);else packed_apply4(g,z+at);
#else
  for(unsigned j=at;j<at+g.width;j++)scalar(j);
#endif
  at+=g.width;
 }
 for(;at<nd;at++)scalar(at);
}
struct Affine{
 std::array<U,64> cols{};
 U off=0;
};
static U linear(const Affine& a,U z){
 U out=0;while(z){unsigned j=std::countr_zero(z);out^=a.cols[j];z&=z-1;}return out;
}
#include "glyph_multi_span_lookup.hpp"
static Affine square(const Affine& a,unsigned width){
 Affine b;b.off=linear(a,a.off)^a.off;
 for(unsigned j=0;j<width;j++)b.cols[j]=linear(a,a.cols[j]);return b;
}
static Affine period_matrix(const Child& c,const Plan& p,std::span<const unsigned> cycle,unsigned ext){
 auto run=[&](U z){for(unsigned s:cycle){auto a=c.actions[s*p.ne+ext];z=apply(c.matrices[a.mode],z)^a.off;}return z;};
 Affine a;a.off=run(0);
 for(unsigned j=0;j<c.width;j++)a.cols[j]=run(U(1)<<j)^a.off;
 return a;
}
// A dense packet often contains repeated short held-input spans. Once
// every parity witness is known, there is no need to sample affine data
// at each tick. Compose the exact affine transform and finite observations
// of a bounded block on demand, retaining it only after repeat evidence.
struct ShortCount {unsigned state,count,first;};
struct ShortBlock {
 unsigned hits=0,end=0,cost=0;bool ready=false,rejected=false;
 std::vector<ShortCount> counts;std::vector<Matrix> matrices;std::vector<U> offsets;PackedSet lanes;
};
static Matrix compact_matrix(const Affine& a,unsigned width){
 // Each nonzero bit (input j -> output k) belongs to one shift diagonal.
 // Applying the masked shifts is exactly the original GF(2) columns.
 std::array<U,127> diagonals{};
 for(unsigned j=0;j<width;j++){U v=a.cols[j];while(v){unsigned k=std::countr_zero(v);diagonals[63+k-j]|=U(1)<<j;v&=v-1;}}
 Matrix m;m.shift=true;
 for(unsigned k=0;k<127;k++)if(diagonals[k]){m.words.push_back(k);m.words.push_back(diagonals[k]);}
 if(m.words.size()>24){m.shift=false;m.words.assign(a.cols.begin(),a.cols.begin()+width);}
 return m;
}
template<bool Shared> static bool prepare_short(ShortBlock& block,const Plan& p,unsigned cs,unsigned ci,unsigned ext,unsigned n){
 std::vector<unsigned> path;path.reserve(n);std::vector<unsigned> count(p.ns),first(p.ns);
 for(unsigned j=0;j<n;j++){path.push_back(cs);cs=p.next[ci*p.ns+cs];if(!count[cs]++)first[cs]=j+1;}
 block.end=cs;
 for(unsigned j=0;j<p.ns;j++)if(count[j])block.counts.push_back({j,count[j],first[j]});
 unsigned terms=0;
 for(unsigned j=0;j<p.nd;++j){auto& c=p.children[j];Matrix m;U off=0;
  if constexpr(Shared){
   if(p.power_class[j]!=j){unsigned cls=p.power_class[j];m=block.matrices[cls];off=block.offsets[cls];}
   else{auto a=period_matrix(c,p,path,ext);m=compact_matrix(a,c.width);off=a.off;}
  }else{auto a=period_matrix(c,p,path,ext);m=compact_matrix(a,c.width);off=a.off;}
  // Large dense-column transforms are not beneficial at short horizons.
  if(!m.shift)return false;terms+=m.words.size()/2;
  block.offsets.push_back(off);block.matrices.push_back(std::move(m));
 }
 // Conservative operation estimate (state histogram update and compact
 // affine transform) compared with at least one state update per tick.
 block.cost=1+block.counts.size()+terms;
 return block.counts.size()+terms<=n*p.nd+n;
}
#include "glyph_multi_prepared_cache.hpp"
template<bool Shared,bool Cached=false> static int run_parsed(bool jumping,const Plan& p,const void* sha,const void* packet,size_t len,void* result,size_t cap,U* stats,U work_limit,StructuralPowers* memo=nullptr){
 try{
  auto in=static_cast<const unsigned char*>(packet);auto out=static_cast<unsigned char*>(result);
  if(std::memcmp(in,sha,32))return 2;std::memcpy(out,sha,32);
  Bytes b{in,len,32};Out o{out,cap,32};U batch=b.get();if(!batch||batch>256||cap!=40+8*p.ow*batch)return 2;o.put(batch);
  U total=0,events=0,work=0,concrete=0,skipped=0;
  if(!work_limit||work_limit>200000000)return 1;
  const U logical_limit=jumping?25600000000ULL:200000000ULL;
  auto charge=[&](U amount){if(amount>work_limit-work)throw 5;work+=amount;};
  std::unordered_map<U,std::vector<Affine>> power_cache;
  struct LocalPower{unsigned charged=0;std::shared_ptr<const std::vector<Affine>> powers;};
  std::unordered_map<U,LocalPower> charged_powers;
  struct ColdShortSlot{U key=NONE;ShortBlock block;};
  struct CachedShortSlot{U key=NONE;ShortBlock block;std::shared_ptr<const ShortBlock> memoized;};
  using ShortSlot=std::conditional_t<Cached,CachedShortSlot,ColdShortSlot>;
  std::vector<ShortSlot> short_cache;std::unordered_map<U,SpanLookupSlot> span_tables;
  LaneApply lanes=nullptr; if constexpr(Shared&&Cached)lanes=select_lane(p);
  for(U k=0;k<batch;k++){
   U ticks=b.get(),count=b.get();if(ticks>100000000ULL||count>100000ULL||ticks>logical_limit-total||count>200000-events)return 2;
   total+=ticks;events+=count;unsigned cs=p.index(b,p.rs);
   std::array<U,16> z{};for(unsigned j=0;j<p.nd;j++){z[j]=b.get();if(z[j]&~p.children[j].mask)return 2;}
   auto [ci,ext]=p.input(b);
   // Wire validation bounds t<1e8, ci<65536, ext<256.
   // Store a compact decoded event and accumulate the histogram on the
   // exact admitted event stream; duplicate complete snapshots are still validated.
   struct Event{uint32_t t;uint16_t ci;uint8_t ext;};
   static_assert(sizeof(Event)<=8);
   std::vector<Event> ev;ev.reserve(count);U prev=0,last=0;
   std::array<unsigned,65> duration_hist{};
   const bool hist=jumping&&count>=1024;
   // Cost-only admission: amortize quotient decoding across held spans.
   // Under an explicit reduced work budget preserve the original route.
   // Every raw symbol is validated before canonicalization.
   const bool quotient=hist&&!p.canonical_inputs.empty()&&(ticks>=count*64||(!p.fast_shift.empty()&&ticks<=count*2))&&work_limit==200000000;
   if(quotient)ext=p.canonical_inputs[ext];
   // Only rootless held spans benefit from this estimate. Preserve legacy
   // work-budget comparisons and avoid setup on dense single-tick streams.
   std::unique_ptr<MediumSpanCost> medium;
   if(hist&&p.nr==0&&ticks>=count*64&&work_limit==200000000)
    medium=std::make_unique<MediumSpanCost>(p);
   unsigned prior_ci=ci,prior_ext=ext;
   for(U j=0;j<count;j++){U t=b.get(4);if(t>=ticks||(j&&t<=prev))return 2;auto [i,e]=p.input(b);if(quotient)e=p.canonical_inputs[e];
    if(!hist||i!=prior_ci||e!=prior_ext){
     if(medium)medium->note(prior_ext,t-last);ev.push_back({uint32_t(t),uint16_t(i),uint8_t(e)});prior_ci=i;prior_ext=e;
     if(hist){U duration=t-last;if(duration<=64)++duration_hist[duration];last=t;}
    }prev=t;
   }
   if(hist&&ticks-last<=64)++duration_hist[ticks-last];
   if(medium){medium->note(prior_ext,ticks-last);medium->finish(p);}
   const unsigned frequent=std::max<U>(64,count/32);
   // Invocation-local exact full-duration bundles. Allocation is lazy;
   // no result or state cache. Every pointer owns an immutable table in
   // the bounded local structural cache. Linear probing verifies keys.
   struct DirectBundle {U key=NONE;std::array<const SpanLookup*,16> child{};};
   std::unique_ptr<std::array<DirectBundle,256>> direct;
   std::vector<U> sc(p.ns,0),sf(p.ns,NONE);
   std::vector<std::vector<std::array<U,2>>> qs;
   for(auto& c:p.children)qs.emplace_back(c.queries.size(),std::array<U,2>{NONE,NONE});
   unsigned maxdim=0,pending_total=0,pending_children=0;std::vector<unsigned> pending(p.nd,0);
   for(unsigned j=0;j<p.nd;j++){maxdim=std::max(maxdim,p.children[j].width+1);pending[j]=2*p.children[j].queries.size();if constexpr(Cached){pending_total+=pending[j];if(pending[j])pending_children|=1u<<j;}}
   auto sample=[&](U t){
    ++sc[cs];if(sf[cs]==NONE)sf[cs]=t;
    auto observe=[&](unsigned j){
     auto& c=p.children[j];for(unsigned q=0;q<c.queries.size();q++){
      auto [m,v]=c.queries[q];unsigned h=((std::popcount(z[j]&m)&1)==v)?0:1;
      if(qs[j][q][h]==NONE){qs[j][q][h]=t;--pending[j];if constexpr(Cached)--pending_total;}
     }
    };
    if constexpr(Cached){unsigned bits=pending_children;while(bits){unsigned j=std::countr_zero(bits);bits&=bits-1;observe(j);if(!pending[j])pending_children&=~(1u<<j);}}
    else for(unsigned j=0;j<p.nd;j++)if(pending[j])observe(j);
   };
   auto has_pending=[&](){if constexpr(Cached)return pending_total!=0;else return std::any_of(pending.begin(),pending.end(),[](unsigned x){return x!=0;});};
   U now=0;sample(now);
   auto one=[&](){
    charge(1);++concrete;
    if constexpr(Cached){unsigned idx=cs*p.ne+ext;if(!p.lane_tables.empty()&&!p.lane_tables[idx].empty()){apply_packed(p.lane_tables[idx],p.nd,z.data(),[&](unsigned j){const auto& c=p.children[j];auto a=c.actions[idx];return std::pair<const Matrix*,U>{&c.matrices[a.mode],a.off};});}else{if constexpr(Shared&&Cached){if(lanes){for(unsigned j=0;j<p.nd;){auto& c=p.children[j];auto a=c.actions[cs*p.ne+ext];auto& m=c.matrices[a.mode];unsigned k=p.run_end[j];if(k-j>=4&&m.shift)lanes(m,a.off,z.data()+j,k-j);else lane_scalar(m,a.off,z.data()+j,k-j);j=k;}}else{for(unsigned j=0;j<p.nd;j++){auto& c=p.children[j];auto a=c.actions[cs*p.ne+ext];z[j]=apply(c.matrices[a.mode],z[j])^a.off;}}}else{for(unsigned j=0;j<p.nd;j++){auto& c=p.children[j];auto a=c.actions[cs*p.ne+ext];z[j]=apply(c.matrices[a.mode],z[j])^a.off;}}}}else{if constexpr(Shared&&Cached){if(lanes){for(unsigned j=0;j<p.nd;){auto& c=p.children[j];auto a=c.actions[cs*p.ne+ext];auto& m=c.matrices[a.mode];unsigned k=p.run_end[j];if(k-j>=4&&m.shift)lanes(m,a.off,z.data()+j,k-j);else lane_scalar(m,a.off,z.data()+j,k-j);j=k;}}else{for(unsigned j=0;j<p.nd;j++){auto& c=p.children[j];auto a=c.actions[cs*p.ne+ext];z[j]=apply(c.matrices[a.mode],z[j])^a.off;}}}else{for(unsigned j=0;j<p.nd;j++){auto& c=p.children[j];auto a=c.actions[cs*p.ne+ext];z[j]=apply(c.matrices[a.mode],z[j])^a.off;}}}
    cs=p.next[ci*p.ns+cs];sample(++now);
   };
   auto try_span_lookup=[&](bool earlier,U key,U count,const Child& c,const std::vector<Affine>& powers,U& state){
    if(!earlier||count<128||count>100000000||std::popcount(count)<3)return false;
    // Exact non-overlapping key for every admitted scenario horizon.
    U skey=key*100000001ULL+count;
    auto it=span_tables.find(skey);
    if(it==span_tables.end()&&span_tables.size()<32)it=span_tables.try_emplace(skey).first;
    if(it==span_tables.end())return false;
    auto& lookup=it->second;
    if(!lookup.table&&++lookup.hits>=16){
     U build=U(c.width+1)*c.width*std::popcount(count)+2040;
     if(build<=work_limit-work){
      charge(build);
      if constexpr(Cached)lookup.table=memo->get_span(skey,powers,count,c.width);
      else {auto v=std::make_shared<SpanLookup>();v->build(powers,count,c.width);lookup.table=std::move(v);}
     }
    }
    if(!lookup.table)return false;
    state=lookup.table->apply(state);return true;
   };
   auto span=[&](U n){
    U dkey=U(ext)*100000001ULL+n;
    unsigned dslot=unsigned((dkey*0x9e3779b97f4a7c15ULL)>>56);
    if(direct&&n&&!has_pending())for(unsigned off=0;off<4;off++){
     const auto& bundle=(*direct)[(dslot+off)&255];
     if(bundle.key==dkey){
      for(unsigned j=0;j<p.nd;j++)z[j]=bundle.child[j]->apply(z[j]);
      sc[0]+=n;now+=n;skipped+=n;return;
     }
     if(bundle.key==NONE)break;
    }
    const U original_n=n;
    const bool want_bundle=medium&&!has_pending();
    if(jumping&&n>=64&&work_limit==200000000&&!p.nr&&p.exact_hold[ext]){
     // Initial sample represents the only finite state; all parity
     // witnesses stay constant under an exact identity map.
     charge(1);sc[0]+=n;now+=n;skipped+=n;return;
    }
    if(jumping&&count>=1024&&n>=3&&n<=64&&duration_hist[n]>=frequent&&!has_pending()){
     U key=(((U(ci)*p.ne+ext)*p.ns+cs)*64)+(n-1);
     if(short_cache.empty())short_cache.resize(512);
     // Bounded open addressing: conflict does not evict useful blocks,
     // and a miss always falls back to the exact tick path.
     size_t at=(key*0x9e3779b97f4a7c15ULL)>>55;ShortSlot* found=nullptr;
     for(unsigned j=0;j<4;j++){auto& slot=short_cache[(at+j)&511];
      if(slot.key==NONE)slot.key=key;
      if(slot.key==key){found=&slot;break;}
     }
     if(found){
      auto& block=found->block;
      if(!block.ready&&!block.rejected&&++block.hits>=3){
       U build=n;
       if constexpr(Shared){for(unsigned j=0;j<p.nd;++j){auto& c=p.children[j];U own=U(c.width+1)*n+U(c.width)*c.width;build+=p.power_class[j]==j?own:std::min<U>(own,128);}}
       else for(const auto& c:p.children)build+=U(c.width+1)*n+U(c.width)*c.width;
       if(build<=work_limit-work){
        charge(build);
        if constexpr(Cached){
         found->memoized=memo->get_short(key,[&](ShortBlock& v){bool ok=prepare_short<Shared>(v,p,cs,ci,ext,unsigned(n));if(ok&&p.lane_width)v.lanes=pack_maps(p.nd,p.lane_width,[&](unsigned j){return std::pair<const Matrix*,U>{&v.matrices[j],v.offsets[j]};});return ok;});
         block.ready=found->memoized->ready;block.rejected=!block.ready;
        }else{block.ready=prepare_short<Shared>(block,p,cs,ci,ext,unsigned(n));block.rejected=!block.ready;}
       }
      }
      if(block.ready){
       const ShortBlock* transform=&block;
       if constexpr(Cached){if(!found->memoized||!found->memoized->ready)throw 4;transform=found->memoized.get();}
       U cost; if constexpr(Cached)cost=transform->cost;else {cost=1+transform->counts.size();for(const auto& m:transform->matrices)cost+=m.words.size()/2;}
       if(cost<=work_limit-work){
        charge(cost);
        if constexpr(Cached){if(!transform->lanes.empty()){apply_packed(transform->lanes,p.nd,z.data(),[&](unsigned j){return std::pair<const Matrix*,U>{&transform->matrices[j],transform->offsets[j]};});}else{if constexpr(Shared&&Cached){if(lanes){for(unsigned j=0;j<p.nd;){unsigned k=p.run_end[j];auto& m=transform->matrices[j];U off=transform->offsets[j];if(k-j>=4)lanes(m,off,z.data()+j,k-j);else lane_scalar(m,off,z.data()+j,k-j);j=k;}}else{for(unsigned j=0;j<p.nd;j++)z[j]=apply(transform->matrices[j],z[j])^transform->offsets[j];}}else{for(unsigned j=0;j<p.nd;j++)z[j]=apply(transform->matrices[j],z[j])^transform->offsets[j];}}}else{if constexpr(Shared&&Cached){if(lanes){for(unsigned j=0;j<p.nd;){unsigned k=p.run_end[j];auto& m=transform->matrices[j];U off=transform->offsets[j];if(k-j>=4)lanes(m,off,z.data()+j,k-j);else lane_scalar(m,off,z.data()+j,k-j);j=k;}}else{for(unsigned j=0;j<p.nd;j++)z[j]=apply(transform->matrices[j],z[j])^transform->offsets[j];}}else{for(unsigned j=0;j<p.nd;j++)z[j]=apply(transform->matrices[j],z[j])^transform->offsets[j];}}
        for(auto row:transform->counts){sc[row.state]+=row.count;if(sf[row.state]==NONE)sf[row.state]=now+row.first;}
        cs=transform->end;now+=n;skipped+=n;return;
       }
      }
     }
    }
    const bool earlier=medium&&medium->admit[ext];
    if(jumping&&n>=(earlier?256:1024)){
     // Exact finite orbit under this held input. State indices are
     // mixed-radix, but the data state is never enumerated.
     // Plan admission bounds the finite joint cardinality by 256.
     // Use one stack-backed orbit and a non-owning cycle slice.
     // For a single finite state (including the empty product),
     // the exact orbit is already known: [0] with zero transient.
     std::array<unsigned,256> path;unsigned mu=0,used=1;path[0]=0;
     if(p.ns!=1){
      std::array<int,256> seen;std::fill_n(seen.begin(),p.ns,-1);
      unsigned at=cs;used=0;
      while(seen[at]<0){seen[at]=int(used);path[used++]=at;at=p.next[ci*p.ns+at];}
      mu=seen[at];
     }
     std::span<const unsigned> cycle(path.data()+mu,used-mu);U L=cycle.size();
     for(unsigned j=0;j<mu&&n;j++){one();--n;}
     // The source-proved per-tick affine maps compose to one affine map
     // F on each child over one entire finite period.
     if(n>=L*2){
      unsigned studied=0;
      // Once all observation witnesses are known, the sole finite
      // state of a zero-root plan was already established at time 0.
      // The entire held span can be exponentiated without a prefix.
      if(p.nr||has_pending()||work_limit!=200000000)do{
       for(U j=0;j<L;j++)one();n-=L;++studied;
       // Every phase query sequence is a linear functional of the
       // augmented cycle state F^i(x,1). Cayley-Hamilton implies that
       // if a Boolean query has not changed over width+1 samples at
       // each phase, it cannot change on later complete cycles or tail.
      }while(n>=L&&studied<maxdim&&has_pending());
      U count=n/L;
      if(count&&n>=(earlier?128:512)){
       if(cs!=cycle.front())throw 4;
       for(unsigned j=0;j<p.nd;j++){
        unsigned child_key=j;if constexpr(Shared)child_key=p.power_class[j];U key=((U(ci)*p.ne+ext)*p.ns+cs)*p.nd+child_key;
        if constexpr(Cached){
         const auto& c=p.children[j];unsigned bits=std::bit_width(count);
         LocalPower scratch,*local=&scratch;
         auto it=charged_powers.find(key);
         if(it!=charged_powers.end())local=&it->second;
         else if(charged_powers.size()<64)local=&charged_powers[key];
         if(!local->charged){charge(U(c.width+1)*L);local->charged=1;}
         while(local->charged<bits){charge(U(c.width+1)*c.width);++local->charged;}
         if(!local->powers||local->powers->size()<bits)local->powers=memo->get(key,bits,c,p,cycle,ext);
         const auto& powers=*local->powers;
         if(!try_span_lookup(bool(medium),key,count,c,powers,z[j])){U q=count;unsigned bit=0;while(q){if(q&1)z[j]=linear(powers[bit],z[j])^powers[bit].off;q>>=1;++bit;}}
        }else{
        std::vector<Affine> scratch;std::vector<Affine>* powers=&scratch;
        auto it=power_cache.find(key);
        if(it!=power_cache.end())powers=&it->second;
        else if(power_cache.size()<64)powers=&power_cache[key];
        auto& c=p.children[j];
        if(powers->empty()){charge(U(c.width+1)*L);powers->push_back(period_matrix(c,p,cycle,ext));}
        if(medium){
         unsigned bits=std::bit_width(count);
         while(powers->size()<bits){charge(U(c.width+1)*c.width);powers->push_back(square(powers->back(),c.width));}
        }
        if(!try_span_lookup(bool(medium),key,count,c,*powers,z[j])){
        U q=count;unsigned bit=0;
        while(q){
         if(bit>=powers->size()){charge(U(c.width+1)*c.width);powers->push_back(square(powers->back(),c.width));}
         if(q&1)z[j]=linear((*powers)[bit],z[j])^(*powers)[bit].off;
         q>>=1;++bit;
        }}
        }
       }
       // Whole-span table lookup is valid once every missing witness
       // has been resolved and the entire exact duration was composed.
       if(want_bundle&&count==original_n){
        bool ready=true;DirectBundle bundle;bundle.key=dkey;
        for(unsigned j=0;j<p.nd;j++){
         unsigned child_key=j;if constexpr(Shared)child_key=p.power_class[j];
         U key=((U(ci)*p.ne+ext)*p.ns+cs)*p.nd+child_key;
         auto it=span_tables.find(key*100000001ULL+count);
         if(it==span_tables.end()||!it->second.table){ready=false;break;}
         bundle.child[j]=it->second.table.get();
        }
        if(ready){
         if(!direct)direct=std::make_unique<std::array<DirectBundle,256>>();
         for(unsigned off=0;off<4;off++){
          auto& slot=(*direct)[(dslot+off)&255];if(slot.key==NONE||slot.key==dkey){slot=bundle;break;}
         }
        }
       }
       // The first full observed cycle established first occurrences
       // for all its states. Each skipped cycle contributes one count
       // for every joint finite state; post-step phase rotation is exact.
       for(unsigned x:cycle){if(sf[x]==NONE)throw 4;sc[x]+=count;}
       skipped+=count*L;now+=count*L;n-=count*L;
      }
     }
    }
    while(n){one();--n;}
   };
   // Rootless high-entropy dense traffic cannot omit input reads.
   // Select an exact compact transition plane instead of the general
   // orbit machinery, but retain it for long and sparse spans.
   if(jumping&&work_limit==200000000&&!p.fast_shift.empty()&&count>=1024&&ticks<=count*2&&ev.size()*8>=ticks){
    auto dense=[&](U end){
     U n=end-now;if(!n)return;
     if(p.exact_hold[ext]){charge(1);sc[0]+=n;now=end;skipped+=n;return;}
     charge(n);concrete+=n;const auto* maps=p.fast_shift.data()+ext*p.nd;
     while(n&&has_pending()){
      for(unsigned j=0;j<p.nd;j++)z[j]=maps[j].apply(z[j]);
      sample(++now);--n;
     }
     if(n){
      for(unsigned j=0;j<p.nd;j++){U x=z[j];for(U q=0;q<n;q++)x=maps[j].apply(x);z[j]=x;}
      sc[0]+=n;now=end;
     }
    };
    for(auto e:ev){dense(e.t);ci=e.ci;ext=e.ext;}dense(ticks);
   }else{for(auto e:ev){span(e.t-now);ci=e.ci;ext=e.ext;}span(ticks-now);}if(now!=ticks)throw 4;
   o.put(ticks);for(unsigned j=0;j<p.nr;j++)o.put(p.states[cs*p.nr+j]);for(unsigned j=0;j<p.nd;j++)o.put(z[j]);
   std::vector<U> counts(p.no,0),first(p.no,NONE);
   for(unsigned s=0;s<p.ns;s++)if(sc[s])for(unsigned v:p.observed[s]){counts[v]+=sc[s];first[v]=std::min(first[v],sf[s]);}
   for(unsigned j=0;j<p.no;j++){o.put(counts[j]);o.put(first[j]);}
   for(auto& child:qs)for(auto& q:child){o.put(q[0]);o.put(q[1]);}
  }
  if(b.i!=b.n||o.i!=o.n||concrete+skipped!=total)return 2;
  if(stats){stats[0]=total;stats[1]=concrete;stats[2]=skipped;stats[3]=work;}
  return 0;
 }catch(int x){return x;}catch(...){return 4;}
}

static int run_impl(bool jumping,const U* words,size_t n,const void* sha,const void* packet,size_t len,void* result,size_t cap,U* stats=nullptr,U work_limit=200000000){
 try{
  if(!words||!sha||!packet||!result||n>2000000||len<40||cap<40)return 1;
  Words w{words,n};Plan p(w);
  // Choose once, outside all inner loops. Non-sharing plans follow
  // unshared matrix/accounting logic with no class checks.
  return p.has_shared?run_parsed<true>(jumping,p,sha,packet,len,result,cap,stats,work_limit):
         run_parsed<false>(jumping,p,sha,packet,len,result,cap,stats,work_limit);
 }catch(int x){return x;}catch(...){return 4;}
}
#ifdef GLYPH_NATIVE_LINK_ISOLATE
// Opaque internal handle; constructed only after source proof by the caller.
extern "C" void* glyph_multi_shared_prepared_create(const U* words,size_t n,const void* fp){
 try{if(!words||!fp||n>2000000)return nullptr;Words w{words,n};return new PreparedMultiPlan(w,fp);}catch(...){return nullptr;}
}
extern "C" void glyph_multi_shared_prepared_destroy(void* h){delete static_cast<PreparedMultiPlan*>(h);}
extern "C" int glyph_multi_shared_prepared_run(void* h,const void* packet,size_t len,void* result,size_t cap,U* stats,U work_limit){
 if(!h||!packet||!result||!stats||len<40||cap<40)return 1;
 auto& v=*static_cast<PreparedMultiPlan*>(h);
 return v.plan.has_shared?run_parsed<true,true>(true,v.plan,v.fp.data(),packet,len,result,cap,stats,work_limit,&v.memo):
        run_parsed<false,true>(true,v.plan,v.fp.data(),packet,len,result,cap,stats,work_limit,&v.memo);
}
extern "C" int glyph_multi_shared_prepared_memo_stats(void* h,U* out,size_t n){
 if(!h||!out||n!=3)return 1;
 auto& memo=static_cast<PreparedMultiPlan*>(h)->memo;std::lock_guard<std::mutex> lock(memo.lock);
 out[0]=memo.entries.size();out[1]=memo.hits;out[2]=memo.extensions;return 0;
}
extern "C" int glyph_multi_shared_prepared_short_memo_stats(void* h,U* out,size_t n){
 if(!h||!out||n!=3)return 1;
 auto& memo=static_cast<PreparedMultiPlan*>(h)->memo;std::lock_guard<std::mutex> lock(memo.short_lock);
 out[0]=memo.short_entries.size();out[1]=memo.short_hits;out[2]=memo.short_builds;return 0;
}

#endif
extern "C" int glyph_multi_shared_run(const U* w,size_t n,const void* sha,const void* packet,size_t len,void* result,size_t cap){
 return run_impl(false,w,n,sha,packet,len,result,cap);
}
extern "C" int glyph_multi_shared_run_jump(const U* w,size_t n,const void* sha,const void* packet,size_t len,void* result,size_t cap){
 return run_impl(true,w,n,sha,packet,len,result,cap);
}
 
extern "C" int glyph_multi_shared_run_stats(int jumping,const U* w,size_t n,const void* sha,const void* packet,size_t len,void* result,size_t cap,U* stats,U work_limit){
 if((jumping!=0&&jumping!=1)||!stats)return 1;
 return run_impl(jumping,w,n,sha,packet,len,result,cap,stats,work_limit);
}

}
