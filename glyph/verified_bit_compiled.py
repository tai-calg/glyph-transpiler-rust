"""Whole-segment native compilation of closed modular source portfolios.

Admits up to 64 state and input bits, complete modular shards plus singleton
identity/input-only shards. Generated code is specialized by *proved*
operations/offsets. Keep general exact orbit path for other source plans.
The mathematical source certificate is not a machine-code proof.
"""
import ctypes,subprocess,tempfile
from pathlib import Path
from .verified_alu_native import _CODE
from .verified_region import Unsupported,MAX_TICKS,MAX_EVENTS
U=ctypes.c_uint64
OPS={'hold':0,'add':1,'sub':2,'xor':3,'and':4,'or':5,'input':6,'zero':7}

def _eligible(p):
    sw,iw=p.cert['state_width'],p.cert['input_width']
    if not p.alu or not 1<=sw<=64 or not 1<=iw<=64:raise Unsupported('compiled bit plan needs modular shard and <=64 state/input bits')
    other=[]
    for g in p.orbits:
        if len(g)!=1:raise Unsupported('compiled bit plan has multi-bit orbit; use exact portfolio')
        j=g[0];r=p.roots[j]
        # Do not create new BDD nodes after source validation.
        if r>=2 and p.manager.nodes[r]==(j,0,1):other.append((j,'hold',r))
        elif all(v>=sw for v in p.manager.support((r,))):other.append((j,'input',r))
        else:raise Unsupported('compiled bit plan has state-dependent orbit; use exact portfolio')
    coverage=[j for v in p.alu.vectors for j in range(v['state_offset'],v['state_offset']+v['width'])]+[j for j,_,_ in other]
    if sorted(coverage)!=list(range(sw)):raise AssertionError('compiled bit coverage')
    return sw,iw,other

def render(p):
    sw,iw,other=_eligible(p)
    mask=lambda w:(1<<w)-1
    def lit(x):return f'UINT64_C({x})'
    # Compact reachable input-only decision graph, each node topologically
    # interned once. For a simple one-bit root emit direct expression.
    ids={0:0,1:1};nodes=[]
    def index(r):
        if r not in ids:
            v,l,h=p.manager.nodes[r];lo=index(l);hi=index(h)
            if v<sw:raise AssertionError('compiled input-only root')
            ids[r]=len(nodes)+2;nodes.append((v-sw,lo,hi))
        return ids[r]
    lines=[]
    for ix,v in enumerate(p.alu.vectors):
        lo,off,w=v['state_offset'],v['input_offset'],v['width'];m=lit(mask(w))
        key='|'.join(f'(((u>>{j})&1)<<{i})' for i,j in enumerate(v['controls'])) or '0'
        ops=','.join(str(OPS[x]) for x in v['operations'])
        lines.append(f''' {{
 static const unsigned types[{len(v['operations'])}]={{{ops}}};
 U a=(u>>{off})&{m}, x=(s>>{lo})&{m};
 unsigned op=types[{key}];
 U q=(observed>>{lo})&{m};
 while(q){{unsigned j=__builtin_ctzll(q);q&=q-1;observe_vector(out+3*({lo}+j),t,n,x,a,j,op,{m});}}
 U next=update(n,x,a,op)&{m};
 s=(s&~({m}<<{lo}))|(next<<{lo});
 }}''')
    for j,kind,r in other:
        if kind=='hold':expr=f'(s>>{j})&1'
        elif r<2:expr=str(r)
        elif p.manager.nodes[r][1:]==(0,1):expr=f'(u>>{p.manager.nodes[r][0]-sw})&1'
        else:expr=f'eval_input({index(r)},u)'
        lines.append(f''' {{U v={expr};if((observed>>{j})&1)record_constant(out+3*{j},t,n,v);
 s=(s&~(UINT64_C(1)<<{j}))|(v<<{j});}}''')
    table=','.join('{%d,%d,%d}'%v for v in nodes) or '{0,0,0}'
    # Preserve v54 artifact reproducibility. New proof mode needs only the
    # shared arithmetic internals, not the two unused floor-sum ABI exports.
    core=_CODE if 'source_diagnostics' not in p.cert else _CODE.split('int glyph_alu_stats(')[0]
    body=core+r'''
#include <stddef.h>
#include <stdio.h>
#include <inttypes.h>
#include <stdlib.h>
#include <ctype.h>
#define MISSING UINT64_MAX
static void record_constant(U *o,U t,U n,U b){
 o[0]+=n*b;if(b){if(o[1]==MISSING)o[1]=t+1;}
 else if(o[2]==MISSING)o[2]=t+1;
}
static U update(U n,U s,U a,unsigned op){
 switch(op){case 0:return s;case 1:return s+n*a;case 2:return s-n*a;
 case 3:return n&1?s^a:s;case 4:return s&a;case 5:return s|a;case 6:return a;default:return 0;}
}
static void observe_vector(U*o,U t,U n,U s,U a,unsigned j,unsigned op,U mask){
 U x=(a>>j)&1,b=(s>>j)&1;
 if(op==1||op==2){
 U d=op==1?a:(-a)&mask,c=count(n,s,d,j);o[0]+=c;
 if(o[1]==MISSING&&c){U f=first(n,s,d,j,c,1);o[1]=t+f;}
 if(o[2]==MISSING&&c<n){U f=first(n,s,d,j,c,0);o[2]=t+f;}
 return;}
 if(op==3&&x){U v=1-b;o[0]+=v?(n+1)/2:n/2;
 if(o[1]==MISSING&&(v||n>=2))o[1]=t+(v?1:2);
 if(o[2]==MISSING&&(!v||n>=2))o[2]=t+(v?2:1);return;}
 switch(op){case 0:case 3:break;case 4:b&=x;break;case 5:b|=x;break;case 6:b=x;break;default:b=0;}
 record_constant(o,t,n,b);
}
typedef struct {unsigned v,l,h;} Node;
static const Node NODES[]={@NODES@};
static U eval_input(unsigned r,U u){while(r>=2){Node n=NODES[r-2];r=(u>>n.v&1)?n.h:n.l;}return r;}
static U span(U s,U u,U t,U n,U observed,U*out){
 if(!n)return s;
 @SPANS@
 return s;
}
int glyph_compiled_bits(U state,U input,U ticks,const U*events,size_t ne,U observed,U*final,U*out){
 if(!final||!out||(ne&&!events)||ticks>100000000||ne>100000||
    (state&~@STATE_MASK@)||(input&~@INPUT_MASK@)||(observed&~@STATE_MASK@))return 1;
 U t=0;for(size_t i=0;i<ne;i++){U k=events[2*i],v=events[2*i+1];
 if(k<=t||k>=ticks||(v&~@INPUT_MASK@))return 2;t=k;}
 for(unsigned j=0;j<@SW@;j++){U b=state>>j&1;out[3*j]=b;out[3*j+1]=b?0:MISSING;out[3*j+2]=b?MISSING:0;}
 t=0;for(size_t i=0;i<ne;i++){U k=events[2*i];state=span(state,input,t,k-t,observed,out);input=events[2*i+1];t=k;}
 *final=span(state,input,t,ticks-t,observed,out);return 0;
}
#ifdef GLYPH_EXEC_MAIN
/* Strict decimal stream, one packed scenario per record. No silent partial result. */
static int number(U*out){
 int c;do{c=getchar();if(c==EOF)return 0;}while(isspace((unsigned char)c));
 U x=0;unsigned len=0;
 do{if(c<'0'||c>'9'||++len>20||x>(UINT64_MAX-(unsigned)(c-'0'))/10)return -1;
 x=x*10+(unsigned)(c-'0');c=getchar();}while(c!=EOF&&!isspace((unsigned char)c));
 *out=x;return 1;
}
int main(void){
 U s,u,n,ne,mask,final,o[@SW@*3];int rc;
 while((rc=number(&s))==1){
 if(number(&u)!=1||number(&n)!=1||number(&ne)!=1||number(&mask)!=1||ne>100000)return 2;
 U*ev=ne?malloc((size_t)ne*2*sizeof(U)):NULL;if(ne&&!ev)return 3;
 for(U i=0;i<2*ne;i++)if(number(ev+i)!=1){free(ev);return 2;}
 rc=glyph_compiled_bits(s,u,n,ev,(size_t)ne,mask,&final,o);free(ev);if(rc)return 2;
 printf("%" PRIu64,final);for(unsigned j=0;j<@SW@;j++)if(mask>>j&1){
   printf(" %" PRIu64,o[3*j]);
   for(unsigned k=1;k<=2;k++){if(o[3*j+k]==MISSING)printf(" -1");else printf(" %" PRIu64,o[3*j+k]);}
 }
 putchar('\n');fflush(stdout);
 }
 return rc<0?2:0;
}
#endif
'''
    return body.replace('@NODES@',table).replace('@SPANS@','\n'.join(lines)).replace('@STATE_MASK@',lit(mask(sw))).replace('@INPUT_MASK@',lit(mask(iw))).replace('@SW@',str(sw))

class CompiledBitSession:
    def __init__(self,p,cc='cc'):
        self.plan=p;self.cc=cc;self.tmp=None;self.fn=None;self.lib=None
    def __enter__(self):
        if self.tmp is not None:raise RuntimeError('compiled session open')
        self.tmp=tempfile.TemporaryDirectory(prefix='glyph-compiled-bit-')
        try:
            from .verified_bit_block_native import _event
            d=Path(self.tmp.name);self.strategy,self.execution_plan,code=_event(self.plan)
            (d/'engine.c').write_text(code)
            r=subprocess.run([self.cc,'-std=c11','-O3','-shared','-fPIC',str(d/'engine.c'),'-o',str(d/'engine.so')],capture_output=True,text=True,timeout=60)
            if r.returncode:raise Unsupported('compiled bit kernel: '+r.stderr[-1000:])
            self.lib=ctypes.CDLL(str(d/'engine.so'));self.fn=self.lib.glyph_compiled_bits
            self.fn.argtypes=[U,U,U,ctypes.POINTER(U),ctypes.c_size_t,U,ctypes.POINTER(U),ctypes.POINTER(U)]
            self.fn.restype=ctypes.c_int;self.sw=self.plan.cert['state_width'];self.iw=self.plan.cert['input_width']
            self.out=(U*(3*self.sw))();self.final=U();self.diagnostic_fn=None;self.last_diagnostics=None
            if self.strategy in ('partitioned-hybrid-events','partitioned-hybrid-events-wide','partitioned-hybrid-events-constant','partitioned-hybrid-events-saturating'):
                self.diagnostic_fn=self.lib.glyph_compiled_bits_diagnostic
                self.diagnostic_fn.argtypes=self.fn.argtypes+[ctypes.POINTER(U)];self.diagnostic_fn.restype=ctypes.c_int
                self.diagnostic_out=(U*5)()
            return self
        except BaseException:
            self.__exit__(None,None,None);raise
    def __exit__(self,*exc):
        self.fn=None;self.lib=None;self.diagnostic_fn=None
        if self.tmp:self.tmp.cleanup();self.tmp=None
    def run(self,state,inputs,ticks,events,bits):
        if self.fn is None:raise RuntimeError('compiled bit session closed')
        if type(state) is not int or not 0<=state<1<<self.sw or type(inputs) is not int or not 0<=inputs<1<<self.iw or type(ticks) is not int or not 0<=ticks<=MAX_TICKS:raise ValueError('compiled bit state/input/horizon')
        bits=tuple(bits)
        if any(type(j) is not int or not 0<=j<self.sw for j in bits) or len(set(bits))!=len(bits):raise ValueError('compiled bit observations')
        es=tuple(events);last=0;flat=[]
        if len(es)>MAX_EVENTS:raise ValueError('compiled event budget')
        for t,x in es:
            if type(t) is not int or not last<t<ticks or type(x) is not int or not 0<=x<1<<self.iw:raise ValueError('compiled event')
            flat.extend((t,x));last=t
        ev=(U*len(flat))(*flat)
        args=(state,inputs,ticks,ev,len(es),sum(1<<j for j in bits),ctypes.byref(self.final),self.out)
        self.last_diagnostics=None
        if self.diagnostic_fn is not None:
            rc=self.diagnostic_fn(*args,self.diagnostic_out)
            if not rc:self.last_diagnostics=dict(zip(('finite_transition_steps','finite_spans','modular_spans','finite_events_coalesced','modular_events_coalesced'),map(int,self.diagnostic_out)))
        else:rc=self.fn(*args)
        if rc:raise Unsupported(f'compiled bit kernel rejected input (status {rc})')
        result={}
        for j in bits:
            c,on,off=map(int,self.out[3*j:3*j+3]);on=None if on==2**64-1 else on;off=None if off==2**64-1 else off
            if not 0<=c<=ticks+1 or (on is None)!=(c==0) or (off is None)!=(c==ticks+1) or any(x is not None and not 0<=x<=ticks for x in (on,off)):raise Unsupported('compiled observer invalid result')
            result[j]={'count_true':c,'first_true':on,'first_false':off}
        return self.final.value,result
