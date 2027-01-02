"""Bounded complete truth-table native period observer for arbitrary Boolean state.

Entire transition table evaluated from canonical source BDD for all packed
state/input assignments, not a sampled learned table. Exact boundary orbit
with prefix counts and first times; explicit work/size budgets.
"""
from .verified_region import Unsupported

MAX_COMPLETE_BITS=16

def eligible(p):
    sw,iw=p.cert['state_width'],p.cert['input_width']
    return 1<=sw and 1<=iw and sw+iw<=MAX_COMPLETE_BITS

def render_finite_periodic(p):
    if not eligible(p):raise Unsupported('native complete finite period table exceeds 16 combined bits')
    sw,iw=p.cert['state_width'],p.cert['input_width'];table=[]
    for z in range(1<<(sw+iw)):
        table.append(sum(p.manager.evaluate(r,z)<<j for j,r in enumerate(p.roots)))
    # Every state/input assignment is represented; state values all fit u16.
    data=','.join(map(str,table))
    c=r'''
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <stdio.h>
#include <inttypes.h>
#include <ctype.h>
#include <string.h>
typedef uint64_t U;
#define MISSING UINT64_MAX
#define SW @SW@
#define SM @SM@
#define IM @IM@
#define NS @NS@
static const uint16_t NEXT[]={@TABLE@};
static unsigned next(unsigned s,U u){return NEXT[(u<<SW)|s];}
static void obs(U*o,U t,U b){o[0]+=b;if(o[b?1:2]==MISSING)o[b?1:2]=t;}
int glyph_compiled_periodic(U state,U ticks,const U*inputs,unsigned L,U observed,U*final,U*out){
 if(!final||!out||!inputs||!L||L>4096||ticks>100000000||state>SM||observed>SM)return 1;
 for(unsigned i=0;i<L;i++)if(inputs[i]>IM)return 2;
 for(unsigned j=0;j<SW;j++){U b=state>>j&1;out[3*j]=b;out[3*j+1]=b?0:MISSING;out[3*j+2]=b?MISSING:0;}
 U q=ticks/L,tail=ticks%L,cap=q<NS?q:NS;cap=cap<32768?cap:32768;
 int32_t *seen=malloc(NS*sizeof(int32_t));uint16_t *boundary=malloc((cap+1)*sizeof(uint16_t));
 U *prefix=calloc((cap+1)*SW,sizeof(U));if(!seen||!boundary||!prefix){free(seen);free(boundary);free(prefix);return 4;}
 for(unsigned i=0;i<NS;i++)seen[i]=-1;
 unsigned s=(unsigned)state;boundary[0]=s;seen[s]=0;U stored=0,mu=0,period=0,work=0;
 for(U k=0;k<q;k++){
 if(stored>=cap||work+L>2000000){free(seen);free(boundary);free(prefix);return 5;}
 U *row=prefix+(k+1)*SW;memcpy(row,prefix+k*SW,SW*sizeof(U));
 for(unsigned i=0;i<L;i++){s=next(s,inputs[i]);U t=k*L+i+1,bits=observed;
 while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;U b=s>>j&1;row[j]+=b;if(out[3*j+(b?1:2)]==MISSING)out[3*j+(b?1:2)]=t;}}
 work+=L;stored++;boundary[stored]=s;
 if(seen[s]>=0){mu=(U)seen[s];period=stored-mu;break;}seen[s]=(int32_t)stored;
 }
 U bits=observed;while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;U count;
 if(q<=stored)count=prefix[q*SW+j];
 else{if(!period){free(seen);free(boundary);free(prefix);return 6;}U reps=(q-mu)/period,rem=(q-mu)%period;
 count=prefix[mu*SW+j]+reps*(prefix[stored*SW+j]-prefix[mu*SW+j])+prefix[(mu+rem)*SW+j]-prefix[mu*SW+j];}
 out[3*j]+=count;
 }
 s=q<=stored?boundary[q]:boundary[mu+(q-mu)%period];
 if(work+tail>2000000){free(seen);free(boundary);free(prefix);return 5;}
 for(unsigned i=0;i<tail;i++){s=next(s,inputs[i]);U bits=observed,t=q*L+i+1;while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;obs(out+3*j,t,s>>j&1);}}
 *final=s;free(seen);free(boundary);free(prefix);return 0;
}
#ifdef GLYPH_EXEC_MAIN
static int number(U*out){int c;do{c=getchar();if(c==EOF)return 0;}while(isspace((unsigned char)c));U x=0;unsigned len=0;
 do{if(c<'0'||c>'9'||++len>20||x>(UINT64_MAX-(unsigned)(c-'0'))/10)return -1;x=x*10+(unsigned)(c-'0');c=getchar();}while(c!=EOF&&!isspace((unsigned char)c));*out=x;return 1;}
int main(void){U s,n,L,mask,final,o[SW*3],p[4096];int rc;
 while((rc=number(&s))==1){if(number(&n)!=1||number(&L)!=1||number(&mask)!=1||!L||L>4096)return 2;
 for(U i=0;i<L;i++)if(number(p+i)!=1)return 2;
 rc=glyph_compiled_periodic(s,n,p,(unsigned)L,mask,&final,o);if(rc)return 2;
 printf("%" PRIu64,final);for(unsigned j=0;j<SW;j++)if(mask>>j&1){printf(" %" PRIu64,o[3*j]);for(unsigned k=1;k<=2;k++){if(o[3*j+k]==MISSING)printf(" -1");else printf(" %" PRIu64,o[3*j+k]);}}
 putchar('\n');fflush(stdout);}return rc<0?2:0;}
#endif
'''
    return c.replace('@SW@',str(sw)).replace('@SM@',str((1<<sw)-1)).replace('@IM@',str((1<<iw)-1)).replace('@NS@',str(1<<sw)).replace('@TABLE@',data)
