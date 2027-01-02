// Numeric + finite/GF(2) independent mixed product. Research candidate;
// explicit separate format, preserving previous direct engine routes.
namespace mixed_product_v1 {
using region_product_v1::Component;using region_product_v1::obj;using region_product_v1::arr;
using region_product_v1::str;using region_product_v1::num;using region_product_v1::boolean;
struct Subset{S source,fn,format;std::set<S> fields,inputs;J cfg;std::vector<FlatScenarioEvents> flat;IndexedEvents indexed;};
Subset subset(const S& raw,const Model& m,const S& top,const std::vector<Component>& cs,const J& cfg,bool numeric,bool compact=false,const std::vector<FlatScenarioEvents>* flat=nullptr,const IndexedEvents* indexed=nullptr){
 Subset r;r.format=numeric?(compact?"glyph.verified-native-region-product.reconstructible.scenarios.v1":"glyph.verified-native-region-product.scenarios.v1"):"glyph.verified-multi-control.scenarios.v1";r.source=raw;
 S sn,in,fn,sp,ip;bool found=false;for(unsigned i=0;i<1024;++i){
  S n="GlyphMix"+std::to_string(i);sn=n+"State";in=n+"Input";fn=n+"Step";sp=n+"StateArg";ip=n+"InputArg";
  if(!m.globals.count(sn)&&!m.globals.count(in)&&!m.globals.count(fn)&&!m.globals.count(sp)&&!m.globals.count(ip)){found=true;break;}
 }
 need(found,"mixed wrapper naming budget");r.fn=fn;
 S sf,inf,body;J components=obj();
 for(auto& c:cs)if((c.backend=="region")==numeric){
  if(!sf.empty()){sf+=",";body+=",";}sf+=c.field+":"+c.state_type;body+=c.fn+"("+sp+"."+c.field+","+ip+"."+c.input+")";
  r.fields.insert(c.field);r.inputs.insert(c.input);components.obj.emplace(c.field,cfg.at("components").at(c.field));
 }
 need(!r.fields.empty(),"mixed empty subset");
 auto& t=m.fn(top);for(auto& [n,ty]:m.product(t.params[1].second))if(r.inputs.count(n)){if(!inf.empty())inf+=",";inf+=n+":"+ty;}
 r.source+="\n*"+sn+"("+sf+")\n*"+in+"("+inf+")\n>"+fn+"("+sp+":"+sn+","+ip+":"+in+"):"+sn+"\n  _ >> "+sn+"("+body+")\n";
 need(r.source.size()<=512*1024,"mixed source augmentation budget");
 J scenarios=arr();size_t si=0;unsigned selected=0;if(indexed){r.indexed.route_names=indexed->route_names;for(unsigned j=0;j<indexed->route_names.size();++j)if(r.inputs.count(indexed->route_names[j]))selected|=1u<<j;}for(auto& sc:cfg.at("scenarios").arr){
  J st=obj(),input=obj(),asserts=obj(),events=arr();
  for(auto& n:r.fields){st.obj.emplace(n,sc.at("initial_state").at(n));asserts.obj.emplace(n,sc.at("assertions").at(n));}
  for(auto& n:r.inputs)input.obj.emplace(n,sc.at("initial_input").at(n));
  if(indexed){
   auto& out=r.indexed.scenarios.emplace_back();U prev=NONE;
   for(const auto& e:indexed->scenarios.at(si).records)if(selected&(1u<<e.route)){
    if(prev!=e.tick){++out.count;prev=e.tick;}out.records.push_back(e);
   }
  }else if(flat){
   auto& projected=r.flat.emplace_back();U prev=NONE;
   for(const auto& e:flat->at(si).patches)if(r.inputs.count(e.route)){
    if(prev!=e.tick){++projected.count;prev=e.tick;}
    projected.patches.push_back({e.tick,e.route,J{},&e.value()});
   }
  }else for(auto& ev:sc.at("events").arr){J patch=obj();for(auto& [n,v]:ev.at("set").obj)if(r.inputs.count(n))patch.obj.emplace(n,v);
   if(!patch.obj.empty()){J e=obj();e.obj={{"tick",ev.at("tick")},{"set",std::move(patch)}};events.arr.push_back(std::move(e));}
  }
  ++si;
  J z=obj();z.obj={{"name",sc.at("name")},{"ticks",sc.at("ticks")},{"initial_state",std::move(st)},{"initial_input",std::move(input)},{"events",std::move(events)},{"assertions",std::move(asserts)}};scenarios.arr.push_back(std::move(z));
 }
 r.cfg=obj();r.cfg.obj={{"format",str(r.format)},{"components",std::move(components)},{"scenarios",std::move(scenarios)}};return r;
}
// Stream the exact deterministic subset JSON with sorted route keys.
// No second event/set tree is allocated. Original source patch values stay
// alive in the root compact parser throughout the synchronous execution.
struct ExactSnapshotFragments{
 std::unordered_map<const J*,S> values;size_t bytes=0;
};
S canonical_flat_subset(const Subset& sub,ExactSnapshotFragments* fragments=nullptr){
 using region_product_v1::append_projected_json;
 S out="{";bool first=true;
 for(const auto& [k,v]:sub.cfg.obj){
  if(!first)out+=',';first=false;out+=jq(k);out+=':';
  if(k!="scenarios"){append_projected_json(out,v);continue;}
  auto& rows=v.array();need(rows.size()==sub.flat.size(),"flat subset shape");out+='[';
  for(size_t i=0;i<rows.size();++i){
   if(i)out+=',';out+='{';bool fr=true;
   for(const auto& [key,x]:rows[i].obj){
    if(!fr)out+=',';fr=false;out+=jq(key);out+=':';
    if(key!="events"){append_projected_json(out,x);continue;}
    need(x.array().empty(),"flat subset event placeholder");
    const auto& v=sub.flat[i];out+='[';std::array<const FlatPatchEvent*,16> order{};size_t pos=0;U count=0;
    while(pos<v.patches.size()){
     const auto tick=v.patches[pos].tick;size_t n=0;
     while(pos<v.patches.size()&&v.patches[pos].tick==tick){need(n<order.size(),"flat subset route budget");order[n++]=&v.patches[pos++];}
     std::sort(order.begin(),order.begin()+n,[](const auto* a,const auto* b){return a->route<b->route;});
     if(count++)out+=',';out+="{\"set\":{";
     for(size_t j=0;j<n;++j){if(j){need(order[j-1]->route!=order[j]->route,"flat subset duplicate route");out+=',';}const auto* event=order[j];const J* ptr=&event->value();
      if(fragments){auto it=fragments->values.find(ptr);if(it!=fragments->values.end()){out+=it->second;continue;}
       S fragment=jq(event->route)+":";append_projected_json(fragment,*ptr);out+=fragment;
       if(fragment.size()<=4*1024*1024-fragments->bytes){fragments->bytes+=fragment.size();fragments->values.emplace(ptr,std::move(fragment));}
      }else{out+=jq(event->route);out+=':';append_projected_json(out,*ptr);}}
     out+="},\"tick\":";out+=std::to_string(tick);out+='}';
    }
    need(count==v.count,"flat subset event count");out+=']';
   }
   out+='}';
  }
  out+=']';
 }
 out+='}';return out;
}
// Digest the exact legacy canonical subgroup specification without
// materializing its potentially megabyte-size fully expanded JSON body.
struct CanonicalSink{
 SHA256_CTX state{};S buffer;
 CanonicalSink(){need(SHA256_Init(&state)==1,"indexed canonical SHA init");buffer.reserve(65536);}
 void flush(){if(!buffer.empty()){need(SHA256_Update(&state,buffer.data(),buffer.size())==1,"indexed canonical SHA update");buffer.clear();}}
 void add(std::string_view v){if(v.size()>=65536){flush();need(SHA256_Update(&state,v.data(),v.size())==1,"indexed canonical SHA update");return;}if(buffer.size()+v.size()>65536)flush();buffer.append(v);}
 Digest end(){flush();Digest d{};need(SHA256_Final(d.data(),&state)==1,"indexed canonical SHA end");return d;}
};
Digest canonical_indexed_digest(const Subset& sub,const IndexedDomains& domains,ExactSnapshotFragments& fragments){
 CanonicalSink out;out.add("{");bool first=true;
 for(const auto& [k,v]:sub.cfg.obj){
  if(!first)out.add(",");first=false;out.add(jq(k));out.add(":");
  if(k!="scenarios"){out.add(canonical(v));continue;}
  const auto& rows=v.array();check_indexed_shape(sub.indexed,rows.size());out.add("[");
  for(size_t i=0;i<rows.size();++i){
   if(i)out.add(",");out.add("{");bool fr=true;
   for(const auto& [key,x]:rows[i].obj){
    if(!fr)out.add(",");fr=false;out.add(jq(key));out.add(":");
    if(key!="events"){out.add(canonical(x));continue;}
    need(x.array().empty(),"indexed subset event placeholder");out.add("[");
    const auto& v=sub.indexed.scenarios[i];U prev=NONE,count=0;bool first_route=true;unsigned last=0;
    for(const auto& e:v.records){
     if(e.tick!=prev){
      if(prev!=NONE){out.add("},\"tick\":");out.add(std::to_string(prev));out.add("},");}
      need(prev==NONE||prev<e.tick,"indexed subset event order");prev=e.tick;out.add("{\"set\":{");first_route=true;++count;
     }
     need(e.route<sub.indexed.route_names.size()&&(first_route||e.route>last),"indexed subset route ordering");last=e.route;
     if(!first_route)out.add(",");first_route=false;
     const auto& route=sub.indexed.route_names[e.route];need(sub.inputs.count(route),"indexed subset route");
     const auto& domain=domains.at(route);need(e.snapshot<domain.size(),"indexed subset snapshot");const J* ptr=&domain[e.snapshot];auto it=fragments.values.find(ptr);
     if(it!=fragments.values.end())out.add(it->second);
     else{S part=jq(route)+":";region_product_v1::append_projected_json(part,*ptr);out.add(part);
      if(part.size()<=4*1024*1024-fragments.bytes){fragments.bytes+=part.size();fragments.values.emplace(ptr,std::move(part));}}
    }
    if(prev!=NONE){out.add("},\"tick\":");out.add(std::to_string(prev));out.add("}");}
    need(count==v.count,"indexed subset event count");out.add("]");
   }
   out.add("}");
  }
  out.add("]");
 }
 out.add("}");return out.end();
}
glyph_native_direct_result run(const S& raw,const S& json,const S& top,const J& original_cfg,const std::vector<FlatScenarioEvents>* flat=nullptr,const B* input_packet=nullptr,const S& trusted_pin=""){
 original_cfg.fields({"format","components","scenarios"});
 const S format=original_cfg.at("format").text();
 const bool typed=format=="glyph.verified-native-mixed-product.typed.scenarios.v1";
 const bool compact=typed||format=="glyph.verified-native-mixed-product.reconstructible.scenarios.v1";
 need(compact||format=="glyph.verified-native-mixed-product.scenarios.v1","mixed format");
 need(typed==bool(input_packet)&&(!typed||(!flat&&trusted_pin.size()==64)),"typed mixed requires trusted root packet");
 need(!flat||(compact&&!typed),"flat mixed format");
 const auto source_pin=sha(bytes(raw)),spec_pin=sha(bytes(json));
 Digest root_input_pin{};
 std::map<S,std::vector<J>> snapshots;
 std::set<S> inputs,names,seen;auto cs=region_product_v1::product(raw,top,original_cfg.at("components"),inputs,true,typed?&snapshots:nullptr);Model m;m.parse(raw,true);
 J expanded_cfg;std::vector<FlatScenarioEvents> typed_flat;IndexedEvents root_indexed;U root_total=0;bool compact_indexed=false;
 if(typed){
  const B& bytes_=*input_packet;const auto top_pin=sha(bytes(top));
  need(bytes_.size()>=112&&S(bytes_.begin(),bytes_.begin()+8)=="GLYPMTI1","typed mixed packet identity");
  need(std::equal(source_pin.begin(),source_pin.end(),bytes_.begin()+8)&&std::equal(spec_pin.begin(),spec_pin.end(),bytes_.begin()+40)&&std::equal(top_pin.begin(),top_pin.end(),bytes_.begin()+72),"typed mixed original binding");
  root_input_pin=sha(bytes_);need(hex(root_input_pin)==trusted_pin,"typed mixed trusted pin");Reader reader{bytes_,104};
  const auto& rows=original_cfg.at("scenarios").array();need(!rows.empty()&&rows.size()<=256&&reader.get()==rows.size(),"typed mixed scenario count");
  expanded_cfg=original_cfg;root_indexed.scenarios.resize(rows.size());
  std::vector<S> ordered(inputs.begin(),inputs.end());root_indexed.route_names=ordered;std::map<S,U> counts;for(auto& c:cs)++counts[c.input];
  U total=0,expanded=0;const U allowed=(U(1)<<ordered.size())-1;
  for(size_t i=0;i<rows.size();++i){
   const auto& sc=rows[i];sc.fields({"name","ticks","initial_state","initial_input","assertions"});
   U h=sc.at("ticks").number();need(h<=100000000&&reader.get()==h,"typed mixed horizon");
   auto& dst=root_indexed.scenarios[i];dst.count=reader.get();need(dst.count<=100000&&(total+=dst.count)<=200000,"typed mixed event budget");
   U prev=0;bool first=true;
   for(U k=0;k<dst.count;++k){
    U tick=reader.get(),mask=reader.get(2);need(tick<h&&(first||prev<tick)&&mask&&!(mask&~allowed),"typed mixed order/mask");first=false;prev=tick;
    for(U rem=mask;rem;rem&=rem-1){unsigned j=std::countr_zero(rem);
     const auto& key=ordered[j];const auto& domain=snapshots.at(key);U ix=reader.get(1);
     need(ix<domain.size(),"typed mixed snapshot out of source domain");
     need((expanded+=counts.at(key))<=200000,"typed mixed expanded event budget");
     dst.records.push_back({tick,j,unsigned(ix)});
    }
   }
   expanded_cfg.obj.at("scenarios").arr[i].obj.emplace("events",arr());
  }
  need(reader.i==bytes_.size(),"typed mixed trailing bytes");root_total=total;compact_indexed=total>=128;
  if(!compact_indexed){typed_flat.resize(rows.size());for(size_t i=0;i<rows.size();++i){auto& dst=typed_flat[i];const auto& in=root_indexed.scenarios[i];dst.count=in.count;for(const auto& e:in.records){const auto& route=ordered[e.route];dst.patches.push_back({e.tick,route,J{},&snapshots.at(route)[e.snapshot]});}}flat=&typed_flat;}

 }
 const J& cfg=typed?expanded_cfg:original_cfg;
 bool region=false,affine=false;std::map<S,U> fanout;J cmap=arr();
 for(auto& c:cs){region|=c.backend=="region";affine|=c.backend=="affine";++fanout[c.input];names.insert(c.field);J v=obj();v.obj={{"field",str(c.field)},{"input_field",str(c.input)},{"function",str(c.fn)},{"backend",str(c.backend)},{"queries",c.queries}};cmap.arr.push_back(std::move(v));}
 need(region&&affine,"mixed requires numeric region and affine (finite optional; no dummy state)");
 const auto& scenarios=cfg.at("scenarios").array();need(!scenarios.empty()&&scenarios.size()<=256,"mixed scenario budget");
 U events=0,expanded=0;J rows=arr();need(!flat||flat->size()==scenarios.size(),"flat mixed scenario shape");size_t si=0;
 for(auto& sc:scenarios){
  sc.fields({"name","ticks","initial_state","initial_input","events","assertions"});S name=sc.at("name").text();U h=sc.at("ticks").number();
  need(!name.empty()&&seen.insert(name).second&&h<=100000000,"mixed scenario identity/horizon");
  sc.at("initial_state").keys(names);sc.at("assertions").keys(names);sc.at("initial_input").keys(inputs);
  for(auto& [n,v]:sc.at("initial_input").obj)need(v.kind==J::Obj,"mixed nested input");
  auto& ev=sc.at("events").array();U prev=0;bool first=true;
  auto validate=[&](const S& n,const J& v){need(fanout.count(n)&&v.kind==J::Obj&&!v.obj.empty(),"mixed event route");for(auto& [k,z]:v.obj)need(sc.at("initial_input").at(n).obj.count(k),"mixed event field");need((expanded+=fanout.at(n))<=200000,"mixed expanded event budget");};
  if(compact_indexed){need(ev.empty(),"indexed mixed metadata event placeholder");events=root_total;}else if(flat){
   const auto& f=flat->at(si);need(ev.empty()&&f.count<=100000&&(events+=f.count)<=200000,"mixed event budget");
   U counted=0;std::set<S> seen_routes;
   for(const auto& e:f.patches){
    if(first||prev!=e.tick){need(e.tick<h&&(first||prev<e.tick),"mixed event order/shape");first=false;prev=e.tick;++counted;seen_routes.clear();}
    need(seen_routes.insert(e.route).second,"flat mixed duplicate route");validate(e.route,e.value());
   }
   need(counted==f.count,"flat mixed event count/order");
  }else{
   need(ev.size()<=100000&&(events+=ev.size())<=200000,"mixed event budget");
   for(auto& e:ev){e.fields({"tick","set"});U t=e.at("tick").number();auto& patch=e.at("set");need(t<h&&(first||prev<t)&&patch.kind==J::Obj&&!patch.obj.empty(),"mixed event order/shape");first=false;prev=t;
    for(auto& [n,v]:patch.obj)validate(n,v);
   }
  }
  ++si;
  J row=obj();row.obj={{"name",str(name)},{"ticks",num(h)},{"last_state",obj()},{"observations",obj()},{"assertions",obj()}};rows.arr.push_back(std::move(row));
 }
 auto bundle=[&](const S& magic){B b=bytes(magic);add(b,source_pin);add(b,spec_pin);put(b,2);return b;};
 B plans=bundle("GLYMXPL1"),packets=bundle(typed?"GLYMXTH1":(compact?"GLYMXPH1":"GLYMXPK1")),results=bundle("GLYMXRS1");
 auto field=[](B& b,const auto& v){constexpr size_t limit=64*1024*1024;need(b.size()<=limit-8&&v.size()<=limit-8-b.size(),"mixed artifact byte budget");put(b,v.size());b.insert(b.end(),v.begin(),v.end());};
 if(typed)field(packets,root_input_pin);
 J meta=obj();meta.obj={{"function",str(top)},{"component_map",cmap}};field(plans,canonical(meta));
 bool all=true;U remaining=200000000;J subproofs=arr();const bool indexed=typed&&events>=128;need(indexed==compact_indexed,"mixed indexed dispatch");ExactSnapshotFragments fragments;
 for(bool numeric:{true,false}){
  auto sub=subset(raw,m,top,cs,cfg,numeric,compact,flat,indexed?&root_indexed:nullptr);S body;Digest child_spec_pin{};
  if(indexed)child_spec_pin=canonical_indexed_digest(sub,snapshots,fragments);
  else body=flat?canonical_flat_subset(sub):canonical(sub.cfg);
  glyph_native_direct_result r;
  if(numeric)r=region_product_v1::run(sub.source,body,sub.fn,sub.cfg,nullptr,"",flat?&sub.flat:nullptr,indexed?&snapshots:nullptr,indexed?&sub.indexed:nullptr,indexed?&child_spec_pin:nullptr);
  else{
   auto p=prepare_direct(sub.source,body,sub.fn,true,sub.cfg,true);need(p->multi!=nullptr,"mixed multi child");
   r=execute_direct(*p,sub.cfg,body,false,{}, {},false,false,remaining,nullptr,nullptr,flat?&sub.flat:nullptr,indexed?&snapshots:nullptr,indexed?&sub.indexed:nullptr);r.plan=std::move(p->plan);
  }
  J rep=JP{r.report}.parse();U charge=numeric?rep.at("charged_work").number():rep.at("diagnostics").at("stats").array().at(3).number();
  need(charge<=remaining,"mixed total work budget");remaining-=charge;need(rep.at("all_pass").kind==J::Bool&&rep.at("all_pass").flag==r.pass,"mixed child pass identity");all&=r.pass;
  auto& sr=rep.at("scenarios").array();need(sr.size()==rows.arr.size(),"mixed child result size");
  for(size_t i=0;i<sr.size();++i){auto& a=sr[i];auto& b=rows.arr[i];need(a.at("name").text()==b.at("name").text()&&a.at("ticks").number()==b.at("ticks").number(),"mixed child result identity");
   for(auto k:{"last_state","observations","assertions"}){a.at(k).keys(sub.fields);for(auto& [n,v]:a.at(k).obj)need(b.obj.at(k).obj.emplace(n,v).second,"mixed duplicate output");}
  }
  field(plans,sub.source);field(plans,r.island_source);field(plans,r.plan);field(plans,r.certificate);if(compact){auto pin=indexed?child_spec_pin:sha(bytes(body));field(packets,pin);if(numeric)field(packets,r.packet);else{auto child_pin=sha(r.packet);field(packets,child_pin);}}else{field(packets,body);field(packets,r.packet);}field(results,r.result);field(results,r.report);
  J e=obj();e.obj={{"format",str(sub.format)},{"function",str(sub.fn)},{"augmented_source_sha256",str(hex(sha(bytes(sub.source))))},{"plan_sha256",str(hex(sha(r.plan)))},{"charged_work",num(charge)}};subproofs.arr.push_back(std::move(e));
 }
 for(auto& row:rows.arr)for(auto key:{"last_state","observations","assertions"})row.at(key).keys(names);
 J out=obj();out.obj={{"format",str(typed?"glyph.native-mixed-product.typed.result.v1":(compact?"glyph.native-mixed-product.reconstructible.result.v1":"glyph.native-mixed-product.result.v1"))},{"original_source_sha256",str(hex(source_pin))},{"spec_sha256",str(hex(spec_pin))},{"function",str(top)},{"component_map",cmap},{"all_pass",boolean(all)},{"charged_work",num(200000000-remaining)},{"subproofs",std::move(subproofs)},{"scenarios",std::move(rows)}};
 if(typed)out.obj.emplace("original_input_packet_sha256",str(hex(root_input_pin)));
 glyph_native_direct_result ret;ret.plan=std::move(plans);ret.packet=std::move(packets);ret.result=std::move(results);ret.report=canonical(out)+"\n";ret.route="mixed-product";ret.pass=all;
 J cert=obj();cert.obj={{"format",str(typed?"glyph.native-mixed-product.typed.certificate.v1":(compact?"glyph.native-mixed-product.reconstructible.certificate.v1":"glyph.native-mixed-product.certificate.v1"))},{"source_sha256",str(hex(source_pin))},{"spec_sha256",str(hex(spec_pin))},{"function",str(top)},{"component_map",std::move(cmap)},{"charged_work",num(200000000-remaining)},{"plan_sha256",str(hex(sha(ret.plan)))},{"packet_sha256",str(hex(sha(ret.packet)))},{"result_sha256",str(hex(sha(ret.result)))},{"report_sha256",str(hex(sha(bytes(ret.report))))},{"scope",str(typed?"pure independent numeric plus finite/GF(2) product; original metadata and trusted typed packet required to reconstruct exact subgroup packets; deterministic subsource projection; not machine-code proof":(compact?"pure independent numeric plus finite/GF(2) product; original spec required to reconstruct exact subgroup packets; deterministic subsource projection; not machine-code proof":"pure independent numeric plus finite/GF(2) product; deterministic subsource projection; not machine-code proof"))}};
 if(typed)cert.obj.emplace("original_input_packet_sha256",str(hex(root_input_pin)));
 ret.certificate=canonical(cert)+"\n";need(ret.report.size()<=64*1024*1024&&ret.certificate.size()<=64*1024*1024,"mixed result byte budget");return ret;
}
}
