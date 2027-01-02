// Explicit opt-in independent region product; existing direct engine is unchanged.
namespace region_product_v1 {
// Compact event parser: preserve original node/depth limits and exact
// field/value admission but do not allocate JSON objects for event/set.
// The original raw JSON remains the artifact identity. Only the explicitly
// reconstructible region route uses this representation.
static constexpr std::string_view compact_format="glyph.verified-native-region-product.reconstructible.scenarios.v1";
static constexpr std::string_view mixed_compact_format="glyph.verified-native-mixed-product.reconstructible.scenarios.v1";
bool compact_probe(const S& s){
 if(s.size()<128*1024||(s.find(compact_format)==S::npos&&s.find(mixed_compact_format)==S::npos))return false;
 size_t i=0;auto ws=[&]{while(i<s.size()&&(s[i]==' '||s[i]=='\t'||s[i]=='\r'||s[i]=='\n'))++i;};
 auto quote=[&](std::string_view& out){
  ws();if(i>=s.size()||s[i]!='"')return false;size_t a=++i;
  while(i<s.size()&&s[i]!='"'){unsigned char c=s[i++];if(c<32||c>=127||c=='\\')return false;}
  if(i==s.size())return false;out=std::string_view(s).substr(a,i-a);++i;return true;
 };
 ws();if(i>=s.size()||s[i++]!='{')return false;
 for(;;){
  std::string_view k;if(!quote(k))return false;ws();if(i>=s.size()||s[i++]!=':')return false;
  ws();if(i>=s.size())return false;
  if(k=="format"){std::string_view v;return quote(v)&&(v==compact_format||v==mixed_compact_format);}
  // This probe is only dispatch, not validation. The full flat parser below
  // still rejects duplicate keys, malformed syntax, values and node budgets.
  if(s[i]=='"'){std::string_view ignored;if(!quote(ignored))return false;}
  else if(s[i]=='{'||s[i]=='['){
   unsigned depth=0;
   do{
    if(i==s.size())return false;char c=s[i];
    if(c=='"'){std::string_view ignored;if(!quote(ignored))return false;continue;}
    ++i;if(c=='{'||c=='['){if(++depth>32)return false;}
    else if(c=='}'||c==']'){if(!depth)return false;--depth;}
   }while(depth);
  }else{
   size_t a=i;while(i<s.size()&&s[i]!=','&&s[i]!='}'&&s[i]!=']'&&s[i]!=' '&&s[i]!='\t'&&s[i]!='\r'&&s[i]!='\n')++i;
   if(i==a)return false;
  }
  ws();if(i>=s.size()||s[i++]!=',')return false;
 }
}
struct CompactRegionParser : JP {
 std::vector<FlatScenarioEvents> flat;
 explicit CompactRegionParser(const S& s):JP{s}{}
 void node(unsigned depth){need(depth<=32&&++nodes<=1500000,"JSON depth/node budget");}
 J array_node(){J v;v.kind=J::Arr;return v;}
 J object_node(){J v;v.kind=J::Obj;return v;}
 void event_array(FlatScenarioEvents& dst){
  node(3);expect('[');if(take(']'))return;
  do{
   need(++dst.count<=100000,"global event budget");
   node(4);expect('{');bool have_tick=false,have_set=false;U tick=0;size_t begin=dst.patches.size();
   need(!take('}'),"event fields");
   do{
    S k=string();expect(':');
    if(k=="tick"){
     need(!have_tick,"duplicate JSON key");have_tick=true;tick=val(5).number();
    }else if(k=="set"){
     need(!have_set,"duplicate JSON key");have_set=true;node(5);expect('{');need(!take('}'),"event order/shape");
     do{
      S route=string();expect(':');
      need(dst.patches.size()-begin<16,"event route budget");
      for(size_t z=begin;z<dst.patches.size();++z)need(dst.patches[z].route!=route,"duplicate JSON key");
      J patch=val(6);need(patch.kind==J::Obj&&!patch.obj.empty(),"event route/shape");
      dst.patches.push_back({0,std::move(route),std::move(patch)});
     }while(take(','));expect('}');
    }else fail("JSON object fields");
   }while(take(','));expect('}');
   need(have_tick&&have_set&&dst.patches.size()>begin,"event fields");
   for(size_t z=begin;z<dst.patches.size();++z)dst.patches[z].tick=tick;
  }while(take(','));expect(']');
 }
 J scenarios(){
  node(1);expect('[');J rows=array_node();if(take(']'))return rows;
  do{
   need(flat.size()<256,"scenario budget");flat.emplace_back();
   node(2);expect('{');J row=object_node();
   if(!take('}')){
    do{
     S key=string();expect(':');J x;
     if(key=="events"){need(!row.obj.count(key),"duplicate JSON key");event_array(flat.back());x=array_node();}
     else x=val(3);
     need(row.obj.emplace(std::move(key),std::move(x)).second,"duplicate JSON key");
    }while(take(','));expect('}');
   }
   rows.arr.push_back(std::move(row));
  }while(take(','));expect(']');return rows;
 }
 J parse_compact(){
  node(0);expect('{');J root=object_node();
  if(!take('}')){
   do{
    S key=string();expect(':');J x;
    if(key=="scenarios"){need(!root.obj.count(key),"duplicate JSON key");x=scenarios();}
    else x=val(1);
    need(root.obj.emplace(std::move(key),std::move(x)).second,"duplicate JSON key");
   }while(take(','));expect('}');
  }
  ws();need(i==s.size(),"JSON trailing data");
  need(root.at("format").text()==compact_format||root.at("format").text()==mixed_compact_format,"compact probe mismatch");return root;
 }
};
struct Component { S field,input,fn; J queries; S backend,state_type,input_type; };
J obj(){J j;j.kind=J::Obj;return j;} J arr(){J j;j.kind=J::Arr;return j;}
J str(S s){J j;j.kind=J::Str;j.str=std::move(s);return j;} J num(U n){J j;j.kind=J::Num;j.num=n;return j;} J boolean(bool b){J j;j.kind=J::Bool;j.flag=b;return j;}
std::vector<Component> product(const S& raw,const S& top,const J& specs,std::set<S>& inputs,bool mixed=false,std::map<S,std::vector<J>>* typed_routes=nullptr){
 // Strict ordinary pure standalone source (do not permit excluded effects).
 Model original;original.parse(raw,true);
 // Already implemented native closure validates static numeric types and
 // recursion for all admitted functions. No sampling or regex projection.
 auto island=native_island(raw,top,true,true);need(island.model.has_value(),"product model");
 auto& m=*island.model;auto& f=m.fn(top);
 need(f.params.size()==2&&f.params[0].first!=f.params[1].first&&f.result==f.params[0].second&&!m.globals.count(f.params[0].first)&&!m.globals.count(f.params[1].first),"top state/input signature");
 const auto& st=m.product(f.result);const auto& it=m.product(f.params[1].second);
 need(!st.empty()&&st.size()<=16&&!it.empty()&&it.size()<=16,"product component budget");
 need(f.branches.size()==1&&!f.branches[0].guard,"product unconditional top");
 const auto& e=f.branches[0].value;need(e.kind==E::Call&&e.text==f.result&&e.args.size()==st.size(),"product exact constructor");
 specs.keys(field_names(st));std::set<S> used;std::vector<Component> result;
 for(size_t j=0;j<st.size();++j){auto& child=e.args[j];auto& field=st[j];
  need(child.kind==E::Call&&child.args.size()==2&&m.functions.count(child.text)&&child.text!=top,"product direct child call");
  auto& g=m.fn(child.text);need(g.params.size()==2&&g.params[0].second==field.second&&g.result==field.second&&is_path(child.args[0],f.params[0].first,field.first),"product independent own old state");
  auto& a=child.args[1];need(a.kind==E::Field&&is_path(a,f.params[1].first,a.text),"product external input field");
  need(g.params[1].second==it[field_index(it,a.text)].second,"product external input type");
  auto& spec=specs.at(field.first);spec.fields({"backend","queries"});S backend=spec.at("backend").text();need(backend=="region"||(mixed&&(backend=="finite"||backend=="affine")),"product backend");spec.at("queries").array();
  auto& fields=m.product(field.second);
  if(backend=="region")need(!fields.empty()&&fields.size()<=5&&m.types.count(fields[0].second)&&m.ty(fields[0].second).sum&&std::all_of(fields.begin()+1,fields.end(),[](const auto& q){return unsigned_type(q.second);}),"product region shape");
  else need(!fields.empty()&&std::all_of(fields.begin(),fields.end(),[&](const auto& v){return backend=="affine"?v.second=="bool":m.scalar(v.second);}),"product finite/affine state shape");
  if(typed_routes&&!typed_routes->count(a.text)){
   // The snapshot indices are decoded from the original source type, not
   // from untrusted metadata. Reuse the resulting immutable full input
   // objects; region_packet still checks every value against each child.
   const auto& fs=m.product(g.params[1].second);const auto rs=sizes(m,fs);
   unsigned domain=bounded_product(rs,256);auto& snapshots=(*typed_routes)[a.text];snapshots.reserve(domain);
   for(unsigned ix=0;ix<domain;++ix){auto ds=split_index(ix,rs);J snap=obj();
    for(size_t k=0;k<fs.size();++k)snap.obj.emplace(fs[k].first,fs[k].second=="bool"?boolean(ds[k]!=0):str(m.ty(fs[k].second).variants.at(ds[k])));
    snapshots.push_back(std::move(snap));
   }
  }
  result.push_back({field.first,a.text,child.text,spec.at("queries"),backend,field.second,g.params[1].second});used.insert(a.text);
 }
 inputs=field_names(it);need(used==inputs,"product unused external input");
 return result;
}
struct Item{size_t j,i;J data;const ProjectedRegionEvents* events;const TypedRegionEvents* typed_events;};
// Emit exactly the old canonical child JSON, without expanding each event
// into a tree of copied maps. The old packet and verifier formats remain valid.
// Serialize immutable projected input arrays once per original route,
// not once per child. Cache lifetime is one synchronous product run.
// It never owns event pointers beyond that run, and it does not change
// the child JSON or any binary artifact. The 64 MiB cache limit is an
// optimization bound, not an extra input rejection criterion.
struct ProjectedCanonicalCache{
 std::set<const ProjectedRegionEvents*> reused;
 std::map<const ProjectedRegionEvents*,S> arrays;
 size_t bytes=0;
};
void append_projected_json(S& out,const J& v){
 if(v.kind==J::Str){out+=jq(v.str);return;}
 if(v.kind==J::Num){out+=std::to_string(v.num);return;}
 if(v.kind==J::Bool){out+=v.flag?"true":"false";return;}
 if(v.kind==J::Null){out+="null";return;}
 const bool object=v.kind==J::Obj;out+=object?'{':'[';bool first=true;
 if(object){for(const auto& [k,x]:v.obj){if(!first)out+=',';first=false;out+=jq(k);out+=':';append_projected_json(out,x);}}
 else for(const auto& x:v.arr){if(!first)out+=',';first=false;append_projected_json(out,x);}
 out+=object?'}':']';
}
void append_projected_events(S& out,const ProjectedRegionEvents& events){
 out+='[';bool first=true;
 for(const auto& e:events){if(!first)out+=',';first=false;need(e.patch,"projected canonical patch");
  out+="{\"set\":";append_projected_json(out,*e.patch);out+=",\"tick\":";out+=std::to_string(e.tick);out+='}';
 }out+=']';
}
S canonical_projected_child(const J& child,const ProjectedRegionBatches& views,ProjectedCanonicalCache& cache){
 S out;out+='{';bool f=true;
 for(const auto& [k,v]:child.obj){if(!f)out+=',';f=false;out+=jq(k);out+=':';
  if(k!="scenarios"){out+=canonical(v);continue;}
  const auto& rows=v.array();need(rows.size()==views.size(),"projected canonical shape");out+='[';
  for(size_t i=0;i<rows.size();++i){if(i)out+=',';out+='{';bool first=true;
   for(const auto& [key,x]:rows[i].obj){if(!first)out+=',';first=false;out+=jq(key);out+=':';
    if(key!="events"){out+=canonical(x);continue;}
    need(x.array().empty()&&views[i],"projected canonical event source");
    const auto* events=views[i];
    if(events->size()<32||!cache.reused.count(events)){append_projected_events(out,*events);continue;}
    auto found=cache.arrays.find(events);
    if(found!=cache.arrays.end()){out+=found->second;continue;}
    const size_t start=out.size();append_projected_events(out,*events);
    const size_t size=out.size()-start;
    constexpr size_t limit=64*1024*1024;
    if(size<=limit-cache.bytes){cache.bytes+=size;cache.arrays.emplace(events,out.substr(start,size));}
   }out+='}';
  }out+=']';
 }out+='}';return out;
}
glyph_native_direct_result run(const S& raw,const S& json,const S& top,const J& cfg,const B* input_packet=nullptr,const S& trusted_pin="",const std::vector<FlatScenarioEvents>* flat=nullptr,const IndexedDomains* indexed_domains=nullptr,const IndexedEvents* root_events=nullptr,const Digest* internal_spec_pin=nullptr){
 cfg.fields({"format","components","scenarios"});const S format=cfg.at("format").text();
 const bool typed=format=="glyph.verified-native-region-product.typed.scenarios.v1";
 const bool reconstructible=typed||format=="glyph.verified-native-region-product.reconstructible.scenarios.v1";
 need(reconstructible||format=="glyph.verified-native-region-product.scenarios.v1","product format");
 need(typed==bool(input_packet)&&(!typed||trusted_pin.size()==64),"typed product requires trusted binary packet");
 need(!flat||(reconstructible&&!typed),"flat JSON format");need(!indexed_domains||flat||root_events,"indexed region requires internal view");need(!root_events||(indexed_domains&&!flat&&!typed&&reconstructible&&internal_spec_pin),"indexed region exclusive view");need(!internal_spec_pin||root_events,"internal region digest scope");const bool indexed=typed||indexed_domains;
 const auto source_pin=sha(bytes(raw)),spec_pin=internal_spec_pin?*internal_spec_pin:sha(bytes(json));
 Digest parent_packet_pin{};B empty;Reader reader{typed?*input_packet:empty,0};
 if(typed){
  const auto top_pin=sha(bytes(top));const auto& b=*input_packet;need(b.size()>=112&&S(b.begin(),b.begin()+8)=="GLYPRTI1","typed product packet identity");
  need(std::equal(source_pin.begin(),source_pin.end(),b.begin()+8)&&std::equal(spec_pin.begin(),spec_pin.end(),b.begin()+40)&&std::equal(top_pin.begin(),top_pin.end(),b.begin()+72),"typed product original binding");
  parent_packet_pin=sha(b);need(hex(parent_packet_pin)==trusted_pin,"typed product packet pin");reader.i=104;
 }
 std::map<S,std::vector<J>> typed_routes;
 std::set<S> inputs,names,seen;auto cs=product(raw,top,cfg.at("components"),inputs,false,typed?&typed_routes:nullptr);
 std::map<S,std::vector<unsigned>> routes;for(unsigned j=0;j<cs.size();++j){names.insert(cs[j].field);routes[cs[j].input].push_back(j);}
 auto& scenarios=cfg.at("scenarios").array();need(!scenarios.empty()&&scenarios.size()<=256,"scenario budget");
 if(typed)need(reader.get()==scenarios.size(),"typed product scenario count");
 if(flat)need(flat->size()==scenarios.size(),"flat scenario count");if(root_events)check_indexed_shape(*root_events,scenarios.size());
 std::vector<S> ordered_inputs(inputs.begin(),inputs.end());std::map<S,std::unordered_map<const J*,unsigned>> indices;
 if(indexed_domains&&!root_events)for(const auto& key:inputs){const auto& domain=indexed_domains->at(key);need(!domain.empty()&&domain.size()<=256,"indexed region source domain");for(unsigned ix=0;ix<domain.size();++ix)indices[key].emplace(&domain[ix],ix);}
 std::map<std::pair<S,S>,std::vector<Item>> groups;J rows=arr();U total=0,expanded=0;
 std::vector<std::map<S,ProjectedRegionEvents>> projected(scenarios.size());std::vector<std::map<S,TypedRegionEvents>> typed_projected(indexed?scenarios.size():0);ProjectedCanonicalCache canonical_cache;
 for(unsigned i=0;i<scenarios.size();++i){auto& sc=scenarios[i];
  if(typed)sc.fields({"name","ticks","initial_state","initial_input","assertions"});else sc.fields({"name","ticks","initial_state","initial_input","events","assertions"});
  S name=sc.at("name").text();U h=sc.at("ticks").number();need(!name.empty()&&seen.insert(name).second&&h<=100000000,"scenario identity/horizon");
  auto& st=sc.at("initial_state");auto& in=sc.at("initial_input");auto& assertions=sc.at("assertions");st.keys(names);in.keys(inputs);assertions.keys(names);for(auto& [k,v]:in.obj)need(v.kind==J::Obj,"nested input");
  auto& routing=projected[i];for(const auto& k:inputs)routing.emplace(k,ProjectedRegionEvents{});U prev=0;bool first=true;
  if(typed){
   auto& tr=typed_projected[i];for(const auto& key:inputs)tr.emplace(key,TypedRegionEvents{&typed_routes.at(key),{}});
   need(reader.get()==h,"typed product horizon");U n=reader.get();need(n<=100000&&(total+=n)<=200000,"global event budget");
   U allowed=(U(1)<<ordered_inputs.size())-1;
   for(U k=0;k<n;++k){U t=reader.get(),mask=reader.get(2);
    need(t<h&&(first||prev<t)&&mask&&!(mask&~allowed),"typed product event order/mask");first=false;prev=t;
    for(unsigned j=0;j<ordered_inputs.size();++j)if(mask&(U(1)<<j)){
     const auto& key=ordered_inputs[j];const auto& snapshots=typed_routes.at(key);U ix=reader.get(1);
     need(ix<snapshots.size(),"typed product snapshot out of source domain");
     need((expanded+=routes.at(key).size())<=200000,"prototype expanded event budget");
     tr.at(key).events.emplace_back(t,unsigned(ix));
    }
   }
  }else if(root_events){
   auto& tr=typed_projected[i];for(const auto& key:inputs)tr.emplace(key,TypedRegionEvents{&indexed_domains->at(key),{}});
   const auto& events=root_events->scenarios.at(i);need(sc.at("events").array().empty()&&events.count<=100000&&(total+=events.count)<=200000,"indexed region budget");
   U counted=0;unsigned mask=0;
   for(const auto& e:events.records){
    if(first||e.tick!=prev){need(e.tick<h&&(first||prev<e.tick),"indexed region event order");first=false;prev=e.tick;++counted;mask=0;}
    need(e.route<root_events->route_names.size()&&!(mask&(1u<<e.route)),"indexed region route");mask|=1u<<e.route;
    const auto& key=root_events->route_names[e.route];need(routes.count(key),"indexed region input route");auto& view=tr.at(key);
    need(e.snapshot<view.snapshots->size()&&(expanded+=routes.at(key).size())<=200000,"indexed region snapshot/event budget");
    view.events.emplace_back(e.tick,e.snapshot);
   }
   need(counted==events.count,"indexed region event count");
  }else if(flat){
   if(indexed_domains){auto& tr=typed_projected[i];for(const auto& key:inputs)tr.emplace(key,TypedRegionEvents{&indexed_domains->at(key),{}});}
   const auto& events=flat->at(i);need(sc.at("events").array().empty()&&events.count<=100000&&(total+=events.count)<=200000,"global event budget");
   // Each flat record is one original route patch. The parser rejected
   // duplicate route names inside a single event. Preserve same order and
   // same expanded budget, and keep the original patch object immutable.
   U counted=0;std::set<S> seen_routes;
   for(const auto& e:events.patches){
    if(first||e.tick!=prev){need(e.tick<h&&(first||prev<e.tick),"event order/shape");first=false;prev=e.tick;++counted;seen_routes.clear();}
    need(seen_routes.insert(e.route).second&&routes.count(e.route)&&e.value().kind==J::Obj&&!e.value().obj.empty(),"event route/shape");
    need((expanded+=routes.at(e.route).size())<=200000,"prototype expanded event budget");
    if(indexed_domains){const auto& map=indices.at(e.route);auto it=map.find(&e.value());need(it!=map.end(),"indexed region snapshot identity");typed_projected[i].at(e.route).events.emplace_back(e.tick,it->second);}
    else{for(const auto& [l,a]:e.value().obj)need(in.at(e.route).obj.count(l),"event patch key");routing.at(e.route).push_back({e.tick,&e.value()});}
   }
   need(counted==events.count,"flat event count/order");
  }else{
   auto& ev=sc.at("events").array();need(ev.size()<=100000&&(total+=ev.size())<=200000,"global event budget");
   for(auto& e:ev){e.fields({"tick","set"});U t=e.at("tick").number();auto& patch=e.at("set");need(t<h&&(first||prev<t)&&patch.kind==J::Obj&&!patch.obj.empty(),"event order/shape");first=false;prev=t;
   for(auto& [k,v]:patch.obj){need(routes.count(k)&&v.kind==J::Obj&&!v.obj.empty(),"event route/shape");for(auto& [l,a]:v.obj)need(in.at(k).obj.count(l),"event patch key");
    need((expanded+=routes.at(k).size())<=200000,"prototype expanded event budget");
    routing.at(k).push_back({t,&v});
   }
  }
  }
  if(!reconstructible)for(auto& [input,events]:routing)if(routes.at(input).size()>1&&events.size()>=32)canonical_cache.reused.insert(&events);
  J row=obj();row.obj={{"name",str(name)},{"ticks",num(h)},{"last_state",obj()},{"observations",obj()},{"assertions",obj()}};rows.arr.push_back(std::move(row));
  for(unsigned j=0;j<cs.size();++j){const auto& c=cs[j];J child=obj();child.obj={{"name",str("c"+std::to_string(j)+"r"+std::to_string(i))},{"ticks",num(h)},{"initial_state",st.at(c.field)},{"initial_input",in.at(c.input)},{"events",arr()},{"assertions",assertions.at(c.field)}};
   groups[{c.fn,canonical(c.queries)}].push_back({j,i,std::move(child),&routing.at(c.input),indexed?&typed_projected[i].at(c.input):nullptr});
  }
 }
 bool all=true;U batches=0,proof_groups=0,remaining=200000000;J proofs=arr();
 if(typed)need(reader.i==input_packet->size(),"typed product trailing input");
 auto bundle=[&](const S& magic){B b=bytes(magic);add(b,source_pin);add(b,spec_pin);put(b,0);return b;};
 B plans=bundle("GLYPRPL1"),packets=bundle(typed?"GLYPRTH1":(reconstructible?"GLYPRPH1":"GLYPRPK1")),results_bundle=bundle("GLYPRRS1");
 auto field=[](B& dst,const auto& v){
  constexpr size_t limit=64*1024*1024;
  need(dst.size()<=limit-8&&v.size()<=limit-8-dst.size(),"product artifact byte budget");
  put(dst,v.size());dst.insert(dst.end(),v.begin(),v.end());
 };
 if(typed)field(packets,parent_packet_pin);
 auto count_header=[](B& dst,U n){for(unsigned j=0;j<8;++j)dst[72+j]=(n>>(8*j))&255;};
 J map=arr();for(const auto& c:cs){J component=obj();component.obj={{"field",str(c.field)},{"input_field",str(c.input)},{"function",str(c.fn)},{"backend",str("region")},{"queries",c.queries}};map.arr.push_back(std::move(component));}
 J meta=obj();meta.obj={{"function",str(top)},{"component_map",map}};field(plans,canonical(meta));
 for(auto& [key,items]:groups){size_t pos=0;
  std::unique_ptr<glyph_native_direct_prepared> prepared;
  while(pos<items.size()){size_t begin=pos;U count=0;J child=obj(),scs=arr();ProjectedRegionBatches views;TypedRegionBatches typed_views;
   while(pos<items.size()&&scs.arr.size()<256){U n=indexed?items[pos].typed_events->events.size():items[pos].events->size();if(count+n>200000)break;count+=n;if(indexed)typed_views.push_back(items[pos].typed_events);else views.push_back(items[pos].events);scs.arr.push_back(items[pos++].data);}
   need(pos>begin,"chunk progress");child.obj={{"format",str("glyph.verified-region.scenarios.v1")},{"queries",JP{key.second}.parse()},{"scenarios",std::move(scs)}};
   S body;if(!reconstructible)body=canonical_projected_child(child,views,canonical_cache);
   // Existing child source/observation verification remains intact.
   // Each child sees the EXACT original raw source, not a generated function.
   const bool first_proof=!prepared;
   if(first_proof){
    prepared=prepare_direct(raw,body,key.first,true,child,false);
    need(prepared->region!=nullptr,"product region child");++proof_groups;
   }
   // Reuse only this exact immutable function/contract proof for chunks
   // of the same group; all scenario/event/result checks still execute.
   need(direct_contract(child)==prepared->contract,"product child contract changed");
   auto result=execute_direct(*prepared,child,body,false,{}, {},false,false,remaining,indexed?nullptr:&views,indexed?&typed_views:nullptr);
   ++batches;
   S rep=result.report;J r=JP{rep}.parse();
   need(r.at("all_pass").kind==J::Bool&&r.at("all_pass").flag==result.pass,"result pass identity");all&=result.pass;
   const auto& stats=r.at("diagnostics").at("stats").array();need(stats.size()==7&&stats[5].number()<=remaining,"product total work budget");remaining-=stats[5].number();
   const auto& results=r.at("scenarios").array();need(results.size()==pos-begin,"result cardinality");
   J evidence=obj();evidence.obj={{"function",str(key.first)},{"queries",JP{key.second}.parse()},{"plan_sha256",str(hex(sha(prepared->plan)))},{"scenario_count",num(results.size())}};proofs.arr.push_back(std::move(evidence));
   if(first_proof){field(plans,result.island_source);field(plans,prepared->plan);field(plans,result.certificate);}
   if(reconstructible){const auto digest=sha(result.packet);field(packets,digest);}
   else{field(packets,body);field(packets,result.packet);}
   field(results_bundle,result.result);field(results_bundle,result.report);
   for(size_t k=0;k<results.size();++k){auto& a=items[begin+k];auto& out=results[k];need(out.at("name").text()==a.data.at("name").text()&&out.at("ticks").number()==a.data.at("ticks").number(),"result identity");
    auto& rrow=rows.arr[a.i];auto& n=cs[a.j].field;J obs=obj();for(auto key:{"counts","first_tick","queries"})obs.obj.emplace(key,out.at(key));
    need(rrow.obj.at("last_state").obj.emplace(n,out.at("last_state")).second&&rrow.obj.at("observations").obj.emplace(n,std::move(obs)).second&&rrow.obj.at("assertions").obj.emplace(n,out.at("assertions")).second,"duplicate result");
   }
 }}
 for(auto& row:rows.arr)for(auto n:{"last_state","observations","assertions"})row.at(n).keys(names);
 count_header(plans,proof_groups);count_header(packets,batches);count_header(results_bundle,batches);
 J out=obj();out.obj={{"format",str(typed?"glyph.native-region-product.typed.result.v1":(reconstructible?"glyph.native-region-product.reconstructible.result.v1":"glyph.native-region-product.result.v1"))},{"original_source_sha256",str(hex(source_pin))},{"spec_sha256",str(hex(spec_pin))},{"function",str(top)},{"component_map",map},{"all_pass",boolean(all)},{"native_proof_batches",num(batches)},{"native_proof_groups",num(proof_groups)},{"charged_work",num(200000000-remaining)},{"child_plans",std::move(proofs)},{"scenarios",std::move(rows)}};
 if(typed)out.obj.emplace("original_input_packet_sha256",str(hex(parent_packet_pin)));
 glyph_native_direct_result ret;ret.plan=std::move(plans);ret.packet=std::move(packets);ret.result=std::move(results_bundle);ret.report=canonical(out)+"\n";need(ret.report.size()<=64*1024*1024,"product report byte budget");ret.route="region-product";ret.pass=all;
 J cert=obj();cert.obj={{"format",str(typed?"glyph.native-region-product.typed.certificate.v1":(reconstructible?"glyph.native-region-product.reconstructible.certificate.v1":"glyph.native-region-product.certificate.v1"))},{"source_sha256",str(hex(source_pin))},{"spec_sha256",str(hex(spec_pin))},{"function",str(top)},{"component_map",std::move(map)},{"native_proof_batches",num(batches)},{"native_proof_groups",num(proof_groups)},{"charged_work",num(200000000-remaining)},{"plan_sha256",str(hex(sha(ret.plan)))},{"packet_sha256",str(hex(sha(ret.packet)))},{"result_sha256",str(hex(sha(ret.result)))},{"report_sha256",str(hex(sha(bytes(ret.report))))},{"scope",str(typed?"pure independent numeric region product; original source, metadata and trusted typed input packet required to reconstruct exact packets; exact child source and observations; not machine-code proof":(reconstructible?"pure independent numeric region product; original spec required to reconstruct exact packets; exact child source and observations; not machine-code proof":"pure independent numeric region product; exact child source and observations; not machine-code proof"))}};
 if(typed)cert.obj.emplace("original_input_packet_sha256",str(hex(parent_packet_pin)));
 ret.certificate=canonical(cert)+"\n";need(ret.certificate.size()<=64*1024*1024,"product certificate byte budget");return ret;
}
}
