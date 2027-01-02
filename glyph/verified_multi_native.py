"""Exact native tick execution for multi-control proof plans.

No Cartesian controller table or joint period is required. Each controller
is a source-certified finite table; each data path is its exact affine
columns for the selected control mode. All wires are old-state wires.
One process handles an entire batch. This is a tick fallback, not a
machine-code equivalence proof or a guarantee of faster execution.
"""
from dataclasses import dataclass
import hashlib,json,struct,subprocess,tempfile,shutil
from pathlib import Path
from .verified_region import Unsupported,MAX_EVENTS,MAX_TICKS
from .verified_affine import pack,unpack
from .verified_affine_native import shift_terms
from .verified_coupled import finite_step
from .verified_compile_cache import compile_native
from .verified_boolean_wires import wire_leaves

U=struct.Struct('<Q');NONE=(1<<64)-1
MAX_TABLE=65536
MAX_CELLS=262144
MAX_NATIVE_TICKS=200_000_000


@dataclass(frozen=True)
class RootLayout:
    root:object
    states:tuple
    inputs:tuple
    table:tuple
    offsets:tuple
    digits:tuple
    pairs:tuple
    @property
    def observations(self):return self.offsets[-1]+len(self.pairs)


@dataclass(frozen=True)
class Layout:
    plan:object
    roots:tuple
    ext_wires:tuple # per child tuple(target bit, top external field, leaf)
    controller_bits:tuple # per child per root state bit contributions
    sha:bytes
    ext_fields:tuple # unique Boolean source external leaves, compact wire packet
    @property
    def ext_bytes(self):return (len(self.ext_fields)+7)//8
    @property
    def output_words(self):
        return 1+len(self.roots)+len(self.plan.data)+2*sum(r.observations for r in self.roots)+2*sum(len(c.plan.queries) for c in self.plan.data)


def layout(p):
    from .verified_multi_control import MultiControlPlan
    if not isinstance(p,MultiControlPlan):raise Unsupported('native multi plan')
    rs=[];cells=0
    for r in p.roots:
        cp=r.plan;cells+=cp.state.size*cp.input.size
        if cp.state.size*cp.input.size>MAX_TABLE or cp.input.size>256 or cells>MAX_CELLS:
            raise Unsupported('native multi controller table budget')
        states=cp.state.domain();inputs=cp.input.domain();lookup={x:i for i,x in enumerate(states)}
        table=tuple(tuple(lookup[finite_step(cp,s,u)] for s in states) for u in inputs)
        offsets=[0]
        for _,t in cp.state.fields:offsets.append(offsets[-1]+t.size)
        digits=tuple(tuple(offsets[i]+t.domain().index(s[i]) for i,(_,t) in enumerate(cp.state.fields)) for s in states)
        pairs=tuple(tuple(all(s[cp.factors[g].fields[j]]==v for g,j,v in q.terms) for s in states) for q in cp.queries)
        rs.append(RootLayout(r,states,inputs,table,tuple(offsets),digits,pairs))
    ext=[];cb=[]
    for c in p.data:
        ext.append(tuple((i,top,leaf) for i,(_,origin,top,leaf) in enumerate(c.wires) if origin=='external'))
        contributions=[]
        for r in rs:
            fields={k:i for i,(k,_) in enumerate(r.root.plan.state.fields)}
            wires=[(i,fields[leaf]) for i,(_,origin,top,leaf) in enumerate(c.wires) if origin=='controller' and top==r.root.field]
            contributions.append(tuple(sum(1<<i for i,j in wires if s[j]) for s in r.states))
        cb.append(tuple(contributions))
    ef=tuple(sorted({(top,leaf) for c in p.data for wire in c.wires for origin,top,leaf in wire_leaves(wire) if origin=='external'}))
    if len(ef)>1024:raise Unsupported('native multi external wire budget')
    sha=hashlib.sha256(json.dumps({'protocol':'multi-native-tick-v1','certificate':p.certificate()},sort_keys=True,separators=(',',':')).encode()).digest()
    return Layout(p,tuple(rs),tuple(ext),tuple(cb),sha,ef)


def render(l):
    p=l.plan
    def word(x):return hex(x)+'ULL'
    def row(xs):return '{'+','.join(map(str,xs))+'}'
    def words(xs):return row(map(word,xs))
    def rows(xs):return row(map(row,xs))
    def expression(terms,var):
        return '^'.join(f'(({var}&{word(m)})<<{s})' if s>0 else f'(({var}&{word(m)})>>{-s})' if s<0 else f'({var}&{word(m)})' for s,m in terms) or '0'
    declarations=[];checks=[];init=[];sample=[];updates=[];advance=[];write=[];unpack=[]
    ci_check=[];indices={x:j for j,x in enumerate(l.ext_fields)}
    root_index={r.root.field:i for i,r in enumerate(l.roots)}
    root_logic={}
    for c in p.data:
        for wire in c.wires:
            if wire[1]!='logic':continue
            for origin,top,leaf in sorted(wire_leaves(wire)):
                if origin!='controller' or (top,leaf) in root_logic:continue
                i=root_index[top];r=l.roots[i]
                fi=next(j for j,(k,_) in enumerate(r.root.plan.state.fields) if k==leaf)
                name=f'WL{len(root_logic)}';root_logic[top,leaf]=(name,i)
                declarations.append(f'constexpr bool {name}[{len(r.states)}]={row("true" if v[fi] else "false" for v in r.states)};')
    def logic_leaf(o,top,leaf):
        if o=='controller':
            name,j=root_logic[top,leaf];return f'{name}[cs[{j}]]'
        if o=='external':
            j=indices[(top,leaf)];return f'bool((bits[{j//8}]>>{j%8})&1U)'
        raise AssertionError('native Boolean wire origin')
    def logic_expr(terms):
        return '('+('^'.join('(' + ('&&'.join(logic_leaf(*v) for v in term) or 'true') + ')' for term in terms) or 'false')+')'

    for i,r in enumerate(l.roots):
        cp=r.root.plan;nf=len(cp.state.fields);nq=len(r.pairs);ns=r.offsets[-1];no=r.observations
        declarations.extend([f'constexpr unsigned NEXT{i}[{len(r.inputs)}][{len(r.states)}]={rows(r.table)};',
            f'constexpr unsigned DIGIT{i}[{len(r.states)}][{nf}]={rows(r.digits)};',
            f'constexpr unsigned PAIR{i}[{len(r.states)}][{max(1,nq)}]={rows(tuple(tuple(int(r.pairs[q][j]) for q in range(nq)) or (0,) for j in range(len(r.states))))};'])
        checks.append(f'if(cs[{i}]>={len(r.states)})throw std::runtime_error("root state");')
        ci_check.append(f'if(ci[{i}]>={len(r.inputs)})throw std::runtime_error("root input");')
        init.append(f'std::array<U,{no}> n{i}{{}},f{i};f{i}.fill(NONE);')
        sample.append(f'for(unsigned j=0;j<{nf};++j){{unsigned d=DIGIT{i}[cs[{i}]][j];++n{i}[d];if(f{i}[d]==NONE)f{i}[d]=t;}}')
        if nq:sample.append(f'for(unsigned j=0;j<{nq};++j)if(PAIR{i}[cs[{i}]][j]){{++n{i}[{ns}+j];if(f{i}[{ns}+j]==NONE)f{i}[{ns}+j]=t;}}')
        advance.append(f'cs[{i}]=NEXT{i}[ci[{i}]][cs[{i}]];')
        write.append(f'for(unsigned j=0;j<{no};++j){{put(out,n{i}[j]);put(out,f{i}[j]);}}')
    for i,c in enumerate(p.data):
        ap=c.plan;n=len(ap.state.fields);mask=ap.state_limit-1
        checks.append(f'if(z[{i}]&~{word(mask)})throw std::runtime_error("data state");')
        cases=[];ctr=ap.controls
        mode='|'.join(f'(((iv>>{j})&1ULL)<<{k})' for k,j in enumerate(ctr)) or '0'
        declarations.append(f'constexpr U AC{i}[{len(ap.columns)}][{n}]='+row(words(tuple(x&mask for x in col[:n])) for col in ap.columns)+';')
        for j,cols in enumerate(ap.columns):
            terms=shift_terms(tuple(x&mask for x in cols[:n]),n)
            body=f'U out={expression(terms,"z")};' if terms is not None else f'U out=0;while(z){{unsigned j=std::countr_zero(z);out^=AC{i}[{j}][j];z&=z-1;}}'
            body+=f'out^={word(cols[-1]&mask)};'
            for k,b in enumerate(ap.data):
                col=cols[n+k]&mask
                if col:body+=f'if((iv>>{b})&1ULL)out^={word(col)};'
            cases.append(f'case {j}:{{{body}return out;}}')
        declarations.append(f'U update{i}(U z,U iv){{switch({mode}){{{"".join(cases)}}}throw std::runtime_error("mode");}}')
        iv=[f'ext[{i}]']
        for j,vals in enumerate(l.controller_bits[i]):
            if any(vals):
                declarations.append(f'constexpr U CB{i}_{j}[{len(vals)}]={words(vals)};');iv.append(f'CB{i}_{j}[cs[{j}]]')
        for j,wire in enumerate(c.wires):
            if wire[1]=='logic':iv.append(f'(U({logic_expr(wire[2])})<<{j})')
        updates.append(f'z[{i}]=update{i}(z[{i}],{"|".join(iv)});')
        nq=len(ap.queries);init.append(f'std::array<std::array<U,2>,{nq}> aq{i};for(auto& q:aq{i})q.fill(NONE);')
        if nq:
            declarations.extend([f'constexpr std::array<U,{nq}> AM{i}={words(q.mask for q in ap.queries)};',
                f'constexpr std::array<bool,{nq}> AV{i}={row("true" if q.value else "false" for q in ap.queries)};'])
            sample.append(f'for(unsigned j=0;j<{nq};++j){{bool h=(std::popcount(z[{i}]&AM{i}[j])&1)==AV{i}[j];if(aq{i}[j][h?0:1]==NONE)aq{i}[j][h?0:1]=t;}}')
        unpack.append(f'ext[{i}]=0;')
        for b,top,leaf in l.ext_wires[i]:
            j=indices[(top,leaf)];unpack.append(f'if((bits[{j//8}]>>{j%8})&1U)ext[{i}]|={word(1<<b)};')
        write.append(f'for(auto& q:aq{i}){{put(out,q[0]);put(out,q[1]);}}')
    padcheck=f'if(bits.back()>>{len(l.ext_fields)%8})throw std::runtime_error("input padding");' if len(l.ext_fields)%8 else ''
    code=r'''
#include <array>
#include <bit>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <vector>
using U=uint64_t;
constexpr U NONE=~U(0),MAX_T=@MAXT@,MAX_E=@MAXE@,MAX_TOTAL_T=@MAXTOTALT@;
constexpr unsigned NR=@NR@,ND=@ND@,EB=@EB@;
constexpr std::array<unsigned char,32> FP=@FP@;
@DECL@
U get(std::istream& in,unsigned width=8){U v=0;for(unsigned j=0;j<width;++j){int b=in.get();if(b==EOF)throw std::runtime_error("truncated");v|=U(b)<<(8*j);}return v;}
void put(std::ostream& out,U v){for(unsigned j=0;j<8;++j)out.put(char((v>>(8*j))&255));}
void fingerprint(std::istream& in){for(unsigned char b:FP)if(in.get()!=b)throw std::runtime_error("identity");}
void fingerprint(std::ostream& out){for(unsigned char b:FP)out.put(char(b));}
using C=std::array<unsigned,NR>;using D=std::array<U,ND>;
using Bits=std::array<unsigned char,EB>;
struct Inputs{C ci;D ext;Bits bits;};
Inputs read_input(std::istream& in) {
 C ci;for(auto& v:ci)v=get(in,1);@CICHECK@
 Bits bits;for(auto& v:bits)v=get(in,1);@PADCHECK@
 D ext;@UNPACK@
 return {ci,ext,bits};
}
struct Event{U tick;Inputs input;};
int main(int argc,char** argv){try{
 if(argc!=3)throw std::runtime_error("args");
 std::ifstream in(argv[1],std::ios::binary);std::ofstream out(argv[2],std::ios::binary|std::ios::trunc);
 if(!in||!out)throw std::runtime_error("files");fingerprint(in);
 U batch=get(in);if(!batch||batch>256)throw std::runtime_error("batch");
 fingerprint(out);put(out,batch);U tot=0,total_ticks=0;
 for(U b=0;b<batch;++b){
  U ticks=get(in),count=get(in);if(ticks>MAX_T||count>MAX_E)throw std::runtime_error("horizon");
  tot+=count;total_ticks+=ticks;if(tot>200000||total_ticks>MAX_TOTAL_T)throw std::runtime_error("budget");
  C cs;D z;for(auto& v:cs)v=get(in,1);for(auto& v:z)v=get(in);
  @CHECK@
  auto initial=read_input(in);C ci=initial.ci;D ext=initial.ext;Bits bits=initial.bits;
  std::vector<Event> ev;ev.reserve(count);U prev=0;
  for(U j=0;j<count;++j){U t=get(in,4);if(t>=ticks||(j&&t<=prev))throw std::runtime_error("event order");ev.push_back({t,read_input(in)});prev=t;}
  @INIT@
  auto sample=[&](U t){@SAMPLE@};
  sample(0);unsigned cursor=0;
  for(U t=0;t<ticks;++t){
   if(cursor<ev.size()&&ev[cursor].tick==t){ci=ev[cursor].input.ci;ext=ev[cursor].input.ext;bits=ev[cursor].input.bits;++cursor;}
   @UPDATES@
   @ADVANCE@
   sample(t+1);
  }
  put(out,ticks);for(auto v:cs)put(out,v);for(auto v:z)put(out,v);@WRITE@
 }
 if(in.peek()!=EOF)throw std::runtime_error("trailing");if(!out)throw std::runtime_error("output");return 0;
 }catch(const std::exception& e){std::cerr<<e.what();return 2;}}
'''
    vals={'MAXT':str(MAX_TICKS),'MAXE':str(MAX_EVENTS),'MAXTOTALT':str(MAX_NATIVE_TICKS),'NR':str(len(l.roots)),'ND':str(len(p.data)),
          'EB':str(l.ext_bytes),'FP':row(l.sha),'DECL':'\n'.join(declarations),'CHECK':'\n'.join(checks),'CICHECK':'\n'.join(ci_check),
          'PADCHECK':padcheck,'UNPACK':'\n'.join(unpack),'INIT':'\n'.join(init),'SAMPLE':'\n'.join(sample),'UPDATES':'\n'.join(updates),
          'ADVANCE':'\n'.join(advance),'WRITE':'\n'.join(write)}
    for k,v in vals.items():code=code.replace('@'+k+'@',v)
    if '@' in code:raise AssertionError('multi native placeholder')
    return code


def encode(l,items):
    """Exact validated full snapshots. Compact root indices + unique Boolean
    external wire bits, independent of repeated fanout."""
    p=l.plan;top_inputs={r.root.input_field:r.root.plan.input for r in l.roots};ext=dict(p.external)
    if not 1<=len(items)<=256:raise ValueError('native batch')
    out=bytearray(l.sha);out.extend(U.pack(len(items)));total=total_ticks=0
    def snap(v):
        if type(v) is not dict or set(v)!={*top_inputs,*ext}:raise ValueError('multi native input fields')
        vals={k:t.value(v[k]) for k,t in top_inputs.items()}
        for k,leaves in ext.items():
            if type(v[k]) is not dict or set(v[k])!=set(leaves) or any(type(x) is not bool for x in v[k].values()):raise ValueError('multi native external value')
        root_bytes=bytes(r.inputs.index(vals[r.root.input_field]) for r in l.roots)
        bv=sum(1<<j for j,(k,f) in enumerate(l.ext_fields) if v[k][f])
        return root_bytes+bv.to_bytes(l.ext_bytes,'little')
    for state,iv,ticks,events in items:
        if type(ticks) is not int or not 0<=ticks<=MAX_TICKS or len(events)>MAX_EVENTS or type(state) is not dict or set(state)!={*[r.root.field for r in l.roots],*[c.field for c in p.data]}:raise ValueError('native multi scenario')
        total+=len(events);total_ticks+=ticks
        if total>200000 or total_ticks>MAX_NATIVE_TICKS:raise ValueError('native multi batch budget')
        out.extend(U.pack(ticks));out.extend(U.pack(len(events)))
        out.extend(bytes(r.states.index(r.root.plan.state.value(state[r.root.field])) for r in l.roots))
        for c in p.data:out.extend(U.pack(pack(c.plan.state,state[c.field])))
        out.extend(snap(iv));prev=-1
        for t,v in events:
            if type(t) is not int or not prev<t<ticks:raise ValueError('native multi event order')
            out.extend(struct.pack('<I',t));out.extend(snap(v));prev=t
    return bytes(out)



def encode_scenarios(l,scenarios):
    """Route validated patches into mixed radix controller input indices and
    compact Boolean wire bits. No full input copies or redundant fanout
    serialization. Byte equality to encode() is independently tested.
    """
    if type(scenarios) is not list or not 1<=len(scenarios)<=256:raise ValueError('multi native scenario budget')
    p=l.plan;out=bytearray(l.sha);out.extend(U.pack(len(scenarios)));total=total_ticks=0
    # One map per distinct shared logical input type.
    rt={r.root.input_field:r.root.plan.input for r in l.roots};ext=dict(p.external)
    ids={k:[] for k in rt}
    for i,r in enumerate(l.roots):ids[r.root.input_field].append(i)
    rm={}
    for top,ty in rt.items():
        stride=1;leaves={}
        for f,t in reversed(ty.fields):
            dom=t.domain();leaves[f]=(t,{v:i for i,v in enumerate(dom)},stride);stride*=len(dom)
        rm[top]=leaves
    em={k:{f:1<<j for j,(a,f) in enumerate(l.ext_fields) if a==k} for k in {*rt,*ext}}
    top_state={r.root.field for r in l.roots}|{c.field for c in p.data}
    for s in scenarios:
        if type(s) is not dict or set(s)!={'name','ticks','initial_state','initial_input','events','assertions'}:raise ValueError('native multi scenario fields')
        state,iv,ticks,events=s['initial_state'],s['initial_input'],s['ticks'],s['events']
        if type(ticks) is not int or not 0<=ticks<=MAX_TICKS or type(events) is not list or len(events)>MAX_EVENTS or type(state) is not dict or set(state)!=top_state or type(iv) is not dict or set(iv)!={*rt,*ext}:raise ValueError('native multi scenario')
        total+=len(events);total_ticks+=ticks
        if total>200000 or total_ticks>MAX_NATIVE_TICKS:raise ValueError('native multi batch budget')
        digits={};ci=[0]*len(l.roots);bits=0
        for k,t in rt.items():
            tv=t.value(iv[k]);digits[k]={f:rm[k][f][1][v] for (f,_),v in zip(t.fields,tv)}
            index=sum(d*rm[k][f][2] for f,d in digits[k].items())
            for i in ids[k]:
                if l.roots[i].inputs[index]!=tv:raise AssertionError('native mixed radix initial')
                ci[i]=index
        for k,leaves in ext.items():
            if type(iv[k]) is not dict or set(iv[k])!=set(leaves) or any(type(v) is not bool for v in iv[k].values()):raise ValueError('native held external input')
        for j,(k,f) in enumerate(l.ext_fields):
            if iv[k][f]:bits|=1<<j
        out.extend(U.pack(ticks));out.extend(U.pack(len(events)))
        out.extend(bytes(r.states.index(r.root.plan.state.value(state[r.root.field])) for r in l.roots))
        for c in p.data:out.extend(U.pack(pack(c.plan.state,state[c.field])))
        out.extend(bytes(ci));out.extend(bits.to_bytes(l.ext_bytes,'little'))
        prev=-1
        for e in events:
            if type(e) is not dict or set(e)!={'tick','set'}:raise ValueError('native multi event fields')
            tick,patch=e['tick'],e['set']
            if type(tick) is not int or not prev<tick<ticks or type(patch) is not dict or not patch or not set(patch)<=iv.keys():raise ValueError('native multi event order/patch')
            for top,ch in patch.items():
                if type(ch) is not dict or not ch or not set(ch)<=iv[top].keys():raise ValueError('native multi nested patch')
                if top in rt:
                    for f,v in ch.items():
                        t,dm,stride=rm[top][f];d=dm[t.value(v)];delta=(d-digits[top][f])*stride;digits[top][f]=d
                        for i in ids[top]:ci[i]+=delta
                else:
                    if any(type(v) is not bool for v in ch.values()):raise ValueError('native multi external patch value')
                for f,v in ch.items():
                    mask=em[top].get(f,0)
                    if mask:bits=(bits|mask) if v else (bits&~mask)
            if any(not 0<=v<len(r.inputs) for r,v in zip(l.roots,ci)):raise AssertionError('native multi input index')
            out.extend(struct.pack('<I',tick));out.extend(bytes(ci));out.extend(bits.to_bytes(l.ext_bytes,'little'));prev=tick
    return bytes(out)

def decode(l,data,horizons):
    if data[:32]!=l.sha or len(data)!=40+8*l.output_words*len(horizons):raise ValueError('native multi result identity/size')
    pos=32
    def get():
        nonlocal pos
        v=U.unpack_from(data,pos)[0];pos+=8;return v
    if get()!=len(horizons):raise ValueError('native multi output batch')
    out=[]
    for ticks in horizons:
        if get()!=ticks:raise ValueError('native multi horizon mismatch')
        state={};obs={}
        for r in l.roots:
            v=get()
            if v>=len(r.states):raise ValueError('native multi output controller state')
            state[r.root.field]=dict(zip((k for k,_ in r.root.plan.state.fields),r.states[v]))
        for c in l.plan.data:
            v=get()
            if v>=c.plan.state_limit:raise ValueError('native multi output affine state')
            state[c.field]=unpack(c.plan.state,v)
        for r in l.roots:
            counts=[];first=[]
            for j in range(r.observations):
                n,f=get(),get()
                if n>ticks+1 or (n==0)!=(f==NONE) or f!=NONE and f>ticks:raise ValueError('native multi observation count/first')
                counts.append(n);first.append(None if f==NONE else f)
            rows=[counts[a:b] for a,b in zip(r.offsets,r.offsets[1:])]
            if any(sum(v)!=ticks+1 for v in rows):raise ValueError('native multi observation coverage')
            co={'counts':rows,'first_tick':[first[a:b] for a,b in zip(r.offsets,r.offsets[1:])]}
            if r.root.plan.queries:co['queries']={q.name:{'count':counts[r.offsets[-1]+i],'first_tick':first[r.offsets[-1]+i]} for i,q in enumerate(r.root.plan.queries)}
            obs[r.root.field]=co
        for c in l.plan.data:
            q={}
            for query in c.plan.queries:
                h,m=get(),get()
                if min(h,m)!=0 or h==m or any(v!=NONE and v>ticks for v in (h,m)):raise ValueError('native multi parity coverage')
                q[query.name]={'first_hit':None if h==NONE else h,'first_miss':None if m==NONE else m}
            obs[c.field]={'queries':q}
        out.append({'last_state':state,'observations':obs,'diagnostic':{'native_tick_count':ticks}})
    return out


class MultiNativeSession:
    def __init__(self,plan,cache_dir=None):
        import time
        self.plan=plan;self.layout=layout(plan);self._tmp=tempfile.TemporaryDirectory(prefix='glyph-multi-native-');self.root=Path(self._tmp.name)
        try:
            t=time.perf_counter();src=self.root/'sim.cpp';self.exe=self.root/'sim';src.write_text(render(self.layout))
            b,self.cache_hit=compile_native(src,self.exe,cache_dir)
            if b!=self.exe:shutil.copy2(b,self.exe)
            self.build_ms=(time.perf_counter()-t)*1000
        except BaseException:self.close();raise
    def run_items(self,items):
        if self._tmp is None:raise ValueError('native multi session closed')
        return self._execute(encode(self.layout,items),[t for _,_,t,_ in items])
    def run_scenarios(self,scenarios):
        if self._tmp is None:raise ValueError('native multi session closed')
        return self._execute(encode_scenarios(self.layout,scenarios),[s['ticks'] for s in scenarios])
    def _execute(self,packet,horizons):
        with tempfile.TemporaryDirectory(dir=self.root) as d:
            r=Path(d);f=r/'in';o=r/'out';f.write_bytes(packet)
            subprocess.run([str(self.exe),str(f),str(o)],check=True,capture_output=True,timeout=120)
            return decode(self.layout,o.read_bytes(),horizons),len(packet)
    def close(self):
        if self._tmp is not None:self._tmp.cleanup();self._tmp=None
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()
