// Direct numeric producer. The allocation size is derived and checked from
// a bounded snapshot of scenario descriptors before reading payload arrays.
// All wire values are still checked against the immutable source plan.
// Error strings are constructed only on failure, not per valid event.
static inline void numeric_require(bool condition,const char* message){
 if(!condition)throw std::runtime_error(message);
}
struct NumericWriter{
 B out;uint8_t* data;size_t limit,offset=0;
 explicit NumericWriter(size_t n,uint8_t* external=nullptr):out(external?0:n),data(external?external:out.data()),limit(n){}
 void span(const void* src,size_t n){
  numeric_require(n<=limit-offset,"numeric writer size");
  if(n){std::memcpy(data+offset,src,n);offset+=n;}
 }
 template<size_t N> void word(U v){
  static_assert(N==1||N==2||N==4||N==8);
  numeric_require(N<=limit-offset,"numeric writer size");
  if constexpr(std::endian::native==std::endian::little){
   if constexpr(N==1)data[offset]=static_cast<uint8_t>(v);
   else if constexpr(N==2){uint16_t x=static_cast<uint16_t>(v);std::memcpy(data+offset,&x,N);}
   else if constexpr(N==4){uint32_t x=static_cast<uint32_t>(v);std::memcpy(data+offset,&x,N);}
   else {uint64_t x=v;std::memcpy(data+offset,&x,N);}
  }else for(size_t i=0;i<N;i++)data[offset+i]=static_cast<uint8_t>(v>>(8*i));
  offset+=N;
 }
 uint8_t* reserve_span(size_t n){numeric_require(n<=limit-offset,"numeric writer size");uint8_t* p=data+offset;offset+=n;return p;}
 B finish(){numeric_require(offset==limit,"numeric writer completion");return std::move(out);}
};
// The entire record region has already been bounded and reserved. For
// common small root tuples, compile-time unrolling removes per-byte
// writer dispatch without dropping any domain, time or validity check.
template<size_t NR,size_t EB> static void numeric_multi_events(NumericWriter& writer,const Compiler& c,const glyph_native_numeric_scenario_v1& x,const U* validity){
 constexpr size_t snap=NR+EB,record=4+snap;
 U e=x.event_count,t=x.ticks;auto* dest=writer.reserve_span(snap+size_t(e)*record);
 auto check=[&](const uint8_t* q){unsigned idx=0;
  for(size_t r=0;r<NR;r++){numeric_require(q[r]<c.is[r],"root input index");idx=idx*c.is[r]+q[r];}
  unsigned bits=EB?q[NR]:0;
  numeric_require(idx<c.ni&&bits<c.ne&&validity[idx*c.ne+bits]==1,"inconsistent shared input snapshot");
 };
 auto* q=x.snapshots;check(q);if constexpr(snap){std::memcpy(dest,q,snap);q+=snap;}dest+=snap;
 U prev=0;
 for(U k=0;k<e;k++,dest+=record){
  U tick=x.times[k];numeric_require(tick<t&&(!k||tick>prev),"numeric event order");prev=tick;check(q);
  if constexpr(std::endian::native==std::endian::little){uint32_t v=static_cast<uint32_t>(tick);std::memcpy(dest,&v,4);}
  else for(unsigned j=0;j<4;j++)dest[j]=static_cast<uint8_t>(tick>>(8*j));
  if constexpr(snap){std::memcpy(dest+4,q,snap);q+=snap;}
 }
}
template<size_t NR> static void numeric_multi_events_root(NumericWriter& out,const Compiler& c,const glyph_native_numeric_scenario_v1& x,const U* valid){
 if(c.eb)numeric_multi_events<NR,1>(out,c,x,valid);else numeric_multi_events<NR,0>(out,c,x,valid);
}
static void numeric_disjoint(const void* a,size_t an,const void* b,size_t bn){
 if(!an||!bn)return;uintptr_t x=reinterpret_cast<uintptr_t>(a),y=reinterpret_cast<uintptr_t>(b);
 numeric_require(an<=UINTPTR_MAX-x&&bn<=UINTPTR_MAX-y&&(x+an<=y||y+bn<=x),"overlapping numeric input/output buffers");
}
static B numeric_packet(const glyph_native_direct_prepared& p,const glyph_native_numeric_scenario_v1* items,size_t n,
 uint8_t* target=nullptr,size_t capacity=0,size_t* written=nullptr,uint8_t* digest=nullptr){
 numeric_require(items&&n>=1&&n<=256,"numeric batch count");
 bool multi=bool(p.multi);bool periodic=!multi&&JP{p.contract}.parse().at("format").text()=="glyph.verified-region.periodic.v1";
 std::array<glyph_native_numeric_scenario_v1,256> descriptors{};
 std::array<size_t,256> lengths{};
 size_t total=multi?40:48,limit=multi?4000000:64*1024*1024+4096;
 U total_events=0;
 // Preflight descriptor size, lengths and allocation budget. Payload pointers
 // remain caller-owned under the synchronous ABI and are read only below.
 for(size_t j=0;j<n;++j){
  descriptors[j]=items[j];const auto& x=descriptors[j];U t=x.ticks,e=x.event_count;
  numeric_require(t<=100000000&&e<=(periodic?64:100000)&&(!e||x.times),"numeric horizon/events");
  if(!periodic){numeric_require(e<=200000-total_events,"numeric batch event budget");total_events+=e;}
  size_t len;
  if(multi){
   const auto& c=*p.multi;size_t nr=c.roots.size(),nd=c.data.size(),snap=nr+c.eb;
   numeric_require(!x.repeats&&!x.initial_mode&&!x.initial_input&&!x.region_inputs&&!x.region_input_count,"unused region argument");
   numeric_require(x.root_count==nr&&(!nr||x.root_states)&&x.state_words&&x.word_count==nd&&(!snap||x.snapshots)&&x.snapshot_bytes==(e+1)*snap,"numeric multi shape");
   len=16+nr+8*nd+x.snapshot_bytes+4*e;lengths[j]=len;
  }else{
   const auto& r=*p.region;
   numeric_require(!x.root_states&&!x.root_count&&!x.snapshots&&!x.snapshot_bytes,"unused multi argument");
   numeric_require(x.word_count==r.n&&(!r.n||x.state_words)&&x.initial_mode<r.nm&&x.initial_input<r.ni&&x.region_input_count==e&&(!e||x.region_inputs),"numeric region shape");
   if(periodic)numeric_require(e&&x.repeats&&t,"numeric periodic dimensions");
   else numeric_require(!x.repeats,"unexpected repeat count");
   lengths[j]=60+8*r.n+(periodic?8:0)+10*e;len=8+lengths[j];
  }
  numeric_require(len<=limit-total,"numeric packet budget");total+=len;
 }
 if(target){
  numeric_require(written&&digest&&capacity>=total,"numeric destination capacity");
  numeric_disjoint(target,total,written,sizeof(*written));numeric_disjoint(target,total,digest,32);numeric_disjoint(written,sizeof(*written),digest,32);
  auto input=[&](const void* ptr,size_t len){numeric_disjoint(target,total,ptr,len);numeric_disjoint(written,sizeof(*written),ptr,len);numeric_disjoint(digest,32,ptr,len);};
  input(items,n*sizeof(*items));
  for(size_t j=0;j<n;j++){const auto& x=descriptors[j];
   input(x.root_states,x.root_count);input(x.state_words,x.word_count*sizeof(uint64_t));input(x.snapshots,x.snapshot_bytes);
   input(x.times,x.event_count*sizeof(uint64_t));input(x.region_inputs,x.region_input_count*sizeof(uint16_t));
  }
 }
 NumericWriter out(total,target);
 if(!multi)out.span("GLYMBAI1",8);out.span(p.fp.data(),p.fp.size());out.word<8>(n);
 for(size_t j=0;j<n;j++){
  const auto& x=descriptors[j];U t=x.ticks,e=x.event_count;
  if(multi){
   const auto& c=*p.multi;size_t nr=c.roots.size(),nd=c.data.size(),snap=nr+c.eb;
   out.word<8>(t);out.word<8>(e);
   for(size_t k=0;k<nr;++k){numeric_require(x.root_states[k]<c.roots[k].ns,"root index");out.word<1>(x.root_states[k]);}
   for(size_t k=0;k<nd;++k){numeric_require(!(x.state_words[k]>>c.data[k].st.size()),"affine word width");out.word<8>(x.state_words[k]);}
   size_t valid=8+2*nr+c.ns*nr+c.ns*c.ni;
   numeric_require(valid<=c.words.size()&&size_t(c.ni)*c.ne<=c.words.size()-valid,"numeric input table shape");
   const U* validity=c.words.data()+valid;
   if(nr==0)numeric_multi_events_root<0>(out,c,x,validity);
   else if(nr==1)numeric_multi_events_root<1>(out,c,x,validity);
   else if(nr==2)numeric_multi_events_root<2>(out,c,x,validity);
   else if(nr==3)numeric_multi_events_root<3>(out,c,x,validity);
   else if(nr==4)numeric_multi_events_root<4>(out,c,x,validity);
   else {
   U prev=0;for(U k=0;k<=e;k++){
    if(k){U tick=x.times[k-1];numeric_require(tick<t&&(k==1||tick>prev),"numeric event order");out.word<4>(tick);prev=tick;}
    const uint8_t* q=x.snapshots+k*snap;unsigned idx=0;
    for(size_t r=0;r<nr;++r){numeric_require(q[r]<c.is[r],"root input index");idx=idx*c.is[r]+q[r];}
    unsigned bits=c.eb?q[nr]:0;
    numeric_require(idx<c.ni&&bits<c.ne&&validity[idx*c.ne+bits]==1,"inconsistent shared input snapshot");
    out.span(q,snap);
   }
   }
  }else{
   const auto& r=*p.region;
   out.word<8>(lengths[j]);out.span(periodic?"GLYMRPT1":"GLYMREG1",8);out.span(p.fp.data(),p.fp.size());
   out.word<8>(t);out.word<8>(e);out.word<2>(x.initial_mode);out.word<2>(x.initial_input);
   for(unsigned k=0;k<r.n;++k){numeric_require(x.state_words[k]<=r.maxima[k],"counter width");out.word<8>(x.state_words[k]);}
   if(periodic){numeric_require(x.region_inputs[0]==x.initial_input,"numeric periodic dimensions");out.word<8>(x.repeats);}
   U prev=0,duration=0;
   for(U k=0;k<e;k++){
    U z=x.times[k];numeric_require(x.region_inputs[k]<r.ni,"numeric region input");
    if(periodic){numeric_require(z&&z<=t-duration,"numeric span duration");duration+=z;}
    else{numeric_require(z<t&&(!k||z>prev),"numeric event order");prev=z;}
    out.word<8>(z);out.word<2>(x.region_inputs[k]);
   }
   if(periodic)numeric_require(duration&&t%duration==0&&t/duration==x.repeats,"numeric periodic horizon");
  }
 }
 auto result=out.finish();if(target){std::array<uint8_t,32> pin{};numeric_require(SHA256(target,total,pin.data())!=nullptr,"numeric SHA256");std::memcpy(digest,pin.data(),pin.size());*written=total;}return result;
}
