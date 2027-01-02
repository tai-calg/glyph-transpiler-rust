// Compile the same checked sidecar assertion semantics into typed offsets
// of the verified binary result. No result/initial state is cached.
enum class AssertKind:uint8_t{Eq,Ne,Digit,Bit};
struct AssertRead{size_t offset;unsigned width;AssertKind kind;U value,divisor=1,radix=1;};
struct glyph_native_direct_assertions{
 Digest fp{},sidecar_pin{};S contract;
 std::vector<U> horizons;std::vector<AssertRead> ops;
};
static void assertion_name(const J& a,std::set<S>& names){
 S name=a.at("name").text();need(!name.empty()&&names.insert(name).second,"assertion identity");
}
template<class T> static size_t assertion_query_index(const std::vector<T>& queries,const S& name){
 auto it=std::find_if(queries.begin(),queries.end(),[&](const auto& q){return q.name==name;});need(it!=queries.end(),"assertion query identity");return size_t(it-queries.begin());
}
static std::unique_ptr<glyph_native_direct_assertions> compile_assertion_plan_cfg(const glyph_native_direct_prepared& p,const J& cfg,const S* side){
 need(direct_contract(cfg)==p.contract,"assertion prepared contract mismatch");
 auto result=std::make_unique<glyph_native_direct_assertions>();result->fp=p.fp;if(side)result->sidecar_pin=sha(bytes(*side));result->contract=p.contract;
 const auto& scenarios=cfg.at("scenarios").array();need(!scenarios.empty()&&scenarios.size()<=256,"assertion scenario count");
 for(auto& s:scenarios){U t=s.at("ticks").number();need(t<=100000000,"assertion horizon");result->horizons.push_back(t);}
 metadata_horizons(cfg,result->horizons);
 auto emit=[&](size_t at,unsigned width,AssertKind kind,U v,U div=1,U mod=1){result->ops.push_back({at,width,kind,v,div,mod});};
 for(size_t i=0;i<scenarios.size();i++){
  const J& assertions=scenarios[i].at("assertions");
  if(p.multi){
   const auto& c=*p.multi;assertions.keys(field_names(c.top_state));
   size_t row=40+8*c.ow*i,obs=row+8*(1+c.roots.size()+c.data.size());
   for(size_t j=0;j<c.roots.size();j++){
    const auto& root=c.roots[j];const auto& aa=assertions.at(root.field).array();need(aa.size()<=128,"finite assertion budget");std::set<S> names;
    size_t query_base=0;for(auto r:root.sd)query_base+=r;
    for(auto& a:aa){assertion_name(a,names);S kind=a.at("kind").text();
     if(kind=="query_never"||kind=="query_eventually"){
      a.fields({"name","kind","query"});size_t k=assertion_query_index(root.queries,a.at("query").text());
      emit(obs+16*(query_base+k),8,kind=="query_never"?AssertKind::Eq:AssertKind::Ne,0);
     }else{
      a.fields({"name","kind","field","value"});unsigned k=field_index(root.st,a.at("field").text()),digit=typed(c.m,root.st[k].second,a.at("value"));
      if(kind=="final"){
       U div=1;for(size_t h=k+1;h<root.sd.size();h++)div*=root.sd[h];
       emit(row+8*(1+j),8,AssertKind::Digit,digit,div,root.sd[k]);
      }else{
       need(kind=="never"||kind=="eventually","finite assertion kind");size_t base=0;for(unsigned h=0;h<k;h++)base+=root.sd[h];
       emit(obs+16*(base+digit),8,kind=="never"?AssertKind::Eq:AssertKind::Ne,0);
      }
     }
    }
    obs+=16*root.observations();
   }
   for(size_t j=0;j<c.data.size();j++){
    const auto& d=c.data[j];const auto& aa=assertions.at(d.field).array();need(aa.size()<=128,"affine assertion budget");std::set<S> names;
    for(auto& a:aa){assertion_name(a,names);S kind=a.at("kind").text();
     if(kind=="final"){
      a.fields({"name","kind","field","value"});unsigned k=field_index(d.st,a.at("field").text());emit(row+8*(1+c.roots.size()+j),8,AssertKind::Bit,a.at("value").boolean(),k);
     }else{
      a.fields({"name","kind","query"});need(kind=="query_never"||kind=="query_eventually"||kind=="query_always","affine assertion kind");
      size_t k=assertion_query_index(d.queries,a.at("query").text());emit(obs+16*k+(kind=="query_always"?8:0),8,kind=="query_eventually"?AssertKind::Ne:AssertKind::Eq,~U(0));
     }
    }
    obs+=16*d.queries.size();
   }
   need(obs==row+8*c.ow,"assertion multi record layout");
  }else{
   const auto& r=*p.region;const auto& aa=assertions.array();need(aa.size()<=128,"assertion budget");std::set<S> names;
   size_t record=56+16*(r.nm+r.queries.size())+2+8*r.n,obs=48+i*(8+record)+8+56,mode=obs+16*(r.nm+r.queries.size());
   for(auto& a:aa){assertion_name(a,names);S kind=a.at("kind").text();
    if(kind=="final"){
     a.fields({"name","kind","field","value"});unsigned j=field_index(r.st,a.at("field").text());
     if(!j)emit(mode,2,AssertKind::Eq,r.mode_value(a.at("value").text()));
     else{U val=a.at("value").number();need(val<=r.maxima[j-1],"counter assertion bound");emit(mode+2+8*(j-1),8,AssertKind::Eq,val);}
    }else{
     size_t j;if(kind=="never"||kind=="eventually"){a.fields({"name","kind","mode"});j=r.mode_value(a.at("mode").text());}
     else{need(kind=="query_never"||kind=="query_eventually","assertion kind");a.fields({"name","kind","query"});j=r.nm+assertion_query_index(r.queries,a.at("query").text());}
     emit(obs+16*j,8,(kind=="never"||kind=="query_never")?AssertKind::Eq:AssertKind::Ne,0);
    }
   }
  }
 }
 return result;
}
// External reusable assertion objects must retain the exact sidecar pin.
static std::unique_ptr<glyph_native_direct_assertions> compile_assertion_plan(const glyph_native_direct_prepared& p,const S& side){
 J cfg=packet_sidecar(JP{side}.parse());return compile_assertion_plan_cfg(p,cfg,&side);
}
static bool evaluate_assertion_plan(const glyph_native_direct_assertions& plan,const uint8_t* data,size_t size,uint8_t* bits){
 size_t bytes=(plan.ops.size()+7)/8;if(bytes)std::memset(bits,0,bytes);bool all=true;
 for(size_t j=0;j<plan.ops.size();j++){
  const auto& a=plan.ops[j];ObservationReader r{data,size,a.offset};U v=r.get(a.width);bool pass=false;
  switch(a.kind){
   case AssertKind::Eq:pass=v==a.value;break;
   case AssertKind::Ne:pass=v!=a.value;break;
   case AssertKind::Digit:pass=(v/a.divisor)%a.radix==a.value;break;
   case AssertKind::Bit:pass=((v>>a.divisor)&1)==a.value;break;
  }
  bits[j/8]|=uint8_t(pass)<<(j%8);all&=pass;
 }
 return all;
}
