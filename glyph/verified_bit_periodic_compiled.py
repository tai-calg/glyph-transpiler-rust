"""Native whole-period engine, same eligible source subset as compiled bits."""
import ctypes,subprocess,tempfile
from pathlib import Path
from .verified_bit_compiled import _eligible,render,OPS,U
from .verified_region import MAX_TICKS,Unsupported
from .verified_bit_periodic import MAX_PERIOD,_delta

def _legacy_strategy(p):
    from .verified_bit_finite_compiled import eligible
    # Preserve every prior artifact's exact generation route. New semantic
    # source mode can compile arbitrary small finite state and mixed words.
    new='source_dispatch' in p.cert
    try:
        _eligible(p)
        if new and eligible(p) and any(set(v['operations'])-{'add','sub','hold'} for v in p.alu.vectors):return 'finite-table'
        return 'translation'
    except Unsupported:
        if new and eligible(p):return 'finite-table'
        raise
def periodic_strategy(p,*,legacy=False):
    if legacy or 'source_dispatch' not in p.cert:return _legacy_strategy(p)
    try:old=_legacy_strategy(p)
    except Unsupported:old=None
    if old=='translation' and all(set(v['operations'])<={'add','sub','hold'} for v in p.alu.vectors):return old
    from .verified_bit_hybrid_compiled import layout
    try:groups=layout(p)
    except Unsupported:
        if old:return old
        raise
    if old=='finite-table':
        # Whole finite table remains cheaper for a single actually coupled
        # component. Splitting here must reduce storage or use translation.
        if len(groups)==1:return old
        global_rows=1<<(p.cert['state_width']+p.cert['input_width'])
        if sum(g.rows() for g in groups)>=global_rows:return old
    if old=='translation' and not any(g.kind=='finite-table' and g.vector is not None for g in groups):return old
    return 'partitioned-hybrid'

def render_periodic(p,*,legacy=False,hybrid_plan=None):
    strategy=periodic_strategy(p,legacy=legacy)
    if strategy=='partitioned-hybrid':
        from .verified_bit_hybrid_compiled import render_hybrid
        return render_hybrid(p,hybrid_plan)
    if strategy=='finite-table':
        from .verified_bit_finite_compiled import render_finite_periodic
        return render_finite_periodic(p)
    sw,iw,other=_eligible(p)
    lit=lambda n:f'UINT64_C({n})'
    lines=[]
    for v in p.alu.vectors:
        lo=v['state_offset'];off=v['input_offset'];w=v['width'];m=lit((1<<w)-1)
        key='|'.join(f'(((u>>{j})&1)<<{i})' for i,j in enumerate(v['controls'])) or '0'
        types=','.join(str(OPS[x]) for x in v['operations'])
        lines.append(f''' {{
 static const unsigned types[{len(v['operations'])}]={{{types}}};
 U prefix[4096],D=0,x=(state>>{lo})&{m};
 for(unsigned i=0;i<L;i++){{U u=inputs[i],a=(u>>{off})&{m};unsigned op=types[{key}];
 if(op==1)D=(D+a)&{m};else if(op==2)D=(D-a)&{m};else if(op!=0)return 3;prefix[i]=D;}}
 U observed_local=(observed>>{lo})&{m};
 for(unsigned i=0;i<L;i++){{U bits=observed_local;
 while(bits){{unsigned j=__builtin_ctzll(bits);bits&=bits-1;U*o=out+3*({lo}+j);
 if(q){{U start=(x+prefix[i]-D)&{m};U c=count(q,start,D,j);o[0]+=c;
 if(c&&(o[1]==MISSING||o[1]>i+1)){{U f=first(q,start,D,j,c,1);U t=(f-1)*L+i+1;if(o[1]==MISSING||t<o[1])o[1]=t;}}
 if(c<q&&(o[2]==MISSING||o[2]>i+1)){{U f=first(q,start,D,j,c,0);U t=(f-1)*L+i+1;if(o[2]==MISSING||t<o[2])o[2]=t;}}}}
 if(i<tail){{U b=((x+q*D+prefix[i])&{m})>>j&1;observe_one(o,q*L+i+1,b);}}
 }} }}
 U end=(x+q*D+(tail?prefix[tail-1]:0))&{m};state=(state&~({m}<<{lo}))|(end<<{lo});
 }}''')
    # Separate input-only graph here; do not rely on indices in normal C.
    ids={0:0,1:1};nodes=[]
    def index(r):
        if r not in ids:
            v,l,h=p.manager.nodes[r];lo=index(l);hi=index(h)
            if v<sw:raise AssertionError('periodic input-only root')
            ids[r]=len(nodes)+2;nodes.append((v-sw,lo,hi))
        return ids[r]
    for j,kind,r in other:
        if kind=='hold':
            lines.append(f''' if((observed>>{j})&1){{U b=state>>{j}&1;if(ticks)record_constant(out+3*{j},0,ticks,b);}}''')
        else:
            expr=str(r) if r<2 else f'(inputs[i]>>{p.manager.nodes[r][0]-sw})&1' if p.manager.nodes[r][1:]==(0,1) else f'eval_periodic({index(r)},inputs[i])'
            lines.append(f''' {{U end=state>>{j}&1;
 for(unsigned i=0;i<L;i++){{U b={expr};if((observed>>{j})&1){{U*o=out+3*{j};
 if(q){{o[0]+=q*b;mark_first(o,i+1,b);}} if(i<tail)observe_one(o,q*L+i+1,b);}}
 if((tail&&i==tail-1)||(!tail&&q&&i==L-1))end=b;
 }}state=(state&~(UINT64_C(1)<<{j}))|(end<<{j});}}''')
    table=','.join('{%d,%d,%d}'%v for v in nodes) or '{0,0,0}'
    base=render(p).split('#ifdef GLYPH_EXEC_MAIN')[0]
    body=r'''
static const Node PNODES[]={@NODES@};
static U eval_periodic(unsigned r,U u){while(r>=2){Node n=PNODES[r-2];r=(u>>n.v&1)?n.h:n.l;}return r;}
static void mark_first(U*o,U t,U b){unsigned k=b?1:2;if(o[k]==MISSING||t<o[k])o[k]=t;}
static void observe_one(U*o,U t,U b){o[0]+=b;mark_first(o,t,b);}
int glyph_compiled_periodic(U state,U ticks,const U*inputs,unsigned L,U observed,U*final,U*out){
 if(!final||!out||!inputs||!L||L>4096||ticks>100000000||(state&~@SM@)||(observed&~@SM@))return 1;
 for(unsigned i=0;i<L;i++)if(inputs[i]&~@IM@)return 2;
 U q=ticks/L,tail=ticks%L;
 for(unsigned j=0;j<@SW@;j++){U b=state>>j&1;out[3*j]=b;out[3*j+1]=b?0:MISSING;out[3*j+2]=b?MISSING:0;}
 @SPANS@
 *final=state;return 0;
}
'''
    # Reuse strict number() parser, not the ordinary event protocol's main.
    original=render(p)
    reader=original[original.index('static int number(U*out)'):original.index('int main(void)')]
    main=r'''
#ifdef GLYPH_EXEC_MAIN
@READER@
int main(void){
 U s,n,L,mask,final,o[@SW@*3],p[4096];int rc;
 while((rc=number(&s))==1){
 if(number(&n)!=1||number(&L)!=1||number(&mask)!=1||!L||L>4096)return 2;
 for(U i=0;i<L;i++)if(number(p+i)!=1)return 2;
 rc=glyph_compiled_periodic(s,n,p,(unsigned)L,mask,&final,o);if(rc)return 2;
 printf("%" PRIu64,final);for(unsigned j=0;j<@SW@;j++)if(mask>>j&1){
 printf(" %" PRIu64,o[3*j]);for(unsigned k=1;k<=2;k++){if(o[3*j+k]==MISSING)printf(" -1");else printf(" %" PRIu64,o[3*j+k]);}}
 putchar('\n');fflush(stdout);
 }
 return rc<0?2:0;
}
#endif
'''
    return base+body.replace('@NODES@',table).replace('@SM@',lit((1<<sw)-1)).replace('@IM@',lit((1<<iw)-1)).replace('@SW@',str(sw)).replace('@SPANS@','\n'.join(lines))+main.replace('@READER@',reader).replace('@SW@',str(sw))

class CompiledPeriodicSession:
    def __init__(self,p,cc='cc'):self.plan=p;self.cc=cc;self.tmp=None;self.lib=None;self.fn=None
    def __enter__(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='glyph-periodic-native-')
        try:
            from .verified_bit_block_native import _period
            d=Path(self.tmp.name);self.strategy,self.execution_plan,code=_period(self.plan)
            (d/'engine.c').write_text(code)
            subprocess.run([self.cc,'-std=c11','-O3','-shared','-fPIC',str(d/'engine.c'),'-o',str(d/'engine.so')],capture_output=True,check=True,timeout=120)
            self.lib=ctypes.CDLL(str(d/'engine.so'));self.fn=self.lib.glyph_compiled_periodic
            self.fn.argtypes=[U,U,ctypes.POINTER(U),ctypes.c_uint,U,ctypes.POINTER(U),ctypes.POINTER(U)];self.fn.restype=ctypes.c_int
            self.sw=self.plan.cert['state_width'];self.iw=self.plan.cert['input_width'];self.out=(U*(3*self.sw))();self.final=U()
            return self
        except BaseException:
            self.__exit__(None,None,None);raise
    def __exit__(self,*exc):
        self.fn=None;self.lib=None
        if self.tmp:self.tmp.cleanup();self.tmp=None
    def run(self,state,ticks,pattern,bits):
        if self.fn is None:raise RuntimeError('compiled periodic session closed')
        if type(state) is not int or not 0<=state<1<<self.sw or type(ticks) is not int or not 0<=ticks<=MAX_TICKS:raise ValueError('periodic compiled state/horizon')
        pattern=tuple(pattern);bits=tuple(bits)
        if not 1<=len(pattern)<=MAX_PERIOD or any(type(x) is not int or not 0<=x<1<<self.iw for x in pattern):raise ValueError('periodic compiled input')
        if any(type(j) is not int or not 0<=j<self.sw for j in bits) or len(set(bits))!=len(bits):raise ValueError('periodic compiled bits')
        if self.strategy=='translation' and any(_delta(v,pattern) is None for v in self.plan.alu.vectors):raise Unsupported('periodic compiled nontranslation source operation')
        data=(U*len(pattern))(*pattern)
        rc=self.fn(state,ticks,data,len(pattern),sum(1<<j for j in bits),ctypes.byref(self.final),self.out)
        if rc:raise Unsupported(f'compiled periodic result rejected (status {rc})')
        result={}
        for j in bits:
            c,on,off=map(int,self.out[3*j:3*j+3]);on=None if on==2**64-1 else on;off=None if off==2**64-1 else off
            if not 0<=c<=ticks+1 or (on is None)!=(c==0) or (off is None)!=(c==ticks+1) or any(x is not None and not 0<=x<=ticks for x in (on,off)):raise Unsupported('invalid compiled periodic observation')
            result[j]={'count_true':c,'first_true':on,'first_false':off}
        return self.final.value,result
