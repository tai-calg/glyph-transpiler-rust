// Included after Matrix in each private namespace. Input bits never mix
// across lanes, so different exact maps and widths are allowed.
struct PackedTerm {unsigned diagonal;std::array<U,8> mask{};};
struct PackedGroup {unsigned start=0,width=0;std::array<U,8> offset{};std::vector<PackedTerm> terms;};
using PackedSet=std::vector<PackedGroup>;
static unsigned packed_width(){
#ifdef GLYPH_SHARED_SIMD
 if(__builtin_cpu_supports("avx512f")&&__builtin_cpu_supports("avx2"))return 8;
 if(__builtin_cpu_supports("avx2"))return 4;
#endif
 return 0;
}
template<class Get> static PackedSet pack_maps(unsigned nd,unsigned lanes,Get get){
 PackedSet out;
 for(unsigned at=0;lanes>=4&&at+4<=nd;){
  bool accepted=false;
  for(unsigned n: {8u,4u}){
   if(n>lanes||at+n>nd)continue;
   PackedGroup g;g.start=at;g.width=n;
   std::array<std::array<U,8>,127> masks{};unsigned scalar_terms=0;bool ok=true;
   for(unsigned j=0;j<n;j++){
    auto [m,off]=get(at+j);g.offset[j]=off;
    if(!m->shift){ok=false;break;}
    scalar_terms+=m->words.size()/2;
    for(size_t k=0;k<m->words.size();k+=2)masks[m->words[k]][j]^=m->words[k+1];
   }
   if(!ok)continue;
   for(unsigned d=0;d<127;d++)if(std::any_of(masks[d].begin(),masks[d].end(),[](U x){return x!=0;}))g.terms.push_back({d,masks[d]});
   // Estimate packed load+shift cost, cap union width and skip sparse
   // groups that would lose to independent scalar work.
   if(g.terms.size()>12||2*g.terms.size()>scalar_terms+1)continue;
   out.push_back(std::move(g));at+=n;accepted=true;break;
  }
  if(!accepted)++at;
 }
 return out;
}
#ifdef GLYPH_SHARED_SIMD
__attribute__((target("avx2"))) static void packed_apply4(const PackedGroup& g,U* z){
 auto v=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(z)),a=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(g.offset.data()));
 for(auto& t:g.terms){unsigned d=t.diagonal;auto q=_mm256_and_si256(v,_mm256_loadu_si256(reinterpret_cast<const __m256i*>(t.mask.data())));auto c=_mm_cvtsi64_si128(d>=63?d-63:63-d);a=_mm256_xor_si256(a,d>=63?_mm256_sll_epi64(q,c):_mm256_srl_epi64(q,c));}
 _mm256_storeu_si256(reinterpret_cast<__m256i*>(z),a);
}
__attribute__((target("avx512f"))) static void packed_apply8(const PackedGroup& g,U* z){
 auto v=_mm512_loadu_si512(z),a=_mm512_loadu_si512(g.offset.data());
 for(auto& t:g.terms){unsigned d=t.diagonal;auto q=_mm512_and_si512(v,_mm512_loadu_si512(t.mask.data()));auto c=_mm_cvtsi64_si128(d>=63?d-63:63-d);a=_mm512_xor_si512(a,d>=63?_mm512_sll_epi64(q,c):_mm512_srl_epi64(q,c));}
 _mm512_storeu_si512(z,a);
}
#endif
