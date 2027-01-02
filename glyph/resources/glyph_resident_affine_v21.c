#include "glyph_resident_trace.h"
#include <string.h>
#define MAX_T GLYPH_RESIDENT_MAX_TICKS
#define MAX_WORDS 131072u
static inline uint64_t rd(const uint8_t *p){
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__==__ORDER_LITTLE_ENDIAN__
 uint64_t v;memcpy(&v,p,8);return v;
#else
 uint64_t v=0;for(unsigned i=0;i<8;i++)v|=(uint64_t)p[i]<<(8*i);return v;
#endif
}
static uint64_t maskw(unsigned n){return n==64?UINT64_MAX:(UINT64_C(1)<<n)-1;}
static unsigned tz(uint64_t v){unsigned k=0;while(v&&!(v&1)){v>>=1;k++;}return k;}
static unsigned pc(uint64_t v){unsigned k=0;while(v){v&=v-1;k++;}return k;}
static uint64_t extract(uint64_t x,uint64_t m){uint64_t y=0,b=1;while(m){uint64_t bit=m&-m;if(x&bit)y|=b;m^=bit;b<<=1;}return y;}
static inline uint64_t shifted(uint64_t v,int s){return s>=0?v<<s:v>>-s;}
static inline uint64_t group(const glyph_aff_shift*g,uint64_t x,uint64_t u){return shifted((g->side?u:x)&g->mask,g->shift);}
static inline uint64_t data_crc(const glyph_aff_ctx*c,uint64_t x,uint64_t u){const glyph_aff_chunk*t=c->chunks;uint64_t i=(x&c->index[0].mask)^(u&c->index[1].mask);return c->constant^(((x&c->shift[0].mask)<<c->shift_left[0])>>c->shift_right[0])^rd(t->table+8*i);}
static inline uint64_t data_state(const glyph_aff_ctx*c,uint64_t x){uint64_t y=c->constant;
#define G(J) ((((x&c->shift[J].mask)<<c->shift_left[J])>>c->shift_right[J]))
 switch(c->shift_count){case 8:y^=G(7);/* fallthrough */case 7:y^=G(6);/* fallthrough */case 6:y^=G(5);/* fallthrough */case 5:y^=G(4);/* fallthrough */case 4:y^=G(3);/* fallthrough */case 3:y^=G(2);/* fallthrough */case 2:y^=G(1);/* fallthrough */case 1:y^=G(0);default:break;}
#undef G
 return y;}
/* Immediate-width reusable shapes: admitted ONLY from exact plan masks. */
static inline unsigned parity64(uint64_t x){
#if defined(__GNUC__) || defined(__clang__)
 return __builtin_parityll(x);
#else
 x^=x>>32;x^=x>>16;x^=x>>8;x^=x>>4;return (0x6996u>>(x&15))&1;
#endif
}
static inline uint64_t data_crc32(const glyph_aff_ctx*c,uint64_t x,uint64_t u){return c->constant^((uint32_t)x>>8)^rd(c->chunks[0].table+8*((x^u)&255));}
static inline uint64_t data_feedback_left(const glyph_aff_ctx*c,uint64_t x){return c->constant^((x<<1)&c->affmask)^parity64(x&c->tap_mask);}
static inline uint64_t data_feedback_right(const glyph_aff_ctx*c,uint64_t x){return c->constant^((x&c->affmask)>>1)^((uint64_t)parity64(x&c->tap_mask)<<c->feedback_bit);}
static inline uint64_t data_step(const glyph_aff_ctx*c,uint64_t x,uint64_t u){uint64_t y=c->constant;
 if(c->native_shape==1)return data_crc32(c,x,u);if(c->native_shape==2)return data_feedback_left(c,x);if(c->native_shape==3)return data_feedback_right(c,x);if(c->fast_crc)return data_crc(c,x,u);if(c->fast_state)return data_state(c,x);
 for(unsigned j=0;j<c->shift_count;j++)y^=group(&c->shift[j],x,u);
 for(unsigned j=0;j<c->chunk_count;j++){const glyph_aff_chunk*t=&c->chunks[j];uint64_t i=0;for(unsigned k=0;k<t->count;k++)i^=group(&c->index[t->first+k],x,u);y^=rd(t->table+8*i);}return y;
}
static inline unsigned gate(const glyph_aff_ctx*c,uint64_t u){return (u&c->pim)==c->piv;}
static inline uint64_t step(const glyph_aff_ctx*c,uint64_t x,uint64_t u){return data_step(c,x,u)|((uint64_t)(gate(c,u)&&((x&c->psm)==c->psv))<<c->pulse);}
static inline uint64_t lin_apply(const glyph_aff_ctx*c,unsigned k,uint64_t x){unsigned lanes=1u<<c->lin_bits;const uint8_t*t=c->linear+8*(size_t)k*c->lin_count*lanes;uint64_t y=0;
 if(c->lin_count==4&&c->lin_bits==8&&c->lin_pos[0]==0&&c->lin_pos[1]==8&&c->lin_pos[2]==16&&c->lin_pos[3]==24)return rd(t+8*(x&255))^rd(t+8*(256+(x>>8&255)))^rd(t+8*(512+(x>>16&255)))^rd(t+8*(768+(x>>24&255)));
 for(unsigned j=0;j<c->lin_count;j++)y^=rd(t+8*((size_t)j*lanes+((x>>c->lin_pos[j])&(lanes-1))));return y;}
static uint64_t lin_jump(const glyph_aff_ctx*c,uint64_t x,uint32_t n){for(unsigned k=0;n;n>>=1,++k)if(n&1)x=lin_apply(c,k,x);return x;}
static int read_group(glyph_aff_shift*g,const uint8_t**p,size_t*left,uint64_t sm,uint64_t im,uint64_t dest){
 if(*left<3)return 1;uint64_t side=rd(*p),shift=rd(*p+8),m=rd(*p+16);*p+=24;*left-=3;if(side>1||shift>126||!m||(m&~(side?im:sm)))return 1;
 int s=(int)shift-63;uint64_t v=shifted(m,s);if((v&~dest)||shifted(v,-s)!=m)return 1;g->mask=m;g->shift=s;g->side=side;return 0;
}
int glyph_affine_init(glyph_aff_ctx*c,const void*blob,size_t bytes){
 if(!c||!blob||bytes<136)return 1;const uint8_t*p=blob;if(memcmp(p,"GLYRAF01",8))return 1;p+=8;uint64_t h[16];for(unsigned i=0;i<16;i++)h[i]=rd(p+8*i);p+=128;
 if(!h[0]||h[0]>64||!h[1]||h[1]>64||h[2]>=h[0]||h[10]>256||h[11]>16||(h[12]!=4&&h[12]!=8)||h[13]>16||h[14]>65536||h[15]>MAX_WORDS||bytes!=136+8*(size_t)h[15])return 1;
 memset(c,0,sizeof(*c));c->sw=h[0];c->iw=h[1];c->pulse=h[2];c->sm=maskw(c->sw);c->im=maskw(c->iw);c->projection=h[3];c->constant=h[4];c->affmask=h[5];c->psm=h[6];c->psv=h[7];c->pim=h[8];c->piv=h[9];
 if(c->affmask!=(c->sm^(UINT64_C(1)<<c->pulse))||(c->projection&~c->sm)||!(c->projection&(UINT64_C(1)<<c->pulse))||(c->constant&~c->affmask)||(c->psm&~c->sm)||(c->psv&~c->psm)||!c->pim||(c->pim&~c->im)||(c->piv&~c->pim))return 1;
 c->projection_shift=tz(c->projection);c->projection_contiguous=(c->projection>>c->projection_shift)==maskw(pc(c->projection));c->sample_bytes=c->iw<=8?1:c->iw<=16?2:c->iw<=32?4:8;
 size_t left=h[15];c->shift_count=h[10];c->chunk_count=h[11];c->lin_bits=h[12];c->lin_count=h[13];
 for(unsigned j=0;j<c->shift_count;j++)if(read_group(&c->shift[j],&p,&left,c->sm,c->im,c->affmask))return 1;
 for(unsigned j=0;j<c->chunk_count;j++){if(left<2)return 1;uint64_t entries=rd(p),count=rd(p+8);p+=16;left-=2;
  if(entries<2||entries>256||(entries&(entries-1))||!count||count>128-c->index_count)return 1;glyph_aff_chunk*t=&c->chunks[j];t->entries=entries;t->first=c->index_count;t->count=count;
  for(unsigned k=0;k<count;k++)if(read_group(&c->index[c->index_count++],&p,&left,c->sm,c->im,entries-1))return 1;
  if(entries>left)return 1;t->table=p;p+=8*entries;left-=entries;if(rd(t->table))return 1;
  for(unsigned k=0;k<entries;k++){uint64_t v=rd(t->table+8*k),want=0;for(unsigned b=1;b<entries;b<<=1)if(k&b)want^=rd(t->table+8*b);if(v!=want||(v&~c->affmask))return 1;}
 }
 if(left<c->lin_count)return 1;unsigned last=0;for(unsigned j=0;j<c->lin_count;j++){uint64_t v=rd(p);p+=8;--left;if(v>=c->sw||v%c->lin_bits||(j&&v<=last))return 1;last=v;c->lin_pos[j]=v;}
 unsigned lanes=1u<<c->lin_bits;if(h[14]!=27*(uint64_t)c->lin_count*lanes||left!=h[14])return 1;c->linear=p;
 for(unsigned k=0;k<27;k++)for(unsigned j=0;j<c->lin_count;j++){const uint8_t*t=p+8*((size_t)k*c->lin_count+j)*lanes;if(rd(t))return 1;
  for(unsigned a=0;a<lanes;a++){uint64_t v=rd(t+8*a),want=0;for(unsigned b=1;b<lanes;b<<=1)if(a&b)want^=rd(t+8*b);if(v!=want||(v&~c->affmask))return 1;
   if(c->lin_pos[j]+c->lin_bits>c->sw&&(a>>(c->sw-c->lin_pos[j]))&&v!=rd(t+8*(a&(unsigned)maskw(c->sw-c->lin_pos[j]))))return 1;}}
 /* Validate all 27 linear powers on each state basis vector, including
  * omitted zero columns. This plus LUT linearity proves each power for
  * every packed state; source proof separately establishes direct step. */
 uint64_t constant=data_step(c,0,0);
 for(unsigned k=0;k<27;k++)for(unsigned j=0;j<c->sw;j++){uint64_t v=UINT64_C(1)<<j;uint64_t want=k?lin_apply(c,k-1,lin_apply(c,k-1,v)):(data_step(c,v,0)^constant);if(lin_apply(c,k,v)!=want)return 1;}
 /* Recognize standard two-source XOR lookup shape, not CRC-specific. */
 if(c->shift_count==1&&c->chunk_count==1&&c->chunks[0].count==2&&c->index[0].side==0&&c->index[1].side==1&&!c->index[0].shift&&!c->index[1].shift)c->fast_crc=1;
 if(!c->chunk_count&&c->shift_count<=8){c->fast_state=1;for(unsigned j=0;j<c->shift_count;j++)if(c->shift[j].side)c->fast_state=0;}
 if(c->fast_crc||c->fast_state)for(unsigned j=0;j<c->shift_count;j++){int d=c->shift[j].shift;c->shift_left[j]=d>=0?d:0;c->shift_right[j]=d<0?-d:0;}
 if(c->fast_crc&&c->sw==33&&c->pulse==32&&c->shift[0].side==0&&c->shift[0].shift==-8&&c->shift[0].mask==UINT64_C(0xffffff00)&&c->index[0].mask==255&&c->index[1].mask==255&&c->chunks[0].entries==256){c->native_shape=1;for(unsigned j=0;j<256;j++)c->crc32_table[j]=(uint32_t)rd(c->chunks[0].table+8*j);}
 if(c->native_shape==1&&c->sample_bytes==2&&c->im==511&&c->pim==256&&c->piv==256&&!(c->psm>>32)){
  /* Eight steps can be folded if every input guard is false.  A(x)
   * is the source-derived linear part; B(b)=LUT[b].  The first four
   * byte columns of A^8 equal A^(7-j)B, so combine state and data bytes.
   * Verify that identity on every value of each independent state byte.
   * No polynomial is assumed.  The affine constant is preserved. */
  for(unsigned j=0;j<8;j++)for(unsigned b=0;b<256;b++){uint32_t v=c->crc32_table[b];for(unsigned k=j+1;k<8;k++)v=(v>>8)^c->crc32_table[v&255];c->crc32_slice[j][b]=v;}
  for(unsigned j=0;j<4;j++)for(unsigned b=0;b<256;b++){uint32_t v=(uint32_t)b<<(8*j);for(unsigned k=0;k<8;k++)v=(v>>8)^c->crc32_table[v&255];if(v!=c->crc32_slice[j][b])return 1;}
  uint32_t z=0;for(unsigned k=0;k<8;k++)z=(z>>8)^c->crc32_table[z&255]^(uint32_t)c->constant;c->crc32_c8=z;c->crc_slice=1;
 }

 // Feedback bit can use ANY original state taps, including old pulse.
 // Exactly one full-word shift and all other groups single-column
 // dependencies to the vacated bit. No data input or overlapping outputs.
 if(c->fast_state&&c->pulse==c->sw-1&&c->pulse>=2){unsigned w=c->pulse;
  for(int dir=1;dir>=-1;dir-=2){uint64_t shift_mask=dir>0?maskw(w-1):(maskw(w)&~UINT64_C(1)),dest=dir>0?1:(UINT64_C(1)<<(w-1));unsigned count=0;uint64_t taps=0;int ok=1;
   for(unsigned j=0;j<c->shift_count;j++){const glyph_aff_shift*g=&c->shift[j];if(g->shift==dir&&g->mask==shift_mask){count++;continue;}if(g->side||shifted(g->mask,g->shift)!=dest){ok=0;break;}taps^=g->mask;}
   if(ok&&count==1){c->native_shape=dir>0?2:3;c->feedback_bit=dir>0?0:w-1;c->tap_mask=taps;break;}
  }
 }

 return 0;
}
static inline uint64_t sample(const glyph_aff_ctx*c,const void*v,size_t i){const uint8_t*p=(const uint8_t*)v+i*c->sample_bytes;switch(c->sample_bytes){case 1:return *p;case 2:{uint16_t x;memcpy(&x,p,2);return x;}case 4:{uint32_t x;memcpy(&x,p,4);return x;}default:{uint64_t x;memcpy(&x,p,8);return x;}}}
static inline int emit(const glyph_aff_ctx*c,uint64_t s,uint32_t t,glyph_resident_event*e,size_t cap,size_t*got){if(*got==cap)return 2;e[*got]=(glyph_resident_event){t,c->projection_contiguous?(s&c->projection)>>c->projection_shift:extract(s,c->projection)};++*got;return 0;}
static int span(const glyph_aff_ctx*c,uint64_t*s,uint64_t u,uint32_t len,uint32_t tick,glyph_resident_event*e,size_t cap,size_t*got){
 if(len>=32&&!gate(c,u)){uint64_t a=data_step(c,0,u),x=*s;for(unsigned k=0;len;len>>=1,k++){if(len&1)x=lin_apply(c,k,x)^a;if(len>1)a=lin_apply(c,k,a)^a;}*s=x;return 0;}
 uint32_t i=0,anchor_i=0,power=1;uint64_t anchor=*s;size_t anchor_event=*got;int found=len<1024;
 while(i<len){*s=step(c,*s,u);if(*s>>c->pulse&1){int rc=emit(c,*s,tick+i,e,cap,got);if(rc)return rc;}++i;
  if(!found){if(*s==anchor){uint32_t cycle=i-anchor_i,copies=(len-i)/cycle;size_t events=*got-anchor_event;if(events&&copies>(cap-*got)/events)return 2;
   if(events)for(uint32_t k=1;k<=copies;k++)for(size_t j=0;j<events;j++){glyph_resident_event v=e[anchor_event+j];v.tick+=k*cycle;e[(*got)++]=v;}i+=copies*cycle;found=1;
  }else if(i-anchor_i==power){anchor_i=i;anchor=*s;anchor_event=*got;power=power<MAX_T/2?power*2:MAX_T;}}}
 return 0;
}
static int period_zero(const glyph_aff_ctx*c,uint64_t state,const void*x,size_t len,uint32_t reps,uint32_t tail,uint64_t*f){
 if(!len||len>4096||reps<16)return 0;uint64_t a=0;for(size_t j=0;j<len;j++){uint64_t u=sample(c,x,j);if((u&~c->im)||gate(c,u))return 0;a=data_step(c,a,u);}
 uint32_t stride=(uint32_t)len;for(uint32_t q=reps;q;q>>=1){if(q&1)state=lin_jump(c,state,stride)^a;if(q>1){a=lin_jump(c,a,stride)^a;stride*=2;}}
 for(unsigned j=0;j<tail;j++)state=data_step(c,state,sample(c,x,j));*f=state;return 1;
}
/* Dense data feedback for the verified word-byte shape.  The source
 * old pulse is not in the data or predicate dependency cone here.  Thus
 * keeping the 32-bit data path and pulse bit separately is exact; select
 * only if the predicate omits old pulse.  Compact table is a checked
 * 32-bit copy of the validated linear XOR table.  Payload extraction
 * remains unchanged. */
#define CRC_DENSE(W,T,FULL) \
static inline int crc_dense##W##FULL(const glyph_aff_ctx*restrict c,uint64_t*restrict state,const uint8_t*restrict data,size_t i,size_t end,glyph_resident_event*restrict e,size_t cap,size_t*restrict got){ \
 const uint32_t*table=c->crc32_table;const uint32_t constant=(uint32_t)c->constant,psm=(uint32_t)c->psm,psv=(uint32_t)c->psv;const uint64_t pim=c->pim,piv=c->piv,invalid=~c->im;uint32_t x=(uint32_t)*state;unsigned pulse=(unsigned)(*state>>32); \
 for(;i<end;i++){T sample;memcpy(&sample,data+i*sizeof(T),sizeof(T));uint64_t u=sample;if(u&invalid)return 1; \
  pulse=(u&pim)==piv&&((FULL?x:(x&psm))==psv);x=constant^(x>>8)^table[(x^u)&255]; \
  if(pulse){int rc=emit(c,(uint64_t)x|(UINT64_C(1)<<32),(uint32_t)i,e,cap,got);if(rc)return rc;}} \
 *state=(uint64_t)x|((uint64_t)pulse<<32);return 0;}
CRC_DENSE(8,uint8_t,0)
CRC_DENSE(8,uint8_t,1)
CRC_DENSE(16,uint16_t,0)
CRC_DENSE(16,uint16_t,1)
CRC_DENSE(32,uint32_t,0)
CRC_DENSE(32,uint32_t,1)
CRC_DENSE(64,uint64_t,0)
CRC_DENSE(64,uint64_t,1)
/* Fixed-width input contract recognized above.  If all high bytes
 * in an eight-sample block are zero, all input bits are valid and
 * the source pulse guard is false for the WHOLE block.  Otherwise
 * replay those samples chronologically with normal validation.
 * Native endian loads preserve every independent uint16 sample. */
#define HIGH_BYTES UINT64_C(0xff00ff00ff00ff00)
static inline int slice_candidate(const uint8_t*x,size_t i,size_t m){
 if(m<16)return 0;unsigned count=0;uint64_t v;for(unsigned j=0;j<4;j++){memcpy(&v,x+2*i+8*j,8);uint64_t z=v&HIGH_BYTES;while(z){z&=z-1;if(++count>2)return 0;}}return 1;
}
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__==__ORDER_BIG_ENDIAN__
#define BYTE_LANE(v,j) ((uint8_t)((v)>>(16*(3-(j)))))
#elif defined(__BYTE_ORDER__) && __BYTE_ORDER__==__ORDER_LITTLE_ENDIAN__
#define BYTE_LANE(v,j) ((uint8_t)((v)>>(16*(j))))
#else
static inline uint8_t lane_native(uint64_t v,unsigned j){uint16_t u[4];memcpy(u,&v,8);return (uint8_t)u[j];}
#define BYTE_LANE(v,j) lane_native(v,j)
#endif
static inline int crc_slice_dense(const glyph_aff_ctx*restrict c,uint64_t*restrict state,const uint8_t*restrict data,size_t i,size_t end,glyph_resident_event*restrict e,size_t cap,size_t*restrict got){
 const uint32_t (*t)[256]=c->crc32_slice;uint32_t x=(uint32_t)*state,psm=(uint32_t)c->psm,psv=(uint32_t)c->psv,constant=(uint32_t)c->constant;unsigned pulse=(unsigned)(*state>>32);
 for(;end-i>=8;){
  uint64_t a,b;memcpy(&a,data+2*i,8);memcpy(&b,data+2*i+8,8);
  if(!((a|b)&HIGH_BYTES)){
   x=c->crc32_c8^t[0][BYTE_LANE(a,0)^(x&255)]^t[1][BYTE_LANE(a,1)^(x>>8&255)]^t[2][BYTE_LANE(a,2)^(x>>16&255)]^t[3][BYTE_LANE(a,3)^(x>>24)]^t[4][BYTE_LANE(b,0)]^t[5][BYTE_LANE(b,1)]^t[6][BYTE_LANE(b,2)]^t[7][BYTE_LANE(b,3)];pulse=0;i+=8;
  }else{
   size_t stop=i+8;for(;i<stop;i++){uint16_t u;memcpy(&u,data+2*i,2);if(u&~511u)return 1;pulse=(u&256)&&((x&psm)==psv);x=constant^(x>>8)^c->crc32_table[(x^u)&255];if(pulse){int rc=emit(c,(uint64_t)x|(UINT64_C(1)<<32),(uint32_t)i,e,cap,got);if(rc)return rc;}}
  }
 }
 for(;i<end;i++){uint16_t u;memcpy(&u,data+2*i,2);if(u&~511u)return 1;pulse=(u&256)&&((x&psm)==psv);x=constant^(x>>8)^c->crc32_table[(x^u)&255];if(pulse){int rc=emit(c,(uint64_t)x|(UINT64_C(1)<<32),(uint32_t)i,e,cap,got);if(rc)return rc;}}
 *state=(uint64_t)x|((uint64_t)pulse<<32);return 0;
}
#undef BYTE_LANE
#undef HIGH_BYTES
/* Typed width dispatch and adaptive raw path. Data shape is selected once
 * per dense chunk. Sparse runs retain zero-pulse affine and cycle proofs. */
#define RAW(W,T) \
static inline T load##W(const uint8_t*x,size_t i){T v;memcpy(&v,x+i*sizeof(T),sizeof(T));return v;} \
static size_t end##W(const uint8_t*x,size_t n,size_t i,T u){++i;if(sizeof(T)<8){const size_t lanes=8/sizeof(T);uint64_t pat=(UINT64_MAX/(uint64_t)(T)~(T)0)*(uint64_t)u;while(n-i>=lanes){uint64_t v;memcpy(&v,x+i*sizeof(T),8);if(v!=pat)break;i+=lanes;}}while(i<n&&load##W(x,i)==u)++i;return i;} \
static int raw##W(const glyph_aff_ctx*c,uint64_t s,const uint8_t*x,size_t n,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){size_t got=0,i=0; \
 while(i<n){size_t m=n-i<64?n-i:64,ch=0;for(size_t j=1;j<m;j++)ch+=load##W(x,i+j)!=load##W(x,i+j-1); \
  if(m<=16||ch*8>=m){size_t end=n-i<1024?n:i+1024; \
   if(W==16&&c->crc_slice&&slice_candidate(x,i,m)){int rc=crc_slice_dense(c,&s,x,i,end,e,cap,&got);if(rc)return rc;i=end;} \
   else if(c->native_shape==1&&!(c->psm>>32)){int rc=c->psm==UINT32_MAX?crc_dense##W##1(c,&s,x,i,end,e,cap,&got):crc_dense##W##0(c,&s,x,i,end,e,cap,&got);if(rc)return rc;i=end;} \
   else if(c->native_shape==1){for(;i<end;i++){uint64_t u=load##W(x,i);if(u&~c->im)return 1;unsigned pulse=gate(c,u)&&((s&c->psm)==c->psv);s=data_crc32(c,s,u)|((uint64_t)pulse<<c->pulse);if(pulse){int rc=emit(c,s,(uint32_t)i,e,cap,&got);if(rc)return rc;}}} \
   else if(c->native_shape==2){for(;i<end;i++){uint64_t u=load##W(x,i);if(u&~c->im)return 1;unsigned pulse=gate(c,u)&&((s&c->psm)==c->psv);s=data_feedback_left(c,s)|((uint64_t)pulse<<c->pulse);if(pulse){int rc=emit(c,s,(uint32_t)i,e,cap,&got);if(rc)return rc;}}} \
   else if(c->native_shape==3){for(;i<end;i++){uint64_t u=load##W(x,i);if(u&~c->im)return 1;unsigned pulse=gate(c,u)&&((s&c->psm)==c->psv);s=data_feedback_right(c,s)|((uint64_t)pulse<<c->pulse);if(pulse){int rc=emit(c,s,(uint32_t)i,e,cap,&got);if(rc)return rc;}}} \
   else if(c->fast_crc){for(;i<end;i++){uint64_t u=load##W(x,i);if(u&~c->im)return 1;unsigned pulse=gate(c,u)&&((s&c->psm)==c->psv);s=data_crc(c,s,u)|((uint64_t)pulse<<c->pulse);if(pulse){int rc=emit(c,s,(uint32_t)i,e,cap,&got);if(rc)return rc;}}} \
   else if(c->fast_state){for(;i<end;i++){uint64_t u=load##W(x,i);if(u&~c->im)return 1;unsigned pulse=gate(c,u)&&((s&c->psm)==c->psv);s=data_state(c,s)|((uint64_t)pulse<<c->pulse);if(pulse){int rc=emit(c,s,(uint32_t)i,e,cap,&got);if(rc)return rc;}}} \
   else {for(;i<end;i++){uint64_t u=load##W(x,i);if(u&~c->im)return 1;s=step(c,s,u);if(s>>c->pulse&1){int rc=emit(c,s,(uint32_t)i,e,cap,&got);if(rc)return rc;}}} \
  }else{T u=load##W(x,i);if((uint64_t)u&~c->im)return 1;size_t end=end##W(x,n,i,u);int rc=span(c,&s,u,(uint32_t)(end-i),(uint32_t)i,e,cap,&got);if(rc)return rc;i=end;}}*f=s;*w=got;return 0;}
RAW(8,uint8_t)
RAW(16,uint16_t)
RAW(32,uint32_t)
RAW(64,uint64_t)
static int raw_base(const glyph_aff_ctx*c,uint64_t s,const void*x,size_t n,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){switch(c->sample_bytes){case 1:return raw8(c,s,x,n,e,cap,f,w);case 2:return raw16(c,s,x,n,e,cap,f,w);case 4:return raw32(c,s,x,n,e,cap,f,w);default:return raw64(c,s,x,n,e,cap,f,w);}}
int glyph_affine_samples(const glyph_aff_ctx*c,uint64_t s,const void*x,size_t n,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 if(n>=4096){uint16_t pi[512]={0};for(unsigned i=1;i<512;i++){unsigned j=pi[i-1];uint64_t v=sample(c,x,i);while(j&&v!=sample(c,x,j))j=pi[j-1];if(v==sample(c,x,j))++j;pi[i]=j;}size_t len=512-pi[511];uint64_t z;
  if(len>=2&&len<=256&&n/len>=32&&period_zero(c,s,x,len,(uint32_t)(n/len),(uint32_t)(n%len),&z)&&!memcmp((const uint8_t*)x+len*c->sample_bytes,x,(n-len)*c->sample_bytes)){*f=z;*w=0;return 0;}}
 return raw_base(c,s,x,n,e,cap,f,w);}
int glyph_affine_runs(const glyph_aff_ctx*c,uint64_t s,const glyph_resident_run*x,size_t n,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){size_t got=0;uint32_t tick=0;for(size_t i=0;i<n;i++){uint32_t len=x[i].ticks;uint64_t u=x[i].input;if(!len||len>MAX_T-tick||(u&~c->im))return 1;int rc=span(c,&s,u,len,tick,e,cap,&got);if(rc)return rc;tick+=len;}*f=s;*w=got;return 0;}
int glyph_affine_packed_runs(const glyph_aff_ctx*c,uint64_t s,const uint8_t*x,size_t n,uint32_t expected,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 size_t got=0;uint32_t t=0;
 for(size_t i=0;i<n;i++,x+=12){uint32_t len=glyph_wire_ticks(x);uint64_t u=glyph_wire_input(x);if(!len||len>expected-t||(u&~c->im))return 1;int rc=span(c,&s,u,len,t,e,cap,&got);if(rc)return rc;t+=len;}
 if(t!=expected)return 1;*f=s;*w=got;return 0;
}
int glyph_affine_periodic(const glyph_aff_ctx*c,uint64_t s,const void*x,size_t len,uint32_t reps,uint32_t tail,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 if(!len){if(reps||tail)return 1;*f=s;*w=0;return 0;}if(tail>=len||(uint64_t)len*reps+tail>MAX_T)return 1;for(size_t j=0;j<len;j++)if(sample(c,x,j)&~c->im)return 1;
 uint64_t z;if(period_zero(c,s,x,len,reps,tail,&z)){*f=z;*w=0;return 0;}
 size_t got=0,anchor_event=0;uint32_t tick=0,i=0,anchor_rep=0,power=1;uint64_t anchor=s;int found=0;
 while(i<reps){uint64_t next;size_t n;int rc=raw_base(c,s,x,len,e?e+got:NULL,cap-got,&next,&n);if(rc)return rc;for(size_t j=0;j<n;j++)e[got+j].tick+=tick;got+=n;s=next;tick+=(uint32_t)len;++i;
  if(!found){if(s==anchor){uint32_t cycle=i-anchor_rep,copies=(reps-i)/cycle,dt=(uint32_t)len*cycle;size_t events=got-anchor_event;if(events&&copies>(cap-got)/events)return 2;
   if(events)for(uint32_t k=1;k<=copies;k++)for(size_t j=0;j<events;j++){glyph_resident_event v=e[anchor_event+j];v.tick+=k*dt;e[got++]=v;}i+=copies*cycle;tick+=copies*dt;found=1;
  }else if(i-anchor_rep==power){anchor_rep=i;anchor_event=got;anchor=s;power=power<MAX_T/2?power*2:MAX_T;}}}
 if(tail){uint64_t next;size_t n;int rc=raw_base(c,s,x,tail,e?e+got:NULL,cap-got,&next,&n);if(rc)return rc;for(size_t j=0;j<n;j++)e[got+j].tick+=tick;got+=n;s=next;}*f=s;*w=got;return 0;}
