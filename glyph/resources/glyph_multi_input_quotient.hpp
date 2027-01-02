// Source-proved input equivalence for the zero-root affine product.
 // Two valid external symbols denote the same entire transition iff each
 // child's exact admitted matrix mode and affine offset coincide. This
 // test is sufficient (not necessary); equal hashes alone never suffice.
 // There is one finite state and one root input in a zero-root plan.
template<class P> static std::vector<unsigned> zero_root_input_quotient(const P& p){
 if(p.nr||p.ne<2)return {};
 std::vector<unsigned> rep(p.ne);
 std::unordered_map<U,std::vector<unsigned>> index;
 bool changed=false;
 for(unsigned e=0;e<p.ne;e++){
  rep[e]=e;if(!p.valid[e])continue;
  U h=0xcbf29ce484222325ULL;
  auto mix=[&](U v){h=(h^v)*0x100000001b3ULL;};
  for(const auto& c:p.children){auto a=c.actions[e];mix(a.mode);mix(a.off);}
  auto& candidates=index[h];
  for(auto f:candidates){
   bool equal=true;
   for(const auto& c:p.children){auto a=c.actions[e],b=c.actions[f];if(a.mode!=b.mode||a.off!=b.off){equal=false;break;}}
   if(equal){rep[e]=f;changed=true;break;}
  }
  if(rep[e]==e)candidates.push_back(e);
 }
 return changed?std::move(rep):std::vector<unsigned>{};
}

// The same exact held-input powers are useful below the legacy 1024-tick
// cutoff, but only when the admitted event stream can amortize their
// construction. A cost estimate is not a semantic proof: correctness
// still follows from the existing finite-orbit and affine-power engine.
struct MediumSpanCost {
 std::array<U,256> saved{};
 std::array<unsigned,256> bits{};
 std::array<bool,256> admit{};
 unsigned witness=1;
 template<class P> explicit MediumSpanCost(const P& p){
  for(const auto& c:p.children)witness=std::max(witness,c.width+1);
 }
 void note(unsigned e,U n){
  if(n>=256&&n<1024){saved[e]+=n-witness;bits[e]=std::max(bits[e],unsigned(std::bit_width(n)));}
 }
 template<class P> void finish(const P& p){
  for(unsigned e=0;e<p.ne;e++)if(bits[e]){
   U setup=0;
   // Same upper-bound setup cost used by the native work accounting:
   // compose one period, then square through the largest required power.
   for(const auto& c:p.children)setup+=U(c.width+1)*(1+U(c.width)*(bits[e]-1));
   admit[e]=saved[e]>=setup;
  }
 }
};

// Exact whole-state identity in the zero-root product. Matrix encoding
// is fully validated before this check. No witness can change under an
// identity transition, even if its opposite value has never appeared.
template<class P> static std::vector<bool> zero_root_identity(const P& p){
 if(p.nr)return {};
 std::vector<bool> held(p.ne,true);
 for(unsigned e=0;e<p.ne;e++)for(const auto& c:p.children){
  auto a=c.actions[e];const auto& m=c.matrices[a.mode];
  bool id=!a.off;
  if(m.shift)id=id&&m.words.size()==2&&m.words[0]==63&&m.words[1]==c.mask;
  else for(unsigned j=0;j<c.width;j++)id=id&&m.words[j]==(U(1)<<j);
  if(!id)held[e]=false;
 }
 return held;
}

// Exact unrolled compact shift map. The admitted masks guarantee that
// a signed shift cannot discard set bits, therefore rotation by the
// same signed distance is identical. Unused terms have zero masks.
struct FastShift {
 std::array<U,4> mask{};std::array<int,4> rotate{};U off=0;
 U apply(U z)const{return off^std::rotl(z&mask[0],rotate[0])^std::rotl(z&mask[1],rotate[1])^std::rotl(z&mask[2],rotate[2])^std::rotl(z&mask[3],rotate[3]);}
};
template<class P> static std::vector<FastShift> zero_root_compact_actions(const P& p){
 if(p.nr||p.ne*p.nd>256)return {};
 std::vector<FastShift> out(p.ne*p.nd);
 for(unsigned e=0;e<p.ne;e++)for(unsigned j=0;j<p.nd;j++){
  const auto& c=p.children[j];auto a=c.actions[e];const auto& m=c.matrices[a.mode];
  if(!m.shift||m.words.size()>8)return {};
  auto& f=out[e*p.nd+j];f.off=a.off;
  for(unsigned k=0;k<m.words.size()/2;k++){f.mask[k]=m.words[k*2+1];f.rotate[k]=int(m.words[k*2])-63;}
 }
 return out;
}
