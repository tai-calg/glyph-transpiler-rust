"""Fresh source-certified C block dispatcher, no persistent external binary.
Each certified event/period engine remains unchanged. The dispatcher composes
initial-inclusive observations in one native call per scenario.
"""
import ctypes,subprocess,tempfile
from pathlib import Path
from types import SimpleNamespace
from .verified_region import Unsupported,MAX_TICKS
from .verified_bit_compiled import U,render as render_event_legacy
from .verified_bit_hybrid_events import event_strategy,render_events
from .verified_bit_hybrid_compiled import compile_plan
from .verified_bit_periodic_compiled import periodic_strategy,render_periodic

DISPATCH=r'''
#include <stdint.h>
#include <stddef.h>
#define SW @SW@
#define SM @SM@
#define IM @IM@
#define MISSING UINT64_MAX
typedef uint64_t U;
#ifdef EVENT
int glyph_compiled_bits(U,U,U,const U*,size_t,U,U*,U*);
#endif
#ifdef PERIOD
int glyph_compiled_periodic(U,U,const U*,unsigned,U,U*,U*);
#endif
// Block record: kind,ticks,initial input (0 for period),data count,data...
// event data contains absolute-relative ticks/input pairs; period data inputs.
int glyph_compiled_blocks(U state,U observed,const U*words,size_t size,U*final,U*out){
 if(!final||!out||(size&&!words)||(state&~SM)||(observed&~SM))return 1;
 for(unsigned j=0;j<SW;j++){U bit=state>>j&1;out[3*j]=bit;out[3*j+1]=bit?0:MISSING;out[3*j+2]=bit?MISSING:0;}
 U origin=0;size_t pos=0,nb=0,total_e=0,total_p=0;U part[3*SW],next;
 while(pos<size){
  if(size-pos<4||++nb>4096)return 2;
  U kind=words[pos++],n=words[pos++],u=words[pos++],k=words[pos++];
  if(!n||n>100000000-origin||(u&~IM))return 3;
  int rc;
  if(kind==0){
#ifdef EVENT
   if(k>100000||k>(size-pos)/2||k>200000-total_e)return 4;
   total_e+=(size_t)k;
   rc=glyph_compiled_bits(state,u,n,words+pos,(size_t)k,observed,&next,part);pos+=(size_t)k*2;
#else
   return 5;
#endif
  }else if(kind==1){
#ifdef PERIOD
   if(u||!k||k>4096||k>size-pos||k>65536-total_p)return 4;
   total_p+=(size_t)k;
   rc=glyph_compiled_periodic(state,n,words+pos,(unsigned)k,observed,&next,part);pos+=(size_t)k;
#else
   return 5;
#endif
  }else return 5;
  if(rc)return 10+rc;
  if(next&~SM)return 6;
  U bits=observed;
  while(bits){unsigned j=__builtin_ctzll(bits);bits&=bits-1;U b=state>>j&1,c=part[j*3],on=part[j*3+1],off=part[j*3+2];
   if(c<b||c>n+1||(on==MISSING)!=(c==0)||(off==MISSING)!=(c==n+1)||(on!=MISSING&&on>n)||(off!=MISSING&&off>n))return 7;
   out[j*3]+=c-b;
   if(out[j*3+1]==MISSING&&on!=MISSING)out[j*3+1]=origin+on;
   if(out[j*3+2]==MISSING&&off!=MISSING)out[j*3+2]=origin+off;
  }
  state=next;origin+=n;
 }
 *final=state;return 0;
}
'''
def _event(p):
    try:strategy=event_strategy(p)
    except Unsupported:
        if 'source_dispatch' not in p.cert:raise
        a=compile_plan(p,mode='events',short_spans=True,wide_orbits=True,wide_inline=True,constant_words=True,saturating_words=True)
        if 'wide_graphs' not in a[2] and not a[2].get('constant_words') and not a[2].get('saturating_words'):raise
        return ('partitioned-hybrid-events-saturating' if a[2].get('saturating_words') else 'partitioned-hybrid-events-constant' if a[2].get('constant_words') else 'partitioned-hybrid-events-wide'),a[2],render_events(p,a)
    if strategy=='partitioned-hybrid-events':
        a=compile_plan(p,mode='events',short_spans=True);return strategy,a[2],render_events(p,a)
    return strategy,{'mode':'legacy-modular','vectors':p.alu.vectors,'singleton_orbits':p.orbits},render_event_legacy(p)

def _period(p):
    try:strategy=periodic_strategy(p)
    except Unsupported:
        if 'source_dispatch' not in p.cert:raise
        a=compile_plan(p,wide_orbits=True,wide_inline=True,constant_words=True,saturating_words=True)
        if 'wide_graphs' not in a[2] and not a[2].get('constant_words') and not a[2].get('saturating_words'):raise
        # Existing renderer dispatch rechecks old eligibility, so invoke the
        # exact new hybrid generator directly from the qualified wide plan.
        from .verified_bit_hybrid_compiled import render_hybrid
        return ('partitioned-hybrid-saturating' if a[2].get('saturating_words') else 'partitioned-hybrid-constant' if a[2].get('constant_words') else 'partitioned-hybrid-wide'),a[2],render_hybrid(p,a)
    a=None
    if strategy=='partitioned-hybrid':
        a=compile_plan(p);plan=a[2]
    elif strategy=='finite-table':
        plan={'mode':'whole-finite-table','state_bits':list(range(p.cert['state_width'])),'input_bits':list(range(p.cert['input_width'])),'table_rows':1<<(p.cert['state_width']+p.cert['input_width'])}
    else:plan={'mode':'translation','vectors':p.alu.vectors,'singleton_orbits':p.orbits}
    return strategy,plan,render_periodic(p,hybrid_plan=a)

class CompiledBlockSession:
    """Reuse a source-bound native dispatcher across independent config runs.
    Kinds are explicit, source-derived and fixed during the session. No global
    budget reset within a batch; each independent run gets its own budget.
    """
    def __init__(self,p,kinds=('events','periodic'),cc='cc'):
        self.p=p;self.kinds=frozenset(kinds);self.cc=cc;self.tmp=None;self.fn=None;self.lib=None;self.plans={}
        if not self.kinds<=frozenset(('events','periodic')):raise ValueError('unknown compiled block kind')
    def __enter__(self):
        if self.tmp is not None:raise RuntimeError('compiled block session already open')
        self.tmp=tempfile.TemporaryDirectory(prefix='glyph-block-native-')
        try:
            d=Path(self.tmp.name);p=self.p;self.sw=p.cert['state_width'];self.iw=p.cert['input_width']
            if not 1<=self.sw<=64 or not 1<=self.iw<=64:raise Unsupported('compiled block packed width')
            files=[];defs=[]
            for kind in sorted(self.kinds):
                strategy,plan,code=(_event if kind=='events' else _period)(p)
                self.plans[kind]=SimpleNamespace(strategy=strategy,execution_plan=plan,sw=self.sw)
                f=d/(kind+'.c');
                if kind=='periodic':
                    # The legacy period renderer embeds the legacy event entry point.
                    # Namespacing it prevents a collision when both TUs are linked.
                    code='#define glyph_compiled_bits glyph_period_internal_bits\n#define glyph_alu_stats glyph_period_internal_alu_stats\n#define glyph_alu_stats_batch glyph_period_internal_alu_stats_batch\n'+code
                f.write_text(code);files.append(str(f));defs.append('-DEVENT' if kind=='events' else '-DPERIOD')
            f=d/'dispatch.c';f.write_text(DISPATCH.replace('@SW@',str(self.sw)).replace('@SM@',str((1<<self.sw)-1)+'ULL').replace('@IM@',str((1<<self.iw)-1)+'ULL'));files.append(str(f))
            r=subprocess.run([self.cc,'-std=c11','-O3','-shared','-fPIC',*defs,*files,'-o',str(d/'engine.so')],capture_output=True,text=True,timeout=120)
            if r.returncode:raise Unsupported('compiled block kernel: '+r.stderr[-1000:])
            self.lib=ctypes.CDLL(str(d/'engine.so'));self.fn=self.lib.glyph_compiled_blocks
            self.fn.argtypes=[U,U,ctypes.POINTER(U),ctypes.c_size_t,ctypes.POINTER(U),ctypes.POINTER(U)];self.fn.restype=ctypes.c_int
            return self
        except BaseException:self.__exit__(None,None,None);raise
    def __exit__(self,*exc):
        self.fn=None;self.lib=None;self.plans={}
        if self.tmp:self.tmp.cleanup();self.tmp=None
    def _run_schedule(self,state,n,schedule,bits):
        if self.fn is None:raise RuntimeError('compiled block session closed')
        words=[]
        for kind,length,arg,es in schedule:
            if kind not in self.kinds:raise Unsupported('block kind not built in resident session')
            if kind=='events':words.extend((0,length,arg,len(es),*(x for e in es for x in e)))
            else:words.extend((1,length,0,len(arg),*arg))
        data=(U*len(words))(*words);out=(U*(3*self.sw))();final=U()
        rc=self.fn(state,sum(1<<j for j in bits),data,len(words),ctypes.byref(final),out)
        if rc:raise Unsupported(f'compiled block kernel rejected input (status {rc})')
        result={}
        for j in bits:
            c,on,off=map(int,out[3*j:3*j+3]);on=None if on==2**64-1 else on;off=None if off==2**64-1 else off
            if not 0<=c<=n+1 or (on is None)!=(c==0) or (off is None)!=(c==n+1) or any(x is not None and not 0<=x<=n for x in (on,off)):raise Unsupported('compiled block invalid observation')
            result[j]={'count_true':c,'first_true':on,'first_false':off}
        return final.value,result
    def run(self,config):
        from .verified_bit_blocks import run_blocks
        return run_blocks(self.p,config,executor='compiled',_resident=self)
