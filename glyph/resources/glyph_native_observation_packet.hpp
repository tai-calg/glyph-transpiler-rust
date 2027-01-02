// Binary-only result ABI: the exact source observation contract and
// pinned packet are still checked. Scenario metadata and assertions do
// not exist on this route; use the compact API for assertion evaluation.
// All buffers are owned by the caller and must be stable during the call.
struct ObservationReader{
 const uint8_t* data;size_t n,i=0;
 void skip(size_t len){numeric_require(i<=n&&len<=n-i,"binary record truncated");i+=len;}
 U get(unsigned len=8){size_t at=i;skip(len);
  if constexpr(std::endian::native==std::endian::little){
   if(len==8){U x;std::memcpy(&x,data+at,8);return x;}
   if(len==2){uint16_t x;std::memcpy(&x,data+at,2);return x;}
  }
  U x=0;for(unsigned j=0;j<len;j++)x|=U(data[at+j])<<(8*j);return x;
 }
 void match(const void* expected,size_t len){size_t at=i;skip(len);numeric_require(!std::memcmp(data+at,expected,len),"binary record identity");}
};
struct ObservationLayout{
 std::array<U,256> hs{};size_t count=0,out_size=0;U total=0;
};
static ObservationLayout observation_layout(const glyph_native_direct_prepared& p,const uint8_t* packet,size_t len){
 numeric_require(packet&&len&&len<=(p.multi?4000000U:64*1024*1024+4096U),"binary input byte budget");
 ObservationReader r{packet,len};ObservationLayout layout;
 if(!p.multi)r.match("GLYMBAI1",8);r.match(p.fp.data(),p.fp.size());
 U n=r.get();numeric_require(n&&n<=256,"binary batch count");layout.count=size_t(n);
 U events=0;
 for(unsigned i=0;i<n;i++){
  U t,e;
  if(p.multi){
   const auto& c=*p.multi;
   t=r.get();e=r.get();numeric_require(t<=100000000&&e<=100000&&e<=200000-events&&t<=25600000000ULL-layout.total,"binary multi event/horizon budget");
   events+=e;size_t nr=c.roots.size(),nd=c.data.size(),snap=nr+c.eb;
   r.skip(nr+8*nd+snap+size_t(e)*(4+snap));
  }else{
   const auto& q=*p.region;
   U length=r.get();size_t at=r.i;numeric_require(length<=1001000&&length<=r.n-r.i&&length>=60+8*q.n,"binary region item length");
   r.match(p.region_periodic?"GLYMRPT1":"GLYMREG1",8);r.match(p.fp.data(),p.fp.size());
   t=r.get();e=r.get();numeric_require(t<=100000000&&e<=(p.region_periodic?64:100000),"binary region event/horizon budget");
   if(!p.region_periodic){numeric_require(e<=200000-events,"binary region batch event budget");events+=e;}
   numeric_require(length==60+8*q.n+(p.region_periodic?8:0)+10*e,"binary region wire length");
   numeric_require(r.i-at<=length,"binary region header length");r.skip(size_t(length)-(r.i-at));
  }
  layout.hs[i]=t;layout.total+=t;
 }
 numeric_require(r.i==r.n,"binary packet trailing bytes");
 if(p.multi)layout.out_size=40+8*p.multi->ow*layout.count;
 else layout.out_size=48+layout.count*(8+56+16*(p.region->nm+p.region->queries.size())+2+8*p.region->n);
 return layout;
}
static void check_observation_pair(U n,U f,U t){
 numeric_require(n<=t+1&&(n==0)==(f==~U(0))&&(f==~U(0)||(f<=t&&n<=t-f+1)),"binary observation count/first");
}
static void check_observation_result(const glyph_native_direct_prepared& p,const ObservationLayout& layout,const uint8_t* data){
 ObservationReader r{data,layout.out_size};
 if(!p.multi)r.match("GLYMBAO1",8);r.match(p.fp.data(),p.fp.size());
 numeric_require(r.get()==layout.count,"binary result count");
 for(unsigned i=0;i<layout.count;i++){
  U t=layout.hs[i];
  if(p.multi){
   const auto& c=*p.multi;numeric_require(r.get()==t,"binary result horizon");
   for(auto& root:c.roots)numeric_require(r.get()<root.ns,"binary final root");
   for(auto& d:c.data)numeric_require(!(r.get()>>d.st.size()),"binary final data width");
   for(auto& root:c.roots){
    for(unsigned count:root.sd){U total=0;for(unsigned j=0;j<count;j++){U n=r.get(),f=r.get();check_observation_pair(n,f,t);total+=n;}numeric_require(total==t+1,"binary finite coverage");}
    for(size_t j=0;j<root.queries.size();j++){U n=r.get(),f=r.get();check_observation_pair(n,f,t);}
   }
   for(auto& d:c.data)for(size_t j=0;j<d.queries.size();j++){U h=r.get(),m=r.get();numeric_require(std::min(h,m)==0&&h!=m&&(h==~U(0)||h<=t)&&(m==~U(0)||m<=t),"binary parity coverage");}
  }else{
   const auto& q=*p.region;
   U len=r.get(),expected=56+16*(q.nm+q.queries.size())+2+8*q.n;size_t at=r.i;
   numeric_require(len==expected&&len<=r.n-r.i,"binary result item length");r.match("GLYMRES1",8);r.match(p.fp.data(),p.fp.size());
   numeric_require(r.get()==t&&r.get()==q.nm+q.queries.size(),"binary region result horizon/observations");
   std::array<U,32> mode_counts{};U total=0;
   for(unsigned j=0;j<q.nm+q.queries.size();j++){U n=r.get(),f=r.get();check_observation_pair(n,f,t);if(j<q.nm){mode_counts[j]=n;total+=n;}}
   numeric_require(total==t+1,"binary mode coverage");unsigned mode=unsigned(r.get(2));numeric_require(mode<q.nm&&mode_counts[mode]>0,"binary final mode coverage");
   for(unsigned j=0;j<q.n;j++)numeric_require(r.get()<=q.maxima[j],"binary result counter bound");
   numeric_require(r.i==at+len,"binary result item end");
  }
 }
 numeric_require(r.i==r.n,"binary result trailing bytes");
}
static std::array<U,7> run_observation_packet(const glyph_native_direct_prepared& p,const ObservationLayout& l,const uint8_t* packet,size_t len,uint8_t* out){
 std::array<U,7> stats{};
 if(p.multi){
  numeric_require(p.multi_handle.p,"prepared multi handle required");auto run=p.multi_handle.share?glyph_multi_shared_prepared_run:glyph_multi_prepared_run;
  numeric_require(run(p.multi_handle.p,packet,len,out,l.out_size,stats.data(),200000000)==0,"binary multi runtime");
  numeric_require(stats[0]==l.total&&stats[1]<=stats[0]&&stats[2]==stats[0]-stats[1]&&stats[3]>=stats[1]&&stats[3]<=200000000,"binary multi work accounting");
 }else{
  std::array<U,7*256> detail{};std::array<char,256> err{};size_t used=0;
  int rc=glyph_region_run_detailed(p.region_handle.p,reinterpret_cast<const char*>(packet),len,4,200000000,reinterpret_cast<char*>(out),l.out_size,&used,stats.data(),detail.data(),7*l.count,err.data(),err.size());
  numeric_require(rc==0&&used==l.out_size,"binary region runtime");
  std::array<U,7> sum{};
  for(size_t i=0;i<l.count;i++){auto z=detail.data()+7*i;numeric_require(z[0]==l.hs[i]&&z[0]==z[1]+z[2]+z[3]+z[4],"binary region item work accounting");for(unsigned j=0;j<7;j++){numeric_require(z[j]<=~U(0)-sum[j],"binary work accounting overflow");sum[j]+=z[j];}}
  numeric_require(sum==stats&&stats[0]==l.total&&stats[5]<=200000000,"binary region work accounting");
 }
 check_observation_result(p,l,out);return stats;
}
