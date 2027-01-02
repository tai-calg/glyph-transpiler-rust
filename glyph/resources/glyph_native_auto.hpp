// Auto portfolio resolves a source-shaped observation contract without
// inventing any observation or silently downgrading a failed proof.
// The resolved config feeds exactly the existing typed proof backends.
J jstr(S s){J j;j.kind=J::Str;j.str=std::move(s);return j;}
J auto_resolve(const S& raw,const S& function,J requested){
 requested.fields({"format","observations","scenarios"});
 need(requested.at("format").text()=="glyph.verified-auto.scenarios.v1","auto format");
 const J& obs=requested.at("observations");const auto& sc=requested.at("scenarios").array();
 need(!sc.empty()&&sc.size()<=256,"auto scenarios");
 Model m;m.parse(raw,true,true);auto& f=m.fn(function);
 need(f.params.size()==2&&f.params[0].second==f.result,"auto state-return signature");
 auto& st=m.product(f.result);need(!st.empty(),"auto state product");
 bool numeric=m.types.count(st[0].second)&&m.ty(st[0].second).sum&&
              std::all_of(st.begin()+1,st.end(),[](const auto& x){return unsigned_type(x.second);});
 J resolved;resolved.kind=J::Obj;
 if(numeric){
  obs.fields({"queries"});bool periodic=sc.front().kind==J::Obj&&sc.front().obj.count("spans");
  for(auto& x:sc)need(x.kind==J::Obj&&bool(x.obj.count("spans"))==periodic,"mixed periodic and event scenarios not supported");
  resolved.obj.emplace("format",jstr(periodic?"glyph.verified-region.periodic.v1":"glyph.verified-region.scenarios.v1"));
  resolved.obj.emplace("queries",obs.at("queries"));
 }else{
  need(std::all_of(st.begin(),st.end(),[&](const auto& x){return m.types.count(x.second)&&!m.ty(x.second).sum;}),"no eligible source-shaped backend");
  obs.fields({"components"});const J& components=obs.at("components");components.keys(field_names(st));
  need(f.branches.size()==1&&!f.branches[0].guard,"auto direct composition only");const E& e=f.branches[0].value;
  need(e.kind==E::Call&&e.text==f.result&&e.args.size()==st.size(),"auto top exact constructor");
  J result;result.kind=J::Obj;
  for(unsigned i=0;i<st.size();++i){
   auto& child=e.args[i];need(child.kind==E::Call&&child.args.size()==2&&m.functions.count(child.text),"auto direct child call");
   auto& fn=m.fn(child.text);need(fn.params.size()==2&&fn.result==st[i].second&&fn.params[0].second==st[i].second&&is_path(child.args[0],f.params[0].first,st[i].first),"auto child old state");
   auto& arg=child.args[1];bool held=arg.kind==E::Field&&arg.args[0].kind==E::Name&&arg.args[0].text==f.params[1].first;
   bool wires=arg.kind==E::Call&&arg.text==fn.params[1].second&&m.types.count(arg.text)&&!m.ty(arg.text).sum;
   need(held!=wires,"undetermined component source dependency");
   J c=components.at(st[i].first);c.fields({"queries"});
   bool affine=wires;
   if(held){
    // The observation contract determines finite-pair versus parity
    // semantics. With no queries, retain finite for bounded small state,
    // but choose affine when flat Boolean cardinality exceeds 256.
    auto& child_state=m.product(fn.result);auto& child_input=m.product(fn.params[1].second);
    bool flat=!child_state.empty()&&child_state.size()<=63&&!child_input.empty()&&child_input.size()<=6&&
      std::all_of(child_state.begin(),child_state.end(),[](const auto& z){return z.second=="bool";})&&
      std::all_of(child_input.begin(),child_input.end(),[](const auto& z){return z.second=="bool";});
    bool parity=false,pair=false;
    for(auto& q:c.at("queries").array()){
     need(q.kind==J::Obj,"auto query shape");parity|=q.obj.count("fields")!=0;pair|=q.obj.count("terms")!=0;
    }
    need(!(parity&&pair),"mixed observation families for held child");
    affine=flat&&!pair&&(parity||child_state.size()>8);
   }
   c.obj.emplace("backend",jstr(affine?"affine":"finite"));
   result.obj.emplace(st[i].first,std::move(c));
  }
  resolved.obj.emplace("format",jstr("glyph.verified-multi-control.scenarios.v1"));resolved.obj.emplace("components",std::move(result));
 }
 resolved.obj.emplace("scenarios",std::move(requested.obj.at("scenarios")));return resolved;
}
