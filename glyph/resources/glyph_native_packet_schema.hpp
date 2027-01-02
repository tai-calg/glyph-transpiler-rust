// The ordered wire layout is derived only from the proved typed source.
S schema_fields(const Model& m,const Fields& fields){
 S out="[";bool first=true;for(auto& [name,type]:fields){
  S domain=type=="bool"?"[false,true]":names_json(m.ty(type).variants);
  append_item(out,first,"{\"name\":"+jq(name)+",\"domain\":"+domain+"}");
 }return out+"]";
}
S schema_multi(const Compiler& c){
 S roots="[",data="[",ext="[",inputs="[";bool fr=true,fd=true,fe=true,fi=true;
 for(const auto& r:c.roots)append_item(roots,fr,"{\"field\":"+jq(r.field)+",\"input_field\":"+jq(r.input_field)+",\"state_fields\":"+schema_fields(c.m,r.st)+",\"input_fields\":"+schema_fields(c.m,r.in)+"}");
 for(const auto& d:c.data){std::vector<S> bits;for(auto& [k,t]:d.st)bits.push_back(k);append_item(data,fd,"{\"field\":"+jq(d.field)+",\"state_bits\":"+names_json(bits)+"}");}
 for(const auto& [k,f]:c.ext)append_item(ext,fe,"["+jq(k)+","+jq(f)+"]");
 for(const auto& [k,t]:c.top_input)append_item(inputs,fi,"{\"field\":"+jq(k)+",\"fields\":"+schema_fields(c.m,c.m.product(t))+"}");
 return ",\"roots\":"+roots+"],\"affine_children\":"+data+"],\"external_bits\":"+ext+"],\"external_bytes\":"+std::to_string(c.eb)+",\"input_products\":"+inputs+"]";
}
S schema_region(const RegionProof& r){
 S counters="[";bool f=true;
 for(unsigned j=0;j<r.n;++j)append_item(counters,f,"{\"name\":"+jq(r.st[j+1].first)+",\"maximum\":"+std::to_string(r.maxima[j])+"}");
 return ",\"mode_field\":"+jq(r.mode_key)+",\"modes\":"+names_json(r.modes)+",\"counters\":"+counters+"],\"input_fields\":"+schema_fields(r.m,r.ins);
}
