// Independent native pure unsigned region proof. Only admitted sources,
// exact integer partition/order feasibility; no representative sampling.
#define GLYPH_NATIVE_PROOF_LIBRARY
#include "glyph_native_multi_frontend.cpp"
using Wide=__int128_t;
U literal(const E& e,U max){
 need(e.kind==E::Number,"unsigned literal required"); U v=0;auto r=std::from_chars(e.text.data(),e.text.data()+e.text.size(),v);
 need(r.ec==std::errc()&&r.ptr==e.text.data()+e.text.size()&&v<=max,"unsigned literal bound");return v;
}
bool field(const E& e,const S& base,const S& key){return e.kind==E::Field&&e.text==key&&e.args[0].kind==E::Name&&e.args[0].text==base;}
bool cmp(unsigned op,U a,U b){switch(op){case 0:return a==b;case 1:return a!=b;case 2:return a<b;case 3:return a<=b;case 4:return a>b;case 5:return a>=b;}fail("comparison");}
unsigned reverse_cmp(unsigned op){return op<2?op:op<4?op+2:op-2;}
unsigned cmp_kind(E::Kind k){switch(k){case E::Eq:return 0;case E::Ne:return 1;case E::Lt:return 2;case E::Le:return 3;case E::Gt:return 4;case E::Ge:return 5;default:fail("comparison expression required");}}
unsigned cmp_text(const S& s){if(s=="=="||s=="=")return 0;if(s=="!=")return 1;if(s=="<")return 2;if(s=="<=")return 3;if(s==">")return 4;if(s==">=")return 5;fail("comparison text");}
struct Cond{enum Kind{Const,Not,And,Or,Mode,Input,Num,Rel} kind;unsigned op=0,j=0;U v=0;std::vector<Cond> sub;size_t mask_id=0;
 bool eval(unsigned mode,const Words& x,const Digits& in,const Digits& rel)const{
 switch(kind){case Const:return bool(v);case Not:return !sub[0].eval(mode,x,in,rel);case And:return sub[0].eval(mode,x,in,rel)&&sub[1].eval(mode,x,in,rel);case Or:return sub[0].eval(mode,x,in,rel)||sub[1].eval(mode,x,in,rel);case Mode:return cmp(op,mode,v);case Input:return cmp(op,in[j],v);case Num:return cmp(op,x[j],v);case Rel:return cmp(op,rel[j],1);}fail("guard kind");}
};
struct Update{int mode=-1;std::vector<std::pair<unsigned,U>> ops;};
struct Query{S name;U mode;std::vector<std::tuple<unsigned,unsigned,U>> terms;};
struct RegionProof{
 Model m;S top,sname,iname,state_ty,input_ty,mode_ty,mode_key;Fields st,ins;
 std::vector<S> modes;std::vector<unsigned> radices;Words maxima;
 std::vector<std::set<Wide>> cutsets;std::vector<std::vector<Wide>> cuts;
 std::vector<std::pair<unsigned,unsigned>> relations;std::vector<Query> queries;
 std::vector<std::pair<Cond,Update>> rules;Words words;
 unsigned n=0,ni=0,nm=0,nc=0;U cells=0,empty=0;
 unsigned mode_value(const S& x)const{auto i=std::find(modes.begin(),modes.end(),x);need(i!=modes.end(),"mode literal");return i-modes.begin();}
 int counter(const E& e)const{for(unsigned j=0;j<n;++j)if(field(e,sname,st[j+1].first))return j;return -1;}
 int input(const E& e)const{for(unsigned j=0;j<ins.size();++j)if(field(e,iname,ins[j].first))return j;return -1;}
 bool mode(const E& e)const{return field(e,sname,mode_key);}
 void cut(unsigned j,unsigned op,U v){if(op==0||op==1||op==2||op==5)cutsets[j].insert(Wide(v));if(op==0||op==1||op==3||op==4)cutsets[j].insert(Wide(v)+1);}
 unsigned finite_lit(const S& ty,const E& e)const{need(e.kind==E::Name,"finite literal required");if(ty=="bool"){need(e.text=="true"||e.text=="false","Boolean literal");return e.text=="true";}need(m.variants.count(e.text)&&m.variants.at(e.text).first==ty,"enum literal type");return m.variants.at(e.text).second;}
 void discover(const S& raw,const S& function){
 m.parse(raw,true);discover_model(function);
 }
 void discover_model(const S& function){
 top=function;need(m.functions.size()==1,"single source function required");auto& f=m.fn(top);need(f.params.size()==2&&f.result==f.params[0].second,"two params/state return");
 sname=f.params[0].first;iname=f.params[1].first;need(sname!=iname&&!m.globals.count(sname)&&!m.globals.count(iname),"parameter shadow/alias");
 state_ty=f.params[0].second;input_ty=f.params[1].second;st=m.product(state_ty);ins=m.product(input_ty);
 need(st.size()>=1&&st.size()<=5&&ins.size()>=1&&ins.size()<=8,"state/input shape");
 mode_key=st[0].first;mode_ty=st[0].second;need(m.ty(mode_ty).sum,"enum mode");modes=m.ty(mode_ty).variants;nm=modes.size();need(nm<=32,"mode budget");n=st.size()-1;
 for(unsigned i=1;i<st.size();++i){S t=st[i].second;need(unsigned_type(t),"unsigned counter type");unsigned width=std::stoi(t.substr(1));U max=width==64?~U(0):(U(1)<<width)-1;maxima.push_back(max);cutsets.push_back({0,Wide(max)+1});}
 radices=sizes(m,ins);ni=bounded_product(radices,256);
 }
 void add_queries(const J& qcfg){
 auto& qs=qcfg.array();need(qs.size()<=32,"query count");std::set<S> names;
 for(auto& q:qs){q.fields({"name","mode","terms"});S name=q.at("name").text();need(!name.empty()&&name.size()<=128&&names.insert(name).second,"query name");U mv=q.at("mode").kind==J::Null?~U(0):mode_value(q.at("mode").text());auto& ts=q.at("terms").array();need(ts.size()<=16&&(mv!=~U(0)||!ts.empty()),"query terms");Query out{name,mv,{}};
 for(auto& z:ts){z.fields({"field","op","value"});unsigned j=field_index(st,z.at("field").text());need(j>0,"query numeric field");--j;unsigned op=cmp_text(z.at("op").text());U v=z.at("value").number();need(v<=maxima[j],"query literal bound");cut(j,op,v);out.terms.emplace_back(j,op,v);}queries.push_back(std::move(out));}
 }
 Cond guard(const E& e,unsigned depth=0){
 need(depth<=96,"guard depth");
 if(e.kind==E::Name&&(e.text=="true"||e.text=="false"))return {Cond::Const,0,0,U(e.text=="true"),{}};
 int ii=input(e);if(ii>=0&&ins[ii].second=="bool")return {Cond::Input,0,unsigned(ii),1,{}};
 if(e.kind==E::Not)return {Cond::Not,0,0,0,{guard(e.args[0],depth+1)}};
 if(e.kind==E::And||e.kind==E::Or)return {e.kind==E::And?Cond::And:Cond::Or,0,0,0,{guard(e.args[0],depth+1),guard(e.args[1],depth+1)}};
 unsigned op=cmp_kind(e.kind);
 for(unsigned rev=0;rev<2;++rev){const E& a=e.args[rev],&b=e.args[1-rev];unsigned o=rev?reverse_cmp(op):op;int j=counter(a),k=counter(b);
  if(j>=0&&k>=0){if(j==k)return {Cond::Const,0,0,U(cmp(o,0,0)),{}};auto pair=std::make_pair(unsigned(std::min(j,k)),unsigned(std::max(j,k)));auto it=std::find(relations.begin(),relations.end(),pair);unsigned ix=it-relations.begin();if(it==relations.end())relations.push_back(pair);return {Cond::Rel,j<k?o:reverse_cmp(o),ix,0,{}};}
  if(j>=0){U v=literal(b,maxima[j]);cut(j,o,v);return {Cond::Num,o,unsigned(j),v,{}};}
  if(mode(a)){need(o<2&&b.kind==E::Name,"mode equality");return {Cond::Mode,o,0,mode_value(b.text),{}};}
  ii=input(a);if(ii>=0){need(o<2,"finite input equality");return {Cond::Input,o,unsigned(ii),finite_lit(ins[ii].second,b),{}};}
 }fail("unsupported guard");
 }
 Update update(const E& e){
  Update u;u.ops.resize(n,{0,0});if(e.kind==E::Name&&e.text==sname)return u;
  need(e.kind==E::Call&&e.text==state_ty&&e.args.size()==n+1,"direct state constructor");
  auto& a=e.args[0];if(!mode(a)){need(a.kind==E::Name,"direct mode");u.mode=mode_value(a.text);}
  for(unsigned j=0;j<n;++j){auto& x=e.args[j+1];if(counter(x)==int(j))continue;if(x.kind==E::Number)u.ops[j]={1,literal(x,maxima[j])};else{need((x.kind==E::Add||x.kind==E::Sub)&&counter(x.args[0])==int(j),"own counter update");u.ops[j]={x.kind==E::Add?2u:3u,literal(x.args[1],maxima[j])};}}
  return u;
 }
 bool bounds(Words& lo,Words& hi,const Digits& signs)const{
  std::vector<std::tuple<unsigned,unsigned,unsigned>> edges;
  for(unsigned i=0;i<relations.size();++i){auto [a,b]=relations[i];if(signs[i]==0)edges.emplace_back(a,b,1);else if(signs[i]==2)edges.emplace_back(b,a,1);else{edges.emplace_back(a,b,0);edges.emplace_back(b,a,0);}}
  if(edges.empty())return true;bool stable=false;
  for(unsigned i=0;i<n;++i){bool changed=false;for(auto [a,b,w]:edges){Wide z=Wide(lo[a])+w;if(z>lo[b]){if(z>hi[b])return false;lo[b]=U(z);changed=true;}}if(!changed){stable=true;break;}}if(!stable)return false;
  stable=false;for(unsigned i=0;i<n;++i){bool changed=false;for(auto [a,b,w]:edges){Wide z=Wide(hi[b])-w;if(z<hi[a]){if(z<lo[a])return false;hi[a]=U(z);changed=true;}}if(!changed){stable=true;break;}}return stable;
 }
 void prove(){
  for(auto& b:m.fn(top).branches)rules.emplace_back(b.guard?guard(*b.guard):Cond{Cond::Const,0,0,1,{}},update(b.value));
  std::vector<unsigned> dims;for(auto& c:cutsets){cuts.emplace_back(c.begin(),c.end());dims.push_back(c.size()-1);}for(auto& r:relations)dims.push_back(3);
  nc=bounded_product(dims,16384);need(U(nc)*nm*ni<=16384,"Cartesian region budget");
  words={n+(relations.empty()?0:256),nm,ni,queries.size(),nc};if(!relations.empty()){words.push_back(relations.size());for(auto [a,b]:relations){words.push_back(a);words.push_back(b);}}
  for(U x:maxima)words.push_back(x);for(auto& c:cuts){words.push_back(c.size()-1);for(unsigned j=1;j<c.size();++j)words.push_back(U(c[j]-1));}
  // Larger Cartesian proof: factor partition feasibility and numeric/
  // relational predicate truth from mode/input. All bits correspond to
  // the exact partition cells in the original order, not samples.
  // Keep the original scalar path for small or over-budget instances.
  using AtomKey=std::tuple<unsigned,unsigned,unsigned,U>;
  std::map<AtomKey,size_t> ids;
  auto index_atom=[&](auto&& self,Cond& g)->void{
   if(g.kind==Cond::Num||g.kind==Cond::Rel){
    auto [it,inserted]=ids.emplace(AtomKey{unsigned(g.kind),g.op,g.j,g.v},ids.size());g.mask_id=it->second;
   }else for(auto& x:g.sub)self(self,x);
  };
  const bool large=nc>=8&&U(nc)*nm*ni>=512;
  if(large)for(auto& r:rules)index_atom(index_atom,r.first);
  const size_t lanes=(nc+63)/64;
  if(large&&ids.size()<=524288/lanes){
   struct Cell{Words lo,fl,fh;Digits signs;bool feasible;};
   std::vector<Cell> table;table.reserve(nc);
   Words feasible(lanes,0);
   for(unsigned r=0;r<nc;++r){
    auto ix=split_index(r,dims);Cell c;Words hi;
    for(unsigned j=0;j<n;++j){c.lo.push_back(U(cuts[j][ix[j]]));hi.push_back(U(cuts[j][ix[j]+1]-1));}
    c.signs.assign(ix.begin()+n,ix.end());c.fl=c.lo;c.fh=std::move(hi);c.feasible=bounds(c.fl,c.fh,c.signs);
    if(c.feasible)feasible[r/64]|=U(1)<<(r%64);
    table.push_back(std::move(c));
   }
   std::vector<Words> masks(ids.size(),Words(lanes,0));
   for(auto& [key,id]:ids){
    auto [kind,op,j,v]=key;
    for(unsigned r=0;r<nc;++r)if(table[r].feasible){
     const auto& c=table[r];bool truth=kind==Cond::Num?cmp(op,c.lo[j],v):cmp(op,c.signs[j],1);
     if(truth)masks[id][r/64]|=U(1)<<(r%64);
    }
   }
   auto evaluate=[&](auto&& self,const Cond& g,unsigned md,const Digits& iv,size_t k)->U{
    switch(g.kind){
     case Cond::Const:return g.v?~U(0):0;
     case Cond::Not:return ~self(self,g.sub[0],md,iv,k);
     case Cond::And:{U a=self(self,g.sub[0],md,iv,k);return a?a&self(self,g.sub[1],md,iv,k):0;}
     case Cond::Or:{U a=self(self,g.sub[0],md,iv,k);return ~a?a|self(self,g.sub[1],md,iv,k):a;}
     case Cond::Mode:return cmp(g.op,md,g.v)?~U(0):0;
     case Cond::Input:return cmp(g.op,iv[g.j],g.v)?~U(0):0;
     case Cond::Num:case Cond::Rel:return masks[g.mask_id][k];
    }fail("guard kind");
   };
   std::vector<size_t> selected(nc);
   for(unsigned i=0;i<ni;++i){auto iv=split_index(i,radices);for(unsigned md=0;md<nm;++md){
    std::fill(selected.begin(),selected.end(),rules.size());Words pending=feasible;
    for(size_t rule=0;rule<rules.size();++rule){
     bool remains=false;
     for(size_t k=0;k<lanes;++k)if(pending[k]){
      U hit=pending[k]&evaluate(evaluate,rules[rule].first,md,iv,k);
      pending[k]&=~hit;remains|=pending[k]!=0;
      while(hit){unsigned j=std::countr_zero(hit);selected[k*64+j]=rule;hit&=hit-1;}
     }
     if(!remains)break;
    }
    for(unsigned r=0;r<nc;++r){const auto& c=table[r];
     if(!c.feasible){++empty;words.push_back(md);for(unsigned j=0;j<n;++j){words.push_back(0);words.push_back(0);}continue;}
     ++cells;need(selected[r]<rules.size(),"missing active rule");const auto& u=rules[selected[r]].second;
     for(unsigned j=0;j<n;++j){auto [op,v]=u.ops[j];need((op!=2||Wide(c.fh[j])+v<=maxima[j])&&(op!=3||c.fl[j]>=v),"active region overflow/underflow");}
     words.push_back(u.mode<0?md:unsigned(u.mode));for(auto [op,v]:u.ops){words.push_back(op);words.push_back(v);}
    }
   }}
  }else{
  for(unsigned i=0;i<ni;++i){auto iv=split_index(i,radices);for(unsigned md=0;md<nm;++md)for(unsigned r=0;r<nc;++r){auto ix=split_index(r,dims);Words lo,hi;for(unsigned j=0;j<n;++j){lo.push_back(U(cuts[j][ix[j]]));hi.push_back(U(cuts[j][ix[j]+1]-1));}Digits signs(ix.begin()+n,ix.end());Words fl=lo,fh=hi;
   Update u;u.ops.resize(n,{0,0});if(bounds(fl,fh,signs)){++cells;bool found=false;for(auto& [g,v]:rules)if(g.eval(md,lo,iv,signs)){u=v;found=true;break;}need(found,"missing active rule");
    for(unsigned j=0;j<n;++j){auto [op,v]=u.ops[j];need((op!=2||Wide(fh[j])+v<=maxima[j])&&(op!=3||fl[j]>=v),"active region overflow/underflow");}
   }else ++empty;
   words.push_back(u.mode<0?md:unsigned(u.mode));for(auto [op,v]:u.ops){words.push_back(op);words.push_back(v);}
  }}
  }
  for(auto& q:queries){words.push_back(q.mode);words.push_back(q.terms.size());for(auto [j,op,v]:q.terms){words.push_back(j);words.push_back(op);words.push_back(v);}}
  need(words.size()<=200000,"plan word budget");
 }
 B plan(const Digest& src,const J& qs,Digest& fp,bool materialize=true)const{
  B identity=bytes("glyph.native-standalone-region.v1");add(identity,src);put(identity,top.size());add(identity,top);S q=canonical(qs);put(identity,q.size());add(identity,q);put(identity,words.size());fp=sha_words(identity,words);if(!materialize)return {};
  B out=bytes("GLYMPLN1");out.reserve(112+words.size()*sizeof(U));add(out,fp);add(out,src);add(out,src);put(out,words.size());append_words(out,words);return out;
 }
};
unsigned input_digit(const RegionProof& p,unsigned j,const J& v){
 auto& t=p.ins[j].second;if(t=="bool")return v.boolean()?1:0;S name=v.text();need(p.m.variants.count(name)&&p.m.variants.at(name).first==t,"invalid finite input");return p.m.variants.at(name).second;
}
Digits full_input(const RegionProof& p,const J& v){v.keys(field_names(p.ins));Digits d;for(unsigned j=0;j<p.ins.size();++j)d.push_back(input_digit(p,j,v.at(p.ins[j].first)));return d;}
// A projected event is a synchronous immutable view of the already parsed
// parent scenario. The caller owns the JSON for the entire packet build.
struct ProjectedRegionEvent{U tick;const J* patch;};
using ProjectedRegionEvents=std::vector<ProjectedRegionEvent>;
using ProjectedRegionBatches=std::vector<const ProjectedRegionEvents*>;
// Explicit typed source-domain route. The complete finite input mapping is
// checked against the actual child's independently proved source once per
// batch; event indices are bounds/order checked, not reinterpreted as JSON.
struct TypedRegionEvents{
 const std::vector<J>* snapshots;
 std::vector<std::pair<U,unsigned>> events;
};
using TypedRegionBatches=std::vector<const TypedRegionEvents*>;
B region_packet(const RegionProof& p,const J& cfg,Digest fp,std::vector<U>& horizons,const ProjectedRegionBatches* views=nullptr,const TypedRegionBatches* typed_views=nullptr){
 const S f=cfg.at("format").text();bool periodic=f=="glyph.verified-region.periodic.v1";need(periodic||f=="glyph.verified-region.scenarios.v1","scenario format");
 const auto& sc=cfg.at("scenarios").array();need(!sc.empty()&&sc.size()<=256,"scenario count");B batch=bytes("GLYMBAI1");add(batch,fp);put(batch,sc.size());std::set<S> names;U total=0;need(!views||(!periodic&&views->size()==sc.size()),"projected region batch shape");need(!typed_views||(!views&&!periodic&&typed_views->size()==sc.size()),"typed projected batch shape");std::set<const std::vector<J>*> checked_domains;size_t scenario_ix=0;
 for(auto& s:sc){
  if(periodic)s.fields({"name","initial_state","spans","repeats","assertions"});else s.fields({"name","ticks","initial_state","initial_input","events","assertions"});
  S name=s.at("name").text();need(!name.empty()&&names.insert(name).second,"scenario identity");
  const J& state=s.at("initial_state");state.keys(field_names(p.st));unsigned md=p.mode_value(state.at(p.mode_key).text());Words x;for(unsigned j=0;j<p.n;++j){U v=state.at(p.st[j+1].first).number();need(v<=p.maxima[j],"initial counter bound");x.push_back(v);}
  U ticks=0,n=0,repeats=0;unsigned iv=0;std::vector<std::pair<U,unsigned>> events;const std::vector<std::pair<U,unsigned>>* typed_events=nullptr;
  if(periodic){const auto& spans=s.at("spans").array();need(!spans.empty()&&spans.size()<=64,"span count");repeats=s.at("repeats").number();need(repeats>0,"repeats");Wide sum=0;for(auto& span:spans){span.fields({"duration","input"});U d=span.at("duration").number();need(d>0&&d<=100000000,"span duration");sum+=d;events.emplace_back(d,index(full_input(p,span.at("input")),p.radices));}need(sum*Wide(repeats)<=100000000,"periodic horizon");ticks=U(sum*repeats);iv=events[0].second;}
  else{ticks=s.at("ticks").number();need(ticks<=100000000,"horizon");Digits d=full_input(p,s.at("initial_input"));iv=index(d,p.radices);const auto& es=s.at("events").array();
   const auto* projected=views?views->at(scenario_ix):nullptr;
   const auto* tview=typed_views?typed_views->at(scenario_ix):nullptr;
   need(!views||(projected&&es.empty()),"projected region event source");
   need(!typed_views||(tview&&es.empty()),"typed projected event source");
   size_t count=tview?tview->events.size():(projected?projected->size():es.size());
   need(count<=100000&&(total+=count)<=200000,"event budget");
   if(tview){
    const auto* snapshots=tview->snapshots;need(snapshots&&snapshots->size()==p.ni,"typed projected source domain");
    if(checked_domains.insert(snapshots).second)
     for(unsigned j=0;j<p.ni;++j)need(index(full_input(p,snapshots->at(j)),p.radices)==j,"typed projected source-domain mapping");
    U prev=0;bool first=true;for(auto [t,ix]:tview->events){
     need(t<ticks&&(first||prev<t)&&ix<p.ni,"typed projected event order/domain");prev=t;first=false;
    }
    typed_events=&tview->events;
   }else{
   events.reserve(count);
   auto accept=[&](U tick,const J& patch){need(tick<ticks&&(events.empty()||tick>events.back().first),"event order");need(patch.kind==J::Obj&&!patch.obj.empty(),"input patch");for(auto& [k,v]:patch.obj){unsigned j=field_index(p.ins,k);d[j]=input_digit(p,j,v);}events.emplace_back(tick,index(d,p.radices));};
   if(projected){for(const auto& e:*projected){need(e.patch,"projected region event patch");accept(e.tick,*e.patch);}}
   else for(auto& e:es){e.fields({"tick","set"});accept(e.at("tick").number(),e.at("set"));}
   }
  }
  const auto& chosen=typed_events?*typed_events:events;n=chosen.size();B item=bytes(periodic?"GLYMRPT1":"GLYMREG1");add(item,fp);put(item,ticks);put(item,n);put(item,md,2);put(item,iv,2);for(U v:x)put(item,v);if(periodic)put(item,repeats);for(auto [t,i]:chosen){put(item,t);put(item,i,2);}put(batch,item.size());batch.insert(batch.end(),item.begin(),item.end());horizons.push_back(ticks);++scenario_ix;
 }
 return batch;
}
template<bool Emit=true>
S region_result(const RegionProof& p,const J& cfg,const B& raw,Digest fp,const std::vector<U>& hs,bool& all_pass,B* flags=nullptr){
 need(raw.size()>=48&&S(raw.begin(),raw.begin()+8)=="GLYMBAO1"&&std::equal(fp.begin(),fp.end(),raw.begin()+8),"batch result identity");Reader r{raw,40};need(r.get()==hs.size(),"batch result count");S rows="[";bool firstrow=true;all_pass=true;
 for(unsigned i=0;i<hs.size();++i){U h=hs[i],len=r.get(),expected=56+16*(p.nm+p.queries.size())+2+8*p.n;need(len==expected&&len<=raw.size()-r.i,"result record length");size_t begin=r.i;need(S(raw.begin()+r.i,raw.begin()+r.i+8)=="GLYMRES1"&&std::equal(fp.begin(),fp.end(),raw.begin()+r.i+8),"result identity");r.i+=40;need(r.get()==h&&r.get()==p.nm+p.queries.size(),"result horizon/observations");
  std::vector<std::pair<U,U>> obs;U sum=0;for(unsigned j=0;j<p.nm+p.queries.size();++j){U c=r.get(),f=r.get();need(c<=h+1&&(c==0)==(f==~U(0))&&(f==~U(0)||(f<=h&&c<=h-f+1)),"observation coverage");if(j<p.nm)sum+=c;obs.emplace_back(c,f);}need(sum==h+1,"mode coverage");
  unsigned mode=r.get(2);need(mode<p.nm&&obs[mode].first>0,"final mode coverage");Words x;for(unsigned j=0;j<p.n;++j){U v=r.get();need(v<=p.maxima[j],"result counter bound");x.push_back(v);}need(r.i==begin+len,"record end");
  S counts,ft,qs,last;
  if constexpr(Emit){
  counts="{",ft="{",qs="{",last="{"+jq(p.mode_key)+":"+jq(p.modes[mode]);bool fc=true,ff=true,fq=true;for(unsigned j=0;j<p.nm;++j){append_item(counts,fc,jq(p.modes[j])+":"+std::to_string(obs[j].first));append_item(ft,ff,jq(p.modes[j])+":"+nullable(obs[j].second));}
  for(unsigned j=0;j<p.queries.size();++j){auto [c,f]=obs[p.nm+j];append_item(qs,fq,jq(p.queries[j].name)+":{\"count\":"+std::to_string(c)+",\"first_tick\":"+nullable(f)+"}");}
  for(unsigned j=0;j<p.n;++j)last+=","+jq(p.st[j+1].first)+":"+std::to_string(x[j]);
  }
  const J& scenario=cfg.at("scenarios").array()[i];S checks="[";bool first=true;std::set<S> names;const auto& assertions=scenario.at("assertions").array();need(assertions.size()<=128,"assertion budget");
  for(auto& a:assertions){S name=a.at("name").text(),kind=a.at("kind").text();need(!name.empty()&&names.insert(name).second,"assertion identity");bool pass=false;S extra;
   if(kind=="final"){a.fields({"name","kind","field","value"});unsigned j=field_index(p.st,a.at("field").text());if(j==0){pass=mode==p.mode_value(a.at("value").text());if constexpr(Emit)extra=",\"observed\":"+jq(p.modes[mode]);}else{U v=a.at("value").number();need(v<=p.maxima[j-1],"counter assertion bound");pass=x[j-1]==v;if constexpr(Emit)extra=",\"observed\":"+std::to_string(x[j-1]);}}
   else{unsigned j;if(kind=="never"||kind=="eventually"){a.fields({"name","kind","mode"});j=p.mode_value(a.at("mode").text());}else{need(kind=="query_never"||kind=="query_eventually","assertion kind");a.fields({"name","kind","query"});S q=a.at("query").text();auto it=std::find_if(p.queries.begin(),p.queries.end(),[&](auto& x){return x.name==q;});need(it!=p.queries.end(),"query assertion identity");j=p.nm+(it-p.queries.begin());}auto [c,f]=obs[j];pass=(kind=="never"||kind=="query_never")?c==0:c>0;if constexpr(Emit)extra=",\"count\":"+std::to_string(c)+",\"first_tick\":"+nullable(f);}
   all_pass&=pass;if constexpr(!Emit){if(flags)flags->push_back(pass?1:0);}else{S aa=canonical(a);aa.pop_back();append_item(checks,first,aa+",\"passed\":"+(pass?"true":"false")+extra+"}");}
  }
  if constexpr(Emit)append_item(rows,firstrow,"{\"name\":"+jq(scenario.at("name").text())+",\"ticks\":"+std::to_string(h)+",\"counts\":"+counts+"},\"first_tick\":"+ft+"},\"last_state\":"+last+"},\"queries\":"+qs+"},\"assertions\":"+checks+"]}");
 }
 need(r.i==raw.size(),"trailing result");if constexpr(Emit)return rows+"]";else return {};
}
#ifndef GLYPH_NATIVE_REGION_LIBRARY
int main(int argc,char** argv){
 try{
  auto start=std::chrono::steady_clock::now();std::map<S,S> a;for(int i=1;i<argc;i+=2){need(i+1<argc,"missing option");S k=argv[i];need((k=="--source"||k=="--queries"||k=="--function"||k=="--output"||k=="--spec"||k=="--template"||k=="--template-sha256"||k=="--output-dir")&&a.emplace(k,argv[i+1]).second,"unknown/duplicate option");}
  bool run=a.count("--spec");need(a.count("--source")&&a.count("--function"),"source/function required");need(run?(a.size()==6&&a.count("--template")&&a.count("--template-sha256")&&a.count("--output-dir")):(a.size()==4&&a.count("--queries")&&a.count("--output")),"required options");
  S raw=read_file(a.at("--source"),512*1024);J cfg,qs;if(run){S json=read_file(a.at("--spec"),64*1024*1024);cfg=JP{json}.parse();if(cfg.kind==J::Obj&&cfg.obj.count("queries")){cfg.fields({"format","queries","scenarios"});qs=cfg.at("queries");}else{cfg.fields({"format","scenarios"});qs.kind=J::Arr;}}
  else{S qraw=read_file(a.at("--queries"),64*1024);qs=JP{qraw}.parse();}
  RegionProof r;r.discover(raw,a.at("--function"));r.add_queries(qs);r.prove();Digest src=sha(bytes(raw)),fp{};B plan=r.plan(src,qs,fp);
  S proof="{\"format\":\"glyph.native-standalone-region.v1\",\"verified_native_source_partition\":true,\"plan_sha256\":"+jq(hex(sha(plan)))+",\"source_sha256\":"+jq(hex(src))+",\"fingerprint_hex\":"+jq(hex(fp))+",\"function\":"+jq(r.top)+",\"queries\":"+canonical(qs)+",\"feasible_cells\":"+std::to_string(r.cells)+",\"empty_cells\":"+std::to_string(r.empty)+",\"relations\":"+std::to_string(r.relations.size())+",\"words\":"+std::to_string(r.words.size())+"}";
  auto end=std::chrono::steady_clock::now();if(!run){fs::path dest=fs::absolute(a.at("--output"));need(!fs::exists(dest)&&fs::is_directory(dest.parent_path()),"new plan path required");Temp tmp(dest.parent_path());write_file(tmp.p/"plan",plan);need(link((tmp.p/"plan").c_str(),dest.c_str())==0,"atomic plan publication failed");std::cout<<proof<<"\n";return 0;}
  fs::path dest=fs::absolute(a.at("--output-dir"));need(!fs::exists(dest)&&fs::is_directory(dest.parent_path()),"new output directory required");
  std::vector<U> hs;B input=region_packet(r,cfg,fp,hs);Temp tmp(dest.parent_path());auto p=tmp.p;write_file(p/"plan",plan);write_file(p/"packet",input);write_file(p/"certificate",bytes(proof+"\n"));
  B code=pack(a.at("--template"),a.at("--template-sha256"),plan);write_file(p/"program",code,true);
  child(p/"program",{"--input",(p/"packet").string(),"--output",(p/"result").string()},p/"runtime.json",180);
  S dr=read_file(p/"runtime.json",1024*1024);J diag=JP{dr}.parse();need(diag.at("plan_sha256").text()==hex(sha(plan))&&diag.at("fingerprint_hex").text()==hex(fp)&&diag.at("source_sha256").text()==hex(src)&&diag.at("runtime_kind").text()=="packed-template"&&diag.at("runtime_sha256").text()==a.at("--template-sha256"),"runtime result identity");
  auto& stats=diag.at("stats").array();U ticks=0;for(U h:hs)ticks+=h;need(stats.size()==7&&stats[0].number()==ticks&&stats[5].number()<=200000000,"work accounting");
  B out=bytes(read_file(p/"result",64*1024*1024));bool pass=false;S rows=region_result(r,cfg,out,fp,hs,pass);
  // Pinned region runner validates plan and constructs resident handle
  // before executing; preserve the evidence of the fused check explicitly.
  write_file(p/"verify.json",bytes("{\"verified_native_structure\":true,\"plan_sha256\":"+jq(hex(sha(plan)))+",\"verification_execution\":\"fused-run\"}\n"));
  S report="{\"format\":\"glyph.native-standalone-region.result.v1\",\"all_pass\":"+S(pass?"true":"false")+",\"scenarios\":"+rows+",\"diagnostics\":"+canonical(diag)+",\"packet_sha256\":"+jq(hex(sha(input)))+",\"result_sha256\":"+jq(hex(sha(out)))+"}";write_file(p/"report",bytes(report+"\n"));
  need(syscall(SYS_renameat2,AT_FDCWD,p.c_str(),AT_FDCWD,dest.c_str(),1)==0,"publish dir");tmp.p.clear();
  std::cout<<"{\"all_pass\":"<<(pass?"true":"false")<<",\"proof_ms\":"<<std::chrono::duration<double,std::milli>(end-start).count()<<",\"total_ms\":"<<std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count()<<",\"plan_sha256\":"<<jq(hex(sha(plan)))<<"}\n";return pass?0:1;
 }catch(const std::exception& e){std::cerr<<"glyph-native-region: "<<e.what()<<"\n";return 2;}
}

#endif
