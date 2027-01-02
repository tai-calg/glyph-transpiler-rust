// Restricted explicit pure-island projection. This is deliberately NOT a
// whole-system implementation or a parser for arbitrary Glyph. The source
// surface is closed: only explicit simple types/functions, external signatures,
// entry/source/sink boundaries, and a narrow temporal observation syntax.
// Preserve original declaration bytes; independently reconstruct the full
// compiler's AST closure to validate scope and binding.
struct NativeIsland {
 S source; std::vector<S> selected; std::optional<Model> model;
};
struct IslandBlock {
 enum Kind {Pure,Effect,System,Temporal} kind; S name,text; unsigned line;
};
struct IslandEffect {Fields params; S result;};
struct IslandSystem {S name,entry;std::map<S,S> roles;};
struct IslandTemporal {S name,type,field;};
NativeIsland native_island(const S& raw,const S& function,bool numeric,bool project_model) {
 need(!raw.empty()&&raw.size()<=512*1024,"island source size");
 for(unsigned char ch:raw)need(ch=='\n'||(ch>=32&&ch<127),"island ASCII LF only");
 std::vector<IslandBlock> blocks;std::istringstream in(raw);S line;unsigned lineno=0;
 for(;std::getline(in,line);){
  need(++lineno<=8192&&line.size()<=16384,"island line budget");
  if(trim(line).empty())continue;
  need(line.find("__glyph_")==S::npos&&line.find('#')==S::npos,"island macro/comment not admitted");
  if(line[0]==' '){
   need(!blocks.empty()&&(blocks.back().kind==IslandBlock::System||
      (blocks.back().kind==IslandBlock::Pure&&blocks.back().text[0]=='>')),"unattached island line");
   blocks.back().text+=line+"\n";continue;
  }
  IslandBlock b; b.line=lineno;b.text=line+"\n";
  if(line[0]=='*'||line[0]=='+'||line[0]=='>'){
   b.kind=IslandBlock::Pure;SP p(line,true);p.expect(S(1,line[0]));b.name=p.named();
  }else if(line[0]=='!'){
   b.kind=IslandBlock::Effect;SP p(line,true);p.expect("!");b.name=p.named();
  }else if(line.starts_with("ext ")){
   b.kind=IslandBlock::Effect;SP p(line,true);p.expect("ext");b.name=p.named();
  }else if(line.starts_with("system ")){
   b.kind=IslandBlock::System;SP p(line,true);p.expect("system");b.name=p.named();p.finish();
  }else if(line[0]=='?'){
   b.kind=IslandBlock::Temporal;
   auto k=line.find('(');need(k!=S::npos&&k>1,"temporal signature");b.name=trim(line.substr(1,k-1));name_ok(b.name);
  }else fail("unsupported original source declaration");
  blocks.push_back(std::move(b));need(blocks.size()<=2048,"island declarations budget");
 }
 S all;std::set<S> seen;std::map<S,IslandEffect> effects;std::set<S> effect_names,external_names;std::vector<IslandSystem> systems;std::vector<IslandTemporal> temporal;
 for(auto& b:blocks){
  need(seen.insert(b.name).second,"duplicate original declaration");
  if(b.kind==IslandBlock::Pure){all+=b.text;continue;}
  if(b.kind==IslandBlock::Effect){
   SP p(trim(b.text.substr(0,b.text.size()-1)),true);need(p.take("!")||p.take("ext"),"effect signature");need(p.named()==b.name,"effect name");
   // External signatures only; no inline implementation or executable effect.
   auto fields=parse_fields(p);p.expect(":");S ty=p.type();p.finish();effects.emplace(b.name,IslandEffect{std::move(fields),ty});if(b.text.starts_with("ext "))external_names.insert(b.name);else effect_names.insert(b.name);
  }else if(b.kind==IslandBlock::System){
   std::istringstream lines(b.text);S l;std::getline(lines,l);IslandSystem s;s.name=b.name;
   while(std::getline(lines,l)){need(!l.empty()&&l[0]==' ',"system indentation");SP p(trim(l));S role=p.named(),name=p.named();p.finish();need(role=="entry"||role=="source"||role=="sink","unsupported system boundary");
    need(s.roles.emplace(name,role).second,"duplicate system boundary");if(role=="entry"){need(s.entry.empty(),"multiple system entries");s.entry=name;}}
   need(!s.entry.empty(),"missing system entry");systems.push_back(std::move(s));
  }else{
   // One compact temporal monitor, kept explicitly outside the projection.
   // Do not silently skip arbitrary expressions or unknown syntax.
   S l=trim(b.text.substr(0,b.text.size()-1));auto e=l.find('=');need(e!=S::npos,"temporal equality");S lhs=trim(l.substr(0,e)),rhs=trim(l.substr(e+1));
   SP p(lhs.substr(1));need(p.named()==b.name,"temporal name");p.expect("(");p.expect("*");S ty=p.type();p.expect(")");p.finish();
   need(rhs.starts_with("@A ")||rhs.starts_with("@E "),"unsupported temporal formula");S f=trim(rhs.substr(3));name_ok(f);temporal.push_back({b.name,ty,f});
  }
 }
 Model m;m.parse(all,true);
 for(auto& b:blocks)if(b.kind!=IslandBlock::Pure)m.global(b.name);
 auto known_type=[&](const S& t){return t=="bool"||unsigned_type(t)||m.types.count(t);};
 for(auto& [name,e]:effects){
  need(known_type(e.result),"effect result type");for(auto& [n,t]:e.params)need(known_type(t)&&!m.globals.count(n),"effect parameter type/shadow");
 }
 for(auto& s:systems){
  std::set<S> declared_ext,declared_sink,reached_ext,reached_sink,visited,active_fn;
  for(auto& [n,role]:s.roles){
   if(role=="entry")need(m.functions.count(n),"unknown system entry");
   else if(role=="source"){need(external_names.count(n),"source is not ext");declared_ext.insert(n);}
   else{need(effect_names.count(n),"sink is not effect");declared_sink.insert(n);}
  }
  auto visit_system=[&](auto&& self,const S& n,unsigned depth)->void{
   need(depth<=64&&!active_fn.count(n),"system recursive function/depth");if(visited.count(n))return;
   if(external_names.count(n)){reached_ext.insert(n);return;}
   if(effect_names.count(n)){reached_sink.insert(n);return;}
   if(m.types.count(n)&&!m.ty(n).sum)return;
   need(m.functions.count(n),"unknown system callable");active_fn.insert(n);
   auto expr=[&](auto&& walk,const E& e,unsigned d)->void{
    need(d<=96,"system expression depth");if(e.kind==E::Call)self(self,e.text,depth+1);
    for(auto& a:e.args)walk(walk,a,d+1);
   };
   for(auto& b:m.fn(n).branches){if(b.guard)expr(expr,*b.guard,0);expr(expr,b.value,0);}
   active_fn.erase(n);visited.insert(n);
  };
  visit_system(visit_system,s.entry,0);
  need(declared_ext==reached_ext&&declared_sink==reached_sink,"system boundary reachability mismatch");
 }
 for(auto& t:temporal){auto& f=m.product(t.type);need(f[field_index(f,t.field)].second=="bool","temporal Boolean field");}
 // All explicit function signatures must resolve, even outside the closure.
 for(auto& [n,f]:m.functions){need(known_type(f.result),"unknown original result type");for(auto& [p,t]:f.params)need(known_type(t)&&!m.globals.count(p),"unknown/shadowed original parameter");}
 // Validate every admitted function body's local static types, including
 // unselected call sites. Their arithmetic safety/temporal/effect behavior
 // remains explicitly outside the pure proof.
 U type_work=0;auto infer=[&](auto&& self,const E& e,const std::map<S,S>& locals,const S& expected,unsigned depth)->S{
  need(depth<=96&&++type_work<=2000000,"island type expression budget"); S t;
  auto recurse=[&](const E& a,const S& want=""){return self(self,a,locals,want,depth+1);};
  switch(e.kind){
   case E::Number:{
    need(unsigned_type(expected),"ambiguous unsigned literal");
    U max=expected=="u8"?UINT8_MAX:expected=="u16"?UINT16_MAX:expected=="u32"?UINT32_MAX:UINT64_MAX;
    (void)literal(e,max);t=expected;break;
   }
   case E::Name:
    if(e.text=="true"||e.text=="false")t="bool";
    else if(locals.count(e.text))t=locals.at(e.text);
    else if(m.variants.count(e.text))t=m.variants.at(e.text).first;
    else fail("unbound original variable");
    break;
   case E::Field:{auto& fields=m.product(recurse(e.args.at(0)));t=fields[field_index(fields,e.text)].second;break;}
   case E::Call:{
    need(!locals.count(e.text),"shadowed original call");Fields f;
    if(m.types.count(e.text)&&!m.ty(e.text).sum){t=e.text;f=m.product(t);}
    else if(m.functions.count(e.text)){auto& g=m.fn(e.text);t=g.result;f=g.params;}
    else if(effects.count(e.text)){auto& g=effects.at(e.text);t=g.result;f=g.params;}
    else fail("unknown original call");
    need(f.size()==e.args.size(),"original call arity");for(unsigned j=0;j<f.size();++j)recurse(e.args[j],f[j].second);break;
   }
   case E::Not:recurse(e.args.at(0),"bool");t="bool";break;
   case E::And:case E::Or:recurse(e.args.at(0),"bool");recurse(e.args.at(1),"bool");t="bool";break;
   case E::Eq:case E::Ne:case E::Lt:case E::Le:case E::Gt:case E::Ge:case E::Add:case E::Sub:{
    bool arithmetic=e.kind==E::Add||e.kind==E::Sub, equality=e.kind==E::Eq||e.kind==E::Ne;
    S z;
    if(arithmetic&&!expected.empty()){z=expected;recurse(e.args.at(0),z);recurse(e.args.at(1),z);}
    else if(e.args.at(0).kind!=E::Number){z=recurse(e.args[0]);recurse(e.args[1],z);}
    else if(e.args.at(1).kind!=E::Number){z=recurse(e.args[1]);recurse(e.args[0],z);}
    else fail("ambiguous original arithmetic/comparison");
    need(unsigned_type(z)||(equality&&m.scalar(z)),"unsupported original operand type");
    t=arithmetic?z:"bool";break;
   }
  }
  need(expected.empty()||t==expected,"original static type mismatch");return t;
 };
 for(auto& [n,f]:m.functions){
  std::map<S,S> loc;for(auto& [p,t]:f.params)need(loc.emplace(p,t).second,"duplicate original parameter");
  for(auto& b:f.branches){if(b.guard)infer(infer,*b.guard,loc,"bool",0);infer(infer,b.value,loc,f.result,0);}
 }
 std::set<S> used_types,used_fn,active;
 auto type=[&](auto&& self,const S& t,unsigned depth)->void{
  need(depth<=96,"island type depth");if(t=="bool"||(numeric&&unsigned_type(t)))return;
  need(m.types.count(t),"island unsupported type");if(!used_types.insert(t).second)return;
  for(auto& [n,ty]:m.ty(t).fields)self(self,ty,depth+1);
 };
 auto visit=[&](auto&& self,const S& n,unsigned depth)->void{
  need(depth<=64&&!active.count(n),"recursive island call/depth");if(used_fn.count(n))return;
  need(m.functions.count(n),"island reaches external/unknown function");active.insert(n);auto& f=m.fn(n);std::set<S> params;
  for(auto& [p,t]:f.params){need(!m.globals.count(p)&&params.insert(p).second,"island parameter shadow");type(type,t,0);}
  type(type,f.result,0);
  auto expr=[&](auto&& walk,const E& e,unsigned d)->void{
   need(d<=96,"island expression depth");
   if(e.kind==E::Name){
    if(e.text=="true"||e.text=="false"||params.count(e.text))return;
    need(m.variants.count(e.text),"island unbound variable");type(type,m.variants.at(e.text).first,0);
   }else if(e.kind==E::Number){need(numeric,"numeric outside Boolean island");}
   else if(e.kind==E::Call){
    need(!params.count(e.text),"island dynamic call");
    if(m.functions.count(e.text))self(self,e.text,depth+1);
    else {need(m.types.count(e.text)&&!m.ty(e.text).sum,"island effect/unknown constructor");type(type,e.text,0);}
   }else if(e.kind==E::Add||e.kind==E::Sub||e.kind==E::Lt||e.kind==E::Le||e.kind==E::Gt||e.kind==E::Ge){need(numeric,"numeric outside Boolean island");}
   for(auto& a:e.args)walk(walk,a,d+1);
  };
  for(auto& b:f.branches){if(b.guard)expr(expr,*b.guard,0);expr(expr,b.value,0);}
  active.erase(n);used_fn.insert(n);
 };
 visit(visit,function,0);
 NativeIsland result;for(auto& b:blocks)if(used_types.count(b.name)||used_fn.count(b.name)){need(b.kind==IslandBlock::Pure,"island closure type");result.selected.push_back(b.name);result.source+=b.text;}
 need(!result.source.empty(),"empty island");
 // The original parser admitted every declaration and validated all types,
 // then the closure walk visited ALL selected bodies/signatures and rejected
 // effects, recursion, unresolved names and (for nonnumeric explicit routes)
 // numeric types and numeric AST operators. Only these admitted nodes may
 // be transferred. Their exact declaration bytes remain the identity.
 // Auto routing is intentionally excluded: it may change grammar after
 // discovering the island, so that route keeps the old fresh parse.
 if(project_model){
  result.model.emplace();auto& p=*result.model;
  for(auto& n:used_types){
   auto node=m.types.extract(n);need(!node.empty(),"projected island type");p.globals.insert(n);
   if(node.mapped().sum)for(auto& v:node.mapped().variants){
    auto variant=m.variants.extract(v);need(!variant.empty(),"projected island variant");p.globals.insert(v);p.variants.insert(std::move(variant));
   }
   p.types.insert(std::move(node));
  }
  for(auto& n:used_fn){auto node=m.functions.extract(n);need(!node.empty(),"projected island function");p.globals.insert(n);p.functions.insert(std::move(node));}
 }
 return result;
}
Digest bind_island(B& plan,const Digest& original,const Digest& island,Digest base){
 need(plan.size()>=112,"island plan header");need(std::equal(island.begin(),island.end(),plan.begin()+40)&&std::equal(island.begin(),island.end(),plan.begin()+72)&&std::equal(base.begin(),base.end(),plan.begin()+8),"island plan binding");
 B id=bytes("glyph.native-island.v1");add(id,original);add(id,island);add(id,base);auto bound=sha(id);
 std::copy(bound.begin(),bound.end(),plan.begin()+8);std::copy(original.begin(),original.end(),plan.begin()+72);return bound;
}
S names_json(const std::vector<S>& names){S s="[";for(auto& n:names){if(s.size()>1)s+=",";s+=jq(n);}return s+"]";}
