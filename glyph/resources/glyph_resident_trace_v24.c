#include "glyph_resident_trace.h"
#include <string.h>
#define VALID 0x47525931u
#define MAX_WORDS 524288u
static inline uint16_t rd16(const uint8_t *p){
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__==__ORDER_LITTLE_ENDIAN__
 uint16_t x;memcpy(&x,p,2);return x;
#else
 return (uint16_t)(p[0]|(uint16_t)p[1]<<8);
#endif
}
static uint32_t rd32(const uint8_t *p){return (uint32_t)p[0]|(uint32_t)p[1]<<8|(uint32_t)p[2]<<16|(uint32_t)p[3]<<24;}
static inline uint64_t rd64(const uint8_t *p){
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__==__ORDER_LITTLE_ENDIAN__
 uint64_t v;memcpy(&v,p,8);return v;
#else
 return rd32(p)|((uint64_t)rd32(p+4)<<32);
#endif
}
static inline unsigned pc(uint64_t v){
#if defined(__GNUC__) || defined(__clang__)
 return (unsigned)__builtin_popcountll(v);
#else
 unsigned k=0;while(v){v&=v-1;++k;}return k;
#endif
}
static inline unsigned tz(uint64_t v){
#if defined(__GNUC__) || defined(__clang__)
 return v?(unsigned)__builtin_ctzll(v):0;
#else
 unsigned k=0;if(!v)return 0;while(!(v&1)){v>>=1;++k;}return k;
#endif
}
static uint64_t maskw(unsigned n){return n==64?UINT64_MAX:(UINT64_C(1)<<n)-1;}
static uint64_t extract(uint64_t x,uint64_t m,unsigned shift,unsigned contiguous){if(contiguous)return (x&m)>>shift;uint64_t y=0,bit=1;while(m){uint64_t b=m&-m;if(x&b)y|=bit;m^=b;bit<<=1;}return y;}
static uint64_t deposit(uint64_t x,uint64_t m,unsigned shift,unsigned contiguous){if(contiguous)return (x<<shift)&m;uint64_t y=0;while(m){uint64_t b=m&-m;if(x&1)y|=b;x>>=1;m^=b;}return y;}
static uint16_t at(const glyph_resident_group*g,unsigned level,unsigned z){return rd16(g->data+2*((size_t)level*g->rows+z));}
static unsigned jump_small(const glyph_resident_group*g,unsigned s,unsigned base,unsigned n){unsigned k=0;while(n){if(n&1)s=at(g,k,base+s);n>>=1;++k;}return s;}
static unsigned jump(const glyph_resident_group*g,unsigned s,unsigned base,uint32_t n){unsigned z=base+s;if(n==1)return at(g,0,z);unsigned mu=at(g,g->levels,z);if(n>=mu){n-=mu;n%=at(g,g->levels+1,z);s=at(g,g->levels+2,z);}return jump_small(g,s,base,n);}
/* Affine complement stores c, B columns and 27 pairs of A^(2^k)
 * and S_k=I+A+...+A^(2^k-1). All local values are width-masked. */
static uint64_t gf_apply(const uint8_t*cols,uint64_t x){uint64_t y=0;while(x){unsigned j=tz(x);x&=x-1;y^=rd64(cols+8*j);}return y;}
static const uint8_t* gf_power(const glyph_resident_group*g,unsigned k){return g->data+8*(1+g->ib+2*(size_t)g->sb*k);}
static int gf_valid(const glyph_resident_group*g){
 size_t n=1+g->ib+54*(size_t)g->sb;for(size_t j=0;j<n;j++)if(rd64(g->data+8*j)&~g->wm)return 0;
 for(unsigned k=0;k<27;k++){
  const uint8_t*a=gf_power(g,k),*sum=a+8*g->sb;
  for(unsigned j=0;j<g->sb;j++){
   uint64_t x=rd64(a+8*j),y=rd64(sum+8*j);
   if(!k&&y!=(UINT64_C(1)<<j))return 0;
   if(k<26){const uint8_t*next=gf_power(g,k+1);
    if(rd64(next+8*j)!=gf_apply(a,x)||rd64(next+8*(g->sb+j))!=(y^gf_apply(a,y)))return 0;
   }
  }
 }return 1;
}
/* Derived solely from already validated GF(2) columns. Compact local
 * nibble lookup for 8..16-bit groups; any other width uses column scan.
 * The bounded inline pool has no lifetime or heap aliasing dependencies. */
static void gf_build_lut(glyph_resident_ctx*c,glyph_resident_group*g,unsigned*used){
 unsigned chunks=(g->sb+3)/4,need=54*chunks*16;
 if(g->sb<8||g->sb>16||need>GLYPH_GF_LUT_WORDS-*used)return;
 g->lut_offset=(uint16_t)*used;g->lut_chunks=(uint8_t)chunks;
 for(unsigned k=0;k<54;k++){
  const uint8_t*cols=gf_power(g,k/2)+(k%2)*8*g->sb;
  if((k&1)&&g->ib<=4){
   /* G_k(u)=S_k*(c+B*u) is another exact linear composition. Reuse
    * the already allocated sum-table storage for all small input keys.
    * No runtime state is part of this table. */
   uint16_t*t=c->gf_lut+*used+16*k*chunks;
   for(unsigned u=0;u<(1u<<g->ib);u++)t[u]=(uint16_t)gf_apply(cols,rd64(g->data)^gf_apply(g->data+8,u));
   continue;
  }
  for(unsigned j=0;j<chunks;j++){
   uint16_t *t=c->gf_lut+*used+16*(k*chunks+j);t[0]=0;
   for(unsigned n=1;n<16;n++){unsigned idx=4*j+tz(n);t[n]=t[n&(n-1)]^(idx<g->sb?(uint16_t)rd64(cols+8*idx):0);}
  }
 }
 *used+=need;
}
static inline uint64_t gf_apply_power(const glyph_resident_ctx*c,const glyph_resident_group*g,unsigned k,unsigned sum,uint64_t x){
 if(!g->lut_chunks)return gf_apply(gf_power(g,k)+sum*8*g->sb,x);
 const uint16_t*t=c->gf_lut+g->lut_offset+16*(2*k+sum)*g->lut_chunks;
 uint16_t y=t[x&15]^t[16+(x>>4&15)];
 if(g->lut_chunks>=3)y^=t[32+(x>>8&15)];
 if(g->lut_chunks==4)y^=t[48+(x>>12&15)];
 return y;
}
/* For varying input, A^8*x + sum_j A^(7-j)*(c+B*u_j).
 * Derive each term from the already verified A/B/c columns. No
 * sampled input-specific state transition is used. */
static void gf_build_block(glyph_resident_ctx*c,glyph_resident_group*g,unsigned*used){
 if(!g->lut_chunks||g->ib>4)return;
 unsigned keys=1u<<g->ib,need=8u*keys;if(need>GLYPH_GF_BLOCK_WORDS-*used)return;
 g->block_offset=(uint16_t)*used;g->block_ready=1;uint16_t*t=c->gf_block+*used;
 for(unsigned u=0;u<keys;u++){
  uint64_t b=rd64(g->data)^gf_apply(g->data+8,u);
  for(unsigned k=8;k>0;--k){t[(k-1)*keys+u]=(uint16_t)b;b=gf_apply(gf_power(g,0),b);}
 }
 *used+=need;
}
/* Complete 256 input patterns for an eight-step block with one input
 * bit; compose the already derived per-position affine contributions. */
static void gf_build_joint(glyph_resident_ctx*c,glyph_resident_group*g,unsigned*used){
 if(!g->block_ready||g->ib!=1||256u>GLYPH_GF_JOINT_WORDS-*used)return;
 g->joint_ready=1;g->joint_offset=(uint16_t)*used;
 const uint16_t*t=c->gf_block+g->block_offset;uint16_t*out=c->gf_joint+*used;
 for(unsigned v=0;v<256;v++){uint16_t y=0;for(unsigned j=0;j<8;j++)y^=t[2*j+(v>>j&1)];out[v]=y;}
 *used+=256;
}
/* Each source byte contributes its one selected bit. Multiplication
 * packs bits: terms 8*a + 56 - 7*b cannot collide for 0<=a,b<8;
 * only a=b lands in the high byte. Little-endian load is explicit. */
static inline unsigned packed_byte_bits(const uint8_t*p,unsigned shift){
 uint64_t bits=(rd64(p)>>shift)&UINT64_C(0x0101010101010101);
 return (unsigned)((bits*UINT64_C(0x0102040810204080))>>56);
}
unsigned glyph_resident_abi(void){return GLYPH_RESIDENT_ABI;}
size_t glyph_resident_context_size(void){return sizeof(glyph_resident_ctx);}
int glyph_resident_init(glyph_resident_ctx *ctx,const void*blob,size_t bytes){
 if(!ctx)return 1;ctx->magic=0;if(!blob||bytes<24)return 1;const uint8_t*p=blob;
 if(memcmp(p,"GLYMOD01",8)==0){glyph_resident_ctx c;memset(&c,0,sizeof(c));if(glyph_mod_init(&c.modular,blob,bytes))return 1;c.magic=VALID;c.kind=3;c.sm=c.modular.sm;c.im=c.modular.im;c.sample_bytes=c.modular.sample_bytes;*ctx=c;return 0;}
 if(memcmp(p,"GLYRAF01",8)==0){glyph_resident_ctx c;memset(&c,0,sizeof(c));if(glyph_affine_init(&c.affine,blob,bytes))return 1;c.magic=VALID;c.kind=2;c.sm=c.affine.sm;c.im=c.affine.im;c.sample_bytes=c.affine.sample_bytes;*ctx=c;return 0;}
 unsigned aff_format=memcmp(p,"GLYRES04",8)==0,var_format=memcmp(p,"GLYRES03",8)==0,variable=var_format||aff_format,mixed=variable||memcmp(p,"GLYRES02",8)==0;if(!mixed&&memcmp(p,"GLYRES01",8)!=0)return 1;unsigned sw=p[8],iw=p[9],pulse=p[10],ng=p[11];
 if(!sw||sw>64||!iw||iw>64||pulse>=sw||!ng||ng>64)return 1;
 uint64_t sm=maskw(sw),im=maskw(iw),projection=rd64(p+12);uint32_t words=rd32(p+20);size_t off=24+(size_t)32*ng;
 if((projection&~sm)||!(projection&(UINT64_C(1)<<pulse))||words>MAX_WORDS||bytes!=off+2*(size_t)words)return 1;
 uint64_t cover=0;uint32_t pos=0;unsigned found=0,mod_count=0,var_count=0,aff_count=0,lut_used=0,block_used=0,joint_used=0;glyph_resident_ctx c;memset(&c,0,sizeof(c));c.all_contiguous=1;
 for(unsigned i=0;i<ng;i++){
  const uint8_t*d=p+24+32*i;glyph_resident_group*g=&c.group[i];g->sm=rd64(d);g->im=rd64(d+8);unsigned rowoff=rd32(d+16);g->rows=rd32(d+20);g->levels=rd32(d+24);unsigned flag=rd32(d+28);
  if(!g->sm||(g->sm&~sm)||(g->im&~im)||(g->sm&cover)||rowoff!=pos)return 1;cover|=g->sm;
  g->sb=pc(g->sm);g->ib=pc(g->im);
  if(flag==4&&aff_format){
   if((g->sm>>pulse)&1||g->sb>63||g->rows!=g->sb||g->levels!=27)return 1;
   unsigned size=4*(1+g->ib+54*g->sb);if(size>words-pos)return 1;
   g->data=p+off+2*(size_t)pos;pos+=size;g->modular=3;mod_count++;aff_count++;g->wm=maskw(g->sb);
   g->ss=tz(g->sm);g->is=tz(g->im);g->sc=(g->sm>>g->ss)==g->wm;g->ic=(g->im>>g->is)==maskw(g->ib);c.all_contiguous&=g->sc&&g->ic;
   if(!gf_valid(g))return 1;gf_build_lut(&c,g,&lut_used);gf_build_block(&c,g,&block_used);gf_build_joint(&c,g,&joint_used);continue;
  }
  if(flag==3&&variable){
   if((g->sm>>pulse)&1||g->sb>63||g->ib>8||g->rows!=(1u<<g->ib)||g->levels)return 1;
   unsigned size=4+g->rows;if(size>words-pos)return 1;g->data=p+off+2*(size_t)pos;pos+=size;g->modular=2;mod_count++;var_count++;g->wm=maskw(g->sb);
   g->operand=rd64(g->data);if((g->operand&~im)||(g->operand&g->im)||pc(g->operand)!=g->sb)return 1;
   g->ss=tz(g->sm);g->is=tz(g->im);g->os=tz(g->operand);g->sc=(g->sm>>g->ss)==g->wm;g->ic=(g->im>>g->is)==maskw(g->ib);g->oc=(g->operand>>g->os)==g->wm;c.all_contiguous&=g->sc&&g->ic;
   for(unsigned z=0;z<g->rows;z++)if(rd16(g->data+8+2*z)>4)return 1;
   continue;
  }
  if(flag==2&&mixed){
   if((g->sm>>pulse)&1||g->sb>63||g->ib>8||g->rows!=(1u<<g->ib)||g->levels)return 1;
   unsigned size=5*g->rows;if(size>words-pos)return 1;g->data=p+off+2*(size_t)pos;pos+=size;g->modular=1;mod_count++;g->wm=maskw(g->sb);
   g->ss=tz(g->sm);g->is=tz(g->im);g->sc=(g->sm>>g->ss)==g->wm;g->ic=(g->im>>g->is)==maskw(g->ib);c.all_contiguous&=g->sc&&g->ic;
   for(unsigned z=0;z<g->rows;z++){const uint8_t*a=g->data+10*(size_t)z;if(rd16(a)>1||(rd64(a+2)&~g->wm))return 1;}
   continue;
  }
  if(g->sb>10||g->ib>8||g->sb+g->ib>12)return 1;
  if(g->rows!=(1u<<(g->sb+g->ib))||g->levels!=g->sb+1)return 1;g->mask=(uint16_t)maskw(g->sb);
  unsigned size=(g->levels+4)*g->rows;if(size>words-pos)return 1;g->data=p+off+2*(size_t)pos;pos+=size;
  g->ss=tz(g->sm);g->is=tz(g->im);g->sc=(g->sm>>g->ss)==g->mask;g->ic=(g->im>>g->is)==maskw(g->ib);c.all_contiguous&=g->sc&&g->ic;
  unsigned has=(g->sm>>pulse)&1;if(flag!=has)return 1;if(has){c.pulse_group=i;c.pulse_local=pc(g->sm&maskw(pulse));found++;}
  unsigned ns=1u<<g->sb;
  /* Validate every index before using it in dependent table lookups. */
  for(unsigned z=0;z<g->rows;z++){
   for(unsigned k=0;k<g->levels;k++)if(at(g,k,z)>=ns)return 1;
   unsigned mu=at(g,g->levels,z),lam=at(g,g->levels+1,z),ent=at(g,g->levels+2,z),dist=at(g,g->levels+3,z);
   if(mu>=ns||!lam||lam>ns||mu+lam>ns||ent>=ns||dist>ns||(!has&&dist))return 1;
  }
  /* Independent recurrence and repeat checks: non-minimal valid periods
   * are harmless, but table, repeat, and first-pulse semantics must hold. */
  for(unsigned z=0;z<g->rows;z++){
   unsigned base=z&~g->mask,s=z&g->mask;
   for(unsigned k=1;k<g->levels;k++)if(at(g,k,z)!=at(g,k-1,base+at(g,k-1,z)))return 1;
   unsigned mu=at(g,g->levels,z),lam=at(g,g->levels+1,z),ent=at(g,g->levels+2,z);
   if(jump_small(g,s,base,mu)!=ent||jump_small(g,ent,base,lam)!=ent)return 1;
   if(has){unsigned y=at(g,0,z),d=at(g,g->levels+3,base+y),expect=(y>>c.pulse_local&1)?1:d?d+1:0;if(at(g,g->levels+3,z)!=expect)return 1;}
  }
 }
 if(cover!=sm||pos!=words||found!=1||(mixed&&!mod_count)||(var_format&&!var_count)||(aff_format&&!aff_count))return 1;c.sm=sm;c.im=im;c.projection=projection;c.projection_shift=tz(projection);c.projection_contiguous=(projection>>c.projection_shift)==maskw(pc(projection));c.ng=ng;c.pulse=pulse;c.sample_bytes=iw<=8?1:iw<=16?2:iw<=32?4:8;c.magic=VALID;c.kind=1;*ctx=c;return 0;
}
static int valid(const glyph_resident_ctx*c,uint64_t s,const void*x,size_t n,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){return c&&c->magic==VALID&&!(s&~c->sm)&&(!n||x)&&(!cap||e)&&f&&w&&n<=GLYPH_RESIDENT_MAX_TICKS;}
static unsigned local_s(const glyph_resident_group*g,uint64_t s){return (unsigned)extract(s,g->sm,g->ss,g->sc);}
static unsigned local_u(const glyph_resident_group*g,uint64_t u){return (unsigned)extract(u,g->im,g->is,g->ic)<<g->sb;}
static inline uint64_t affine_advance(const glyph_resident_ctx*c,const glyph_resident_group*g,uint64_t s,uint64_t u,uint32_t len){
 uint64_t x=extract(s,g->sm,g->ss,g->sc),key=extract(u,g->im,g->is,g->ic);unsigned k=0;
 if(g->lut_chunks&&g->ib<=4){
  while(len){if(len&1){const uint16_t*t=c->gf_lut+g->lut_offset+16*(2*k+1)*g->lut_chunks;x=gf_apply_power(c,g,k,0,x)^t[key];}len>>=1;++k;}
 }else{
  uint64_t b=rd64(g->data)^gf_apply(g->data+8,key);
  while(len){if(len&1){x=gf_apply_power(c,g,k,0,x)^(b?(k?gf_apply_power(c,g,k,1,b):b):0);}len>>=1;++k;}
 }
 return deposit(x,g->sm,g->ss,g->sc);
}
static uint64_t affine_linear(const glyph_resident_ctx*c,const glyph_resident_group*g,uint64_t s,size_t len){
 unsigned k=0;while(len){if(len&1)s=gf_apply_power(c,g,k,0,s);len>>=1;++k;}return s;
}
static inline uint64_t mod_advance(const glyph_resident_ctx*c,const glyph_resident_group*g,uint64_t s,uint64_t u,uint32_t len){
 if(g->modular==3)return affine_advance(c,g,s,u,len);
 uint64_t x=extract(s,g->sm,g->ss,g->sc),key=extract(u,g->im,g->is,g->ic);
 if(g->modular==2){uint64_t op=rd16(g->data+8+2*key),v=extract(u,g->operand,g->os,g->oc);
  if(op==1)x+=v*len;else if(op==2)x-=v*len;else if(op==3)x=v;else if(op==4)x=0;
  return deposit(x&g->wm,g->sm,g->ss,g->sc);}
 const uint8_t*a=g->data+10*key;uint64_t d=rd64(a+2);
 return deposit(rd16(a)?d:(x+d*len)&g->wm,g->sm,g->ss,g->sc);
}
static uint64_t advance(const glyph_resident_ctx*c,uint64_t s,uint64_t u,uint32_t len){uint64_t n=0;for(unsigned i=0;i<c->ng;i++){const glyph_resident_group*g=&c->group[i];if(g->modular){n|=mod_advance(c,g,s,u,len);continue;}unsigned y=jump(g,local_s(g,s),local_u(g,u),len);n|=deposit(y,g->sm,g->ss,g->sc);}return n;}
static inline uint64_t contig_step(const glyph_resident_ctx*c,const glyph_resident_group*g,uint64_t s,uint64_t u){
 if(g->modular)return mod_advance(c,g,s,u,1);
 unsigned z=(unsigned)((s&g->sm)>>g->ss)|((unsigned)((u&g->im)>>g->is)<<g->sb);
 return (uint64_t)rd16(g->data+2*(size_t)z)<<g->ss;
}
static inline uint64_t step1_two(const glyph_resident_ctx*c,uint64_t s,uint64_t u){return contig_step(c,&c->group[0],s,u)|contig_step(c,&c->group[1],s,u);}
static inline uint64_t step1_general(const glyph_resident_ctx*c,uint64_t s,uint64_t u){uint64_t n=0;
 if(c->all_contiguous){for(unsigned i=0;i<c->ng;i++)n|=contig_step(c,&c->group[i],s,u);}
 else for(unsigned i=0;i<c->ng;i++){const glyph_resident_group*g=&c->group[i];n|=g->modular?mod_advance(c,g,s,u,1):deposit(at(g,0,local_s(g,s)+local_u(g,u)),g->sm,g->ss,g->sc);}return n;
}
static inline uint64_t step1(const glyph_resident_ctx*c,uint64_t s,uint64_t u){return c->all_contiguous&&c->ng==2?step1_two(c,s,u):step1_general(c,s,u);}
static int emit(const glyph_resident_ctx*c,uint64_t s,uint32_t t,glyph_resident_event*e,size_t cap,size_t*got){if(*got==cap)return 2;e[*got]=(glyph_resident_event){t,extract(s,c->projection,c->projection_shift,c->projection_contiguous)};++*got;return 0;}
static int span(const glyph_resident_ctx*c,uint64_t*s,uint64_t u,uint32_t len,uint32_t tick,glyph_resident_event*e,size_t cap,size_t*got){
 if(len==1){*s=step1(c,*s,u);return (*s>>c->pulse&1)?emit(c,*s,tick,e,cap,got):0;}
 const glyph_resident_group*g=&c->group[c->pulse_group];unsigned base=local_u(g,u);uint32_t used=0;
 while(used<len){uint32_t d=at(g,g->levels+3,base+local_s(g,*s));if(!d||d>len-used){*s=advance(c,*s,u,len-used);return 0;}
  *s=advance(c,*s,u,d);used+=d;int rc=emit(c,*s,tick+used-1,e,cap,got);if(rc)return rc;}
 return 0;
}
static uint64_t sample(const glyph_resident_ctx*c,const void*v,size_t i){const uint8_t*p=(const uint8_t*)v+i*c->sample_bytes;switch(c->sample_bytes){case 1:return *p;case 2:{uint16_t x;memcpy(&x,p,2);return x;}case 4:{uint32_t x;memcpy(&x,p,4);return x;}default:{uint64_t x;memcpy(&x,p,8);return x;}}}
/* Dispatch native sample width once; dense path avoids equal-run probes
 * per tick and specializes contiguous two-shard state updates. */
#define RAW(W,T) \
static inline T load##W(const uint8_t*x,size_t i){T v;memcpy(&v,x+i*sizeof(T),sizeof(T));return v;} \
static size_t end##W(const uint8_t*x,size_t n,size_t i,T u){ \
 ++i;if(sizeof(T)<8){const size_t lanes=8/sizeof(T);uint64_t pat=(UINT64_MAX/(uint64_t)(T)~(T)0)*(uint64_t)u; \
 while(n-i>=lanes){uint64_t v;memcpy(&v,x+i*sizeof(T),8);if(v!=pat)break;i+=lanes;}} \
 while(i<n&&load##W(x,i)==u)++i;return i;} \
static int raw##W(const glyph_resident_ctx*c,uint64_t s,const uint8_t*x,size_t n,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){size_t got=0,i=0; \
 while(i<n){size_t m=n-i<64?n-i:64,changes=0;for(size_t j=1;j<m;j++)changes+=load##W(x,i+j)!=load##W(x,i+j-1); \
  if(m<=16||changes*8>=m){size_t end=n-i<1024?n:i+1024; \
   if(c->all_contiguous&&c->ng==2){for(;i<end;i++){uint64_t u=load##W(x,i);if(u&~c->im)return 1;s=step1_two(c,s,u);if(s>>c->pulse&1){int rc=emit(c,s,(uint32_t)i,e,cap,&got);if(rc)return rc;}}} \
   else {for(;i<end;i++){uint64_t u=load##W(x,i);if(u&~c->im)return 1;s=step1_general(c,s,u);if(s>>c->pulse&1){int rc=emit(c,s,(uint32_t)i,e,cap,&got);if(rc)return rc;}}} \
  }else{T u=load##W(x,i);if((uint64_t)u&~c->im)return 1;size_t end=end##W(x,n,i,u);int rc=span(c,&s,u,(uint32_t)(end-i),(uint32_t)i,e,cap,&got);if(rc)return rc;i=end;} \
 }*f=s;*w=got;return 0;}
RAW(8,uint8_t)
RAW(16,uint16_t)
RAW(32,uint32_t)
RAW(64,uint64_t)
int glyph_resident_samples_sequential(const glyph_resident_ctx*c,uint64_t s,const void*x,size_t n,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){if(!valid(c,s,x,n,e,cap,f,w))return 1;if(c->kind==3)return glyph_mod_samples(&c->modular,s,x,n,e,cap,f,w);if(c->kind==2)return glyph_affine_samples(&c->affine,s,x,n,e,cap,f,w);
 switch(c->sample_bytes){case 1:return raw8(c,s,x,n,e,cap,f,w);case 2:return raw16(c,s,x,n,e,cap,f,w);case 4:return raw32(c,s,x,n,e,cap,f,w);default:return raw64(c,s,x,n,e,cap,f,w);}}
/* Dense raw input: independently scan the finite pulse automaton, then
 * materialize each complement only at observed event boundaries and
 * final time. Small affine complements consume eight varying samples
 * at once using exact block contributions. Modular words maintain
 * local scalar arithmetic without repeated scatter/gather. */
static uint64_t raw_group_segment_generic(const glyph_resident_ctx*c,const glyph_resident_group*g,uint64_t global,const void*input,size_t i,size_t end){
 uint64_t x=extract(global,g->sm,g->ss,g->sc);
 if(g->modular==3&&g->block_ready){
  const uint16_t*t=c->gf_block+g->block_offset;unsigned keys=1u<<g->ib;
  while(end-i>=8){
   uint64_t q=gf_apply_power(c,g,3,0,x);
   for(unsigned j=0;j<8;j++){uint64_t u=sample(c,input,i+j);q^=t[j*keys+extract(u,g->im,g->is,g->ic)];}
   x=q;i+=8;
  }
  for(;i<end;i++){uint64_t u=sample(c,input,i);x=gf_apply_power(c,g,0,0,x)^t[7*keys+extract(u,g->im,g->is,g->ic)];}
 }else if(g->modular==1){
  for(;i<end;i++){uint64_t u=sample(c,input,i);const uint8_t*a=g->data+10*extract(u,g->im,g->is,g->ic);uint64_t d=rd64(a+2);x=rd16(a)?d:x+d;}x&=g->wm;
 }else if(g->modular==2){
  for(;i<end;i++){uint64_t u=sample(c,input,i),key=extract(u,g->im,g->is,g->ic),op=rd16(g->data+8+2*key),v=extract(u,g->operand,g->os,g->oc);
   if(op==1)x+=v;else if(op==2)x-=v;else if(op==3)x=v;else if(op==4)x=0;}x&=g->wm;
 }else if(!g->modular){
  for(;i<end;i++)x=at(g,0,local_u(g,sample(c,input,i))+(unsigned)x);
 }else{
  for(;i<end;i++)global=mod_advance(c,g,global,sample(c,input,i),1);
  return global;
 }
 return deposit(x,g->sm,g->ss,g->sc);
}
/* Dispatch sample width once, then specialize the contiguous source
 * masks proved during context initialization. Generic sparse masks use
 * the existing exact gather/scatter path. */
#define DENSE_SEG(W,T) \
static inline T dense_load##W(const void*p,size_t i){T u;memcpy(&u,(const uint8_t*)p+i*sizeof(T),sizeof(T));return u;} \
static uint64_t dense_segment##W(const glyph_resident_ctx*c,const glyph_resident_group*g,uint64_t global,const void*input,size_t i,size_t end){ \
 if(!g->sc||!g->ic||(g->modular==2&&!g->oc)||(g->modular==3&&!g->block_ready))return raw_group_segment_generic(c,g,global,input,i,end); \
 uint64_t x=(global&g->sm)>>g->ss; \
 if(g->modular==3){ \
  unsigned keys=1u<<g->ib;const uint16_t*t=c->gf_block+g->block_offset; \
  if(g->joint_ready&&W==8){const uint16_t*j=c->gf_joint+g->joint_offset;while(end-i>=8){x=gf_apply_power(c,g,3,0,x)^j[packed_byte_bits((const uint8_t*)input+i,g->is)];i+=8;}} \
  else if(g->joint_ready){const uint16_t*j=c->gf_joint+g->joint_offset;while(end-i>=8){unsigned u=0;for(unsigned a=0;a<8;a++)u|=(unsigned)((dense_load##W(input,i+a)&g->im)>>g->is)<<a;x=gf_apply_power(c,g,3,0,x)^j[u];i+=8;}} \
  else while(end-i>=8){uint64_t q=gf_apply_power(c,g,3,0,x);for(unsigned j=0;j<8;j++)q^=t[j*keys+((dense_load##W(input,i+j)&g->im)>>g->is)];x=q;i+=8;} \
  for(;i<end;i++)x=gf_apply_power(c,g,0,0,x)^t[7*keys+((dense_load##W(input,i)&g->im)>>g->is)]; \
 }else if(g->modular==1){for(;i<end;i++){const uint8_t*a=g->data+10*((dense_load##W(input,i)&g->im)>>g->is);uint64_t d=rd64(a+2);x=rd16(a)?d:x+d;}x&=g->wm;} \
 else if(g->modular==2){for(;i<end;i++){uint64_t u=dense_load##W(input,i),op=rd16(g->data+8+2*((u&g->im)>>g->is)),v=(u&g->operand)>>g->os;if(op==1)x+=v;else if(op==2)x-=v;else if(op==3)x=v;else if(op==4)x=0;}x&=g->wm;} \
 else for(;i<end;i++)x=at(g,0,(unsigned)x+((unsigned)((dense_load##W(input,i)&g->im)>>g->is)<<g->sb)); \
 return (x<<g->ss)&g->sm; \
} \
static int dense_pulse##W(const glyph_resident_ctx*c,const glyph_resident_group*g,unsigned*ps,const void*x,size_t n,glyph_resident_event*e,size_t cap,size_t*got){ \
 unsigned state=*ps; \
 if(g->ic){for(size_t i=0;i<n;i++){uint64_t u=dense_load##W(x,i);if(u&~c->im)return 1;state=at(g,0,state+((unsigned)((u&g->im)>>g->is)<<g->sb));if(state>>c->pulse_local&1){int rc=emit(c,deposit(state,g->sm,g->ss,g->sc),(uint32_t)i,e,cap,got);if(rc)return rc;}}} \
 else{for(size_t i=0;i<n;i++){uint64_t u=dense_load##W(x,i);if(u&~c->im)return 1;state=at(g,0,state+local_u(g,u));if(state>>c->pulse_local&1){int rc=emit(c,deposit(state,g->sm,g->ss,g->sc),(uint32_t)i,e,cap,got);if(rc)return rc;}}} \
 *ps=state;return 0; \
}
DENSE_SEG(8,uint8_t)
DENSE_SEG(16,uint16_t)
DENSE_SEG(32,uint32_t)
DENSE_SEG(64,uint64_t)
static uint64_t raw_group_segment(const glyph_resident_ctx*c,const glyph_resident_group*g,uint64_t s,const void*x,size_t start,size_t end){
 switch(c->sample_bytes){case 1:return dense_segment8(c,g,s,x,start,end);case 2:return dense_segment16(c,g,s,x,start,end);case 4:return dense_segment32(c,g,s,x,start,end);default:return dense_segment64(c,g,s,x,start,end);}
}
int glyph_resident_samples_block(const glyph_resident_ctx*c,uint64_t s,const void*x,size_t n,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 if(!valid(c,s,x,n,e,cap,f,w))return 1;
 if(c->kind!=1)return glyph_resident_samples_sequential(c,s,x,n,e,cap,f,w);
 const glyph_resident_group*g=&c->group[c->pulse_group];unsigned ps=local_s(g,s);size_t got=0;
 int rc;switch(c->sample_bytes){case 1:rc=dense_pulse8(c,g,&ps,x,n,e,cap,&got);break;case 2:rc=dense_pulse16(c,g,&ps,x,n,e,cap,&got);break;case 4:rc=dense_pulse32(c,g,&ps,x,n,e,cap,&got);break;default:rc=dense_pulse64(c,g,&ps,x,n,e,cap,&got);break;}if(rc)return rc;
 uint64_t final=deposit(ps,g->sm,g->ss,g->sc);
 for(unsigned j=0;j<c->ng;j++){
  if(j==c->pulse_group)continue;g=&c->group[j];uint64_t state=s&g->sm;size_t start=0;
  if(g->sm&c->projection)for(size_t k=0;k<got;k++){
   size_t end=(size_t)e[k].tick+1;state=raw_group_segment(c,g,state,x,start,end);start=end;
   e[k].state|=extract(state,c->projection,c->projection_shift,c->projection_contiguous);
  }
  state=raw_group_segment(c,g,state,x,start,n);final|=state;
 }
 *f=final;*w=got;return 0;
}
/* Cost hint only. Uniformly distributed neighboring samples estimate
 * raw input density. A bounded exact pulse prefix detects output-rich
 * cases that would prevent block grouping. Sparse/unsupported workloads
 * use the existing raw run-discovery strategy. */
int glyph_resident_sample_strategy(const glyph_resident_ctx*c,uint64_t s,const void*x,size_t n){
 if(!c||c->magic!=VALID||(s&~c->sm)||n>GLYPH_RESIDENT_MAX_TICKS||(n&&!x))return -1;
 if(c->kind!=1||c->ng<2||c->ng>16||!c->all_contiguous||n<1024)return 0;
 unsigned mod=0,aff=0,observed=0;
 for(unsigned j=0;j<c->ng;j++){
  const glyph_resident_group*g=&c->group[j];
  if(g->modular==1||g->modular==2)mod++;
  if(g->modular==2&&!g->oc)return 0;
  if(g->modular==3){if(!g->block_ready)return 0;aff++;}
  if(j!=c->pulse_group&&(g->sm&c->projection))observed++;
 }
 if(!aff&&mod<2)return 0;
 unsigned changes=0;
 for(unsigned i=0;i<64;i++){
  size_t j=1+(size_t)((uint64_t)i*(n-2)/63);
  changes+=sample(c,x,j)!=sample(c,x,j-1);
 }
 if(changes<32)return 0;
 if(observed){
  const glyph_resident_group*g=&c->group[c->pulse_group];unsigned ps=local_s(g,s),events=0;
  for(unsigned i=0;i<64;i++){uint64_t u=sample(c,x,i);if(u&~c->im)return 0;ps=at(g,0,local_u(g,u)+ps);if((ps>>c->pulse_local&1)&&++events>16)return 0;}
 }
 return 1;
}
int glyph_resident_samples(const glyph_resident_ctx*c,uint64_t s,const void*x,size_t n,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 int strategy=glyph_resident_sample_strategy(c,s,x,n);if(strategy<0)return 1;
 return strategy?glyph_resident_samples_block(c,s,x,n,e,cap,f,w):glyph_resident_samples_sequential(c,s,x,n,e,cap,f,w);
}
int glyph_resident_runs_sequential(const glyph_resident_ctx*c,uint64_t s,const glyph_resident_run*x,size_t n,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){if(!valid(c,s,x,n,e,cap,f,w))return 1;if(c->kind==3)return glyph_mod_runs(&c->modular,s,x,n,e,cap,f,w);if(c->kind==2)return glyph_affine_runs(&c->affine,s,x,n,e,cap,f,w);size_t got=0;uint32_t tick=0;
 for(size_t i=0;i<n;i++){uint32_t len=x[i].ticks;uint64_t u=x[i].input;if(!len||len>GLYPH_RESIDENT_MAX_TICKS-tick||(u&~c->im))return 1;int rc=span(c,&s,u,len,tick,e,cap,&got);if(rc)return rc;tick+=len;}*f=s;*w=got;return 0;}
int glyph_resident_packed_runs_sequential(const glyph_resident_ctx*c,uint64_t s,const void*x,size_t bytes,uint32_t expected,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 if(bytes%12||expected>GLYPH_RESIDENT_MAX_TICKS)return 1;
 size_t n=bytes/12;if(!valid(c,s,x,n,e,cap,f,w))return 1;
 const uint8_t*p=x;
 if(c->kind==3)return glyph_mod_packed_runs(&c->modular,s,p,n,expected,e,cap,f,w);
 if(c->kind==2)return glyph_affine_packed_runs(&c->affine,s,p,n,expected,e,cap,f,w);
 size_t got=0;uint32_t tick=0;
 for(size_t i=0;i<n;i++,p+=12){
  uint32_t len=glyph_wire_ticks(p);uint64_t u=glyph_wire_input(p);
  if(!len||len>expected-tick||(u&~c->im))return 1;
  int rc=span(c,&s,u,len,tick,e,cap,&got);if(rc)return rc;tick+=len;
 }
 if(tick!=expected)return 1;*f=s;*w=got;return 0;
}
/* Exact group-local scan for held-input runs. The finite pulse group
 * first writes the complete global event timeline. Every independent
 * complement is then advanced across all relevant input changes and
 * every observed event boundary; unobserved groups need only their
 * final state. Output state bits are ORed in their original projection
 * order. No local input outside the proved support can affect a shard.
 * Scratch events are not published until all groups finish. */
typedef struct {const uint8_t*wire;const glyph_resident_run*native;size_t n;unsigned packed;} shard_runs;
static inline uint32_t shard_len(const shard_runs*r,size_t i){return r->packed?glyph_wire_ticks(r->wire+12*i):r->native[i].ticks;}
static inline uint64_t shard_u(const shard_runs*r,size_t i){return r->packed?glyph_wire_input(r->wire+12*i):r->native[i].input;}
static inline uint64_t advance_group(const glyph_resident_ctx*c,const glyph_resident_group*g,uint64_t s,uint64_t u,uint32_t n){
 if(!n)return s;
 return g->modular?mod_advance(c,g,s,u,n):deposit(jump(g,local_s(g,s),local_u(g,u),n),g->sm,g->ss,g->sc);
}
/* The run list has already been validated, so merged lengths are <= MAX_T. */
static inline size_t next_local_span(const shard_runs*r,size_t i,uint64_t mask,uint64_t*u,uint32_t*len){
 *u=shard_u(r,i)&mask;*len=shard_len(r,i);++i;
 while(i<r->n&&(shard_u(r,i)&mask)==*u){*len+=shard_len(r,i);++i;}return i;
}
static int run_shards(const glyph_resident_ctx*c,uint64_t initial,const shard_runs*r,uint32_t expected,unsigned check_expected,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 uint32_t total=0;
 for(size_t i=0;i<r->n;i++){uint32_t n=shard_len(r,i);if(!n||n>GLYPH_RESIDENT_MAX_TICKS-total||(shard_u(r,i)&~c->im))return 1;total+=n;}
 if(check_expected&&total!=expected)return 1;
 const glyph_resident_group*g=&c->group[c->pulse_group];uint64_t state=initial&g->sm,final=0,u,mask=g->im;uint32_t tick=0,len;size_t got=0,i=0;
 while(i<r->n){
  i=next_local_span(r,i,mask,&u,&len);unsigned base=local_u(g,u);uint32_t used=0;
  while(used<len){
   uint32_t d=at(g,g->levels+3,base+local_s(g,state));
   if(!d||d>len-used){state=advance_group(c,g,state,u,len-used);break;}
   state=advance_group(c,g,state,u,d);used+=d;
   int rc=emit(c,state,tick+used-1,e,cap,&got);if(rc)return rc;
  }
  tick+=len;
 }
 final=state;
 for(unsigned j=0;j<c->ng;j++){
  if(j==c->pulse_group)continue;g=&c->group[j];state=initial&g->sm;
  mask=g->im|g->operand;tick=0;i=0;size_t k=0;unsigned observed=!!(g->sm&c->projection);
  while(i<r->n){
   i=next_local_span(r,i,mask,&u,&len);uint32_t end=tick+len;
   if(observed)while(k<got&&e[k].tick<end){
    uint32_t boundary=e[k].tick+1;
    if(boundary<tick)return 1;
    state=advance_group(c,g,state,u,boundary-tick);tick=boundary;
    e[k].state|=extract(state,c->projection,c->projection_shift,c->projection_contiguous);++k;
   }
   state=advance_group(c,g,state,u,end-tick);tick=end;
  }
  if(observed&&k!=got)return 1;final|=state;
 }
 *f=final;*w=got;return 0;
}
int glyph_resident_runs_sharded(const glyph_resident_ctx*c,uint64_t s,const glyph_resident_run*x,size_t n,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 if(!valid(c,s,x,n,e,cap,f,w))return 1;
 if(c->kind!=1)return glyph_resident_runs_sequential(c,s,x,n,e,cap,f,w);
 shard_runs r={0,x,n,0};return run_shards(c,s,&r,0,0,e,cap,f,w);
}
int glyph_resident_packed_runs_sharded(const glyph_resident_ctx*c,uint64_t s,const void*x,size_t bytes,uint32_t expected,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 if(bytes%12||expected>GLYPH_RESIDENT_MAX_TICKS)return 1;
 size_t n=bytes/12;if(!valid(c,s,x,n,e,cap,f,w))return 1;
 if(c->kind!=1)return glyph_resident_packed_runs_sequential(c,s,x,bytes,expected,e,cap,f,w);
 shard_runs r={x,0,n,1};return run_shards(c,s,&r,expected,1,e,cap,f,w);
}
/* Cost-only dispatcher. Cheap distributed adjacent-pair samples measure
 * relevant local input changes. A bounded prefix of the exact pulse
 * automaton measures whether event boundaries will split most merged spans.
 * Either kernel is already exact; a poor estimate affects speed only. */
int glyph_resident_run_strategy(const glyph_resident_ctx*c,uint64_t s,const void*x,size_t units,unsigned packed){
 if(!c||c->magic!=VALID||(s&~c->sm)||packed>1||(packed&&units%12))return -1;
 size_t n=packed?units/12:units;
 if(n>GLYPH_RESIDENT_MAX_TICKS||(n&&!x))return -1;
 if(c->kind!=1||c->ng<2||c->ng>16||n<128)return 0;
 shard_runs r={packed?x:0,packed?0:x,n,packed};
 unsigned samples=64,saved=0,observed=0;
 for(unsigned j=0;j<c->ng;j++)if(j!=c->pulse_group&&(c->group[j].sm&c->projection))observed++;
 for(unsigned i=0;i<samples;i++){
  size_t j=1+(size_t)((uint64_t)i*(n-2)/(samples-1));
  uint64_t delta=shard_u(&r,j)^shard_u(&r,j-1);
  for(unsigned h=0;h<c->ng;h++)saved+=!(delta&(c->group[h].im|c->group[h].operand));
 }
 if(saved*5<3*samples*c->ng)return 0;
 if(observed){
  const glyph_resident_group*g=&c->group[c->pulse_group];
  unsigned local=local_s(g,s),events=0;
  for(unsigned i=0;i<32;i++){
   uint32_t len=shard_len(&r,i);uint64_t u=shard_u(&r,i);
   if(!len||len>GLYPH_RESIDENT_MAX_TICKS||(u&~c->im))return 0;
   unsigned base=local_u(g,u);uint32_t used=0;
   while(used<len){
    uint32_t d=at(g,g->levels+3,base+local);
    if(!d||d>len-used){local=jump(g,local,base,len-used);break;}
    if(++events>16)return 0;local=jump(g,local,base,d);used+=d;
   }
  }
 }
 return 1;
}
int glyph_resident_runs(const glyph_resident_ctx*c,uint64_t s,const glyph_resident_run*x,size_t n,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 int strategy=glyph_resident_run_strategy(c,s,x,n,0);if(strategy<0)return 1;
 return strategy?glyph_resident_runs_sharded(c,s,x,n,e,cap,f,w):glyph_resident_runs_sequential(c,s,x,n,e,cap,f,w);
}
int glyph_resident_packed_runs(const glyph_resident_ctx*c,uint64_t s,const void*x,size_t bytes,uint32_t expected,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 if(expected>GLYPH_RESIDENT_MAX_TICKS)return 1;
 int strategy=glyph_resident_run_strategy(c,s,x,bytes,1);if(strategy<0)return 1;
 return strategy?glyph_resident_packed_runs_sharded(c,s,x,bytes,expected,e,cap,f,w):glyph_resident_packed_runs_sequential(c,s,x,bytes,expected,e,cap,f,w);
}
/* Exact composition of independent groups for a repeated pattern.
 * Only used after the finite pulse group returns to the same boundary
 * state with zero events over a complete cycle. Therefore every skipped
 * copy has no pulse, irrespective of the independent complement state.
 * For a modular group each step is x+d or set(d); composition remains
 * x+D or set(D). Finite complements jump their own period-boundary orbit.
 */
static unsigned finite_period_step(const glyph_resident_ctx*c,const glyph_resident_group*g,unsigned s,const void*x,size_t len){
 for(size_t j=0;j<len;j++)s=at(g,0,local_u(g,sample(c,x,j))+s);return s;
}
static unsigned finite_period_skip(const glyph_resident_ctx*c,const glyph_resident_group*g,unsigned s,const void*x,size_t len,uint32_t n){
 unsigned anchor=s;uint32_t i=0,anchor_at=0,power=1;
 while(i<n){s=finite_period_step(c,g,s,x,len);++i;
  if(s==anchor){uint32_t cycle=i-anchor_at,tail=(n-i)%cycle;while(tail--)s=finite_period_step(c,g,s,x,len);return s;}
  if(i-anchor_at==power){anchor=s;anchor_at=i;power*=2;}
 }return s;
}
static uint64_t modular_period_skip(const glyph_resident_ctx*c,const glyph_resident_group*g,uint64_t s,const void*x,size_t len,uint32_t n){
 uint64_t z=0;unsigned set=0;
 for(size_t j=0;j<len;j++){
  uint64_t u=sample(c,x,j),key=extract(u,g->im,g->is,g->ic);
  set|=g->modular==1?rd16(g->data+10*key)!=0:rd16(g->data+8+2*key)>=3;
  z=mod_advance(c,g,z,u,1);
 }
 uint64_t d=extract(z,g->sm,g->ss,g->sc),initial=extract(s,g->sm,g->ss,g->sc);
 return deposit((set?d:initial+d*n)&g->wm,g->sm,g->ss,g->sc);
}
static uint64_t gf_local_apply(const uint64_t*a,uint64_t x){uint64_t y=0;while(x){unsigned j=tz(x);x&=x-1;y^=a[j];}return y;}
static uint64_t affine_period_skip(const glyph_resident_ctx*c,const glyph_resident_group*g,uint64_t s,const void*x,size_t len,uint32_t n){
 uint64_t a[64],next[64],b=0,state=extract(s,g->sm,g->ss,g->sc);
 for(unsigned j=0;j<g->sb;j++)a[j]=affine_linear(c,g,UINT64_C(1)<<j,len);
 for(size_t j=0;j<len;j++)b=affine_advance(c,g,b,sample(c,x,j),1);
 b=extract(b,g->sm,g->ss,g->sc);
 while(n){if(n&1)state=gf_local_apply(a,state)^b;n>>=1;if(!n)break;
  b=gf_local_apply(a,b)^b;for(unsigned j=0;j<g->sb;j++)next[j]=gf_local_apply(a,a[j]);memcpy(a,next,g->sb*sizeof(uint64_t));
 }return deposit(state,g->sm,g->ss,g->sc);
}
static uint64_t mixed_period_skip(const glyph_resident_ctx*c,uint64_t s,const void*x,size_t len,uint32_t n){
 uint64_t out=0;
 for(unsigned i=0;i<c->ng;i++){
  const glyph_resident_group*g=&c->group[i];
  if(i==c->pulse_group)out|=s&g->sm; /* exact recurrence established */
  else if(g->modular==3)out|=affine_period_skip(c,g,s,x,len,n);
  else if(g->modular)out|=modular_period_skip(c,g,s,x,len,n);
  else out|=deposit(finite_period_skip(c,g,local_s(g,s),x,len,n),g->sm,g->ss,g->sc);
 }return out;
}
int glyph_resident_periodic(const glyph_resident_ctx*c,uint64_t s,const void*x,size_t len,uint32_t reps,uint32_t tail,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 if(!valid(c,s,x,len,e,cap,f,w))return 1;if(c->kind==3)return glyph_mod_periodic(&c->modular,s,x,len,reps,tail,e,cap,f,w);if(c->kind==2)return glyph_affine_periodic(&c->affine,s,x,len,reps,tail,e,cap,f,w);if(!len){if(reps||tail)return 1;*f=s;*w=0;return 0;}if(tail>=len||(uint64_t)len*reps+tail>GLYPH_RESIDENT_MAX_TICKS)return 1;
 for(size_t j=0;j<len;j++)if(sample(c,x,j)&~c->im)return 1;size_t got=0,anchor_event=0;uint32_t tick=0,i=0,anchor_rep=0,power=1;uint64_t anchor=s;int found=0;
 unsigned mixed=0;for(unsigned j=0;j<c->ng;j++)mixed|=c->group[j].modular;
 mixed=!!mixed&&len<=4096&&reps>=16;
 const glyph_resident_group*pg=&c->group[c->pulse_group];unsigned pulse_anchor=local_s(pg,s);
 uint32_t pulse_anchor_rep=0,pulse_power=1;size_t pulse_anchor_got=0;

 while(i<reps){uint64_t next;size_t n;int rc=glyph_resident_samples(c,s,x,len,e?e+got:NULL,cap-got,&next,&n);if(rc)return rc;for(size_t j=0;j<n;j++)e[got+j].tick+=tick;got+=n;s=next;tick+=(uint32_t)len;++i;
  if(mixed){
   unsigned ps=local_s(pg,s);
   if(ps==pulse_anchor){
    uint32_t cycle=i-pulse_anchor_rep,skip=((reps-i)/cycle)*cycle;
    if(got==pulse_anchor_got&&skip>=16){s=mixed_period_skip(c,s,x,len,skip);i+=skip;tick+=(uint32_t)len*skip;found=1;}
    mixed=0;
   }else if(i-pulse_anchor_rep==pulse_power){pulse_anchor=ps;pulse_anchor_rep=i;pulse_anchor_got=got;pulse_power*=2;}
  }
  if(!found){if(s==anchor){uint32_t cycle=i-anchor_rep,copies=(reps-i)/cycle,dt=(uint32_t)len*cycle;size_t events=got-anchor_event;if(events&&copies>(cap-got)/events)return 2;
   if(events)for(uint32_t k=1;k<=copies;k++)for(size_t j=0;j<events;j++){glyph_resident_event v=e[anchor_event+j];v.tick+=k*dt;e[got++]=v;}i+=copies*cycle;tick+=copies*dt;found=1;
  }else if(i-anchor_rep==power){anchor_rep=i;anchor_event=got;anchor=s;power=power<GLYPH_RESIDENT_MAX_TICKS/2?power*2:GLYPH_RESIDENT_MAX_TICKS;}}}
 if(tail){uint64_t next;size_t n;int rc=glyph_resident_samples(c,s,x,tail,e?e+got:NULL,cap-got,&next,&n);if(rc)return rc;for(size_t j=0;j<n;j++)e[got+j].tick+=tick;got+=n;s=next;}*f=s;*w=got;return 0;
}
