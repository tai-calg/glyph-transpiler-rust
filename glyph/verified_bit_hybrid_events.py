"""Native event-stream execution of closed finite and modular state shards.

Unlike periodic schedules, arbitrary timestamped held-input changes are
handled without repeating assumptions. Consecutive events with unchanged
semantic input projection are coalesced independently per shard.
"""
from .verified_region import Unsupported
from .verified_alu_native import _CODE
from .verified_bit_compiled import OPS
from .verified_bit_hybrid_compiled import compile_plan,layout,MAX_ORBIT_WORK,MAX_BOUNDARIES,MAX_ALLOC_BYTES,_arr,_lit

def event_strategy(p):
    from .verified_bit_compiled import _eligible
    try:_eligible(p);return 'legacy-modular'
    except Unsupported:
        if 'source_dispatch' not in p.cert:raise
        layout(p,mode='events')
        return 'partitioned-hybrid-events'

def render_events(p,compiled_plan=None):
    groups,tables,cert=compile_plan(p,mode='events',short_spans=True) if compiled_plan is None else compiled_plan
    sw,iw=p.cert['state_width'],p.cert['input_width'];decl=[];body=[]
    for i,sh in enumerate(groups):
        if sh.kind=='finite-table':
            decl.append(f'static const uint8_t S{i}[]={{'+_arr(sh.bits)+'};')
            decl.append(f'static const uint8_t I{i}[]={{'+_arr(sh.inputs)+'};')
            decl.append(f'static const uint16_t T{i}[]={{'+_arr(tables[i])+'};')
            body.append(f' rc=finite_events(&state,input,ticks,events,ne,observed,out,S{i},{len(sh.bits)},I{i},{len(sh.inputs)},T{i},diag);if(rc)return rc;')
        elif sh.kind=='saturating-word':
            from .verified_bit_saturating_word import declarations as jd
            decl.extend(jd(i,sh,cert['shards'][i]))
            body.append(f' sat_events(&state,input,ticks,events,ne,observed,out,JS{i},{len(sh.bits)},JI{i},{len(sh.inputs)},JO{i},JA{i},diag);')
        elif sh.kind=='constant-modular':
            from .verified_bit_constant_word import declarations as kd
            decl.extend(kd(i,sh,cert['shards'][i]))
            body.append(f' constant_word_events(&state,input,ticks,events,ne,observed,out,KS{i},{len(sh.bits)},KI{i},{len(sh.inputs)},KO{i},KA{i},diag);')
        elif sh.kind=='bdd-orbit':
            from .verified_bit_wide_orbit import declarations as wd
            decl.extend(wd(i,sh,cert['wide_graphs'][str(i)]))
            im=sum(1<<j for j in sh.inputs)
            step=''
            if 'wide_inline_node_cap' in cert:
                from .verified_bit_wide_orbit import inline_declaration
                if cert['shards'][i]['bdd_step_mode']=='inline-shannon':
                    decl.append(inline_declaration(i,sh,cert['wide_graphs'][str(i)],sw));step=f'WI{i},'
                else:step='NULL,'
            body.append(f' rc=wide_events(&state,input,ticks,events,ne,observed,out,WN{i},WR{i},WS{i},{len(sh.bits)},{_lit(im)},{step}diag);if(rc)return rc;')
        else:
            v=sh.vector;decl.append(f'static const uint8_t C{i}[]={{'+_arr(v['controls'])+'};')
            decl.append(f'static const uint8_t O{i}[]={{'+_arr(OPS[x] for x in v['operations'])+'};')
            body.append(f' modular_events(&state,input,ticks,events,ne,observed,out,{v["state_offset"]},{v["width"]},{v["input_offset"]},C{i},{len(v["controls"])},O{i},diag);')
    core=_CODE.split('int glyph_alu_stats(')[0]
    c=r'''
#include <stddef.h>
#include <stdlib.h>
#include <stdio.h>
#include <inttypes.h>
#include <ctype.h>
#include <string.h>
#define MISSING UINT64_MAX
#define SW @SW@
#define SM @SM@
#define IM @IM@
#define MAX_WORK @WORK@
#define MAX_BOUND @BOUND@
#define MAX_ALLOC @ALLOC@
@DECL@
static U mask_n(unsigned n){return n==64?UINT64_MAX:(UINT64_C(1)<<n)-1;}
static U project(U z,const uint8_t*pos,unsigned w){U x=0;for(unsigned i=0;i<w;i++)x|=((z>>pos[i])&1)<<i;return x;}
static U scatter(U z,U x,const uint8_t*pos,unsigned w){for(unsigned i=0;i<w;i++){U mask=UINT64_C(1)<<pos[i];z=(z&~mask)|(((x>>i)&1)<<pos[i]);}return z;}
static void mark(U*o,U t,U b){unsigned k=b?1:2;if(o[k]==MISSING)o[k]=t;}
static void observe(U*o,U t,U b){o[0]+=b;mark(o,t,b);}
static void constant(U*o,U origin,U n,U b){o[0]+=n*b;if(n)mark(o,origin+1,b);}
static unsigned next_local(const uint16_t*table,unsigned s,unsigned u,unsigned sb){return table[(u<<sb)|s];}
static int finite_span(unsigned*s,unsigned u,U origin,U n,U obs,U*out,const uint8_t*sp,unsigned sb,const uint16_t*table,U*work){
 if(!n)return 0;
 // Dense short segments need no allocations or cycle history.
 if(n<=8){
 if(MAX_WORK-*work<n)return 5;
 for(U k=0;k<n;k++){*s=next_local(table,*s,u,sb);U bits=obs;
 while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;observe(out+3*sp[j],origin+k+1,*s>>j&1);}}
 *work+=n;return 0;}
 unsigned ns=1u<<sb;U cap=n<ns?n:ns;if(cap>MAX_BOUND)cap=MAX_BOUND;
 size_t bytes=(size_t)ns*sizeof(int32_t)+(size_t)(cap+1)*sizeof(uint16_t)+(size_t)(cap+1)*sb*sizeof(U);
 if(bytes>MAX_ALLOC)return 4;
 int32_t*seen=malloc(ns*sizeof(int32_t));uint16_t*boundary=malloc((cap+1)*sizeof(uint16_t));U*prefix=calloc((cap+1)*sb,sizeof(U));
 if(!seen||!boundary||!prefix){free(seen);free(boundary);free(prefix);return 4;}
 for(unsigned i=0;i<ns;i++)seen[i]=-1;
 unsigned x=*s;boundary[0]=x;seen[x]=0;U stored=0,mu=0,period=0;int rc=0;
 for(U k=0;k<n;k++){
 if(stored>=cap||*work>=MAX_WORK){rc=5;goto done;}
 U*row=prefix+(k+1)*sb;memcpy(row,prefix+k*sb,sb*sizeof(U));
 x=next_local(table,x,u,sb);U bits=obs;
 while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;U b=x>>j&1;row[j]+=b;mark(out+3*sp[j],origin+k+1,b);}
 (*work)++;stored++;boundary[stored]=x;
 if(seen[x]>=0){mu=(U)seen[x];period=stored-mu;break;}seen[x]=(int32_t)stored;
 }
 U bits=obs;while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;U total;
 if(n<=stored)total=prefix[n*sb+j];
 else{if(!period){rc=6;goto done;}U reps=(n-mu)/period,rem=(n-mu)%period;
 total=prefix[mu*sb+j]+reps*(prefix[stored*sb+j]-prefix[mu*sb+j])+prefix[(mu+rem)*sb+j]-prefix[mu*sb+j];}
 out[3*sp[j]]+=total;
 }
 *s=n<=stored?boundary[n]:boundary[mu+(n-mu)%period];
 done:free(seen);free(boundary);free(prefix);return rc;
}
static int finite_events(U*state,U input,U ticks,const U*events,size_t ne,U observed,U*out,
 const uint8_t*sp,unsigned sb,const uint8_t*ip,unsigned ib,const uint16_t*table,U*diag){
 unsigned s=(unsigned)project(*state,sp,sb),u=(unsigned)project(input,ip,ib);
 U obs=project(observed,sp,sb),start=0;int rc;
 for(size_t i=0;i<ne;i++){
 unsigned v=(unsigned)project(events[2*i+1],ip,ib);
 if(v==u){diag[3]++;continue;}
 U end=events[2*i];diag[1]++;rc=finite_span(&s,u,start,end-start,obs,out,sp,sb,table,diag);if(rc)return rc;
 u=v;start=end;
 }
 if(ticks>start)diag[1]++;rc=finite_span(&s,u,start,ticks-start,obs,out,sp,sb,table,diag);if(rc)return rc;
 *state=scatter(*state,s,sp,sb);return 0;
}
static U update(U n,U s,U a,unsigned op){
 switch(op){case 0:return s;case 1:return s+n*a;case 2:return s-n*a;case 3:return n&1?s^a:s;case 4:return s&a;case 5:return s|a;case 6:return a;default:return 0;}
}
static void modular_span(U*x,U origin,U n,U a,unsigned op,U local,U*out,unsigned lo,U mask){
 if(!n)return;
 U s=*x,bits=local;
 while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;U*o=out+3*(lo+j);U x=(a>>j)&1,b=(s>>j)&1;
 if(op==1||op==2){U d=op==1?a:(-a)&mask,c=count(n,s,d,j);o[0]+=c;
 if(c&&o[1]==MISSING)mark(o,origin+first(n,s,d,j,c,1),1);
 if(c<n&&o[2]==MISSING)mark(o,origin+first(n,s,d,j,c,0),0);continue;}
 if(op==3&&x){U v=1-b;o[0]+=v?(n+1)/2:n/2;
 if(v||n>=2)mark(o,origin+(v?1:2),1);
 if(!v||n>=2)mark(o,origin+(v?2:1),0);continue;}
 switch(op){case 0:case 3:break;case 4:b&=x;break;case 5:b|=x;break;case 6:b=x;break;default:b=0;}
 constant(o,origin,n,b);
 }
 *x=update(n,s,a,op)&mask;
}
static void modular_events(U*state,U input,U ticks,const U*events,size_t ne,U observed,U*out,
 unsigned lo,unsigned w,unsigned off,const uint8_t*ctrl,unsigned nc,const uint8_t*ops,U*diag){
 U mask=mask_n(w),x=(*state>>lo)&mask,local=(observed>>lo)&mask,start=0;
 unsigned op=ops[project(input,ctrl,nc)];U a=(op==0||op==7)?0:(input>>off)&mask;
 for(size_t i=0;i<ne;i++){U u=events[2*i+1];unsigned next=ops[project(u,ctrl,nc)];U b=(next==0||next==7)?0:(u>>off)&mask;
 if(op==next&&a==b){diag[4]++;continue;}
 U end=events[2*i];diag[2]++;modular_span(&x,start,end-start,a,op,local,out,lo,mask);a=b;op=next;start=end;}
 if(ticks>start)diag[2]++;modular_span(&x,start,ticks-start,a,op,local,out,lo,mask);*state=(*state&~(mask<<lo))|(x<<lo);
}
int glyph_compiled_bits_diagnostic(U state,U input,U ticks,const U*events,size_t ne,U observed,U*final,U*out,U*diag){
 if(!diag||!final||!out||(ne&&!events)||ticks>100000000||ne>100000||(state&~SM)||(input&~IM)||(observed&~SM))return 1;
 U t=0;for(size_t i=0;i<ne;i++){U k=events[2*i],v=events[2*i+1];if(k<=t||k>=ticks||(v&~IM))return 2;t=k;}
 for(unsigned j=0;j<SW;j++){U b=state>>j&1;out[3*j]=b;out[3*j+1]=b?0:MISSING;out[3*j+2]=b?MISSING:0;}
 for(unsigned i=0;i<5;i++)diag[i]=0;int rc=0;
 @BODY@
 *final=state;return 0;
}
int glyph_compiled_bits(U state,U input,U ticks,const U*events,size_t ne,U observed,U*final,U*out){U diag[5];return glyph_compiled_bits_diagnostic(state,input,ticks,events,ne,observed,final,out,diag);}
#ifdef GLYPH_EXEC_MAIN
static int number(U*out){int c;do{c=getchar();if(c==EOF)return 0;}while(isspace((unsigned char)c));U x=0;unsigned len=0;
 do{if(c<'0'||c>'9'||++len>20||x>(UINT64_MAX-(unsigned)(c-'0'))/10)return -1;x=x*10+(unsigned)(c-'0');c=getchar();}while(c!=EOF&&!isspace((unsigned char)c));*out=x;return 1;}
int main(void){U s,u,n,ne,mask,final,o[SW*3];int rc;
 while((rc=number(&s))==1){if(number(&u)!=1||number(&n)!=1||number(&ne)!=1||number(&mask)!=1||ne>100000)return 2;
 U*ev=ne?malloc((size_t)ne*2*sizeof(U)):NULL;if(ne&&!ev)return 3;
 for(U i=0;i<2*ne;i++)if(number(ev+i)!=1){free(ev);return 2;}
 rc=glyph_compiled_bits(s,u,n,ev,ne,mask,&final,o);free(ev);if(rc){fprintf(stderr,"native events status=%d\n",rc);return 2;}
 printf("%" PRIu64,final);for(unsigned j=0;j<SW;j++)if(mask>>j&1){printf(" %" PRIu64,o[3*j]);for(unsigned k=1;k<=2;k++){if(o[3*j+k]==MISSING)printf(" -1");else printf(" %" PRIu64,o[3*j+k]);}}
 putchar('\n');fflush(stdout);}return rc<0?2:0;}
#endif
'''
    if cert.get('saturating_words'):
        from .verified_bit_saturating_word import C_TYPE,C_COMMON,C_EVENT as CJ
        c=c.replace('@DECL@',C_TYPE+'\n@DECL@').replace('static unsigned next_local',C_COMMON+CJ+'\nstatic unsigned next_local',1)
    if cert.get('constant_words'):
        from .verified_bit_constant_word import C_EVENT as CK
        c=c.replace('static unsigned next_local',CK+'\nstatic unsigned next_local',1)
    if 'wide_graphs' in cert:
        from .verified_bit_wide_orbit import C_WIDE,C_EVENT
        from .verified_bit_wide_orbit import inline_c
        wc,ec=(inline_c(),inline_c(event=True)) if 'wide_inline_node_cap' in cert else (C_WIDE,C_EVENT)
        typedef,impl=wc.split('static U wide_eval',1)
        c=c.replace('@DECL@',typedef+'\n@DECL@').replace('static unsigned next_local','static U wide_eval'+impl+ec+'\nstatic unsigned next_local',1)
    for k,v in {'SW':str(sw),'SM':_lit((1<<sw)-1),'IM':_lit((1<<iw)-1),'WORK':str(MAX_ORBIT_WORK),'BOUND':str(MAX_BOUNDARIES),'ALLOC':str(MAX_ALLOC_BYTES),'DECL':'\n'.join(decl),'BODY':'\n'.join(body)}.items():c=c.replace('@'+k+'@',v)
    if cert.get('modular_short_span_direct_limit')==8:
        c=c.replace(' U s=*x,bits=local;', ''' if(n<=8){U s=*x;for(U k=0;k<n;k++){s=update(1,s,a,op)&mask;U bits=local;while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;observe(out+3*(lo+j),origin+k+1,s>>j&1);}}*x=s;return;}
 U s=*x,bits=local;''')
    return core+c
