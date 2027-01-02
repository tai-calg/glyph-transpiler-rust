// Generic linked proof+result compiler. Pure standalone only; no output
// executable or template pin is claimed. Runtime linked at generic build.
#define GLYPH_NATIVE_REGION_LIBRARY
#include "glyph_native_region_frontend.cpp"
#include "glyph_native_island.hpp"
#include "glyph_native_auto.hpp"
#include "glyph_native_packet_input.hpp"
#include "glyph_native_packet_schema.hpp"
#include "glyph_native_direct_api.h"
#include <memory>
#include <cstring>
extern "C" unsigned glyph_region_resident_abi();
extern "C" void* glyph_region_create(const U*,size_t,const uint8_t*,char*,size_t);
extern "C" void glyph_region_destroy(void*);
extern "C" int glyph_region_run_detailed(const void*,const char*,size_t,unsigned,U,char*,size_t,size_t*,U*,U*,size_t,char*,size_t);
extern "C" int glyph_multi_run_stats(int,const U*,size_t,const void*,const void*,size_t,void*,size_t,U*,U);
extern "C" int glyph_multi_shared_run_stats(int,const U*,size_t,const void*,const void*,size_t,void*,size_t,U*,U);

extern "C" void* glyph_multi_prepared_create(const U*,size_t,const void*);
extern "C" void glyph_multi_prepared_destroy(void*);
extern "C" int glyph_multi_prepared_run(void*,const void*,size_t,void*,size_t,U*,U);
extern "C" int glyph_multi_prepared_memo_stats(void*,U*,size_t);
extern "C" int glyph_multi_prepared_short_memo_stats(void*,U*,size_t);
extern "C" void* glyph_multi_shared_prepared_create(const U*,size_t,const void*);
extern "C" void glyph_multi_shared_prepared_destroy(void*);
extern "C" int glyph_multi_shared_prepared_run(void*,const void*,size_t,void*,size_t,U*,U);
extern "C" int glyph_multi_shared_prepared_memo_stats(void*,U*,size_t);
extern "C" int glyph_multi_shared_prepared_short_memo_stats(void*,U*,size_t);
struct MultiHandle{
 void* p=nullptr;bool share=false;
 ~MultiHandle(){if(p)(share?glyph_multi_shared_prepared_destroy:glyph_multi_prepared_destroy)(p);}
};
struct RegionHandle{void* p;~RegionHandle(){if(p)glyph_region_destroy(p);}};
S array_json(U* a,size_t n){S s="[";for(size_t i=0;i<n;++i){if(i)s+=",";s+=std::to_string(a[i]);}return s+"]";}
struct glyph_native_direct_result{
 B plan,packet,result;S certificate,report,island_source,resolved_contract,route;bool pass=false;
};
// A handle owns the exact proved source/observation plan. No files or
// caller-owned mutable source/contract references survive preparation.
struct glyph_native_direct_prepared{
 Digest fp{}; B plan; S route,contract,proof,certificate,island_source,resolved_contract,packet_schema;
 std::unique_ptr<Compiler> multi;std::unique_ptr<RegionProof> region;
 RegionHandle region_handle{nullptr};MultiHandle multi_handle;bool region_periodic=false;
};
#include "glyph_native_numeric_packet.hpp"
#include "glyph_native_observation_packet.hpp"
static S direct_contract(const J& cfg){
 J c;c.kind=J::Obj;c.obj.emplace("format",cfg.at("format"));
 if(cfg.obj.count("components"))c.obj.emplace("components",cfg.at("components"));
 else if(cfg.obj.count("queries"))c.obj.emplace("queries",cfg.at("queries"));
 else{J empty;empty.kind=J::Arr;c.obj.emplace("queries",std::move(empty));}
 return canonical(c);
}
#include "glyph_native_assertion_plan.hpp"
static std::unique_ptr<glyph_native_direct_prepared> prepare_direct(S raw,const S& json,const S& fn,bool island,J& cfg,bool allow_auto,bool lean=false){
 auto p=std::make_unique<glyph_native_direct_prepared>();
 S format=cfg.at("format").text();
 bool automatic=format=="glyph.verified-auto.scenarios.v1";
 Digest original{};if(island||!lean)original=sha(bytes(raw));NativeIsland selection;if(island){selection=native_island(raw,fn,format!="glyph.verified-multi-control.scenarios.v1",!automatic);raw=selection.source;}
 S resolved_contract,requested_hash;
 if(automatic){
  need(allow_auto,"prepare requires an explicit resolved observation contract");
  requested_hash=hex(sha(bytes(json)));cfg=auto_resolve(raw,fn,std::move(cfg));format=cfg.at("format").text();
  resolved_contract=direct_contract(cfg);
 }
 Digest src=sha(bytes(raw));Digest& fp=p->fp;S proof;
 if(format=="glyph.verified-multi-control.scenarios.v1"){
  cfg.fields({"format","components","scenarios"});p->multi=std::make_unique<Compiler>(fn);auto& c=*p->multi;
  if(selection.model)c.m=std::move(*selection.model);else c.m.parse(raw,false,true);c.discover(cfg.at("components"));c.prove();c.encode_plan();p->plan=c.plan(src,cfg.at("components"),fp,!lean||island);if(island)fp=bind_island(p->plan,original,src,fp);
  bool share=c.reused_actions!=0;p->route="finite-affine";
  if(!allow_auto){
   p->multi_handle.share=share;
   p->multi_handle.p=(share?glyph_multi_shared_prepared_create:glyph_multi_prepared_create)(c.words.data(),c.words.size(),fp.data());
   need(p->multi_handle.p,"prepared multi structure validation");
  }
   if(!lean)proof="{\"format\":\"glyph.native-standalone-multi.v1\",\"function\":"+jq(fn)+",\"observation_contract\":"+canonical(cfg.at("components"))+",\"finite_table_rows\":"+std::to_string(c.proof_rows)+",\"exhaustive_affine_input_modes\":"+std::to_string(c.proof_modes)+",\"symbolic_nodes_evaluated\":"+std::to_string(c.proof_work)+",\"reused_finite_rows\":"+std::to_string(c.reused_rows)+",\"reused_affine_input_modes\":"+std::to_string(c.reused_modes)+",\"reused_wire_action_rows\":"+std::to_string(c.reused_actions)+",\"runtime_portfolio\":"+jq(share?"exact-shared-affine":"unchanged-baseline-affine");
 }else{
  need(format=="glyph.verified-region.periodic.v1"||format=="glyph.verified-region.scenarios.v1","unsupported direct scenario contract");J qs;
  if(cfg.kind==J::Obj&&cfg.obj.count("queries")){cfg.fields({"format","queries","scenarios"});qs=cfg.at("queries");}else{cfg.fields({"format","scenarios"});qs.kind=J::Arr;}
  p->region_periodic=format=="glyph.verified-region.periodic.v1";p->region=std::make_unique<RegionProof>();auto& r=*p->region;
  if(selection.model){r.m=std::move(*selection.model);r.discover_model(fn);}else r.discover(raw,fn);r.add_queries(qs);r.prove();p->plan=r.plan(src,qs,fp,!lean||island);if(island)fp=bind_island(p->plan,original,src,fp);
  need(glyph_region_resident_abi()==1,"region runtime ABI");std::array<char,256> err{};
  p->region_handle.p=glyph_region_create(r.words.data(),r.words.size(),fp.data(),err.data(),err.size());need(p->region_handle.p,"region structure validation");
  p->route=r.relations.empty()?"unsigned-region":"relational-region";
   if(!lean)proof="{\"format\":\"glyph.native-standalone-region.v1\",\"function\":"+jq(fn)+",\"queries\":"+canonical(qs)+",\"feasible_cells\":"+std::to_string(r.cells)+",\"empty_cells\":"+std::to_string(r.empty);
 }
  if(!lean){proof+=",\"scope\":"+jq(island?"explicit closed pure island only, excluded system/effect/temporal behavior not executed or proved":"pure standalone source, linked native runtime, not machine-code proof")+",\"source_sha256\":"+jq(hex(src))+",\"plan_sha256\":"+jq(hex(sha(p->plan)))+",\"fingerprint_hex\":"+jq(hex(fp));if(island)proof+=",\"original_raw_sha256\":"+jq(hex(original))+",\"selected_declarations\":"+names_json(selection.selected)+",\"island_binding\":\"glyph.native-island.v1\"";if(automatic)proof+=",\"requested_spec_sha256\":"+jq(requested_hash)+",\"resolved_observation_contract\":"+resolved_contract+",\"selection\":\"source-typed-portfolio-v1\"";
 p->proof=std::move(proof);}if(!allow_auto){p->contract=direct_contract(cfg);if(!lean){
 p->certificate=p->proof+",\"source_proof_prepared\":true,\"prepared_contract\":"+p->contract+"}\n";
  p->packet_schema="{\"format\":\"glyph.native-direct.packet-schema.v1\",\"fingerprint_hex\":"+jq(hex(fp))+",\"route\":"+jq(p->route)+",\"contract\":"+p->contract+
    (p->multi?schema_multi(*p->multi):schema_region(*p->region))+"}\n";
 }}
 if(lean)B().swap(p->plan);
 if(island)p->island_source=std::move(selection.source);
 if(automatic)p->resolved_contract=std::move(resolved_contract)+"\n";
 return p;
}
static glyph_native_direct_result execute_direct(const glyph_native_direct_prepared& p,const J& cfg,const S& json,bool binary,B packet_data,S input_hash,bool prepared,bool compact=false,U work_budget=200000000,const ProjectedRegionBatches* views=nullptr,const TypedRegionBatches* typed_views=nullptr,const std::vector<FlatScenarioEvents>* flat_multi=nullptr,const IndexedDomains* multi_domains=nullptr,const IndexedEvents* multi_indexed=nullptr){
 // The proof only covers the exact original contract; scenario metadata
 // may vary, but never reinterprets a packet or its observation semantics.
 need((!views&&!typed_views)||(!binary&&!p.multi&&!(views&&typed_views)),"projected region exclusive input");
 need(!flat_multi||(!binary&&p.multi&&!views&&!typed_views),"flat multi exclusive input");need(!multi_domains||flat_multi||multi_indexed,"indexed multi internal view");need(!multi_indexed||(!binary&&p.multi&&!views&&!typed_views&&!flat_multi&&multi_domains),"indexed multi exclusive input");
 if(prepared)need(direct_contract(cfg)==p.contract,"prepared contract mismatch");
 Digest fp=p.fp;B input,out,assertions;S rows,stats_json,route=p.route;bool pass=false;std::vector<U> hs;
 if(p.multi){
  const auto& c=*p.multi;
  if(binary){need(packet_data.size()<=4000000,"packet byte budget");input=std::move(packet_data);hs=multi_packet_horizons(c,input,fp,cfg);}else input=packet(c,cfg,fp,hs,flat_multi,multi_domains,multi_indexed);
   out.resize(40+8*c.ow*hs.size());std::array<U,4> stats{};bool share=c.reused_actions!=0;auto run_multi=share?glyph_multi_shared_run_stats:glyph_multi_run_stats;int rc=p.multi_handle.p?
     (share?glyph_multi_shared_prepared_run:glyph_multi_prepared_run)(p.multi_handle.p,input.data(),input.size(),out.data(),out.size(),stats.data(),work_budget):
     run_multi(1,c.words.data(),c.words.size(),fp.data(),input.data(),input.size(),out.data(),out.size(),stats.data(),work_budget);need(rc==0,"linked multi runtime error");
   U ticks=0;for(U h:hs)ticks+=h;need(stats[0]==ticks&&stats[1]<=ticks&&stats[2]==ticks-stats[1]&&stats[3]>=stats[1]&&stats[3]<=work_budget,"native multi work accounting");
   if(compact)check_result<false>(c,cfg,fp,out,hs,pass,&assertions);else rows=check_result(c,cfg,fp,out,hs,pass);stats_json=array_json(stats.data(),stats.size());
 }else{
  const auto& r=*p.region;
  if(binary){need(packet_data.size()<=64*1024*1024+4096,"packet byte budget");input=std::move(packet_data);hs=region_packet_horizons(r,input,fp,cfg);}else input=region_packet(r,cfg,fp,hs,views,typed_views);
  std::array<char,256> err{};
   out.resize(48+hs.size()*(8+56+16*(r.nm+r.queries.size())+2+8*r.n));size_t used=0;std::array<U,7> stats{};std::vector<U> detail(7*hs.size());
   int rc=glyph_region_run_detailed(p.region_handle.p,reinterpret_cast<const char*>(input.data()),input.size(),4,work_budget,reinterpret_cast<char*>(out.data()),out.size(),&used,stats.data(),detail.data(),detail.size(),err.data(),err.size());need(rc==0&&used==out.size(),S("linked region runtime: ")+err.data());
   std::array<U,7> sum{};for(unsigned i=0;i<hs.size();++i){const U* z=detail.data()+7*i;need(z[0]==hs[i]&&z[0]==z[1]+z[2]+z[3]+z[4],"item work accounting");for(unsigned j=0;j<7;++j){need(z[j]<=~U(0)-sum[j],"work accounting overflow");sum[j]+=z[j];}}need(sum==stats&&stats[5]<=work_budget,"region work accounting");
   if(compact)region_result<false>(r,cfg,out,fp,hs,pass,&assertions);else rows=region_result(r,cfg,out,fp,hs,pass);stats_json=array_json(stats.data(),stats.size());
 }
 if(!binary)input_hash=hex(sha(input));
 if(compact){
  B bits((assertions.size()+7)/8);for(size_t i=0;i<assertions.size();++i)bits[i/8]|=assertions[i]<<(i%8);
  static const char* digits="0123456789abcdef";S packed;packed.reserve(bits.size()*2);
  for(auto v:bits){packed+=digits[v>>4];packed+=digits[v&15];}
  glyph_native_direct_result r;r.result=std::move(out);r.pass=pass;r.route=route;
  r.report="{\"format\":\"glyph.native-direct.compact.v1\",\"route\":"+jq(route)+",\"all_pass\":"+(pass?"true":"false")+
   ",\"verified_native_structure\":true,\"source_proof_reused\":true,\"diagnostics\":{\"stats\":"+stats_json+
   "},\"assertion_count\":"+std::to_string(assertions.size())+",\"assertion_bits_le_hex\":"+jq(packed)+
   ",\"fingerprint_hex\":"+jq(hex(fp))+",\"packet_sha256\":"+jq(input_hash)+",\"packet_sidecar_sha256\":"+jq(hex(sha(bytes(json))))+
   ",\"result_sha256\":"+jq(hex(sha(r.result)))+"}\n";
  return r;
 }
 S proof=p.proof;
if(binary)proof+=",\"binary_input_verified_sha256\":"+jq(input_hash)+",\"packet_sidecar_sha256\":"+jq(hex(sha(bytes(json))));if(prepared)proof+=",\"source_proof_reused\":true";proof+="}";
  S report="{\"format\":\"glyph.native-direct.result.v1\",\"route\":"+jq(route)+",\"all_pass\":"+S(pass?"true":"false")+",\"verified_native_structure\":true,\"diagnostics\":{\"stats\":"+stats_json+"},\"scenarios\":"+rows+",\"packet_sha256\":"+jq(input_hash)+",\"result_sha256\":"+jq(hex(sha(out)))+"}";
 glyph_native_direct_result r;
 if(prepared)r.plan=p.plan;
 r.packet=std::move(input);r.result=std::move(out);r.certificate=std::move(proof)+"\n";r.report=std::move(report)+"\n";
 r.island_source=p.island_source;r.resolved_contract=p.resolved_contract;r.route=std::move(route);r.pass=pass;
 return r;
}
#include "glyph_native_region_product.hpp"
#include "glyph_native_mixed_product.hpp"
static glyph_native_direct_result direct_run(S raw,const S& json,const S& fn,bool island,bool binary,B packet_data={},S input_hash={}){
 if(!island&&!binary&&region_product_v1::compact_probe(json)){
  region_product_v1::CompactRegionParser p(json);J cfg=p.parse_compact();
  if(cfg.at("format").text()==region_product_v1::mixed_compact_format)return mixed_product_v1::run(raw,json,fn,cfg,&p.flat);
  return region_product_v1::run(raw,json,fn,cfg,nullptr,"",&p.flat);
 }
 J cfg=JP{json}.parse();
 if(cfg.kind==J::Obj&&cfg.obj.count("format")&&cfg.at("format").kind==J::Str&&cfg.at("format").text()=="glyph.verified-native-region-product.typed.scenarios.v1"){
  need(!island&&binary,"typed region product requires whole pure source and trusted binary packet");
  return region_product_v1::run(raw,json,fn,cfg,&packet_data,input_hash);
 }
 if(cfg.kind==J::Obj&&cfg.obj.count("format")&&cfg.at("format").kind==J::Str&&cfg.at("format").text()=="glyph.verified-native-mixed-product.typed.scenarios.v1"){
  need(!island&&binary,"typed mixed product requires whole pure source and trusted binary packet");
  return mixed_product_v1::run(raw,json,fn,cfg,nullptr,&packet_data,input_hash);
 }
 if(cfg.kind==J::Obj&&cfg.obj.count("format")&&cfg.at("format").kind==J::Str&&(cfg.at("format").text()=="glyph.verified-native-mixed-product.scenarios.v1"||cfg.at("format").text()=="glyph.verified-native-mixed-product.reconstructible.scenarios.v1")){
  need(!island&&!binary,"mixed product requires whole pure source and JSON scenarios");return mixed_product_v1::run(raw,json,fn,cfg);
 }
 if(cfg.kind==J::Obj&&cfg.obj.count("format")&&cfg.at("format").kind==J::Str&&(cfg.at("format").text()=="glyph.verified-native-region-product.scenarios.v1"||cfg.at("format").text()=="glyph.verified-native-region-product.reconstructible.scenarios.v1")){
  need(!island&&!binary,"region product requires whole pure source and JSON scenarios");return region_product_v1::run(raw,json,fn,cfg);
 }
 if(binary)cfg=packet_sidecar(std::move(cfg));
 auto p=prepare_direct(std::move(raw),json,fn,island,cfg,true);
 auto r=execute_direct(*p,cfg,json,binary,std::move(packet_data),std::move(input_hash),false);
 r.plan=std::move(p->plan);return r;
}
static void direct_error(char* out,size_t cap,const char* message) noexcept {
 if(!out||!cap)return;size_t n=std::min(cap-1,std::strlen(message));std::memcpy(out,message,n);out[n]=0;
}
extern "C" unsigned glyph_native_direct_abi(){return 1;}
extern "C" int glyph_native_direct_run_v1(const char* source,size_t source_size,const char* spec,size_t spec_size,
 const char* fn,size_t fn_size,unsigned flags,const uint8_t* packet,size_t packet_size,
 const char* pin,size_t pin_size,glyph_native_direct_result** result,char* error,size_t error_size){
 if(!result){direct_error(error,error_size,"result pointer required");return 2;}
 *result=nullptr;direct_error(error,error_size,"");
 try{
  need(source&&source_size<=512*1024&&spec&&spec_size<=64*1024*1024&&fn&&fn_size>0&&fn_size<=512,"source/spec/function buffer budget");
  need(!(flags&~3U),"unsupported direct flags");
  bool binary=flags&GLYPH_DIRECT_BINARY_INPUT;B data;S digest;
  if(binary){
   need(packet&&packet_size&&packet_size<=64*1024*1024+4096&&pin&&pin_size==64,"packet buffer and trusted pin required");
   data.assign(packet,packet+packet_size);digest=hex(sha(data));need(digest==S(pin,pin_size),"packet SHA256 mismatch");
  }else need(!packet&&!packet_size&&!pin&&!pin_size,"binary input requires flag");
  auto r=std::make_unique<glyph_native_direct_result>(direct_run(S(source,source_size),S(spec,spec_size),S(fn,fn_size),flags&GLYPH_DIRECT_PURE_ISLAND,binary,std::move(data),std::move(digest)));
  int rc=r->pass?0:1;*result=r.release();return rc;
 }catch(const std::exception& e){direct_error(error,error_size,e.what());return 2;}
 catch(...){direct_error(error,error_size,"unknown run failure");return 2;}
}
extern "C" int glyph_native_direct_get_v1(const glyph_native_direct_result* r,unsigned artifact,const uint8_t** data,size_t* size){
 if(!data||!size)return 2;*data=nullptr;*size=0;if(!r)return 2;
 const B* b=nullptr;const S* s=nullptr;
 switch(artifact){
 case GLYPH_DIRECT_PLAN:b=&r->plan;break;
 case GLYPH_DIRECT_PACKET:b=&r->packet;break;
 case GLYPH_DIRECT_RESULT:b=&r->result;break;
 case GLYPH_DIRECT_CERTIFICATE:s=&r->certificate;break;
 case GLYPH_DIRECT_REPORT:s=&r->report;break;
 case GLYPH_DIRECT_ISLAND_SOURCE:s=&r->island_source;break;
 case GLYPH_DIRECT_RESOLVED_CONTRACT:s=&r->resolved_contract;break;
 default:return 2;
 }
 if(b&&!b->empty()){*data=b->data();*size=b->size();return 0;}
 if(s&&!s->empty()){*data=reinterpret_cast<const uint8_t*>(s->data());*size=s->size();return 0;}
 return 2;
}
extern "C" void glyph_native_direct_destroy_v1(glyph_native_direct_result* r){delete r;}
extern "C" int glyph_native_direct_prepare_v1(const char* source,size_t source_size,const char* contract,size_t contract_size,
 const char* fn,size_t fn_size,unsigned flags,glyph_native_direct_prepared** result,char* error,size_t error_size){
 if(!result){direct_error(error,error_size,"prepared result pointer required");return 2;}*result=nullptr;direct_error(error,error_size,"");
 try{
  need(source&&source_size<=512*1024&&contract&&contract_size<=1024*1024&&fn&&fn_size>0&&fn_size<=512,"prepare buffer budget");
  need(!(flags&~unsigned(GLYPH_DIRECT_PURE_ISLAND)),"unsupported prepare flags");
  S json(contract,contract_size);J cfg=JP{json}.parse();
  J empty;empty.kind=J::Arr;need(cfg.kind==J::Obj&&cfg.obj.emplace("scenarios",std::move(empty)).second,"prepare is contract only");
  auto r=prepare_direct(S(source,source_size),json,S(fn,fn_size),flags&GLYPH_DIRECT_PURE_ISLAND,cfg,false);
  *result=r.release();return 0;
 }catch(const std::exception& e){direct_error(error,error_size,e.what());return 2;}
 catch(...){direct_error(error,error_size,"unknown preparation failure");return 2;}
}
extern "C" int glyph_native_direct_prepared_get_v1(const glyph_native_direct_prepared* r,unsigned artifact,const uint8_t** data,size_t* size){
 if(!data||!size)return 2;*data=nullptr;*size=0;if(!r)return 2;
 if(artifact==GLYPH_DIRECT_PLAN){*data=r->plan.data();*size=r->plan.size();return 0;}
 const S* s=nullptr;
 if(artifact==GLYPH_DIRECT_CERTIFICATE)s=&r->certificate;
 else if(artifact==GLYPH_DIRECT_ISLAND_SOURCE)s=&r->island_source;
 else if(artifact==GLYPH_DIRECT_RESOLVED_CONTRACT)s=&r->contract;
 else if(artifact==GLYPH_DIRECT_PACKET_SCHEMA)s=&r->packet_schema;
 if(!s||s->empty())return 2;*data=reinterpret_cast<const uint8_t*>(s->data());*size=s->size();return 0;
}
static int run_prepared_common(bool compact,const glyph_native_direct_prepared* p,const char* spec,size_t spec_size,
 const uint8_t* packet,size_t packet_size,const char* pin,size_t pin_size,glyph_native_direct_result** result,char* error,size_t error_size){
 if(!result){direct_error(error,error_size,"result pointer required");return 2;}*result=nullptr;direct_error(error,error_size,"");
 try{
  need(p&&spec&&spec_size<=64*1024*1024&&packet&&packet_size&&packet_size<=(p->multi?4000000U:64*1024*1024+4096U)&&pin&&pin_size==64,"prepared packet buffer and trusted pin required");
  B data(packet,packet+packet_size);S digest=hex(sha(data));need(digest==S(pin,pin_size),"packet SHA256 mismatch");
  S json(spec,spec_size);J cfg=packet_sidecar(JP{json}.parse());
  auto r=std::make_unique<glyph_native_direct_result>(execute_direct(*p,cfg,json,true,std::move(data),std::move(digest),true,compact));
  int rc=r->pass?0:1;*result=r.release();return rc;
 }catch(const std::exception& e){direct_error(error,error_size,e.what());return 2;}
 catch(...){direct_error(error,error_size,"unknown prepared run failure");return 2;}
}
extern "C" int glyph_native_direct_run_prepared_v1(const glyph_native_direct_prepared* p,const char* spec,size_t spec_size,
 const uint8_t* packet,size_t packet_size,const char* pin,size_t pin_size,glyph_native_direct_result** result,char* error,size_t error_size){return run_prepared_common(false,p,spec,spec_size,packet,packet_size,pin,pin_size,result,error,error_size);}
extern "C" int glyph_native_direct_run_prepared_compact_v1(const glyph_native_direct_prepared* p,const char* spec,size_t spec_size,
 const uint8_t* packet,size_t packet_size,const char* pin,size_t pin_size,glyph_native_direct_result** result,char* error,size_t error_size){return run_prepared_common(true,p,spec,spec_size,packet,packet_size,pin,pin_size,result,error,error_size);}
extern "C" int glyph_native_direct_pack_numeric_v1(const glyph_native_direct_prepared* p,const glyph_native_numeric_scenario_v1* items,size_t n,glyph_native_direct_result** result,char* error,size_t error_size){
 if(!result){direct_error(error,error_size,"result pointer required");return 2;}*result=nullptr;direct_error(error,error_size,"");
 try{
  need(p,"prepared handle required");auto r=std::make_unique<glyph_native_direct_result>();r->packet=numeric_packet(*p,items,n);
  r->report="{\"format\":\"glyph.native-direct.numeric-packet.v1\",\"packet_sha256\":"+jq(hex(sha(r->packet)))+",\"packet_bytes\":"+std::to_string(r->packet.size())+"}\n";
  *result=r.release();return 0;
 }catch(const std::exception& e){direct_error(error,error_size,e.what());return 2;}
 catch(...){direct_error(error,error_size,"unknown numeric producer failure");return 2;}
}
extern "C" int glyph_native_direct_pack_numeric_into_v1(const glyph_native_direct_prepared* p,const glyph_native_numeric_scenario_v1* items,size_t n,uint8_t* packet,size_t capacity,size_t* written,uint8_t digest[32],char* error,size_t error_size){
 direct_error(error,error_size,"");
 try{need(p&&packet&&written&&digest,"numeric destination required");
  numeric_packet(*p,items,n,packet,capacity,written,digest);return 0;
 }catch(const std::exception& e){direct_error(error,error_size,e.what());return 2;}
 catch(...){direct_error(error,error_size,"unknown numeric destination failure");return 2;}
}
extern "C" int glyph_native_direct_observation_size_v1(const glyph_native_direct_prepared* p,const uint8_t* packet,size_t len,size_t* needed,char* error,size_t error_size){
 direct_error(error,error_size,"");
 try{numeric_require(p&&needed,"binary size output required");numeric_disjoint(packet,len,needed,sizeof(*needed));auto l=observation_layout(*p,packet,len);*needed=l.out_size;return 0;}
 catch(const std::exception& e){direct_error(error,error_size,e.what());return 2;}catch(...){direct_error(error,error_size,"binary observation size failure");return 2;}
}
extern "C" int glyph_native_direct_observations_into_v1(const glyph_native_direct_prepared* p,const uint8_t* packet,size_t len,const uint8_t pin[32],
 uint8_t* out,size_t cap,size_t* written,uint8_t digest[32],uint64_t stats[7],char* error,size_t error_size){
 direct_error(error,error_size,"");
 try{
  numeric_require(p&&pin&&out&&written&&digest&&stats,"binary observation buffers required");
  auto l=observation_layout(*p,packet,len);numeric_require(cap>=l.out_size,"binary observation output capacity");
  struct Range{const void* ptr;size_t len;};Range outputs[]={{out,l.out_size},{written,sizeof(*written)},{digest,32},{stats,7*sizeof(uint64_t)}};
  for(unsigned j=0;j<4;j++){numeric_disjoint(packet,len,outputs[j].ptr,outputs[j].len);numeric_disjoint(pin,32,outputs[j].ptr,outputs[j].len);for(unsigned k=0;k<j;k++)numeric_disjoint(outputs[k].ptr,outputs[k].len,outputs[j].ptr,outputs[j].len);}
  Digest actual{};numeric_require(SHA256(packet,len,actual.data())&&!std::memcmp(actual.data(),pin,32),"binary observation packet SHA256");
  auto values=run_observation_packet(*p,l,packet,len,out);
  Digest output_pin{};numeric_require(SHA256(out,l.out_size,output_pin.data())!=nullptr,"binary observation result SHA256");
  std::memcpy(digest,output_pin.data(),32);std::memcpy(stats,values.data(),sizeof(values));*written=l.out_size;return 0;
 }catch(const std::exception& e){direct_error(error,error_size,e.what());return 2;}catch(...){direct_error(error,error_size,"binary observation failure");return 2;}
}
extern "C" int glyph_native_direct_assertions_prepare_v1(const glyph_native_direct_prepared* p,const char* sidecar,size_t size,glyph_native_direct_assertions** result,size_t* count,char* error,size_t error_size){
 direct_error(error,error_size,"");
 if(!result)return 2;*result=nullptr;
 try{numeric_require(p&&sidecar&&size<=64*1024*1024&&count,"assertion preparation buffers");auto plan=compile_assertion_plan(*p,S(sidecar,size));*count=plan->ops.size();*result=plan.release();return 0;}
 catch(const std::exception& e){direct_error(error,error_size,e.what());return 2;}catch(...){direct_error(error,error_size,"assertion preparation failure");return 2;}
}
extern "C" void glyph_native_direct_assertions_destroy_v1(glyph_native_direct_assertions* p){delete p;}
extern "C" int glyph_native_direct_assertions_pin_v1(const glyph_native_direct_assertions* p,uint8_t digest[32]){if(!p||!digest)return 2;std::memcpy(digest,p->sidecar_pin.data(),32);return 0;}
extern "C" int glyph_native_direct_checked_observations_into_v1(const glyph_native_direct_prepared* p,const glyph_native_direct_assertions* a,const uint8_t* packet,size_t len,const uint8_t pin[32],
 uint8_t* out,size_t cap,size_t* written,uint8_t digest[32],uint64_t stats[7],uint8_t* bits,size_t bit_capacity,char* error,size_t error_size){
 direct_error(error,error_size,"");
 try{
  numeric_require(p&&a&&pin&&out&&written&&digest&&stats&&a->fp==p->fp&&a->contract==p->contract,"assertion proof/buffer mismatch");
  auto l=observation_layout(*p,packet,len);numeric_require(a->horizons.size()==l.count&&std::equal(a->horizons.begin(),a->horizons.end(),l.hs.begin()),"assertion packet horizon mismatch");
  size_t n=(a->ops.size()+7)/8;numeric_require(cap>=l.out_size&&(!n||(bits&&bit_capacity>=n)),"checked observation output capacity");
  struct Range{const void* ptr;size_t len;};Range outputs[]={{out,l.out_size},{written,sizeof(*written)},{digest,32},{stats,7*sizeof(uint64_t)},{bits,n}};
  for(unsigned j=0;j<5;j++){numeric_disjoint(packet,len,outputs[j].ptr,outputs[j].len);numeric_disjoint(pin,32,outputs[j].ptr,outputs[j].len);for(unsigned k=0;k<j;k++)numeric_disjoint(outputs[k].ptr,outputs[k].len,outputs[j].ptr,outputs[j].len);}
  Digest actual{};numeric_require(SHA256(packet,len,actual.data())&&!std::memcmp(actual.data(),pin,32),"checked observation packet SHA256");
  auto values=run_observation_packet(*p,l,packet,len,out);bool pass=evaluate_assertion_plan(*a,out,l.out_size,bits);
  Digest output_pin{};numeric_require(SHA256(out,l.out_size,output_pin.data())!=nullptr,"checked observation result SHA256");
  std::memcpy(digest,output_pin.data(),32);std::memcpy(stats,values.data(),sizeof(values));*written=l.out_size;return pass?0:1;
 }catch(const std::exception& e){direct_error(error,error_size,e.what());return 2;}catch(...){direct_error(error,error_size,"checked observation failure");return 2;}
}
extern "C" int glyph_native_direct_source_checked_into_v1(const char* source,size_t source_size,const char* sidecar,size_t sidecar_size,const char* fn,size_t fn_size,unsigned flags,
 const uint8_t* packet,size_t len,const uint8_t pin[32],uint8_t* out,size_t cap,size_t* written,uint8_t digest[32],uint64_t stats[7],uint8_t* bits,size_t bit_capacity,size_t* count,char* error,size_t error_size){
 bool error_safe=false;
 try{
  numeric_require(source&&source_size&&source_size<=512*1024&&sidecar&&sidecar_size&&sidecar_size<=64*1024*1024&&fn&&fn_size&&fn_size<=512,"fresh checked source buffers");
  numeric_require(!(flags&~unsigned(GLYPH_DIRECT_PURE_ISLAND))&&packet&&len&&len<=64*1024*1024+4096&&pin&&out&&written&&digest&&stats&&count&&(!bit_capacity||bits),"fresh checked packet/output buffers");
  struct Range{const void* ptr;size_t len;};
  Range inputs[]={{source,source_size},{sidecar,sidecar_size},{fn,fn_size},{packet,len},{pin,32}};
  Range outputs[]={{out,cap},{written,sizeof(*written)},{digest,32},{stats,7*sizeof(uint64_t)},{bits,bit_capacity},{count,sizeof(*count)}};
  for(auto a:inputs)numeric_disjoint(a.ptr,a.len,error,error_size);
  for(auto a:outputs)numeric_disjoint(a.ptr,a.len,error,error_size);
  error_safe=true;direct_error(error,error_size,"");
  for(unsigned j=0;j<6;j++){for(auto a:inputs)numeric_disjoint(a.ptr,a.len,outputs[j].ptr,outputs[j].len);for(unsigned k=0;k<j;k++)numeric_disjoint(outputs[k].ptr,outputs[k].len,outputs[j].ptr,outputs[j].len);}
  Digest actual{};numeric_require(SHA256(packet,len,actual.data())&&!std::memcmp(actual.data(),pin,32),"fresh checked packet SHA256");
  S json(sidecar,sidecar_size);J cfg=packet_sidecar(JP{json}.parse());auto p=prepare_direct(S(source,source_size),json,S(fn,fn_size),flags&GLYPH_DIRECT_PURE_ISLAND,cfg,false,true);
  // This call consumes the same validated cfg used by the fresh source proof. No reusable assertion object or sidecar pin escapes.
  auto a=compile_assertion_plan_cfg(*p,cfg,nullptr);auto l=observation_layout(*p,packet,len);
  numeric_require(a->horizons.size()==l.count&&std::equal(a->horizons.begin(),a->horizons.end(),l.hs.begin()),"fresh checked horizon mismatch");
  size_t n=(a->ops.size()+7)/8;numeric_require(cap>=l.out_size&&(!n||(bits&&bit_capacity>=n)),"fresh checked output capacity");
  auto values=run_observation_packet(*p,l,packet,len,out);bool pass=evaluate_assertion_plan(*a,out,l.out_size,bits);
  Digest output_pin{};numeric_require(SHA256(out,l.out_size,output_pin.data())!=nullptr,"fresh checked result SHA256");
  std::memcpy(digest,output_pin.data(),32);std::memcpy(stats,values.data(),sizeof(values));*written=l.out_size;*count=a->ops.size();return pass?0:1;
 }catch(const std::exception& e){if(error_safe)direct_error(error,error_size,e.what());return 2;}catch(...){if(error_safe)direct_error(error,error_size,"fresh checked observation failure");return 2;}
}
extern "C" int glyph_native_direct_prepared_memo_stats_v1(const glyph_native_direct_prepared* p,U* out,size_t n){
 if(!p||!out||n!=3)return 2;
 if(!p->multi_handle.p){std::fill(out,out+n,0);return 0;}
 return (p->multi_handle.share?glyph_multi_shared_prepared_memo_stats:glyph_multi_prepared_memo_stats)(p->multi_handle.p,out,n)?2:0;
}
extern "C" int glyph_native_direct_prepared_short_memo_stats_v1(const glyph_native_direct_prepared* p,U* out,size_t n){
 if(!p||!out||n!=3)return 2;
 if(!p->multi_handle.p){std::fill(out,out+n,0);return 0;}
 return (p->multi_handle.share?glyph_multi_shared_prepared_short_memo_stats:glyph_multi_prepared_short_memo_stats)(p->multi_handle.p,out,n)?2:0;
}
extern "C" void glyph_native_direct_prepared_destroy_v1(glyph_native_direct_prepared* r){delete r;}
#ifndef GLYPH_NATIVE_DIRECT_LIBRARY_ONLY
int main(int argc,char** argv){
 try{
  auto start=std::chrono::steady_clock::now();std::map<S,S>a;
  for(int i=1;i<argc;i+=2){need(i+1<argc,"missing option");S k=argv[i];need((k=="--source"||k=="--spec"||k=="--function"||k=="--output-dir"||k=="--pure-island"||k=="--packet"||k=="--packet-sha256")&&a.emplace(k,argv[i+1]).second,"unknown/duplicate option");}need(a.count("--source")&&a.count("--spec")&&a.count("--function")&&a.count("--output-dir"),"source/spec/function/output-dir required");bool binary=a.count("--packet");need(binary==bool(a.count("--packet-sha256")),"packet path and SHA required together");bool island=a.count("--pure-island");if(island)need(a.at("--pure-island")=="yes","explicit --pure-island yes required");
  fs::path dest=fs::absolute(a.at("--output-dir"));need(!fs::exists(dest)&&fs::is_directory(dest.parent_path()),"new output directory required");
  S raw=read_file(a.at("--source"),512*1024),json=read_file(a.at("--spec"),64*1024*1024);
  B data;S digest;if(binary)data=pinned_packet(a.at("--packet"),a.at("--packet-sha256"),64*1024*1024+4096,digest);
  auto r=direct_run(std::move(raw),json,a.at("--function"),island,binary,std::move(data),std::move(digest));
  Temp tmp(dest.parent_path());auto p=tmp.p;
  if(!r.island_source.empty())write_file(p/"island-source",bytes(r.island_source));
  if(!r.resolved_contract.empty())write_file(p/"resolved-contract",bytes(r.resolved_contract));
  write_file(p/"plan",r.plan);write_file(p/"packet",r.packet);write_file(p/"result",r.result);
  write_file(p/"certificate",bytes(r.certificate));write_file(p/"report",bytes(r.report));
  need(syscall(SYS_renameat2,AT_FDCWD,p.c_str(),AT_FDCWD,dest.c_str(),1)==0,"publish directory");tmp.p.clear();
  std::cout<<"{\"all_pass\":"<<(r.pass?"true":"false")<<",\"route\":"<<jq(r.route)<<",\"total_ms\":"<<std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count()<<"}\n";return r.pass?0:1;
 }catch(const std::exception& e){std::cerr<<"glyph-native-direct: "<<e.what()<<"\n";return 2;}
}
#endif
