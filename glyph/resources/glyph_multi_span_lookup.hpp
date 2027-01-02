// A source-bound affine power decomposes exactly into eight byte tables,
// since GF(2) linear maps distribute over XOR. No result reuse or state
// approximation. Only the structural transform, not input data, is cached.
struct SpanLookup {
 bool ready=false;
 U off=0;
 std::unique_ptr<std::array<std::array<U,256>,8>> bytes;
 U apply(U z)const{
  U out=off;
  for(unsigned j=0;j<8;j++){out^=(*bytes)[j][z&255];z>>=8;}
  return out;
 }
 void build(const std::vector<Affine>& powers,U count,unsigned width){
  auto run=[&](U z){U q=count;unsigned bit=0;while(q){if(q&1)z=linear(powers[bit],z)^powers[bit].off;q>>=1;++bit;}return z;};
  off=run(0);std::array<U,64> cols{};
  for(unsigned j=0;j<width;j++)cols[j]=run(U(1)<<j)^off;
  bytes=std::make_unique<std::array<std::array<U,256>,8>>();
  for(unsigned b=0;b<8;b++)for(unsigned x=1;x<256;x++){
   unsigned low=std::countr_zero(x);(*bytes)[b][x]=(*bytes)[b][x&(x-1)]^cols[b*8+low];
  }
  ready=true;
 }
};

struct SpanLookupSlot {unsigned hits=0;std::shared_ptr<const SpanLookup> table;};
