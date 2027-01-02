"""Generated native tick fallback for dense finite-control -> affine-data events.

Use the exact source-certified controller transition tables and affine
matrix columns. This route does not skip ticks; it is a distinct fallback
for the crossover where repeated Python proof/segment overhead dominates.
"""
from dataclasses import dataclass
import hashlib,json,struct,subprocess,tempfile,shutil
from pathlib import Path
from .verified_region import Unsupported,MAX_TICKS,MAX_EVENTS
from .verified_affine import pack,unpack
from .verified_affine_native import shift_terms
from .verified_coupled import finite_step
from .verified_compile_cache import compile_native

U=struct.Struct('<Q');NONE=(1<<64)-1
MAX_TABLE=65536
@dataclass(frozen=True)
class NativeLayout:
    plan:object
    states:tuple
    inputs:tuple
    table:tuple
    controller_bits:tuple
    external_targets:tuple
    digits:tuple
    offsets:tuple
    pairs:tuple
    sha:bytes
    @property
    def total_observations(self):return self.offsets[-1]+len(self.pairs)
    @property
    def external_bytes(self):
        n=len(self.plan.external_fields)
        return 1 if n<=8 else 2 if n<=16 else 4 if n<=32 else 8
    @property
    def event_struct(self):return struct.Struct('<IB'+{1:'B',2:'H',4:'I',8:'Q'}[self.external_bytes])

def layout(p):
    cp=p.controller
    if cp.state.size*cp.input.size>MAX_TABLE or cp.input.size>256:raise Unsupported('native controller table budget')
    states=cp.state.domain();inputs=cp.input.domain();lookup={x:i for i,x in enumerate(states)}
    table=tuple(tuple(lookup[finite_step(cp,s,u)] for s in states) for u in inputs)
    names=[k for k,_ in cp.state.fields];external=[];bits=[]
    for x in states:
        v=0
        for j,(_,origin,leaf) in enumerate(p.wires):
            if origin=='controller' and x[names.index(leaf)]:v|=1<<j
        bits.append(v)
    for j,(_,origin,leaf) in enumerate(p.wires):
        if origin=='external':external.append((j,leaf))
    offsets=[0]
    for _,t in cp.state.fields:offsets.append(offsets[-1]+t.size)
    digits=tuple(tuple(offsets[i]+t.domain().index(x[i]) for i,(_,t) in enumerate(cp.state.fields)) for x in states)
    pairs=[]
    for q in cp.queries:
        pairs.append(tuple(all(x[cp.factors[g].fields[j]]==v for g,j,v in q.terms) for x in states))
    sha=hashlib.sha256(json.dumps({'protocol':'coupled-native-v2','certificate':p.certificate()},sort_keys=True,separators=(',',':')).encode()).digest()
    return NativeLayout(p,states,inputs,table,tuple(bits),tuple(external),digits,tuple(offsets),tuple(pairs),sha)

def render(l):
    p=l.plan;ap=p.data;n=len(ap.state.fields);mask=ap.state_limit-1;ctr=ap.controls
    def word(x):return hex(x)+'ULL'
    def row(xs):return '{'+','.join(map(str,xs))+'}'
    def rows(xs):return '{'+','.join(row(x) for x in xs)+'}'
    def words(xs):return '{'+','.join(word(x) for x in xs)+'}'
    def expression(terms,var):
        parts=[]
        for shift,m in terms:
            base=f'({var}&{word(m)})'
            parts.append(f'({base}<<{shift})' if shift>0 else f'({base}>>{-shift})' if shift<0 else base)
        return '^'.join(parts) or '0'
    mode='|'.join(f'(((iv>>{j})&1ULL)<<{i})' for i,j in enumerate(ctr)) or '0'
    cases=[]
    for i,cols in enumerate(ap.columns):
        state=tuple(x&mask for x in cols[:n]);terms=shift_terms(state,n)
        body=f'U out={expression(terms,"z")};' if terms is not None else 'U out=0;while(z){unsigned j=std::countr_zero(z);out^=AC['+str(i)+'][j];z&=z-1;}'
        # Held-data columns are exact affine offsets, selected by original input positions.
        body+=f'out^={word(cols[-1]&mask)};'
        for k,j in enumerate(ap.data):
            col=cols[n+k]&mask
            if col:body+=f'if((iv>>{j})&1ULL)out^={word(col)};'
        cases.append(f'case {i}:{{{body}return out;}}')
    extmask=sum(1<<j for j,_ in l.external_targets)
    dataqueries=ap.queries
    pairs=tuple(tuple(int(l.pairs[q][i]) for q in range(len(l.pairs))) for i in range(len(l.states)))
    code=r'''
#include <array>
#include <bit>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <limits>
using U=uint64_t;
constexpr U NONE=~U(0),MAX_T=100000000,MAX_E=100000,DATA_MASK=@MASK@,EXT_MASK=@EXT@,EXT_LIMIT=@EXTLIMIT@;
constexpr unsigned CS=@CS@,CI=@CI@,NF=@NF@,NQ=@NQ@,NO=@NO@,NA=@NA@,NS=@NS@,NM=@NM@,NSTATE=@NSTATE@;
constexpr unsigned NEXT[CI][CS]=@NEXT@;
constexpr U CB[CS]=@CB@;
constexpr unsigned DIGIT[CS][NF]=@DIGIT@;
constexpr unsigned PAIR[CS][NQ?NQ:1]=@PAIR@;
constexpr U AC[NM][NSTATE]=@AC@;
constexpr std::array<U,NA> AMASK=@AMASK@;
constexpr std::array<bool,NA> AVALUE=@AVALUE@;
constexpr std::array<unsigned char,32> FP=@FP@;
U update(U z,U iv){switch(@MODE@){@CASES@}throw std::runtime_error("mode");}
U get(std::istream& in,unsigned width=8){U v=0;for(unsigned j=0;j<width;++j){int b=in.get();if(b==EOF)throw std::runtime_error("truncated");v|=U(b)<<(8*j);}return v;}
void put(std::ostream& out,U v){for(unsigned j=0;j<8;++j)out.put(char((v>>(8*j))&255));}
void fingerprint(std::istream& in){for(unsigned char b:FP)if(in.get()!=b)throw std::runtime_error("identity");}
void fingerprint(std::ostream& out){for(unsigned char b:FP)out.put(char(b));}
struct Event{U tick,ci,ext;};
void check(U ci,U ext){if(ci>=CI||ext>=EXT_LIMIT)throw std::runtime_error("input");}
U expand(U packed){U ext=0;@EXPAND@ if(ext&~EXT_MASK)throw std::runtime_error("wire");return ext;}
int main(int argc,char** argv){try{
 if(argc!=3)throw std::runtime_error("args");
 std::ifstream in(argv[1],std::ios::binary);std::ofstream out(argv[2],std::ios::binary|std::ios::trunc);
 if(!in||!out)throw std::runtime_error("files");fingerprint(in);U batch=get(in);if(!batch||batch>256)throw std::runtime_error("batch");
 fingerprint(out);put(out,batch);U tot=0;
 for(U b=0;b<batch;++b){
  U ticks=get(in),count=get(in),cs=get(in),z=get(in),ci=get(in),ext=get(in);
  if(ticks>MAX_T||count>MAX_E||cs>=CS||(z&~DATA_MASK))throw std::runtime_error("state");check(ci,ext);
  tot+=count;if(tot>200000)throw std::runtime_error("events");
  std::vector<Event> events;events.reserve(count);U prev=0;
  for(U j=0;j<count;++j){Event e{get(in,4),get(in,1),get(in,@EXTBYTES@)};if(e.tick>=ticks||(j&&e.tick<=prev))throw std::runtime_error("order");check(e.ci,e.ext);e.ext=expand(e.ext);events.push_back(e);prev=e.tick;}
  std::array<U,NO> counts{},first;first.fill(NONE);
  std::array<std::array<U,2>,NA> aq;for(auto& v:aq)v.fill(NONE);
  auto hit=[&](unsigned q,U t){++counts[q];if(first[q]==NONE)first[q]=t;};
  auto sample=[&](U t){for(unsigned j=0;j<NF;++j)hit(DIGIT[cs][j],t);for(unsigned j=0;j<NQ;++j)if(PAIR[cs][j])hit(NS+j,t);for(unsigned j=0;j<NA;++j){bool h=(std::popcount(z&AMASK[j])&1)==AVALUE[j];if(aq[j][h?0:1]==NONE)aq[j][h?0:1]=t;}};
  ext=expand(ext);sample(0);unsigned cursor=0;
  for(U t=0;t<ticks;++t){if(cursor<events.size()&&events[cursor].tick==t){ci=events[cursor].ci;ext=events[cursor].ext;++cursor;}
   z=update(z,CB[cs]|ext);cs=NEXT[ci][cs];sample(t+1);
  }
  put(out,ticks);put(out,cs);put(out,z);
  for(unsigned j=0;j<NO;++j){put(out,counts[j]);put(out,first[j]);}
  for(auto& q:aq){put(out,q[0]);put(out,q[1]);}
 }
 if(in.peek()!=EOF)throw std::runtime_error("trailing");if(!out)throw std::runtime_error("output");return 0;
 }catch(const std::exception& e){std::cerr<<e.what();return 2;}}
'''
    code=code.replace('#include <limits>','#include <limits>\n#include <vector>')
    vals={'MASK':word(mask),'EXT':word(extmask),'EXTLIMIT':word(1<<len(p.external_fields)),'EXTBYTES':str(l.external_bytes),'EXPAND':''.join(f'if((packed>>{p.external_fields.index(k)})&1ULL)ext|={word(1<<j)};' for j,k in l.external_targets),'CS':str(len(l.states)),'CI':str(len(l.inputs)),'NF':str(len(p.controller.state.fields)),
          'NQ':str(len(l.pairs)),'NO':str(l.total_observations),'NA':str(len(dataqueries)),'NS':str(l.offsets[-1]),
          'NM':str(len(ap.columns)),'NSTATE':str(n),'NEXT':rows(l.table),'CB':words(l.controller_bits),'DIGIT':rows(l.digits),
          'PAIR':rows(pairs if l.pairs else ((0,),)*len(l.states)),'AC':'{'+','.join(words(tuple(x&mask for x in c[:n])) for c in ap.columns)+'}',
          'AMASK':words(tuple(q.mask for q in dataqueries)),'AVALUE':row(tuple('true' if q.value else 'false' for q in dataqueries)),
          'FP':row(l.sha),'MODE':mode,'CASES':''.join(cases)}
    for k,v in vals.items():code=code.replace('@'+k+'@',v)
    if '@' in code:raise AssertionError('native template placeholder')
    return code

def encode(l,items):
    if not 1<=len(items)<=256:raise ValueError('native scenario budget')
    p=l.plan;out=bytearray(l.sha);out.extend(U.pack(len(items)));total=0;event=l.event_struct
    def inp(v):
        if type(v) is not dict or set(v)!={p.controller_input_field,p.external_field}:raise ValueError('coupled input fields')
        u=l.inputs.index(p.controller.input.value(v[p.controller_input_field]));ext=v[p.external_field]
        if type(ext) is not dict or set(ext)!=set(p.external_fields) or any(type(x) is not bool for x in ext.values()):raise ValueError('external input')
        return u,sum(1<<j for j,k in enumerate(p.external_fields) if ext[k])
    def add(*xs):
        for x in xs:out.extend(U.pack(x))
    for s,iv,ticks,events in items:
        if type(ticks) is not int or not 0<=ticks<=MAX_TICKS or len(events)>MAX_EVENTS or type(s) is not dict or set(s)!={p.controller_field,p.data_field}:raise ValueError('native scenario')
        total+=len(events)
        if total>200000:raise ValueError('native batch event budget')
        add(ticks,len(events),l.states.index(p.controller.state.value(s[p.controller_field])),pack(p.data.state,s[p.data_field]),*inp(iv))
        prev=-1
        for t,u in events:
            if type(t) is not int or not prev<t<ticks:raise ValueError('native event order')
            out.extend(event.pack(t,*inp(u)));prev=t
    return bytes(out)

def encode_patches(l,scenarios):
    """Validate and encode nested event deltas directly, without rebuilding
    and re-validating the full input products at every event.
    """
    if type(scenarios) is not list or not 1<=len(scenarios)<=256:raise ValueError('native scenario budget')
    p=l.plan;out=bytearray(l.sha);out.extend(U.pack(len(scenarios)));total=0;event=l.event_struct
    cfields=p.controller.input.fields;axes=tuple(t.domain() for _,t in cfields)
    stride=1;strides=[]
    for axis in reversed(axes):strides.append(stride);stride*=len(axis)
    strides.reverse()
    cm={name:(i,t,{v:j for j,v in enumerate(axes[i])},strides[i]) for i,(name,t) in enumerate(cfields)}
    em={name:1<<j for j,name in enumerate(p.external_fields)};cl={v:i for i,v in enumerate(l.inputs)};sl={v:i for i,v in enumerate(l.states)}
    def add(*xs):
        for x in xs:out.extend(U.pack(x))
    for s in scenarios:
        if type(s) is not dict or set(s)!={'name','ticks','initial_state','initial_input','events','assertions'}:raise ValueError('native scenario fields')
        ticks=s['ticks'];initial=s['initial_state'];iv=s['initial_input'];events=s['events']
        if type(ticks) is not int or not 0<=ticks<=MAX_TICKS or type(events) is not list or len(events)>MAX_EVENTS or type(initial) is not dict or set(initial)!={p.controller_field,p.data_field}:
            raise ValueError('native scenario')
        if type(iv) is not dict or set(iv)!={p.controller_input_field,p.external_field}:raise ValueError('native initial input fields')
        cval=p.controller.input.value(iv[p.controller_input_field]);ci=cl[cval];digits=[axes[i].index(v) for i,v in enumerate(cval)]
        ext=iv[p.external_field]
        if type(ext) is not dict or set(ext)!=em.keys() or any(type(v) is not bool for v in ext.values()):raise ValueError('native initial external input')
        bits=sum(em[k] for k,v in ext.items() if v)
        total+=len(events)
        if total>200000:raise ValueError('native batch event budget')
        add(ticks,len(events),sl[p.controller.state.value(initial[p.controller_field])],pack(p.data.state,initial[p.data_field]),ci,bits)
        prev=-1
        for e in events:
            if type(e) is not dict or set(e)!={'tick','set'}:raise ValueError('native event fields')
            tick=e['tick'];patch=e['set']
            if type(tick) is not int or not prev<tick<ticks or type(patch) is not dict or not patch or not set(patch)<=iv.keys():raise ValueError('native event order/patch')
            for key,changes in patch.items():
                if type(changes) is not dict or not changes:raise ValueError('native nested patch')
                if key==p.controller_input_field:
                    for leaf,v in changes.items():
                        if leaf not in cm:raise ValueError('native controller leaf')
                        j,t,dm,mult=cm[leaf];digit=dm[t.value(v)];ci+=(digit-digits[j])*mult;digits[j]=digit
                else:
                    for leaf,v in changes.items():
                        if leaf not in em or type(v) is not bool:raise ValueError('native external leaf')
                        bit=em[leaf];bits=(bits|bit) if v else (bits&~bit)
            if not 0<=ci<len(l.inputs):raise AssertionError('mixed radix controller encoding')
            out.extend(event.pack(tick,ci,bits));prev=tick
    return bytes(out)

def decode(l,data,horizons):
    if data[:32]!=l.sha or len(data)!=40+len(horizons)*(24+16*l.total_observations+16*len(l.plan.data.queries)):raise ValueError('native output identity/size')
    pos=32
    def get():
        nonlocal pos
        v=U.unpack_from(data,pos)[0];pos+=8;return v
    if get()!=len(horizons):raise ValueError('native batch output count')
    p=l.plan;out=[]
    for t in horizons:
        if get()!=t:raise ValueError('native horizon mismatch')
        ci,z=get(),get()
        if ci>=len(l.states) or z>=p.data.state_limit:raise ValueError('native output state')
        counts=[];first=[]
        for j in range(l.total_observations):
            n,f=get(),get()
            if n>t+1 or (n==0)!=(f==NONE) or f!=NONE and f>t:raise ValueError('native count/first')
            counts.append(n);first.append(None if f==NONE else f)
        rows=[counts[a:b] for a,b in zip(l.offsets,l.offsets[1:])];times=[first[a:b] for a,b in zip(l.offsets,l.offsets[1:])]
        if any(sum(row)!=t+1 for row in rows):raise ValueError('native count coverage')
        co={'counts':rows,'first_tick':times}
        if p.controller.queries:co['queries']={q.name:{'count':counts[l.offsets[-1]+i],'first_tick':first[l.offsets[-1]+i]} for i,q in enumerate(p.controller.queries)}
        aq={}
        for q in p.data.queries:
            h,m=get(),get()
            if min(h,m)!=0 or h==m or any(v!=NONE and v>t for v in (h,m)):raise ValueError('native parity first')
            aq[q.name]={'first_hit':None if h==NONE else h,'first_miss':None if m==NONE else m}
        out.append({'last_state':{p.controller_field:dict(zip((k for k,_ in p.controller.state.fields),l.states[ci])),p.data_field:unpack(p.data.state,z)},
                    'observations':{p.controller_field:co,p.data_field:{'queries':aq}},'diagnostic':{'native_tick_count':t}})
    return out

@dataclass(frozen=True)
class PreparedBatch:
    identity:bytes
    payload:bytes
    horizons:tuple

class CoupledNativeSession:
    def __init__(self,plan,cache_dir=None):
        self.plan=plan;self.l=layout(plan);self._tmp=tempfile.TemporaryDirectory(prefix='glyph-coupled-native-');self.root=Path(self._tmp.name)
        try:
            src=self.root/'sim.cpp';src.write_text(render(self.l));self.exe=self.root/'sim';binary,hit=compile_native(src,self.exe,cache_dir)
            if binary!=self.exe:shutil.copy2(binary,self.exe)
        except BaseException:self.close();raise
    def prepare_items(self,items):
        if self._tmp is None:raise ValueError('native session closed')
        # Exactly validated immutable bytes and horizons; new scenarios
        # require a new packet. Bound the packet to this native session.
        return PreparedBatch(self.l.sha,encode(self.l,items),tuple(t for _,_,t,_ in items))
    def prepare_scenarios(self,scenarios):
        if self._tmp is None:raise ValueError('native session closed')
        return PreparedBatch(self.l.sha,encode_patches(self.l,scenarios),tuple(s['ticks'] for s in scenarios))
    def run_scenarios(self,scenarios):return self.run_prepared(self.prepare_scenarios(scenarios))
    def run_items(self,items):return self.run_prepared(self.prepare_items(items))
    def run_prepared(self,batch):
        if self._tmp is None:raise ValueError('native session closed')
        if not isinstance(batch,PreparedBatch) or batch.identity!=self.l.sha:raise ValueError('prepared native identity')
        with tempfile.TemporaryDirectory(dir=self.root) as d:
            r=Path(d);src=r/'in';out=r/'out';src.write_bytes(batch.payload)
            subprocess.run([str(self.exe),str(src),str(out)],check=True,capture_output=True,timeout=120)
            return decode(self.l,out.read_bytes(),batch.horizons)
    def close(self):
        if self._tmp is not None:self._tmp.cleanup();self._tmp=None
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
