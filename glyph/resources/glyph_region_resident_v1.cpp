// Source-independent checked multi-counter region executor.
// Core region/drift algorithm follows verified_region_native.py.
#include <algorithm>
#include <atomic>
#include <mutex>
#include <new>
#include <array>
#include <bit>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <sstream>
#include <type_traits>
#include <unordered_map>
#include <vector>
#ifdef GLYPH_NATIVE_LINK_ISOLATE
namespace glyph_region_private {
#endif
using U=uint64_t;
using Wide=__int128_t;
constexpr U UNSET=std::numeric_limits<U>::max(), MAX_WORK=200000000;
constexpr size_t MAX_CELLS=16384, MAX_HISTORY=32768;
struct Work { U cap,charged=0,logical=0,jumps=0,region=0,exact=0,drift=0,rejected=0;
 void charge(U n=1){if(n>cap-charged)throw std::runtime_error("work budget");charged+=n;}
};
struct Words {
 const U* p;size_t len,pos=0;
 U get(){if(pos>=len)throw std::runtime_error("plan truncated");return p[pos++];}
 void end(){if(pos!=len)throw std::runtime_error("plan trailing words");}
};
// Exact little-endian wire access without copying large event packets into
// std::string/iostream. Bounds are checked before every read or subspan.
struct Reader{
 const char* p;size_t left;
 const char* take(size_t n){if(n>left)throw std::runtime_error("truncated packet");const char* r=p;p+=n;left-=n;return r;}
 template<class T>T get(){static_assert(std::is_unsigned_v<T>);const auto* q=take(sizeof(T));T v=0;
   if constexpr(std::endian::native==std::endian::little)std::memcpy(&v,q,sizeof(T));
   else for(size_t i=0;i<sizeof(T);i++)v|=T(T(uint8_t(q[i]))<<(8*i));
   return v;
 }
 // One validated wire-record read. The 10-byte span is checked before both fields.
 std::pair<U,uint16_t> event(){const auto*q=take(10);U t=0;uint16_t v=0;if constexpr(std::endian::native==std::endian::little){std::memcpy(&t,q,8);std::memcpy(&v,q+8,2);}else{for(unsigned j=0;j<8;j++)t|=U(uint8_t(q[j]))<<(8*j);v=uint16_t(uint8_t(q[8]))|uint16_t(uint8_t(q[9]))<<8;}return{t,v};}
 void end()const{if(left)throw std::runtime_error("trailing input");}
};
template<class T>void write(std::string& out,T v){static_assert(std::is_unsigned_v<T>);
 if constexpr(std::endian::native==std::endian::little)out.append(reinterpret_cast<const char*>(&v),sizeof(v));
 else for(size_t i=0;i<sizeof(T);i++)out.push_back(char((v>>(8*i))&255));
}
struct Update{unsigned op;U v;};
struct Term{unsigned j,op;U v;};
struct Query{U mode;std::vector<Term> terms;};
bool cmp(unsigned op,U x,U v){
 switch(op){case 0:return x==v;case 1:return x!=v;case 2:return x<v;case 3:return x<=v;case 4:return x>v;case 5:return x>=v;default:throw std::runtime_error("query comparator");}
}
using StatRow=std::array<U,7>;
StatRow stats_of(const Work& w){return {w.logical,w.jumps,w.region,w.exact,w.drift,w.charged,w.rejected};}
StatRow stats_delta(const Work& w,const StatRow& before){
 auto after=stats_of(w);for(size_t j=0;j<after.size();j++){
   if(after[j]<before[j])throw std::runtime_error("work accounting order");
   after[j]-=before[j];
 }
 if(after[0]!=after[1]+after[2]+after[3]+after[4])throw std::runtime_error("item work accounting");
 return after;
}
struct Base{
 virtual ~Base()=default;
 virtual std::string run(const char*,size_t,unsigned,Work&,std::vector<StatRow>*)const=0;
};
template<size_t N>struct Plan final:Base{
 using Values=std::array<U,N>;
 using Cells=std::array<size_t,N+6>;
 using Counts=std::array<U,64>;
 struct Action{unsigned mode;std::array<Update,N> u;};
 size_t NM,NI,NQ,NC,OBS;
 Values MAX{};
 std::array<uint8_t,32> FP{};
 std::array<std::vector<U>,N> UPPER{};
 std::vector<std::pair<size_t,size_t>> REL;size_t REL_CELLS=1;
 std::vector<Action> TABLE;
 std::vector<Query> QUERIES;
 std::array<bool,N> QUERY_COUNTER{};
 std::vector<uint8_t> ACYCLIC_INPUT; // original all-mode cost proof
 std::vector<uint32_t> LOCAL_ACYCLIC,LOCAL_FAST;std::vector<uint8_t> FAST_CONSTANT; // start-mode reachable subset proof
 bool local_acyclic(size_t iv,unsigned mode)const{return !REL.empty()?false:(LOCAL_ACYCLIC[iv]&(uint32_t(1)<<mode))!=0;}
 bool local_fast(size_t iv,unsigned mode)const{return !REL.empty()?false:(LOCAL_FAST[iv]&(uint32_t(1)<<mode))!=0;}
 std::vector<uint8_t> CONSTANT_INPUT; // proof of constant map over all source cells
 struct ConstantClass{unsigned mode;Values x;uint32_t queries;};
 std::vector<ConstantClass> CONSTANT_CLASSES;std::vector<uint16_t> CONSTANT_CLASS;
 std::vector<uint8_t> IDENTITY_GROUP;
 std::vector<uint8_t> IDENTITY_BY_MODE; // all feasible cells preserve mode and all counters
 // V232 research: exact reachable-mode input equivalence. A representative
 // may change mode/counters, unlike stationary and common-image classes.
 mutable std::once_flag SEMANTIC_ONCE;
 mutable std::vector<uint16_t> SEMANTIC_CLASS; // transposed [start mode][input]
 void make_semantic()const{
   if(!REL.empty())return;
   const size_t block=NC;
   std::vector<uint16_t> groups(NM*NI);
   std::vector<uint32_t> reach(NM*NI);
   for(size_t m=0;m<NM;m++){
     std::unordered_map<U,std::vector<unsigned>> buckets;
     for(size_t iv=0;iv<NI;iv++){
       const auto* a=TABLE.data()+(iv*NM+m)*block;
       U hash=1469598103934665603ULL;uint32_t mask=uint32_t(1)<<m;
       auto add=[&](U v){hash^=v;hash*=1099511628211ULL;};
       for(size_t c=0;c<block;c++){add(a[c].mode);mask|=uint32_t(1)<<a[c].mode;for(auto u:a[c].u){add(u.op);add(u.v);}}
       reach[iv*NM+m]=mask;auto& candidates=buckets[hash];unsigned rep=unsigned(iv);
       for(unsigned k:candidates){const auto* b=TABLE.data()+(k*NM+m)*block;bool equal=true;for(size_t c=0;c<block;c++)if(!equal_action(a[c],b[c])){equal=false;break;}if(equal){rep=k;break;}}
       if(rep==iv)candidates.push_back(rep);groups[m*NI+iv]=uint16_t(rep);
     }
   }
   // Exact mode graph reachability over every Cartesian cell. It is an
   // overapproximation of concrete reach, so a proof may be conservative.
   for(size_t iv=0;iv<NI;iv++)for(size_t k=0;k<NM;k++)for(size_t m=0;m<NM;m++)if(reach[iv*NM+m]&(uint32_t(1)<<k))reach[iv*NM+m]|=reach[iv*NM+k];
   SEMANTIC_CLASS.resize(NM*NI);
   for(size_t m=0;m<NM;m++){
     std::unordered_map<U,std::vector<unsigned>> buckets;
     for(size_t iv=0;iv<NI;iv++){
       const auto r=reach[iv*NM+m];U hash=r;auto mask=r;
       while(mask){unsigned k=std::countr_zero(mask);mask&=mask-1;hash^=groups[k*NI+iv];hash*=1099511628211ULL;}
       auto& candidates=buckets[hash];unsigned rep=unsigned(iv);
       for(unsigned v:candidates){if(reach[v*NM+m]!=r)continue;bool equal=true;mask=r;while(mask){unsigned k=std::countr_zero(mask);mask&=mask-1;if(groups[k*NI+iv]!=groups[k*NI+v]){equal=false;break;}}if(equal){rep=v;break;}}
       if(rep==iv)candidates.push_back(rep);SEMANTIC_CLASS[m*NI+iv]=uint16_t(rep);
     }
   }
 }
 bool semantic_ready()const{if(!REL.empty()||NI<2)return false;std::call_once(SEMANTIC_ONCE,[this]{make_semantic();});return !SEMANTIC_CLASS.empty();}
 // Descriptor is derived only from the checked Cartesian action table.
 // axis=N means no moving axis; fixed: 0=mixed/unproved, 1=all, 2=none.
 struct Desc { unsigned axis=N; U bound=0; uint8_t fixed=0; bool has_set=false; };
 // Only representative rows after the independently proven axis reduction.
 // Co-locate the complete action and jump descriptor in one compact record.
 struct FlatFast{Action action;Desc desc;};
 mutable std::vector<FlatFast> FAST_FLAT;mutable std::vector<size_t> FAST_BASE;
 size_t flat_index(size_t iv,unsigned mode,const Values& x)const{size_t group=iv*NM+mode,idx=0;unsigned mask=FAST_AXES[group];while(mask){unsigned j=std::countr_zero(mask);mask&=mask-1;idx=idx*UPPER[j].size()+(std::lower_bound(UPPER[j].begin(),UPPER[j].end(),x[j])-UPPER[j].begin());}return FAST_BASE[group]+idx;}
 mutable std::vector<uint8_t> FAST_AXES;
 mutable std::array<size_t,N> FAST_STEPS{};
 bool FAST_ELIGIBLE=false;
 mutable std::once_flag FAST_ONCE;
 mutable std::atomic<bool> FAST_DONE{false},FAST_READY{false};
 struct FQ{unsigned index,axis;U value;};
 mutable std::vector<std::vector<FQ>> FAST_QUERIES;
 size_t fast_index(size_t iv,unsigned mode,const Values& x)const{size_t group=iv*NM+mode,idx=group*NC;auto mask=FAST_AXES[group];while(mask){unsigned j=std::countr_zero(unsigned(mask));mask&=mask-1;idx+=(std::lower_bound(UPPER[j].begin(),UPPER[j].end(),x[j])-UPPER[j].begin())*FAST_STEPS[j];}return idx;}
 static bool equal_action(const Action&a,const Action&b){if(a.mode!=b.mode)return false;for(size_t j=0;j<N;j++)if(a.u[j].op!=b.u[j].op||a.u[j].v!=b.u[j].v)return false;return true;}
 Cells decode(size_t r)const{Cells c{};for(size_t j=N;j>0;--j){c[j-1]=r%UPPER[j-1].size();r/=UPPER[j-1].size();}return c;}
 bool fixed_point(const Action&a,unsigned mode,const Values&v)const{return a.mode==mode&&next_one(a,v)==v;}
 void make_fast()const{
   if(!REL.empty())return;
   bool any=false;for(size_t i=0;i<NI;i++)any|=LOCAL_FAST[i]!=0||FAST_CONSTANT[i];if(!any)return;
   // Proven fast-entry sets are closed under successors for held inputs.
   // Constant maps admit all modes for that input. Allocate only admitted groups.
   const size_t ng=NI*NM;std::vector<size_t> desc_base(ng,UNSET);
   size_t active=0;for(size_t g=0;g<ng;g++)if(local_fast(g/NM,unsigned(g%NM))||FAST_CONSTANT[g/NM]){desc_base[g]=active;active+=NC;}
   std::vector<Desc> descriptors(active);std::array<size_t,N> steps{};size_t step=1;for(size_t j=N;j>0;--j){steps[j-1]=step;step*=UPPER[j-1].size();}
   // Each cell propagation is within the group; no cross-group descriptor reads.
   for(size_t g=0;g<ng;g++){
     if(desc_base[g]==UNSET)continue;const size_t base=g*NC;const auto* acts=TABLE.data()+base;auto* ds=descriptors.data()+desc_base[g];const unsigned mode=unsigned(g%NM);
     for(size_t i=0;i<NC;i++){const auto&a=acts[i];auto&d=ds[i];for(auto u:a.u)d.has_set|=u.op==1;if(a.mode!=mode)continue;unsigned axis=N;for(unsigned j=0;j<N;j++)if((a.u[j].op==2||a.u[j].op==3)&&a.u[j].v){if(axis!=N){axis=N;break;}axis=j;}d.axis=axis;}
     for(size_t k=0;k<NC;k++){size_t i=NC-1-k;auto&d=ds[i];unsigned j=d.axis;if(j==N||acts[i].u[j].op!=2)continue;auto c=decode(i);d.bound=UPPER[j][c[j]];if(c[j]+1<UPPER[j].size()&&equal_action(acts[i],acts[i+steps[j]]))d.bound=ds[i+steps[j]].bound;}
     for(size_t i=0;i<NC;i++){auto&d=ds[i];unsigned j=d.axis;if(j==N||acts[i].u[j].op!=3)continue;auto c=decode(i);d.bound=c[j]?UPPER[j][c[j]-1]+1:0;if(c[j]&&equal_action(acts[i],acts[i-steps[j]]))d.bound=ds[i-steps[j]].bound;}
   }
   // Preserve the original classification count and order across ALL groups.
   // Disabled rows consume the same proven cell-intersection budget, but their
   // fixed-point classifications are not stored or evaluated.
   size_t total=0;for(size_t g=0;g<ng;g++){
     const bool enabled=desc_base[g]!=UNSET;const size_t iv=g/NM,mode=g%NM,base=g*NC;
     for(size_t i=0;i<NC;i++){
       const auto&a=TABLE[base+i];if(a.mode==mode)continue;auto c=decode(i);Values lo{},hi{};Cells l{},h{},cc{};size_t cost=1;
       for(size_t j=0;j<N;j++){U x=c[j]?UPPER[j][c[j]-1]+1:0,y=UPPER[j][c[j]];auto u=a.u[j];lo[j]=u.op==1?u.v:u.op==2?x+u.v:u.op==3?x-u.v:x;hi[j]=u.op==1?u.v:u.op==2?y+u.v:u.op==3?y-u.v:y;l[j]=std::lower_bound(UPPER[j].begin(),UPPER[j].end(),lo[j])-UPPER[j].begin();h[j]=std::lower_bound(UPPER[j].begin(),UPPER[j].end(),hi[j])-UPPER[j].begin();cost*=h[j]-l[j]+1;}
       if(cost>4096||cost>200000-total)continue;total+=cost;if(!enabled)continue;cc=l;unsigned mask=0;
       for(size_t k=0;k<cost;k++){
         const auto&b=TABLE[(iv*NM+a.mode)*NC+region(cc)];unsigned cls=1;if(b.mode!=a.mode)cls=2;else for(size_t j=0;j<N;j++){
           U x=std::max(lo[j],cc[j]?UPPER[j][cc[j]-1]+1:0),y=std::min(hi[j],UPPER[j][cc[j]]);auto u=b.u[j];unsigned v=1;
           if((u.op==2||u.op==3)&&u.v)v=2;else if(u.op==1){if(u.v<x||u.v>y)v=2;else if(x!=y)v=0;}
           if(v==2){cls=2;break;}if(v==0)cls=0;
         }
         mask|=1u<<cls;for(size_t j=N;j>0;--j){if(cc[j-1]<h[j-1]){++cc[j-1];break;}cc[j-1]=l[j-1];}
       }
       descriptors[desc_base[g]+i].fixed=mask==2?1:mask==4?2:0;
     }
   }
   FAST_QUERIES.resize(NM);for(unsigned m=0;m<NM;m++)for(unsigned q=0;q<NQ;q++)if(QUERIES[q].mode==UNSET||QUERIES[q].mode==m){const auto&ts=QUERIES[q].terms;bool simple=ts.size()==1&&ts[0].op==5;FAST_QUERIES[m].push_back({q,simple?ts[0].j:unsigned(N),simple?ts[0].v:0});}
   FAST_STEPS=steps;FAST_AXES.assign(ng,0);FAST_BASE.resize(ng);size_t total_rows=0;
   for(size_t g=0;g<ng;g++){
     FAST_BASE[g]=total_rows;if(desc_base[g]==UNSET)continue;const auto* acts=TABLE.data()+g*NC;const auto* ds=descriptors.data()+desc_base[g];uint8_t axes=0;
     for(size_t i=0;i<NC;i++){
       auto c=decode(i);const auto&d=ds[i];for(unsigned j=0;j<N;j++)if(c[j]+1<UPPER[j].size()&&!(axes&(1u<<j))){
         size_t k=i+steps[j];const auto&e=ds[k];if(!equal_action(acts[i],acts[k])||d.axis!=e.axis||d.bound!=e.bound||d.fixed!=e.fixed)axes|=uint8_t(1u<<j);
       }
     }
     FAST_AXES[g]=axes;size_t n=1;for(size_t j=0;j<N;j++)if(axes&(1u<<j))n*=UPPER[j].size();total_rows+=n;
   }
   FAST_FLAT.resize(total_rows);
   for(size_t g=0;g<ng;g++){if(desc_base[g]==UNSET)continue;size_t n=(g+1<ng?FAST_BASE[g+1]:total_rows)-FAST_BASE[g];for(size_t v=0;v<n;v++){size_t rem=v,from=0;for(size_t j=N;j>0;--j)if(FAST_AXES[g]&(1u<<(j-1))){size_t span=UPPER[j-1].size();from+=(rem%span)*steps[j-1];rem/=span;}auto&f=FAST_FLAT[FAST_BASE[g]+v];f.action=TABLE[g*NC+from];f.desc=descriptors[desc_base[g]+from];}}

 }
 static Wide floor_pos(Wide a,Wide d){if(d==1)return a;Wide q=a/d,r=a%d;return q-(r<0);}
 std::pair<U,U> q_interval(size_t q,unsigned mode,const Values&x,unsigned axis,Update u,U n)const{
   const auto&v=QUERIES[q];if(v.mode!=UNSET&&mode!=v.mode)return {0,UNSET};
   // Specialized data-only kernel for common single lower-bound observation.
   if(v.terms.size()==1&&v.terms[0].op==5){auto t=v.terms[0];
     if(t.j!=axis||!u.v)return x[t.j]>=t.v?std::pair<U,U>{n,1}:std::pair<U,U>{0,UNSET};
     U count=0,off=1;
     if(u.op==2){if(x[axis]<t.v){U diff=t.v-x[axis];off=u.v==1?diff:(diff-1)/u.v+1;}if(off<=n)count=n-off+1;}
     else if(x[axis]>=t.v){U d=x[axis]-t.v;count=std::min(n,u.v==1?d:d/u.v);}
     return count?std::pair<U,U>{count,off}:std::pair<U,U>{0,UNSET};
   }
   Wide lo=1,hi=n,dd=u.v;std::array<Wide,16> exclude{};size_t ne=0;
   for(auto t:v.terms){if(t.j!=axis||!u.v){if(!cmp(t.op,x[t.j],t.v))return {0,UNSET};continue;}
     Wide z=x[axis],a=t.v;if(u.op==3){z=-z;a=-a;static constexpr unsigned flip[]={0,1,4,5,2,3};t.op=flip[t.op];}a-=z;
     switch(t.op){case 0:case 1:{Wide k=dd==1?a:a/dd,r=dd==1?0:a%dd;if(t.op==0){if(r)return {0,UNSET};lo=std::max(lo,k);hi=std::min(hi,k);}else if(!r&&k>=lo&&k<=hi)exclude[ne++]=k;break;}
       case 2:hi=std::min(hi,floor_pos(a-1,dd));break;case 3:hi=std::min(hi,floor_pos(a,dd));break;case 4:lo=std::max(lo,floor_pos(a,dd)+1);break;case 5:lo=std::max(lo,-floor_pos(-a,dd));break;}
     if(lo>hi)return {0,UNSET};
   }
   if(ne){std::sort(exclude.begin(),exclude.begin()+ne);size_t outside=0;Wide prev=0;bool seen=false;for(size_t k=0;k<ne;k++){Wide v=exclude[k];if(v<lo||v>hi||(seen&&v==prev))continue;prev=v;seen=true;++outside;}Wide cnt=hi-lo+1-Wide(outside);if(cnt<=0)return {0,UNSET};Wide f=lo;for(size_t k=0;k<ne;k++){if(exclude[k]<f)continue;if(exclude[k]==f)++f;else break;}return {U(cnt),U(f)};}
   return {U(hi-lo+1),U(lo)};
 }
 bool order_bounds(Values& lo,Values& hi,const Cells& c)const{
   // Exact integer difference-bound constraints x[b]>=x[a]+w.
   // Independent of Python's solver. Wide arithmetic cannot wrap at u64.
   struct Edge{size_t a,b;unsigned w;};std::array<Edge,12> edges{};size_t count=0;
   for(size_t r=0;r<REL.size();r++){
     auto [a,b]=REL[r];size_t sign=c[N+r];
     if(sign==0)edges[count++]={a,b,1};
     else if(sign==2)edges[count++]={b,a,1};
     else{edges[count++]={a,b,0};edges[count++]={b,a,0};}
   }
   if(!count)return true;
   const Values lower=lo,upper=hi;
   for(size_t it=0;it<N;it++){
     bool changed=false;
     for(size_t k=0;k<count;k++){auto [a,b,w]=edges[k];Wide z=Wide(lo[a])+w;
       if(z>lo[b]){if(z>upper[b])return false;lo[b]=U(z);changed=true;}}
     if(!changed)break;if(it+1==N)return false;
   }
   for(size_t it=0;it<N;it++){
     bool changed=false;
     for(size_t k=0;k<count;k++){auto [a,b,w]=edges[k];Wide z=Wide(hi[b])-w;
       if(z<hi[a]){if(z<lower[a])return false;hi[a]=U(z);changed=true;}}
     if(!changed)break;if(it+1==N)return false;
   }
   for(size_t j=0;j<N;j++)if(lo[j]>hi[j])return false;
   return true;
 }
 Plan(Words& w,const uint8_t* fp,bool relational){
   NM=w.get();NI=w.get();NQ=w.get();NC=w.get();
   if(!NM||NM>32||!NI||NI>256||NQ>32||!NC||NC>MAX_CELLS||NC>MAX_CELLS/(NM*NI))throw std::runtime_error("plan dimensions");
   OBS=NM+NQ;std::copy(fp,fp+32,FP.begin());
   if(relational){
     U n=w.get();if(!n||n>6||n>N*(N-1)/2)throw std::runtime_error("relation dimensions");
     for(U j=0;j<n;j++){
       U a=w.get(),b=w.get();if(a>=b||b>=N)throw std::runtime_error("relation pair");
       std::pair<size_t,size_t> pair{size_t(a),size_t(b)};
       if(std::find(REL.begin(),REL.end(),pair)!=REL.end())throw std::runtime_error("duplicate relation");
       REL.push_back(pair);REL_CELLS*=3;
     }
   }
   for(auto& v:MAX){v=w.get();if(v!=UINT8_MAX&&v!=UINT16_MAX&&v!=UINT32_MAX&&v!=UINT64_MAX)throw std::runtime_error("counter type");}
   size_t cells=1;
   for(size_t j=0;j<N;j++){
     U n=w.get();if(!n||n>MAX_CELLS||cells>MAX_CELLS/n)throw std::runtime_error("cut count");
     auto& up=UPPER[j];up.reserve(n);
     for(U k=0;k<n;k++){U z=w.get();if(z>MAX[j]||(k&&z<=up.back()))throw std::runtime_error("ordered cuts");up.push_back(z);}
     if(up.back()!=MAX[j])throw std::runtime_error("cut coverage");
     cells*=size_t(n);
   }
   if(cells>MAX_CELLS/REL_CELLS||cells*REL_CELLS!=NC)throw std::runtime_error("cell count mismatch");
   TABLE.reserve(NM*NI*NC);CONSTANT_INPUT.assign(NI,1);IDENTITY_GROUP.assign(NM*NI,1);
   ACYCLIC_INPUT.assign(NI,REL.empty()?1:0);LOCAL_ACYCLIC.assign(NI,0);LOCAL_FAST.assign(NI,0);FAST_CONSTANT.assign(NI,0);
   std::vector<uint32_t> bad_monotone(NI),bad_axis(NI);
   std::vector<std::array<uint32_t,32>> edges;
   std::vector<std::array<std::array<uint8_t,N>,32>> direction;
   if(REL.empty()){edges.resize(NI);direction.resize(NI);}

   std::vector<Values> constant_values(NI);std::vector<unsigned> constant_mode(NI);std::vector<uint8_t> constant_seen(NI,0);
   // Partition bounds/feasibility depend only on the cell index,
   // never on input, source mode, or action contents. Reuse independently
   // derived exact bounds without skipping any per-action validation.
   struct BoundCell{Values lo{},hi{};bool feasible=false;};
   auto cell_bounds=[&](size_t r){
     Cells c{};BoundCell b;
     for(size_t j=REL.size();j>0;--j){c[N+j-1]=r%3;r/=3;}
     for(size_t j=N;j>0;--j){c[j-1]=r%UPPER[j-1].size();r/=UPPER[j-1].size();b.hi[j-1]=UPPER[j-1][c[j-1]];b.lo[j-1]=c[j-1]?UPPER[j-1][c[j-1]-1]+1:0;}
     b.feasible=order_bounds(b.lo,b.hi,c);return b;
   };
   std::vector<BoundCell> bounds_cache;
   if(NM*NI>=4&&NM*NI*NC>=512){bounds_cache.reserve(NC);for(size_t r=0;r<NC;r++)bounds_cache.push_back(cell_bounds(r));}
   for(size_t iv=0;iv<NI;iv++)for(unsigned from=0;from<NM;from++)for(size_t r=0;r<NC;r++){
     U m=w.get();if(m>=NM)throw std::runtime_error("target mode");
     Action a{};a.mode=unsigned(m);
     const BoundCell b=bounds_cache.empty()?cell_bounds(r):bounds_cache[r];
     const Values& lo=b.lo;const Values& hi=b.hi;bool feasible=b.feasible;
     bool first=!constant_seen[iv];Values fixed{};
     if(feasible){
       if(first)constant_mode[iv]=a.mode;
       else if(a.mode!=constant_mode[iv])CONSTANT_INPUT[iv]=0;
     }else if(a.mode!=from)throw std::runtime_error("impossible cell mode");
     for(size_t j=0;j<N;j++){
       U op=w.get(),v=w.get();
       if(op>3||v>MAX[j]||(op==0&&v)||(!feasible&&(op!=0||v))||(feasible&&((op==2&&v>MAX[j]-hi[j])||(op==3&&v>lo[j]))))
         throw std::runtime_error("active region action bound");
       a.u[j]={unsigned(op),v};
       if(!feasible)continue;
       if(op!=1&&lo[j]!=hi[j])CONSTANT_INPUT[iv]=0;
       fixed[j]=op==1?v:op==2?lo[j]+v:op==3?lo[j]-v:lo[j];
       if(!first&&fixed[j]!=constant_values[iv][j])CONSTANT_INPUT[iv]=0;
     }
     // Cost proof derived from every feasible source cell. For a
     // fixed input, if the non-self mode graph is acyclic and self
     // updates are coordinatewise monotone, the Cartesian partition
     // cannot revisit a distinct region. Relation cuts are excluded:
     // monotone individual counters need not imply monotone differences.
     // This only selects the existing exact region algorithm; it does
     // not discharge any source semantics or observation obligation.
     if(feasible&&REL.empty()){
       const uint32_t bit=uint32_t(1)<<from;
       if(a.mode!=from)edges[iv][from]|=uint32_t(1)<<a.mode;
       else {unsigned moving=0;for(size_t j=0;j<N;j++){
         auto u=a.u[j];uint8_t sign=0;
         if(u.op==2&&u.v){sign=1;++moving;}
         else if(u.op==3&&u.v){sign=2;++moving;}
         else if(u.op==1&&!(lo[j]==hi[j]&&lo[j]==u.v)){
           if(u.v>=hi[j])sign=1;
           else if(u.v<=lo[j])sign=2;
           else{bad_monotone[iv]|=bit;}
         }
         direction[iv][from][j]|=sign;
         if(direction[iv][from][j]==3)bad_monotone[iv]|=bit;
       }if(moving>1)bad_axis[iv]|=bit;}
     }
     if(feasible){bool same=a.mode==from;for(size_t j=0;j<N;j++){auto u=a.u[j];same&=u.op==0||(u.op>=2&&!u.v)||(u.op==1&&lo[j]==hi[j]&&lo[j]==u.v);}if(!same)IDENTITY_GROUP[iv*NM+from]=0;}
     if(feasible&&first){constant_values[iv]=fixed;constant_seen[iv]=1;}
     TABLE.push_back(a);
   }
   if(std::find(constant_seen.begin(),constant_seen.end(),uint8_t(0))!=constant_seen.end())throw std::runtime_error("no feasible input cell");
   // Bounded transitive closure, self edges intentionally absent.
   for(size_t iv=0;iv<NI;iv++)if(REL.empty()){
     auto& graph=edges[iv];
     for(size_t k=0;k<NM;k++)for(size_t j=0;j<NM;j++)
       if(graph[j]&(uint32_t(1)<<k))graph[j]|=graph[k];
     uint32_t bad=bad_monotone[iv];for(size_t j=0;j<NM;j++)if(graph[j]&(uint32_t(1)<<j))bad|=uint32_t(1)<<j;
     ACYCLIC_INPUT[iv]=bad==0;
     for(size_t j=0;j<NM;j++){const uint32_t bit=uint32_t(1)<<j;const auto reach=bit|graph[j];if(!(reach&bad))LOCAL_ACYCLIC[iv]|=bit;if(!(reach&(bad|bad_axis[iv])))LOCAL_FAST[iv]|=bit;}
   }

   for(size_t q=0;q<NQ;q++){
     U m=w.get(),n=w.get();if((m!=UNSET&&m>=NM)||n>16||(m==UNSET&&!n))throw std::runtime_error("query metadata");
     Query query{m,{}};
     for(U k=0;k<n;k++){
       U j=w.get(),op=w.get(),v=w.get();if(j>=N||op>5||v>MAX[j])throw std::runtime_error("query term");
       // Every query truth must be constant in every relevant pre-cell.
       // For == and != endpoint equality alone misses an interior literal.
       U lo=0;for(U hi:UPPER[j]){
         if((op<=1&&lo<=v&&v<=hi&&lo!=hi)||cmp(op,lo,v)!=cmp(op,hi,v))throw std::runtime_error("query not refined");
         if(hi!=UNSET)lo=hi+1;
       }
       QUERY_COUNTER[j]=true;query.terms.push_back({unsigned(j),unsigned(op),v});
     }
     QUERIES.push_back(std::move(query));
   }
   IDENTITY_BY_MODE.resize(NI*NM);for(size_t m=0;m<NM;m++)for(size_t iv=0;iv<NI;iv++)IDENTITY_BY_MODE[m*NI+iv]=IDENTITY_GROUP[iv*NM+m];
   CONSTANT_CLASS.assign(NI,0);CONSTANT_CLASSES.push_back({});
   if(REL.empty())for(size_t iv=0;iv<NI;iv++)if(CONSTANT_INPUT[iv]){size_t c=1;for(;c<CONSTANT_CLASSES.size();c++)if(CONSTANT_CLASSES[c].mode==constant_mode[iv]&&CONSTANT_CLASSES[c].x==constant_values[iv])break;
     if(c==CONSTANT_CLASSES.size()){uint32_t mask=0;for(size_t q=0;q<NQ;q++)if(match(q,constant_mode[iv],constant_values[iv]))mask|=uint32_t(1)<<q;CONSTANT_CLASSES.push_back({constant_mode[iv],constant_values[iv],mask});}CONSTANT_CLASS[iv]=uint16_t(c);}
   w.end();
   FAST_ELIGIBLE=REL.empty();bool any=false;for(size_t v=0;v<NI;v++){FAST_CONSTANT[v]=CONSTANT_INPUT[v]&&bad_axis[v]==0;any|=LOCAL_FAST[v]!=0||FAST_CONSTANT[v];}FAST_ELIGIBLE&=any;
   // The lazy derivation checks every self action for at most one moving
   // axis. Do not scan the table again for workloads that never request it.
 }
 U fast_threshold()const{return 128+(TABLE.size()+1)/2;}
 bool maybe_fast(U events)const{
   // Admission is per scenario, not a function of prior calls or thread order.
   // A ready cache avoids re-derivation, but never changes the work budget,
   // accounting, or algorithm chosen for an identical packet.
   if(!FAST_ELIGIBLE||events<fast_threshold())return false;
   if(FAST_DONE.load(std::memory_order_acquire))return FAST_READY.load(std::memory_order_acquire);
   std::call_once(FAST_ONCE,[&](){
     try{make_fast();FAST_READY.store(!FAST_FLAT.empty(),std::memory_order_release);}
     catch(const std::bad_alloc&){std::vector<FlatFast>().swap(FAST_FLAT);std::vector<size_t>().swap(FAST_BASE);std::vector<uint8_t>().swap(FAST_AXES);std::vector<std::vector<FQ>>().swap(FAST_QUERIES); }
     FAST_DONE.store(true,std::memory_order_release);
   });
   return FAST_READY.load(std::memory_order_acquire);
 }
 bool match(size_t q,unsigned m,const Values& x)const{
   const auto& v=QUERIES[q];if(v.mode!=UNSET&&m!=v.mode)return false;
   for(const auto& t:v.terms)if(!cmp(t.op,x[t.j],t.v))return false;return true;
 }
 Cells cells(const Values& x)const{
   Cells c{};for(size_t j=0;j<N;j++)c[j]=std::lower_bound(UPPER[j].begin(),UPPER[j].end(),x[j])-UPPER[j].begin();
   for(size_t r=0;r<REL.size();r++){auto [a,b]=REL[r];c[N+r]=x[a]<x[b]?0:x[a]==x[b]?1:2;}
   return c;
 }
 size_t region(const Cells& c)const{size_t i=0;for(size_t j=0;j<N;j++)i=i*UPPER[j].size()+c[j];for(size_t r=0;r<REL.size();r++)i=i*3+c[N+r];return i;}
 static Wide stride(Update u){return u.op==2?Wide(u.v):u.op==3?-Wide(u.v):0;}
 static U relation_bound(size_t sign,Wide lo,Wide hi,Wide delta,U limit){
   if(sign==0){if(hi>=0)throw std::runtime_error("negative relation region");
     return delta>0?U(std::min(Wide(limit),(-1-hi)/delta)):limit;}
   if(sign==2){if(lo<=0)throw std::runtime_error("positive relation region");
     return delta<0?U(std::min(Wide(limit),(lo-1)/(-delta))):limit;}
   if(sign!=1||lo!=0||hi!=0)throw std::runtime_error("equal relation region");
   return delta?0:limit;
 }
 U relation_jump(const Cells& c,const Values& x,const Action& a,U n)const{
   for(size_t r=0;r<REL.size();r++){auto [j,k]=REL[r];Wide d=Wide(x[j])-Wide(x[k]);
     n=std::min(n,relation_bound(c[N+r],d,d,stride(a.u[j])-stride(a.u[k]),n-1)+1);}
   return n;
 }
 // The selected table row was independently checked for the entire
 // current cell, so scalar addition/subtraction cannot wrap.
 Values next_one(const Action& a,const Values& x)const{
   Values out{};
   for(size_t j=0;j<N;j++){auto u=a.u[j];
     switch(u.op){case 0:out[j]=x[j];break;case 1:out[j]=u.v;break;
     case 2:out[j]=x[j]+u.v;break;case 3:out[j]=x[j]-u.v;break;
     default:throw std::runtime_error("action opcode");}
   }
   return out;
 }
 Values next(const Action& a,const Values& x,U n)const{
   Values out{};
   for(size_t j=0;j<N;j++){auto u=a.u[j];Wide z=u.op==1?Wide(u.v):Wide(x[j])+(u.op==2?Wide(n)*u.v:u.op==3?-Wide(n)*u.v:0);
     if(z<0||z>MAX[j])throw std::runtime_error("certified bound escaped");out[j]=U(z);}
   return out;
 }
 struct Key{unsigned m;Values x;bool operator==(const Key&)const=default;};
 struct KeyHash{size_t operator()(const Key& k)const noexcept{size_t h=k.m+0x9e3779b97f4a7c15ULL;for(U v:k.x)h^=std::hash<U>{}(v)+0x9e3779b97f4a7c15ULL+(h<<6)+(h>>2);return h;}};
 struct Snap{U cursor;Counts counts;Values x;size_t pos;};
 struct Jump{Cells c;Values start;U n;const Action* a;};
 U prove(const std::vector<Jump>& history,size_t pos,const std::array<Wide,N>& d,U limit,Work& work)const{
   U q=limit;
   for(size_t i=pos;i<history.size();i++){
     work.charge();
     const auto& h=history[i];
     for(size_t j=0;j<N;j++){
       if(d[j]==0)continue;
       auto u=h.a->u[j];if(u.op==1)return 0;
       Wide stride=u.op==2?Wide(u.v):u.op==3?-Wide(u.v):0;
       Wide tail=Wide(h.start[j])+Wide(h.n-1)*stride;
       Wide lo=std::min(Wide(h.start[j]),tail),hi=std::max(Wide(h.start[j]),tail);
       Wide lower=h.c[j]?Wide(UPPER[j][h.c[j]-1])+1:0,upper=UPPER[j][h.c[j]];
       if(lo<lower||hi>upper)throw std::runtime_error("history escaped region");
       Wide bound=d[j]>0?(upper-hi)/d[j]:(lo-lower)/(-d[j]);q=U(std::min(Wide(q),bound));if(!q)return 0;
       if(QUERY_COUNTER[j]){
         Wide post=Wide(h.start[j])+Wide(h.n)*stride;
         if(post<0||post>MAX[j])throw std::runtime_error("query post bound");
         size_t pc=std::lower_bound(UPPER[j].begin(),UPPER[j].end(),U(post))-UPPER[j].begin();
         Wide pl=pc?Wide(UPPER[j][pc-1])+1:0,ph=UPPER[j][pc];
         Wide pb=d[j]>0?(ph-post)/d[j]:(post-pl)/(-d[j]);q=U(std::min(Wide(q),pb));if(!q)return 0;
       }
     }
     for(size_t r=0;r<REL.size();r++){
       auto [j,k]=REL[r];Wide head=Wide(h.start[j])-Wide(h.start[k]);
       Wide tail=head+Wide(h.n-1)*(stride(h.a->u[j])-stride(h.a->u[k]));
       q=relation_bound(h.c[N+r],std::min(head,tail),std::max(head,tail),d[j]-d[k],q);if(!q)return 0;
     }
   }
   return q;
 }
 // A bounded hierarchical trace: a primitive Jump plus the extrema
 // of the translations already proved by an inner repeated cycle.
 struct Envelope{Jump j;std::array<Wide,N> min_shift{},max_shift{};std::array<Wide,6> min_rel{},max_rel{};};
 U prove_envelopes(const std::vector<Envelope>& trace,size_t pos,const std::array<Wide,N>& d,U limit,Work& work)const{
   U q=limit;
   for(size_t i=pos;i<trace.size();i++){
     work.charge();const auto& e=trace[i];const auto& h=e.j;
     for(size_t j=0;j<N;j++){
       if(d[j]==0)continue;
       auto u=h.a->u[j];if(u.op==1)return 0;
       Wide stride=u.op==2?Wide(u.v):u.op==3?-Wide(u.v):0;
       Wide tail=Wide(h.start[j])+Wide(h.n-1)*stride;
       Wide lo=std::min(Wide(h.start[j]),tail)+e.min_shift[j];
       Wide hi=std::max(Wide(h.start[j]),tail)+e.max_shift[j];
       Wide lower=h.c[j]?Wide(UPPER[j][h.c[j]-1])+1:0,upper=UPPER[j][h.c[j]];
       if(lo<lower||hi>upper||lo>hi)throw std::runtime_error("outer envelope escaped region");
       Wide bound=d[j]>0?(upper-hi)/d[j]:(lo-lower)/(-d[j]);
       q=U(std::min(Wide(q),bound));if(!q)return 0;
       if(QUERY_COUNTER[j]){
         Wide post=Wide(h.start[j])+Wide(h.n)*stride;
         if(post<0||post>MAX[j])throw std::runtime_error("outer post bound");
         size_t pc=std::lower_bound(UPPER[j].begin(),UPPER[j].end(),U(post))-UPPER[j].begin();
         Wide pl=pc?Wide(UPPER[j][pc-1])+1:0,ph=UPPER[j][pc];
         Wide plo=post+e.min_shift[j],phi=post+e.max_shift[j];
         if(plo<pl||phi>ph||plo>phi)throw std::runtime_error("outer envelope query bound");
         Wide pb=d[j]>0?(ph-phi)/d[j]:(plo-pl)/(-d[j]);
         q=U(std::min(Wide(q),pb));if(!q)return 0;
       }
     }
     for(size_t r=0;r<REL.size();r++){
       auto [j,k]=REL[r];Wide head=Wide(h.start[j])-Wide(h.start[k]);
       Wide tail=head+Wide(h.n-1)*(stride(h.a->u[j])-stride(h.a->u[k]));
       q=relation_bound(h.c[N+r],std::min(head,tail)+e.min_rel[r],std::max(head,tail)+e.max_rel[r],d[j]-d[k],q);if(!q)return 0;
     }
   }
   return q;
 }
 struct InputSpan{U duration;size_t input;bool operator==(const InputSpan&)const=default;};
 // Detect a long exact prefix of repeating positive spans. If the
 // final span or a later region differs, retain the last *complete*
 // verified period and execute the untouched suffix ordinarily.
 // No hash, no extrapolation from the probe, no dropped event.
 struct RepeatedPrefix{
   std::vector<InputSpan> pattern;
   U repetitions=0,consumed_events=0,end=0;
   size_t next_input=0;
   Reader remainder{};
 };
 RepeatedPrefix repeated_prefix(Reader original,U ticks,U events,size_t initial,U begin,Work& work)const{
   RepeatedPrefix found{};
   if(events<127)return found;
   U start=begin;size_t iv=initial;Reader probe=original;
   const size_t count=size_t(events)+1,prefix=std::min<size_t>(128,count);
   std::vector<InputSpan> first;first.reserve(prefix);
   auto span=[&](Reader& in,size_t j)->InputSpan{
     U end=ticks;size_t v=iv;
     if(j<size_t(events)){end=in.get<U>();v=in.get<uint16_t>();
       if(end>=ticks||end<=start||v>=NI)throw std::runtime_error("periodic candidate invalid");}
     if(end<=start)throw std::runtime_error("periodic span duration");
     InputSpan r{end-start,iv};start=end;iv=v;return r;
   };
   // A zero-time initial event is valid only at the original beginning.
   // It remains on the normal parser path (no optimistic inference).
   Reader head=original;if(begin==0&&head.get<U>()==0)return found;
   for(size_t j=0;j<prefix;j++)first.push_back(span(probe,j));
   size_t period=0;
   for(size_t p=1;p<=64&&p*4<=count;p++){
     bool same=true;
     for(size_t j=p;j<prefix;j++)if(first[j]!=first[j%p]){same=false;break;}
     if(same){period=p;break;}
   }
   if(!period)return found;
   // Retain exact reader and input state at each full-period boundary.
   // Re-reading the bounded probe avoids storing per-span reader copies.
   probe=original;start=begin;iv=initial;
   for(size_t j=0;j<count;j++){
     if(span(probe,j)!=first[j%period])break;
     if((j+1)%period==0){
       found.repetitions=U((j+1)/period);
       found.consumed_events=U(std::min(j+1,size_t(events)));
       found.end=start;found.next_input=iv;found.remainder=probe;
     }
   }
   if(found.repetitions<4)return RepeatedPrefix{};
   work.charge(found.repetitions*U(period));
   first.resize(period);found.pattern=std::move(first);return found;
 }
 struct State{
   const Plan& p;Work& work;unsigned m;Values x;bool fast=false,may_fast=false,window=false;U cursor=0;Counts counts{},first{};
   State(const Plan& plan,Work& w,unsigned mode,Values values,bool use_fast=false):p(plan),work(w),m(mode),x(values),may_fast(use_fast){
     first.fill(UNSET);counts[m]=1;first[m]=0;for(size_t q=0;q<p.NQ;q++)if(p.match(q,m,x)){counts[p.NM+q]=1;first[p.NM+q]=0;}
   }
   // Defer construction until an ordinary (not repeated-prefix) suffix.
   // An exact bounded prefix count proves sufficient effective input changes
   // for this cost policy; no statistical estimate or caller-history key.
   void offer_fast(Reader r,U events,size_t initial){
     if(!may_fast)return;may_fast=false;
     if(events<p.fast_threshold())return;
     const U required=(p.fast_threshold()+1)/2,limit=std::min(events,p.fast_threshold()*4);U changes=0;unsigned prev=unsigned(initial);
     for(U i=0;i<limit;i++){
       r.get<U>();unsigned next=r.get<uint16_t>();changes+=next!=prev;prev=next;
       if(changes>=required){fast=p.maybe_fast(events);break;}
     }
   }
   void skip(const Snap& s,U q,U period,const std::array<Wide,N>& d,bool affine){
     for(size_t j=0;j<p.OBS;j++)counts[j]+=(counts[j]-s.counts[j])*q;
     for(size_t j=0;j<N;j++){Wide z=Wide(x[j])+d[j]*q;if(z<0||z>p.MAX[j])throw std::runtime_error("affine proof escaped bounds");x[j]=U(z);}
     U n=q*period;cursor+=n;(affine?work.drift:work.exact)+=n;
   }
   template<int M>void periodic(const std::vector<InputSpan>& spans,U repeats){
     std::unordered_map<Key,Snap,KeyHash> seen;
     // Boundary phase is always exactly the start of the same input period.
     // Keep a complete bounded proof trace, with inner repeated cycles
     // represented by certified guard/query envelopes. A storage-exhausted
     // trace is invalidated and may not support an outer affine skip.
     std::unordered_map<U,Snap> regions;
     std::vector<Envelope> trace;
     U period=0;bool affine=true;
     for(const auto& a:spans){period+=a.duration;if(p.CONSTANT_INPUT[a.input])affine=false;}
     U done=0;
     while(done<repeats){
       work.charge();Key k{m,x};auto it=seen.find(k);
       if(it!=seen.end()){
         U elapsed=cursor-it->second.cursor;
         if(!elapsed||elapsed%period)throw std::runtime_error("periodic cycle");
         U cycle=elapsed/period,q=(repeats-done)/cycle;
         if(q){skip(it->second,q,elapsed,{},false);done+=q*cycle;seen.clear();regions.clear();trace.clear();continue;}
       }else if(seen.size()<MAX_HISTORY)seen.emplace(k,Snap{cursor,counts,x,0});
       if constexpr(M>=3&&N>0){
         // A source-proven constant input anywhere in the period makes
         // its full state map constant. Exact repetition suffices, so do
         // not allocate an affine trace. Otherwise trace from the start.
         if(!affine||repeats-done<4){
           for(const auto& a:spans)segment<M>(cursor+a.duration,a.input);
           ++done;continue;
         }
         U key=m*p.NC+p.region(p.cells(x));
         auto ri=regions.find(key);
         if(ri!=regions.end()){
           const auto& old=ri->second;U elapsed=cursor-old.cursor;
           if(!elapsed||elapsed%period||old.pos>=trace.size())throw std::runtime_error("invalid outer trace");
           U cycle=elapsed/period,limit=(repeats-done)/cycle;
           std::array<Wide,N> d{};bool changed=false;
           for(size_t j=0;j<N;j++){d[j]=Wide(x[j])-Wide(old.x[j]);changed|=d[j]!=0;}
           if(changed&&limit){
             U q=p.prove_envelopes(trace,old.pos,d,limit,work);
             if(q){skip(old,q,elapsed,d,true);done+=q*cycle;seen.clear();regions.clear();trace.clear();continue;}
             ++work.rejected;
           }
         }
         if(trace.size()>=MAX_HISTORY){regions.clear();trace.clear();}
         regions.insert_or_assign(key,Snap{cursor,counts,x,trace.size()});
         bool complete=true;
         for(const auto& a:spans)segment<M>(cursor+a.duration,a.input,&trace,&complete);
         if(!complete){regions.clear();trace.clear();}
       }else for(const auto& a:spans)segment<M>(cursor+a.duration,a.input);
       ++done;
     }
   }
   bool identity(size_t iv)const{return p.REL.empty()&&p.IDENTITY_GROUP[iv*p.NM+m]!=0;}
   // Admission requires an exact, bounded witness of a useful stationary or
   // common-image input window, not merely a possible identity in some mode.
   // After admission, all ordinary actions remain individually proved.
   void offer_window(Reader r,U events,size_t iv){if(window||events<4||!p.REL.empty())return;unsigned cls=p.CONSTANT_CLASS[iv];if(!cls&&!identity(iv))return;
     unsigned count=0;size_t prev=iv;for(U i=0;i<std::min<U>(events,128);i++){r.get<U>();unsigned next=r.get<uint16_t>();if(next>=p.NI)return;if(cls?p.CONSTANT_CLASS[next]!=cls:!identity(next))return;if(next!=prev){if(++count==4){window=true;return;}prev=next;}}
   }
   void identity_segment(U end){if(cursor>=end)return;work.charge();U n=end-cursor;for(size_t q=0;q<p.NQ;q++)if(p.match(q,m,x)){size_t j=p.NM+q;counts[j]+=n;first[j]=std::min(first[j],cursor+1);}counts[m]+=n;first[m]=std::min(first[m],cursor+1);cursor=end;++work.jumps;work.region+=n-1;}
   void constant_segment(U end,size_t iv){if(cursor>=end)return;work.charge();U n=end-cursor;const auto& c=p.CONSTANT_CLASSES[p.CONSTANT_CLASS[iv]];m=c.mode;x=c.x;auto mask=c.queries;while(mask){unsigned q=std::countr_zero(mask);mask&=mask-1;size_t j=p.NM+q;counts[j]+=n;first[j]=std::min(first[j],cursor+1);}counts[m]+=n;first[m]=std::min(first[m],cursor+1);cursor=end;++work.jumps;work.region+=n-1;}
   template<int M>void ordinary_event(U t,size_t& iv,size_t v){
     if(v==iv)return;
     if constexpr(M==4){if(window){if(p.CONSTANT_CLASS[iv]){if(p.CONSTANT_CLASS[iv]!=p.CONSTANT_CLASS[v])constant_segment(t,iv);iv=v;return;}if(identity(iv)){if(!identity(v))identity_segment(t);iv=v;return;}}}
     ordinary_end<M>(t,iv);iv=v;
   }
   template<int M>void ordinary_end(U t,size_t iv){if constexpr(M==4){if(window){if(identity(iv)){identity_segment(t);return;}if(p.CONSTANT_CLASS[iv]){constant_segment(t,iv);return;}}}segment<M>(t,iv);}
   // Admit only dense enough candidate windows. Before paying for a full
   // proof, demand four input label changes with at least the same first
   // active mode's action row. This witness is a cost gate, not the proof.
   bool semantic=false,semantic_available=false;unsigned semantic_records=0,semantic_coalesced=0;
   void offer_semantic(Reader r,U events,size_t iv){
     if(semantic||window||!p.REL.empty()||events<std::max<U>(512,p.TABLE.size()*2))return;
     unsigned count=0,changes=0;size_t prev=iv;const U limit=std::min<U>(events,128);
     if(!semantic_available){Reader probe=r;
       // Necessary but deliberately incomplete cheap adjacent row test.
       for(U i=0;i<limit;i++){probe.get<U>();unsigned next=probe.get<uint16_t>();if(next>=p.NI)return;if(next!=prev){++changes;count+=p.equal_action(p.TABLE[(prev*p.NM+m)*p.NC],p.TABLE[(next*p.NM+m)*p.NC]);prev=next;}}
       if(count<4||count*4<changes||!p.semantic_ready())return;semantic_available=true;
     }
     // Cost witness uses exact proved classes on adjacent labels, not a
     // requirement for one unbroken class. This does not prove future cost.
     // Actual scanning always recomputes the class at the current mode.
     const auto* row=p.SEMANTIC_CLASS.data()+m*p.NI;count=changes=0;prev=iv;
     for(U i=0;i<limit;i++){r.get<U>();unsigned v=r.get<uint16_t>();if(v>=p.NI)return;if(v!=prev){++changes;count+=row[v]==row[prev];prev=v;}}
     if(count>=4&&count*4>=changes){semantic=true;semantic_records=semantic_coalesced=0;}
   }
   // All reachable modes of the representative are closed under the
   // representative's exact actions. Every other label in its class has
   // identical actions on every such mode and every counter cell. Hence any
   // sequence of these labels induces exactly the held-input trajectory.
   bool scan_semantic(Reader& in,U& j,U end,U ticks,U& prev,size_t& iv){
     if(!semantic||j>=end)return false;
     const auto* row=p.SEMANTIC_CLASS.data()+m*p.NI;const auto cls=row[iv];
     const U count=end-j;if(count>in.left/10)throw std::runtime_error("truncated semantic span");
     const char* data=in.p;U done=0;
     for(;done<count;){const char* q=data+10*done;U t=0;uint16_t v=0;if constexpr(std::endian::native==std::endian::little){std::memcpy(&t,q,8);std::memcpy(&v,q+8,2);}else{for(unsigned k=0;k<8;k++)t|=U(uint8_t(q[k]))<<(8*k);v=uint16_t(uint8_t(q[8]))|uint16_t(uint8_t(q[9]))<<8;}
       if(t>=ticks||(j&&t<=prev)||v>=p.NI)throw std::runtime_error("event sequence");prev=t;++j;++done;
       ++semantic_records;
       if(row[v]!=cls){in.p+=10*done;in.left-=10*done;ordinary_event<4>(t,iv,v);if(semantic_records>=128){if(semantic_coalesced*8<semantic_records)semantic=false;semantic_records=semantic_coalesced=0;}return true;}
       semantic_coalesced+=v!=iv;iv=v;
     }in.p+=10*done;in.left-=10*done;return true;
   }
   // Scan a proved common-image/identity interval without redispatching
   // every record. The first incompatible record is consumed and handled
   // by the existing exact event path. All wire validation is retained.
   bool scan_window(Reader& in,U& j,U end,U ticks,U& prev,size_t& iv){
     if(!window||j>=end)return false;const auto cls=p.CONSTANT_CLASS[iv];const auto* row=p.IDENTITY_BY_MODE.data()+m*p.NI;
     if(!cls&&!identity(iv))return false;
     const auto* classes=p.CONSTANT_CLASS.data();const U count=end-j;if(count>in.left/10)throw std::runtime_error("truncated event window");
     const char* data=in.p;U done=0;
     // The checked span bounds every 10-byte record; no repeated length check.
     for(;done<count;){const char* q=data+10*done;U t=0;uint16_t v=0;if constexpr(std::endian::native==std::endian::little){std::memcpy(&t,q,8);std::memcpy(&v,q+8,2);}else{for(unsigned k=0;k<8;k++)t|=U(uint8_t(q[k]))<<(8*k);v=uint16_t(uint8_t(q[8]))|uint16_t(uint8_t(q[9]))<<8;}
       if(t>=ticks||(j&&t<=prev)||v>=p.NI)throw std::runtime_error("event sequence");prev=t;++j;++done;
       if(cls?classes[v]!=cls:!row[v]){in.p+=10*done;in.left-=10*done;ordinary_event<4>(t,iv,v);return true;}iv=v;
     }in.p+=10*done;in.left-=10*done;return true;
   }
   // Consume a contiguous validated wire span while the currently held
   // input is eligible for the exact fast execution engine. End at the
   // original reprobe boundary; OTHER modes retain every existing check.
   bool scan_fast(Reader& in,U& j,U end,U ticks,U& prev,size_t& iv){
     if(!fast||window||semantic||j>=end||!(p.local_fast(iv,m)||p.FAST_CONSTANT[iv]))return false;
     const U count=end-j;if(count>in.left/10)throw std::runtime_error("truncated fast span");
     const char* data=in.p;U done=0;
     while(done<count){
       const char* q=data+10*done;U t=0;uint16_t v=0;
       if constexpr(std::endian::native==std::endian::little){std::memcpy(&t,q,8);std::memcpy(&v,q+8,2);}
       else{for(unsigned k=0;k<8;k++)t|=U(uint8_t(q[k]))<<(8*k);v=uint16_t(uint8_t(q[8]))|uint16_t(uint8_t(q[9]))<<8;}
       if(t>=ticks||(j&&t<=prev)||v>=p.NI)throw std::runtime_error("event sequence");
       prev=t;++j;++done;
       if(v!=iv){fast_segment(t,iv);iv=v;if(!(p.local_fast(iv,m)||p.FAST_CONSTANT[iv]))break;}
     }
     in.p+=10*done;in.left-=10*done;return done!=0;
   }
   void fast_segment(U end,size_t iv){
     while(cursor<end){work.charge();U rem=end-cursor,n=1;const auto&f=p.FAST_FLAT[p.flat_index(iv,m,x)];const auto&a=f.action;const auto&d=f.desc;Values y{};bool analytic=false;
       if(a.mode==m&&!d.has_set){
         y=x;if(d.axis==N)n=rem;else{unsigned j=d.axis;auto u=a.u[j];U q=(u.op==2?d.bound-x[j]:x[j]-d.bound);if(u.v!=1)q/=u.v;n=q<rem-1?q+1:rem;
           // All intermediate pre-states remain in identical verified cells;
           // the last action was separately checked for the full source cell.
           y[j]=u.op==2?x[j]+n*u.v:x[j]-n*u.v;analytic=true;}
       } else {
         y=p.next_one(a,x);
         if(a.mode!=m){if(d.fixed==1)n=rem;else if(d.fixed==0){const auto&b=p.FAST_FLAT[p.flat_index(iv,a.mode,y)].action;if(p.fixed_point(b,a.mode,y))n=rem;}}
         else if(y==x)n=rem;
         else if(d.axis<N){bool can=true;for(size_t j=0;j<N;j++)if(a.u[j].op==1&&y[j]!=x[j])can=false;if(can){unsigned j=d.axis;auto u=a.u[j];U q=(u.op==2?d.bound-x[j]:x[j]-d.bound);if(u.v!=1)q/=u.v;n=q<rem-1?q+1:rem;Wide z=Wide(x[j])+(u.op==2?Wide(n)*u.v:-Wide(n)*u.v);if(z<0||z>p.MAX[j])throw std::runtime_error("fast interval bound");y[j]=U(z);analytic=true;}}
       }
       if(!n||n>rem)throw std::runtime_error("fast jump bound");
       for(auto qd:p.FAST_QUERIES[a.mode]){
         unsigned q=qd.index;U count=0,off=1;
         if(qd.axis<N){unsigned j=qd.axis;U val=qd.value;
           if(!analytic||d.axis!=j){if(y[j]>=val)count=n;}
           else {auto u=a.u[j];if(u.op==2){if(x[j]<val){U diff=val-x[j];off=u.v==1?diff:(diff-1)/u.v+1;}if(off<=n)count=n-off+1;}
             else if(x[j]>=val){U diff=x[j]-val;count=std::min(n,u.v==1?diff:diff/u.v);}}
         }else if(analytic){auto ans=p.q_interval(q,a.mode,x,d.axis,a.u[d.axis],n);count=ans.first;off=ans.second;}else if(p.match(q,a.mode,y))count=n;
         if(count){size_t j=p.NM+q;counts[j]+=count;first[j]=std::min(first[j],cursor+off);}
       }
       m=a.mode;x=y;counts[m]+=n;first[m]=std::min(first[m],cursor+1);cursor+=n;++work.jumps;work.region+=n-1;
     }
   }
   template<int M>void segment(U end,size_t iv,std::vector<Envelope>* outer_trace=nullptr,bool* outer_complete=nullptr){
     // Coalesced jumps cross original cut cells. Never put them in an
     // outer recurrence trace whose proof requires cell-bounded jumps.
     if constexpr(M==4){if(fast&&!outer_trace&&(p.local_fast(iv,m)||p.FAST_CONSTANT[iv])){fast_segment(end,iv);return;}}
     // Existing cycle/drift search requires at least 32 remaining clocks.
     // Short segments are equivalent to the region-only engine and should
     // never construct three history containers per input change.
     if constexpr(M>=2){if(end-cursor<32){segment<1>(end,iv,outer_trace,outer_complete);return;}}
     // Keep the outer periodic proof, but do not allocate/search held
     // segment history where the admitted plan proves no recurrence.
     // Explicitly requested cycle/drift engines retain their behavior.
     if constexpr(M==4){if(p.local_acyclic(iv,m)){segment<1>(end,iv,outer_trace,outer_complete);return;}}

     std::unordered_map<Key,Snap,KeyHash> exact_seen;
     std::unordered_map<U,Snap> region_seen;
     std::vector<Jump> history;U local_jumps=0;const bool long_segment=end-cursor>=32;
     while(cursor<end){
       work.charge();
       U rem=end-cursor;Cells c=p.cells(x);size_t r=p.region(c);
       if constexpr(M>=2){
         if(rem>=32&&(M!=4||local_jumps>=4)){
           Key k{m,x};auto it=exact_seen.find(k);
           if(it!=exact_seen.end()){
             U period=cursor-it->second.cursor;if(!period)throw std::runtime_error("zero period");U q=rem/period;
             if(q){skip(it->second,q,period,{},false);exact_seen.clear();region_seen.clear();history.clear();continue;}
           }else if(exact_seen.size()<MAX_HISTORY)exact_seen.emplace(k,Snap{cursor,counts,x,history.size()});
           if constexpr(M>=3){
             U key=m*p.NC+r;auto ri=region_seen.find(key);
             if(ri!=region_seen.end()){
               const auto& s=ri->second;U period=cursor-s.cursor;if(!period)throw std::runtime_error("zero drift period");std::array<Wide,N> d{};bool changed=false;
               for(size_t j=0;j<N;j++){d[j]=Wide(x[j])-Wide(s.x[j]);changed|=d[j]!=0;}
               if(changed){
                 U q=p.prove(history,s.pos,d,rem/period,work);
                 if(q){
                   // Inner proof covers every primitive jump and translated
                   // iteration 1..q. Compress these guard/query obligations
                   // as envelopes for the enclosing periodic proof.
                   if(outer_trace&&*outer_complete){
                     size_t count=history.size()-s.pos;
                     if(count>MAX_HISTORY-outer_trace->size())*outer_complete=false;
                     else for(size_t h=s.pos;h<history.size();h++){
                       Envelope e{history[h]};
                       for(size_t j=0;j<N;j++){Wide end=d[j]*q;e.min_shift[j]=std::min(d[j],end);e.max_shift[j]=std::max(d[j],end);}
                       for(size_t r=0;r<p.REL.size();r++){auto [j,k]=p.REL[r];Wide diff=d[j]-d[k],end=diff*q;e.min_rel[r]=std::min(diff,end);e.max_rel[r]=std::max(diff,end);}
                       outer_trace->push_back(std::move(e));work.charge();
                     }
                   }
                   skip(s,q,period,d,true);exact_seen.clear();region_seen.clear();history.clear();continue;
                 }
                 ++work.rejected;
               }
             }
             if(history.size()<MAX_HISTORY)region_seen.insert_or_assign(key,Snap{cursor,counts,x,history.size()});
           }
         }
       }
       const Action& a=p.TABLE[(iv*p.NM+m)*p.NC+r];Values out=p.next_one(a,x);U n=1;
       if constexpr(M>=1){
         if(a.mode==m){
           if(out==x)n=rem;
           else {
             bool can=true;for(size_t j=0;j<N;j++)if(a.u[j].op==1&&out[j]!=x[j])can=false;
             if(can){n=rem;
               for(size_t j=0;j<N;j++){
                 auto u=a.u[j];if(u.op==2&&u.v){U q=(p.UPPER[j][c[j]]-x[j])/u.v;if(q<n-1)n=q+1;}
                 if(u.op==3&&u.v){U lo=c[j]?p.UPPER[j][c[j]-1]+1:0,q=(x[j]-lo)/u.v;if(q<n-1)n=q+1;}
               }
               if(!p.REL.empty())n=p.relation_jump(c,x,a,n);
               if(n>1)out=p.next(a,x,n);
             }
           }
         }
       }
       if(!n||n>rem)throw std::runtime_error("invalid jump bound");
       if(outer_trace&&*outer_complete){
         if(outer_trace->size()<MAX_HISTORY)outer_trace->push_back(Envelope{Jump{c,x,n,&a}});
         else *outer_complete=false;
       }
       if constexpr(M>=3){if(long_segment&&(M!=4||local_jumps>=4)){if(history.size()<MAX_HISTORY)history.push_back({c,x,n,&a});else{history.clear();region_seen.clear();}}}
       if(p.NQ){
         Values interior{};if(n>1)interior=p.next_one(a,x);
         for(size_t q=0;q<p.NQ;q++){
           size_t j=p.NM+q;
           if(n>1&&p.match(q,a.mode,interior)){counts[j]+=n-1;first[j]=std::min(first[j],cursor+1);}
           if(p.match(q,a.mode,out)){++counts[j];first[j]=std::min(first[j],cursor+n);}
         }
       }
       m=a.mode;x=out;counts[m]+=n;first[m]=std::min(first[m],cursor+1);cursor+=n;
       ++work.jumps;work.region+=n-1;++local_jumps;
     }
   }
 };
 template<int M>std::string simulate(Reader& in,Work& work)const{
   const char* magic=in.take(8);const bool compressed=std::memcmp(magic,"GLYMRPT1",8)==0;
   if((!compressed&&std::memcmp(magic,"GLYMREG1",8))||std::memcmp(in.take(32),FP.data(),32))throw std::runtime_error("identity");
   U ticks=in.get<U>(),events=in.get<U>();unsigned m=in.get<uint16_t>();size_t iv=in.get<uint16_t>();Values x{};
   for(auto& v:x)v=in.get<U>();
   if(ticks>100000000||events>(compressed?64:100000)||m>=NM||iv>=NI||in.left!=events*10+(compressed?8:0))throw std::runtime_error("input budget");
   for(size_t j=0;j<N;j++)if(x[j]>MAX[j])throw std::runtime_error("initial counter bound");
   bool may_fast=false;if constexpr(M==4)if(!compressed)may_fast=FAST_ELIGIBLE&&events>=fast_threshold();
   State s(*this,work,m,x,may_fast);U prev=0;
   bool periodic=false;
   if(compressed){
     U repeats=in.get<U>(),duration=0;std::vector<InputSpan> pattern;
     if(!repeats||!events||!ticks)throw std::runtime_error("periodic packet dimensions");
     for(U j=0;j<events;j++){
       U d=in.get<U>();auto v=in.get<uint16_t>();
       if(!d||d>ticks-duration||v>=NI||(!j&&v!=iv))throw std::runtime_error("periodic packet span");
       duration+=d;pattern.push_back({d,v});
     }
     if(ticks%duration||ticks/duration!=repeats)throw std::runtime_error("periodic packet horizon");
     in.end();
     if constexpr(M>=2)s.template periodic<M>(pattern,repeats);
     else for(U k=0;k<repeats;k++)for(auto a:pattern)s.template segment<M>(s.cursor+a.duration,a.input);
     if(s.cursor!=ticks)throw std::runtime_error("periodic packet coverage");
     periodic=true;
   }
   U consumed=0;
   if constexpr(M==4){if(!periodic){
     size_t probes_left=8;U fallback_window=128;
     while(events-consumed>=127&&s.cursor<ticks){
       auto found=repeated_prefix(in,ticks,events-consumed,iv,s.cursor,work);
       if(found.pattern.empty()){
         s.offer_fast(in,events-consumed,iv);s.offer_window(in,events-consumed,iv);s.offer_semantic(in,events-consumed,iv);
         // A bounded, exponentially spaced re-probe can discover later
         // periodic regimes after irregular input. Do not restart a scan
         // for every event on noisy data. Consume real input meanwhile.
         if(!probes_left)break;--probes_left;
         U end=std::min(events,consumed+fallback_window);
         while(consumed<end){
           if(s.scan_window(in,consumed,end,ticks,prev,iv)||s.scan_semantic(in,consumed,end,ticks,prev,iv)||s.scan_fast(in,consumed,end,ticks,prev,iv))continue;
           auto [t,v]=in.event();
           if(t>=ticks||(consumed&&t<=prev)||v>=NI)throw std::runtime_error("event sequence");
           prev=t;s.template ordinary_event<M>(t,iv,v);++consumed;
         }
         if(s.cursor<prev)s.template ordinary_end<M>(prev,iv);
         fallback_window=std::min<U>(4096,fallback_window*2);continue;
       }
       probes_left=8;fallback_window=128;
       s.template periodic<M>(found.pattern,found.repetitions);
       if(s.cursor!=found.end)throw std::runtime_error("periodic prefix coverage");
       in=found.remainder;consumed+=found.consumed_events;
       prev=found.end;iv=found.next_input;
       if(s.cursor==ticks){in.end();periodic=true;break;}
       if(!found.consumed_events)throw std::runtime_error("periodic prefix progress");
     }
   }}
   if constexpr(M==4){if(!periodic){s.offer_fast(in,events-consumed,iv);s.offer_window(in,events-consumed,iv);s.offer_semantic(in,events-consumed,iv);}}
   if(!periodic)for(U j=consumed;j<events;){
     if constexpr(M==4){if(j!=consumed&&((j-consumed)&4095)==0){if(!s.window)s.offer_window(in,events-j,iv);s.offer_semantic(in,events-j,iv);}if(s.scan_window(in,j,events,ticks,prev,iv)||s.scan_semantic(in,j,events,ticks,prev,iv)||s.scan_fast(in,j,std::min(events,j+4096-((j-consumed)&4095)),ticks,prev,iv))continue;}
     auto [t,v]=in.event();if(t>=ticks||(j&&t<=prev)||v>=NI)throw std::runtime_error("event sequence");prev=t;
     s.template ordinary_event<M>(t,iv,v);++j;
   }
   in.end();if(!periodic)s.template ordinary_end<M>(ticks,iv);
   work.logical+=ticks;
   U sum=0;for(size_t j=0;j<NM;j++)sum+=s.counts[j];if(sum!=ticks+1)throw std::runtime_error("coverage");
   std::string out;out.reserve(56+16*OBS+2+8*N);
   out.append("GLYMRES1",8);out.append((const char*)FP.data(),32);write(out,ticks);write(out,U(OBS));
   for(size_t j=0;j<OBS;j++){write(out,s.counts[j]);write(out,s.first[j]);}
   write(out,uint16_t(s.m));for(U v:s.x)write(out,v);
   return out;
 }
 template<int M>std::string execute(const char* packet,size_t len,Work& work,std::vector<StatRow>* details)const{
   Reader in{packet,len};if(len<8)throw std::runtime_error("short packet");
   if(std::memcmp(packet,"GLYMBAI1",8)!=0){
     auto before=stats_of(work);auto result=simulate<M>(in,work);
     if(details)details->push_back(stats_delta(work,before));return result;
   }
   in.take(8);if(std::memcmp(in.take(32),FP.data(),32))throw std::runtime_error("batch identity");
   U n=in.get<U>();if(n==0||n>256)throw std::runtime_error("batch count");
   std::string out;out.reserve(48+n*(8+56+16*OBS+2+8*N));out.append("GLYMBAO1",8);out.append((const char*)FP.data(),32);write(out,n);
   U total=0;
   for(U j=0;j<n;j++){
     U bytes=in.get<U>();if(bytes<56||bytes>1001000||bytes>64*1024*1024-total)throw std::runtime_error("batch size");total+=bytes;
     Reader local{in.take(size_t(bytes)),size_t(bytes)};
     auto before=stats_of(work);auto r=simulate<M>(local,work);
     if(details)details->push_back(stats_delta(work,before));
     write(out,U(r.size()));out.append(r);
   }
   in.end();return out;
 }
 std::string run(const char* packet,size_t len,unsigned engine,Work& w,std::vector<StatRow>* details)const override{
   switch(engine){case 0:return execute<0>(packet,len,w,details);case 1:return execute<1>(packet,len,w,details);case 2:return execute<2>(packet,len,w,details);case 3:return execute<3>(packet,len,w,details);case 4:return execute<4>(packet,len,w,details);default:throw std::runtime_error("engine");}
 }
};
void err(char* out,size_t n,const char* msg){if(!out||!n)return;size_t k=std::min(n-1,std::strlen(msg));std::memcpy(out,msg,k);out[k]=0;}
extern "C" unsigned glyph_region_resident_abi(){return 1;}
extern "C" void* glyph_region_create(const U* data,size_t n,const uint8_t* fp,char* e,size_t en){
 try{
   if(!data||!fp||n<5||n>200000)throw std::runtime_error("plan size");
   Words w{data,n};U tag=w.get();bool relational=tag>=256;U dim=relational?tag-256:tag;std::unique_ptr<Base> p;
   if(relational&&dim<2)throw std::runtime_error("relation dimension");
   switch(dim){case 0:p=std::make_unique<Plan<0>>(w,fp,relational);break;case 1:p=std::make_unique<Plan<1>>(w,fp,relational);break;case 2:p=std::make_unique<Plan<2>>(w,fp,relational);break;case 3:p=std::make_unique<Plan<3>>(w,fp,relational);break;case 4:p=std::make_unique<Plan<4>>(w,fp,relational);break;default:throw std::runtime_error("counter dimension");}
   return p.release();
 }catch(const std::exception& x){err(e,en,x.what());return nullptr;}catch(...){err(e,en,"unknown create failure");return nullptr;}
}
extern "C" void glyph_region_destroy(void* h){delete static_cast<Base*>(h);}
extern "C" int glyph_region_run(const void* h,const char* packet,size_t len,unsigned engine,U cap,char* out,size_t outcap,size_t* used,U* stats,char* e,size_t en){
 if(used)*used=0;if(stats)std::fill(stats,stats+7,0);
 try{
   if(!h||!packet||!out||!used||!stats||len<56||len>64*1024*1024+4096||!cap||cap>MAX_WORK)throw std::runtime_error("execution parameters");
   Work w{cap};
   auto result=static_cast<const Base*>(h)->run(packet,len,engine,w,nullptr);
   if(w.logical!=w.jumps+w.region+w.exact+w.drift)throw std::runtime_error("work accounting");
   if(result.size()>outcap)throw std::runtime_error("output capacity");
   std::memcpy(out,result.data(),result.size());
   *used=result.size();stats[0]=w.logical;stats[1]=w.jumps;stats[2]=w.region;stats[3]=w.exact;stats[4]=w.drift;stats[5]=w.charged;stats[6]=w.rejected;
   return 0;
 }catch(const std::exception& x){err(e,en,x.what());return 1;}catch(...){err(e,en,"unknown execute failure");return 1;}
}


// Optional ABI-1 extension. Preserve old symbol and wire protocol.
// Return all per-item accounting in a single native call; no partial
// result or detail row is published on malformed input or budget failure.
extern "C" int glyph_region_run_detailed(const void* h,const char* packet,size_t len,unsigned engine,U cap,char* out,size_t outcap,size_t* used,U* stats,U* detail,size_t detail_words,char* e,size_t en){
 if(used)*used=0;if(stats)std::fill(stats,stats+7,0);
 if(detail&&detail_words<=256*7)std::fill(detail,detail+detail_words,0);
 try{
   if(!h||!packet||!out||!used||!stats||!detail||!detail_words||detail_words%7||detail_words>256*7||len<56||len>64*1024*1024+4096||!cap||cap>MAX_WORK)
     throw std::runtime_error("detailed execution parameters");
   Work w{cap};std::vector<StatRow> rows;rows.reserve(detail_words/7);
   auto result=static_cast<const Base*>(h)->run(packet,len,engine,w,&rows);
   if(rows.size()*7!=detail_words||w.logical!=w.jumps+w.region+w.exact+w.drift)
     throw std::runtime_error("detailed work accounting");
   if(result.size()>outcap)throw std::runtime_error("output capacity");
   StatRow aggregate{};for(const auto& row:rows)for(size_t j=0;j<7;j++)aggregate[j]+=row[j];
   if(aggregate!=stats_of(w))throw std::runtime_error("detailed sum accounting");
   std::memcpy(out,result.data(),result.size());*used=result.size();
   std::copy(aggregate.begin(),aggregate.end(),stats);
   for(size_t i=0;i<rows.size();i++)std::copy(rows[i].begin(),rows[i].end(),detail+7*i);
   return 0;
 }catch(const std::exception& x){err(e,en,x.what());return 1;}catch(...){err(e,en,"unknown execute failure");return 1;}
}

#ifdef GLYPH_NATIVE_LINK_ISOLATE
}
#endif
