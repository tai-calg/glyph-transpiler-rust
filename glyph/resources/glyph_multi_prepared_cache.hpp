// Included inside the private resident namespace after Plan/Affine helpers.
// Exact structural powers only; this never stores input states or results.
struct StructuralPowers{
 std::mutex lock;
 std::unordered_map<U,std::shared_ptr<const std::vector<Affine>>> entries;
 U hits=0,extensions=0;
 std::mutex short_lock;
 std::unordered_map<U,std::shared_ptr<const ShortBlock>> short_entries;
 U short_hits=0,short_builds=0;
 std::mutex span_lock;
 std::unordered_map<U,std::shared_ptr<const SpanLookup>> span_entries;
 // Immutable structural data only. An admitted plan's identity and the
 // exact key (child matrix class, input symbol, span length) bind each
 // table. Bounded retention, no state/result cache.
 std::shared_ptr<const SpanLookup> get_span(U key,const std::vector<Affine>& powers,U count,unsigned width){
  std::unique_lock<std::mutex> lock(span_lock);auto it=span_entries.find(key);
  if(it!=span_entries.end())return it->second;
  bool retain=span_entries.size()<32;
  if(!retain)lock.unlock();
  auto v=std::make_shared<SpanLookup>();v->build(powers,count,width);
  if(retain)span_entries.emplace(key,v);
  return v;
 }

 template<class Builder> std::shared_ptr<const ShortBlock> get_short(U key,Builder build){
  std::unique_lock<std::mutex> lock(short_lock);auto it=short_entries.find(key);
  if(it!=short_entries.end()){++short_hits;return it->second;}
  bool retain=short_entries.size()<256;
  if(!retain)lock.unlock();
  auto block=std::make_shared<ShortBlock>();block->ready=build(*block);block->rejected=!block->ready;
  if(retain){short_entries.emplace(key,block);++short_builds;}
  return block;
 }

 std::shared_ptr<const std::vector<Affine>> get(U key,unsigned n,const Child& c,const Plan& p,std::span<const unsigned> cycle,unsigned ext){
  std::unique_lock<std::mutex> l(lock);auto it=entries.find(key);
  if(it!=entries.end()&&it->second->size()>=n){++hits;return it->second;}
  bool retain=it!=entries.end()||entries.size()<64;
  std::shared_ptr<const std::vector<Affine>> old=it==entries.end()?nullptr:it->second;
  // Don't keep unbounded transforms for arbitrary packet input.
  if(!retain)l.unlock();
  auto v=std::make_shared<std::vector<Affine>>();v->reserve(n);
  if(old)v->assign(old->begin(),old->end());
  if(v->empty())v->push_back(period_matrix(c,p,cycle,ext));
  while(v->size()<n)v->push_back(square(v->back(),c.width));
  if(retain){entries[key]=v;++extensions;}
  return v;
 }
};
struct PreparedMultiPlan{
 Plan plan;std::array<unsigned char,32> fp{};StructuralPowers memo;
 PreparedMultiPlan(Words& w,const void* fingerprint):plan(w){plan.prepare_lanes();std::memcpy(fp.data(),fingerprint,32);}
};
