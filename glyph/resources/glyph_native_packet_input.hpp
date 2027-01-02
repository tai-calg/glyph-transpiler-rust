// Read-only source-bound binary scenario input: the caller explicitly pins
// the exact bytes. Every event/value remains checked by the resident engine.
// The small JSON sidecar carries the observation contract, names and
// assertions, never a second lossy/duplicated description of the input.
void skip_packet(Reader& r,size_t n){need(r.i<=r.b.size()&&n<=r.b.size()-r.i,"packet truncated");r.i+=n;}
void metadata_horizons(const J& cfg,const std::vector<U>& hs){
 const auto& s=cfg.at("scenarios").array();need(!s.empty()&&s.size()==hs.size()&&s.size()<=256,"packet scenario count");
 std::set<S> names;for(unsigned j=0;j<s.size();++j){s[j].fields({"name","ticks","assertions"});S name=s[j].at("name").text();need(!name.empty()&&names.insert(name).second&&s[j].at("ticks").number()==hs[j],"packet scenario identity/horizon");}
}
B pinned_packet(const S& path,const S& pin,size_t max,S& hash){
 std::ifstream f(path,std::ios::binary|std::ios::ate);need(bool(f),"cannot read packet");
 auto n=f.tellg();need(n>=0&&U(n)<=max,"packet file budget");B b(static_cast<size_t>(n));f.seekg(0);
 need(bool(f.read(reinterpret_cast<char*>(b.data()),n))&&f.peek()==EOF,"packet read length");
 hash=hex(sha(b));need(hash==pin,"packet SHA256 mismatch");return b;
}
std::vector<U> multi_packet_horizons(const Compiler& c,const B& b,Digest fp,const J& cfg){
 need(b.size()>=40&&std::equal(fp.begin(),fp.end(),b.begin()),"packet proof identity");Reader r{b,32};U n=r.get();need(n>=1&&n<=256,"batch count");
 std::vector<U> hs;U total=0,events=0;for(unsigned j=0;j<n;++j){
  U t=r.get(),count=r.get();need(t<=100000000&&count<=100000&&count<=200000-events&&t<=25600000000ULL-total,"packet logical/event budget");total+=t;events+=count;hs.push_back(t);
  size_t root=c.roots.size(),data=c.data.size(),snap=root+c.eb;
  skip_packet(r,root+8*data+snap+size_t(count)*(4+snap));
 }
 need(r.i==b.size(),"packet trailing bytes");metadata_horizons(cfg,hs);
 for(auto& s:cfg.at("scenarios").array())s.at("assertions").keys(field_names(c.top_state));
 return hs;
}
std::vector<U> region_packet_horizons(const RegionProof& p,const B& b,Digest fp,const J& cfg){
 need(b.size()>=48&&S(b.begin(),b.begin()+8)=="GLYMBAI1"&&std::equal(fp.begin(),fp.end(),b.begin()+8),"packet batch identity");
 Reader r{b,40};U n=r.get();need(n>=1&&n<=256,"region batch count");std::vector<U> hs;U total_events=0;
 bool periodic=cfg.at("format").text()=="glyph.verified-region.periodic.v1";
 for(unsigned j=0;j<n;++j){
  U length=r.get();size_t begin=r.i;need(length<=1001000&&length<=b.size()-r.i&&length>=60+8*p.n,"packet item length");
  S kind(b.begin()+r.i,b.begin()+r.i+8);need(kind==(periodic?"GLYMRPT1":"GLYMREG1"),"packet item contract");r.i+=8;
  need(std::equal(fp.begin(),fp.end(),b.begin()+r.i),"packet item identity");r.i+=32;
  U ticks=r.get(),events=r.get();need(ticks<=100000000&&events<=(periodic?64:100000),"packet item bounds");
  if(!periodic){need(events<=200000-total_events,"packet batch event budget");total_events+=events;}
  U expected=60+8*p.n+10*events+(periodic?8:0);need(length==expected,"packet item wire length");
  hs.push_back(ticks);skip_packet(r,size_t(length)-(r.i-begin));need(r.i==begin+length,"item end");
 }
 need(r.i==b.size(),"packet trailing bytes");metadata_horizons(cfg,hs);return hs;
}
J packet_sidecar(J side){
 side.fields({"format","contract","scenarios"});need(side.at("format").text()=="glyph.verified-native-packet.scenarios.v1","packet sidecar format");
 J c=side.at("contract");S f=c.at("format").text();
 if(f=="glyph.verified-multi-control.scenarios.v1")c.fields({"format","components"});
 else{need(f=="glyph.verified-region.scenarios.v1"||f=="glyph.verified-region.periodic.v1","packet route");if(c.obj.count("queries"))c.fields({"format","queries"});else c.fields({"format"});}
 c.obj.emplace("scenarios",std::move(side.obj.at("scenarios")));return c;
}
