#include "glyph_resident_trace.h"
#include <string.h>
#define MAX_T GLYPH_RESIDENT_MAX_TICKS
static uint64_t rd(const uint8_t*p){uint64_t x=0;for(unsigned j=0;j<8;j++)x|=(uint64_t)p[j]<<(8*j);return x;}
static uint64_t maskw(unsigned w){return w==64?UINT64_MAX:(UINT64_C(1)<<w)-1;}
static unsigned pc(uint64_t x){unsigned n=0;while(x){x&=x-1;++n;}return n;}
static unsigned tz(uint64_t x){unsigned n=0;if(!x)return 0;while(!(x&1)){x>>=1;++n;}return n;}
static uint64_t pack(uint64_t x,uint64_t m,unsigned sh,unsigned contiguous){if(contiguous)return (x&m)>>sh;uint64_t y=0,b=1;while(m){uint64_t k=m&-m;if(x&k)y|=b;m^=k;b<<=1;}return y;}
static uint64_t unpack(uint64_t x,uint64_t m,unsigned sh,unsigned contiguous){if(contiguous)return (x<<sh)&m;uint64_t y=0;while(m){uint64_t k=m&-m;if(x&1)y|=k;m^=k;x>>=1;}return y;}
int glyph_mod_init(glyph_mod_ctx*c,const void*blob,size_t bytes){
 if(!c||!blob||bytes<88||memcmp(blob,"GLYMOD01",8))return 1;const uint8_t*p=(const uint8_t*)blob+8;uint64_t h[10];for(unsigned j=0;j<10;j++)h[j]=rd(p+8*j);p+=80;
 if(!h[0]||h[0]>64||!h[1]||h[1]>64||h[2]>=h[0]||h[7]>1||!h[8]||h[8]>256||h[9]||bytes!=88+48*(size_t)h[8])return 1;
 memset(c,0,sizeof(*c));c->sw=h[0];c->iw=h[1];c->pulse=h[2];c->sm=maskw(c->sw);c->im=maskw(c->iw);c->projection=h[3];c->word_mask=h[4];c->key_mask=h[5];c->operand_mask=h[6];c->variable=h[7];c->count=h[8];
 unsigned width=pc(c->word_mask),keys=pc(c->key_mask);uint64_t pm=UINT64_C(1)<<c->pulse;
 if(!width||width>63||c->word_mask!=(c->sm^pm)||(c->projection&~c->sm)||!(c->projection&pm)||(c->key_mask&~c->im)||keys>8||c->count!=(1u<<keys)||(c->operand_mask&~c->im)||(c->variable?pc(c->operand_mask)!=width:c->operand_mask!=0))return 1;
 c->wm=maskw(width);c->sample_bytes=c->iw<=8?1:c->iw<=16?2:c->iw<=32?4:8;
 c->word_shift=tz(c->word_mask);c->key_shift=tz(c->key_mask);c->operand_shift=tz(c->operand_mask);c->proj_shift=tz(c->projection);
 c->word_contig=(c->word_mask>>c->word_shift)==c->wm;c->key_contig=(c->key_mask>>c->key_shift)==maskw(keys);c->operand_contig=(c->operand_mask>>c->operand_shift)==maskw(pc(c->operand_mask));c->proj_contig=(c->projection>>c->proj_shift)==maskw(pc(c->projection));
 for(unsigned j=0;j<c->count;j++,p+=48){uint64_t v[6];for(unsigned k=0;k<6;k++)v[k]=rd(p+8*k);if(v[0]>1||v[1]>2||v[2]>width||((v[1]==2)!=(v[2]!=0))||(v[3]&~maskw(v[2]))||(v[4]&~c->wm)||v[5]>2||(!c->variable&&v[5]!=1)||(c->variable&&v[4]))return 1;
  c->cases[j]=(glyph_mod_case){v[4],v[3],maskw(v[2]),v[0],v[1],v[2],v[5]};}
 return 0;
}
static inline uint64_t key(const glyph_mod_ctx*c,uint64_t u){return pack(u,c->key_mask,c->key_shift,c->key_contig);}
static inline uint64_t arg(const glyph_mod_ctx*c,const glyph_mod_case*a,uint64_t u){
 if(!c->variable)return a->arg;uint64_t v=pack(u,c->operand_mask,c->operand_shift,c->operand_contig);return (a->coefficient==0?-v:a->coefficient==2?v:0)&c->wm;
}
static inline unsigned match(const glyph_mod_case*a,uint64_t q){return a->mode==1||(a->mode==2&&(q&a->mask)==a->target);}
static inline uint64_t state(const glyph_mod_ctx*c,uint64_t q,unsigned p){return unpack(q,c->word_mask,c->word_shift,c->word_contig)|((uint64_t)p<<c->pulse);}
static inline int emit(const glyph_mod_ctx*c,uint64_t q,uint32_t tick,glyph_resident_event*e,size_t cap,size_t*got){
 if(*got==cap)return 2;e[(*got)++]=(glyph_resident_event){tick,pack(state(c,q,1),c->projection,c->proj_shift,c->proj_contig)};return 0;
}
static uint64_t inverse_odd(uint64_t x){uint64_t y=x;for(unsigned k=0;k<6;k++)y*=2-x*y;return y;}
static inline int span(const glyph_mod_ctx*c,uint64_t*q,unsigned*p,uint64_t u,uint32_t n,uint32_t t,glyph_resident_event*e,size_t cap,size_t*got){
 const glyph_mod_case*a=&c->cases[key(c,u)];uint64_t d=arg(c,a,u),start=*q;unsigned last=0;
 if(n==1){last=match(a,start);*q=a->op?d:(start+d)&c->wm;if(last){int rc=emit(c,*q,t,e,cap,got);if(rc)return rc;}*p=last;return 0;}
 if(a->op){unsigned first=match(a,start);last=match(a,d);uint64_t count=first+(uint64_t)last*(n-1);if(count>cap-*got)return 2;
  if(first)emit(c,d,t,e,cap,got);if(last)for(uint32_t j=1;j<n;j++)emit(c,d,t+j,e,cap,got);*q=d;*p=last;return 0;}
 uint64_t first=0,period=1;int has=a->mode!=0;
 if(a->mode==2){uint64_t diff=(a->target-start)&a->mask,m=d&a->mask;
  if(!m){has=diff==0;}else{unsigned g=tz(m);if(diff&maskw(g))has=0;else{period=UINT64_C(1)<<(a->bits-g);first=((diff>>g)*inverse_odd(m>>g))&(period-1);}}}
 if(has&&first<n){uint64_t count=1+(n-1-first)/period;if(count>cap-*got)return 2;
  for(uint64_t j=first;j<n;j+=period)emit(c,(start+d*(j+1))&c->wm,t+(uint32_t)j,e,cap,got);}
 last=match(a,(start+d*(n-1))&c->wm);*q=(start+d*n)&c->wm;*p=last;return 0;
}
static inline uint64_t sample(const glyph_mod_ctx*c,const void*x,size_t i){const uint8_t*p=(const uint8_t*)x+i*c->sample_bytes;switch(c->sample_bytes){case 1:return *p;case 2:{uint16_t v;memcpy(&v,p,2);return v;}case 4:{uint32_t v;memcpy(&v,p,4);return v;}default:{uint64_t v;memcpy(&v,p,8);return v;}}}
int glyph_mod_runs(const glyph_mod_ctx*c,uint64_t s,const glyph_resident_run*x,size_t n,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 uint64_t q=pack(s,c->word_mask,c->word_shift,c->word_contig);unsigned p=(s>>c->pulse)&1;size_t got=0;uint32_t t=0;
 for(size_t i=0;i<n;i++){uint32_t len=x[i].ticks;uint64_t u=x[i].input;if(!len||len>MAX_T-t||(u&~c->im))return 1;int rc=span(c,&q,&p,u,len,t,e,cap,&got);if(rc)return rc;t+=len;}*f=state(c,q,p);*w=got;return 0;
}
int glyph_mod_packed_runs(const glyph_mod_ctx*c,uint64_t s,const uint8_t*x,size_t n,uint32_t expected,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 uint64_t q=pack(s,c->word_mask,c->word_shift,c->word_contig);unsigned p=(s>>c->pulse)&1;size_t got=0;uint32_t t=0;
 for(size_t i=0;i<n;i++,x+=12){uint32_t len=glyph_wire_ticks(x);uint64_t u=glyph_wire_input(x);if(!len||len>expected-t||(u&~c->im))return 1;int rc=span(c,&q,&p,u,len,t,e,cap,&got);if(rc)return rc;t+=len;}
 if(t!=expected)return 1;*f=state(c,q,p);*w=got;return 0;
}
/* Dense typed paths avoid per-sample run discovery and dynamic ABI
 * dispatch. A common contiguous 32-bit operand + 3 control-bit layout
 * is selected ONLY by matching exact proved masks, not a source name.
 * Predicate/operation table remains data-dependent and exact. */
static inline int dense32(const glyph_mod_ctx*restrict c,uint64_t*restrict q0,unsigned*restrict p0,const uint8_t*restrict x,size_t i,size_t end,glyph_resident_event*restrict e,size_t cap,size_t*restrict got){
 uint32_t q=(uint32_t)*q0;unsigned p=*p0;const uint64_t invalid=~c->im;const glyph_mod_case*cases=c->cases;
 for(;i<end;i++){uint64_t u;memcpy(&u,x+8*i,8);if(u&invalid)return 1;const glyph_mod_case*a=&cases[(u>>32)&7];uint32_t v=(uint32_t)u,d=a->coefficient==0?-v:a->coefficient==2?v:0;
  p=(a->mode==1)|((a->mode==2)&((q&(uint32_t)a->mask)==(uint32_t)a->target));q=(q&-(uint32_t)!a->op)+d;
  if(p){int rc=emit(c,q,(uint32_t)i,e,cap,got);if(rc)return rc;}}
 *q0=q;*p0=p;return 0;
}
/* Match the entire proved table, not just the word layout. Unknown
 * operation or predicate cofactors continue through dense32. */
static int dense_kind(const glyph_mod_ctx*c){
 if(c->iw!=35)return 0;
 const glyph_mod_case*m=&c->cases[4];
 if(m->mode!=2)return 0;
 int hold=1,reset=1;
 for(unsigned k=0;k<8;k++){
  const glyph_mod_case*a=&c->cases[k];unsigned sel=k&1,keep=(k>>1)&1,marker=k>>2;
  if(a->mode!=(marker?2:0)||(marker&&(a->mask!=m->mask||a->target!=m->target)))return 0;
  hold&=a->op==0&&a->coefficient==(keep?1:sel?0:2);
  reset&=a->op==keep&&a->coefficient==(keep?(sel?2:1):sel?0:2);
 }
 return hold?1:reset?2:0;
}
#define FAST32(NAME,RESET) \
static __attribute__((noinline)) int NAME(const glyph_mod_ctx*c,uint64_t*q0,unsigned*p0,const uint8_t*x,size_t i,size_t end,glyph_resident_event*e,size_t cap,size_t*got){ \
 uint32_t q=(uint32_t)*q0,mask=(uint32_t)c->cases[4].mask,target=(uint32_t)c->cases[4].target;unsigned p=*p0; \
 for(;i<end;i++){uint64_t u;memcpy(&u,x+8*i,8);if(u>>35)return 1; \
  uint32_t v=(uint32_t)u,sel=(u>>32)&1,keep=(u>>33)&1,neg=sel&!keep; \
  uint32_t d=(v^-neg)+neg;d&=-(uint32_t)(!keep||(RESET&&sel)); \
  p=(u>>34&1)&&((q&mask)==target);q=(q&-(uint32_t)(!RESET||!keep))+d; \
  if(p){int rc=emit(c,q,(uint32_t)i,e,cap,got);if(rc)return rc;}} \
 *q0=q;*p0=p;return 0;}
FAST32(dense_hold32,0)
FAST32(dense_reset32,1)
#define RAW(W,T) \
static inline T load##W(const uint8_t*x,size_t i){T u;memcpy(&u,x+i*sizeof(T),sizeof(T));return u;} \
static inline size_t run_end##W(const uint8_t*x,size_t n,size_t i,T u){++i;if(sizeof(T)<8){const size_t lanes=8/sizeof(T);uint64_t pat=(UINT64_MAX/(uint64_t)(T)~(T)0)*(uint64_t)u;while(n-i>=lanes){uint64_t v;memcpy(&v,x+i*sizeof(T),8);if(v!=pat)break;i+=lanes;}}while(i<n&&load##W(x,i)==u)++i;return i;} \
static int raw##W(const glyph_mod_ctx*c,uint64_t s,const uint8_t*x,size_t n,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){ \
 uint64_t q=pack(s,c->word_mask,c->word_shift,c->word_contig);unsigned p=(s>>c->pulse)&1;size_t got=0,i=0; \
 const int shape=W==64&&c->variable&&c->word_mask==UINT32_MAX&&c->pulse==32&&c->operand_mask==UINT32_MAX&&c->key_mask==(UINT64_C(7)<<32); \
 const int kind=shape?dense_kind(c):0; \
 while(i<n){size_t m=n-i<64?n-i:64,ch=0;for(size_t j=1;j<m;j++)ch+=load##W(x,i+j)!=load##W(x,i+j-1); \
  if(m<=16||ch*8>=m){size_t end=n-i<1024?n:i+1024;if(shape){int rc=kind==1?dense_hold32(c,&q,&p,x,i,end,e,cap,&got):kind==2?dense_reset32(c,&q,&p,x,i,end,e,cap,&got):dense32(c,&q,&p,x,i,end,e,cap,&got);if(rc)return rc;i=end;} \
   else for(;i<end;i++){uint64_t u=load##W(x,i);if(u&~c->im)return 1;const glyph_mod_case*a=&c->cases[key(c,u)];uint64_t d=arg(c,a,u);p=match(a,q);q=a->op?d:(q+d)&c->wm;if(p){int rc=emit(c,q,(uint32_t)i,e,cap,&got);if(rc)return rc;}} \
  }else{T u=load##W(x,i);if((uint64_t)u&~c->im)return 1;size_t j=run_end##W(x,n,i,u);int rc=span(c,&q,&p,u,(uint32_t)(j-i),(uint32_t)i,e,cap,&got);if(rc)return rc;i=j;}} \
 *f=state(c,q,p);*w=got;return 0;}
RAW(8,uint8_t)
RAW(16,uint16_t)
RAW(32,uint32_t)
RAW(64,uint64_t)
int glyph_mod_samples(const glyph_mod_ctx*c,uint64_t s,const void*x,size_t n,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 switch(c->sample_bytes){case 1:return raw8(c,s,x,n,e,cap,f,w);case 2:return raw16(c,s,x,n,e,cap,f,w);case 4:return raw32(c,s,x,n,e,cap,f,w);default:return raw64(c,s,x,n,e,cap,f,w);}
}
int glyph_mod_periodic(const glyph_mod_ctx*c,uint64_t s,const void*x,size_t len,uint32_t reps,uint32_t tail,glyph_resident_event*e,size_t cap,uint64_t*f,size_t*w){
 if(!len){if(reps||tail)return 1;*f=s;*w=0;return 0;}if(tail>=len||(uint64_t)len*reps+tail>MAX_T)return 1;
 for(size_t j=0;j<len;j++)if(sample(c,x,j)&~c->im)return 1;size_t got=0,anchor_event=0;uint32_t tick=0,i=0,anchor_rep=0,power=1;uint64_t anchor=s;int found=0;
 while(i<reps){uint64_t next;size_t n;int rc=glyph_mod_samples(c,s,x,len,e?e+got:NULL,cap-got,&next,&n);if(rc)return rc;for(size_t j=0;j<n;j++)e[got+j].tick+=tick;got+=n;s=next;tick+=(uint32_t)len;++i;
  if(!found){if(s==anchor){uint32_t cycle=i-anchor_rep,copies=(reps-i)/cycle,dt=(uint32_t)len*cycle;size_t events=got-anchor_event;if(events&&copies>(cap-got)/events)return 2;
   if(events)for(uint32_t k=1;k<=copies;k++)for(size_t j=0;j<events;j++){glyph_resident_event v=e[anchor_event+j];v.tick+=k*dt;e[got++]=v;}i+=copies*cycle;tick+=copies*dt;found=1;
  }else if(i-anchor_rep==power){anchor_rep=i;anchor_event=got;anchor=s;power=power<MAX_T/2?power*2:MAX_T;}}}
 if(tail){uint64_t next;size_t n;int rc=glyph_mod_samples(c,s,x,tail,e?e+got:NULL,cap-got,&next,&n);if(rc)return rc;for(size_t j=0;j<n;j++)e[got+j].tick+=tick;got+=n;s=next;}*f=s;*w=got;return 0;
}
