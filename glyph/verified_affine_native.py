"""Packed native GF(2) matrix-power/parity observer; no cycle enumeration."""
import hashlib,json,struct
from itertools import islice
from .verified_affine import pack,unpack,square,apply
from .verified_region import MAX_TICKS,MAX_EVENTS
HDR=struct.Struct('<8s32sQQ')
EVENT=struct.Struct('<QQ')
MAX_BATCH_BYTES=64*1024*1024

def fp(p):
    return hashlib.sha256(json.dumps(p.certificate(),sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()).digest()

def encode(p,state,input_,ticks,events):
    if type(ticks) is not int or not 0<=ticks<=MAX_TICKS:raise ValueError('horizon')
    ev=list(islice(events,MAX_EVENTS+1))
    if len(ev)>MAX_EVENTS:raise ValueError('event budget')
    out=bytearray(HDR.pack(b'GLYAFIN1',fp(p),ticks,len(ev)))
    out.extend(EVENT.pack(pack(p.state,state),pack(p.input,input_)))
    prev=-1
    for t,v in ev:
        if type(t) is not int or not prev<t<ticks:raise ValueError('event order')
        out.extend(EVENT.pack(t,pack(p.input,v)));prev=t
    return bytes(out)

def decode(p,data,ticks):
    if len(data)!=HDR.size+8+16*len(p.queries):raise ValueError('affine output size')
    if HDR.unpack_from(data)!=(b'GLYAFOUT',fp(p),ticks,len(p.queries)):raise ValueError('affine output identity')
    pos=HDR.size;last=struct.unpack_from('<Q',data,pos)[0];pos+=8
    if last>=p.state_limit:raise ValueError('invalid state bits')
    queries={};none=(1<<64)-1
    for q in p.queries:
        a,b=struct.unpack_from('<QQ',data,pos);pos+=16
        if min(a,b)!=0 or a==b or any(x!=none and x>ticks for x in (a,b)):raise ValueError('invalid first observation')
        queries[q.name]={'first_hit':None if a==none else a,'first_miss':None if b==none else b}
    return {'last_state':unpack(p.state,last),'queries':queries}

def encode_batch(p,items):
    if type(items) not in (tuple,list) or not 1<=len(items)<=256:raise ValueError('batch count')
    identity=fp(p);out=bytearray(HDR.pack(b'GLYAFBI1',identity,len(items),0));total=0
    for b in items:
        if type(b) is not bytes or len(b)<HDR.size+EVENT.size or HDR.unpack_from(b)[:2]!=(b'GLYAFIN1',identity):raise ValueError('batch identity')
        total+=len(b)
        if total>MAX_BATCH_BYTES:raise ValueError('batch byte budget')
        out.extend(struct.pack('<Q',len(b)));out.extend(b)
    return bytes(out)

def decode_batch(p,data,horizons):
    if len(data)<HDR.size or HDR.unpack_from(data)!=(b'GLYAFBO1',fp(p),len(horizons),0):raise ValueError('batch identity')
    pos=HDR.size;out=[]
    for n in horizons:
        if pos+8>len(data):raise ValueError('truncated batch')
        size=struct.unpack_from('<Q',data,pos)[0];pos+=8
        if size!=HDR.size+8+16*len(p.queries) or pos+size>len(data):raise ValueError('batch item size')
        out.append(decode(p,data[pos:pos+size],n));pos+=size
    if pos!=len(data):raise ValueError('batch trailing bytes')
    return out

def powers(p):
    depth=MAX_TICKS.bit_length();pool={};table=[];held_mask=(p.const-1)&~(p.state_limit-1)|p.const
    for cols in p.columns:
        row=[]
        for _ in range(depth):
            if any(not 0<=x<2*p.const or x&held_mask!=((1<<j)&held_mask) for j,x in enumerate(cols)):raise ValueError('augmented matrix invariant')
            if cols not in pool:pool[cols]=len(pool)
            row.append(pool[cols]);cols=square(cols)
        table.append(tuple(row))
    matrices=tuple(pool)
    if len(matrices)>=65536:raise ValueError('matrix index budget')
    return matrices,tuple(table)

def separated_powers(p):
    """Exact x <- A*x xor b specialization of the homogeneous lift.

    For a power 2^k, A_k=A^(2^k), S_k=I xor A xor ... xor A^(2^k-1).
    Check both blocks against every column of the full homogeneous square.
    Data/constant columns must equal S_k times their original offset columns.
    """
    n=len(p.state.fields);m=len(p.input.fields);mask=p.state_limit-1;depth=MAX_TICKS.bit_length()
    identity=tuple(1<<j for j in range(n));pool={};aids=[];sids=[];offsets=[];kinds=[]
    heldmask=(p.const-1)&~mask|p.const
    def intern(x):
        if x not in pool:pool[x]=len(pool)
        return pool[x]
    for cols in p.columns:
        a=tuple(x&mask for x in cols[:n]);s=identity;full=cols;original=tuple(x&mask for x in cols[n:])
        off=[0]*(m+1)
        for k,j in enumerate(p.data):off[j]=original[k]
        off[-1]=original[-1];offsets.append(tuple(off))
        kinds.append(1 if not any(a) else 2 if a==identity else 0)
        ar=[];sr=[]
        for k in range(depth):
            if tuple(x&mask for x in full[:n])!=a or tuple(x&mask for x in full[n:])!=tuple(apply(s,x) for x in original):
                raise ValueError('separated power equivalence mismatch')
            if any(x&heldmask!=((1<<j)&heldmask) for j,x in enumerate(full)):raise ValueError('separated held invariant')
            ar.append(intern(a));sr.append(intern(s))
            if k+1<depth:
                s=tuple(x^apply(a,x) for x in s);a=square(a);full=square(full)
        aids.append(tuple(ar));sids.append(tuple(sr))
    if len(pool)>=65536:raise ValueError('matrix index budget')
    return tuple(pool),tuple(aids),tuple(sids),tuple(offsets),tuple(kinds)

def shift_terms(columns,out_width,*,max_groups=12):
    """Group exact GF(2) matrix edges by output-input bit displacement.

    A_n z is XOR of masked shifted input subsets, one group per
    displacement. Verify reconstruction of every matrix column, including
    cancellation and zero columns. No heuristic changes the result; a
    large shift group count simply selects the generic column kernel.
    """
    masks={}
    for j,c in enumerate(columns):
        if not 0<=c<1<<out_width:raise ValueError('shift matrix column')
        while c:
            b=c&-c;i=b.bit_length()-1;c^=b;d=i-j
            masks[d]=masks.get(d,0)|(1<<j)
    if len(masks)>max_groups:return None
    terms=tuple(sorted(masks.items()))
    for j,c in enumerate(columns):
        rebuilt=0
        for d,mask in terms:
            if mask>>j&1:
                if not 0<=j+d<out_width:raise ValueError('shift displacement bound')
                rebuilt^=1<<(j+d)
        if rebuilt!=c:raise ValueError('shift reconstruction mismatch')
    return terms

NATIVE_INCLUDES='#include <array>\n#include <cstdint>\n#include <fstream>\n#include <cstring>\n#include <stdexcept>\n#include <string>\n#include <sstream>\n#include <algorithm>\n#include <filesystem>\n#include <unistd.h>\n#include <iostream>\n'

def render(p,*,layout='separated',bitwise=True,namespace=None):
    if layout not in ('separated','augmented'):raise ValueError('unknown matrix layout')
    n=len(p.state.fields);m=len(p.input.fields);depth=MAX_TICKS.bit_length()
    def word(x):return hex(x)+'ULL'
    def table(rows,f=str):return ',\n'.join('{{'+','.join(f(v) for v in r)+'}}' for r in rows)
    query=','.join('Query{'+word(q.mask)+','+('true' if q.value else 'false')+'}' for q in p.queries)
    mode='|'.join(f'unsigned((u>>{j})&1ULL)<<{i}' for i,j in enumerate(p.controls)) or '0'
    bounds=table(tuple(tuple(x.bit_length() for x in row) for row in p.query_recurrences))
    if layout=='augmented':
        matrices,idx=powers(p);wide=p.dimension>64
        def vec(x):
            return '((V('+word(x>>64)+')<<64)|V('+word(x&((1<<64)-1))+'))' if wide and x>>64 else 'V('+word(x)+')'
        statecode=r'''
using V=@VTYPE@;constexpr V CONST=@CONST@;
using Matrix=std::array<V,@D@>;
constexpr std::array<Matrix,@NM@> M={{@M@}};
constexpr std::array<std::array<uint16_t,L>,NI> IDX={{@IDX@}};
inline unsigned bit_index(V z){@INDEX@}
inline V apply_gf(const Matrix& m,V z){V out=0;while(z){unsigned k=bit_index(z);out^=m[k];z&=z-1;}return out;}
inline U offset_for(unsigned,U){return 0;}
inline V augmented(V z,U u){return V(U(z)&STATE_MASK)|CONST|(@DATA@);}
inline V step_state(unsigned mode,V z,U){return apply_gf(M[IDX[mode][0]],z);}
inline V jump_state(unsigned mode,V z,U,U count){size_t j=0;while(count){if(count&1)z=apply_gf(M[IDX[mode][j]],z);count>>=1;++j;}return z;}
'''
        vals={'@VTYPE@':'__uint128_t' if wide else 'uint64_t','@CONST@':vec(p.const),'@D@':str(p.dimension),'@NM@':str(len(matrices)),'@M@':table(matrices,vec),'@IDX@':table(idx),'@INDEX@':'U lo=U(z);return lo?__builtin_ctzll(lo):64+__builtin_ctzll(U(z>>64));' if wide else 'return __builtin_ctzll(z);','@DATA@':'|'.join(f'(V((u>>{j})&1ULL)<<{n+i})' for i,j in enumerate(p.data)) or 'V(0)'}
    else:
        matrices,ai,si,off,kinds=separated_powers(p)
        def expression(terms,var):
            result=[]
            for d,mask in terms:
                x=f'({var}&{word(mask)})'
                if d:x=f'({x}{"<<" if d>0 else ">>"}{abs(d)})'
                result.append(x)
            return '('+'^'.join(result)+')' if result else 'U(0)'
        step_cases=[];offset_cases=[]
        if bitwise:
            for i in range(len(p.columns)):
                a=shift_terms(matrices[ai[i][0]],n)
                if a is not None and not kinds[i]:step_cases.append(f'case {i}:return {expression(a,"z")}^b;')
                o=shift_terms(off[i][:-1],n)
                if o is not None:offset_cases.append(f'case {i}:return {expression(o,"u")}^{word(off[i][-1])};')
        step_dispatch='switch(mode){'+''.join(step_cases)+'}' if step_cases else ''
        offset_dispatch='switch(mode){'+''.join(offset_cases)+'}' if offset_cases else ''
        statecode=r'''
using V=U;
using Matrix=std::array<U,@N@>;
constexpr std::array<Matrix,@NM@> M={{@M@}};
constexpr std::array<std::array<uint16_t,L>,NI> AI={{@AI@}},SI={{@SI@}};
constexpr std::array<std::array<U,@OFFWIDTH@>,NI> OFF={{@OFF@}};
constexpr std::array<uint8_t,NI> KIND={{@KIND@}};
inline U apply_gf(const Matrix& m,U z){U out=0;while(z){unsigned k=__builtin_ctzll(z);out^=m[k];z&=z-1;}return out;}
inline U offset_for(unsigned mode,U u){@OFFDISP@ U b=OFF[mode][@IBITS@];while(u){unsigned k=__builtin_ctzll(u);b^=OFF[mode][k];u&=u-1;}return b;}
inline V augmented(V z,U){return z&STATE_MASK;}
inline V step_state(unsigned mode,V z,U b){if(KIND[mode]==1)return b;if(KIND[mode]==2)return z^b;@STEPDISP@ return apply_gf(M[AI[mode][0]],z)^b;}
inline V jump_state(unsigned mode,V z,U b,U count){
 if(!count)return z;if(KIND[mode]==1)return b;if(KIND[mode]==2)return z^((count&1)?b:0);
 for(size_t j=0;count;count>>=1,++j)if(count&1)z=apply_gf(M[AI[mode][j]],z)^(b?apply_gf(M[SI[mode][j]],b):0);
 return z;
}
'''
        vals={'@N@':str(n),'@NM@':str(len(matrices)),'@M@':table(matrices,word),'@AI@':table(ai),'@SI@':table(si),'@OFFWIDTH@':str(m+1),'@OFF@':table(off,word),'@KIND@':','.join(map(str,kinds)),'@IBITS@':str(m),'@STEPDISP@':step_dispatch,'@OFFDISP@':offset_dispatch}
    for k,v in vals.items():statecode=statecode.replace(k,v)
    src=r'''
using U=uint64_t;
constexpr size_t NI=@NI@,L=@L@,NQ=@NQ@;
constexpr U STATE_MASK=@SMASK@,INPUT_LIMIT=@ILIMIT@,NONE=~U(0);
constexpr std::array<uint8_t,32> FP={{@FP@}};
struct Query{U mask;bool value;};constexpr std::array<Query,NQ> Q={{@Q@}};
constexpr std::array<std::array<uint8_t,NQ>,NI> QB={{@QB@}};
inline unsigned mode_id(U u){return @MODE@;}
@STATECODE@
template<class T>T read(std::istream& in){T v=0;for(size_t j=0;j<sizeof(T);j++){int x=in.get();if(x==EOF)throw std::runtime_error("read");v|=T(T(x)<<(8*j));}return v;}
template<class T>void write(std::ostream& f,T x){for(size_t j=0;j<sizeof(T);j++)f.put(char((x>>(8*j))&255));}
void header(std::istream& in,const char* expected){char magic[8];std::array<uint8_t,32> got{};in.read(magic,8);in.read((char*)got.data(),32);if(!in||memcmp(magic,expected,8)||got!=FP)throw std::runtime_error("identity");}
void header_out(std::ostream& out,const char* magic){out.write(magic,8);out.write((const char*)FP.data(),32);}
template<bool FAST>std::string simulate(std::istream& in){
 header(in,"GLYAFIN1");U ticks=read<U>(in),events=read<U>(in),initial=read<U>(in),u=read<U>(in);
 if(ticks>@TICKS@||events>@EVENTS@||initial>STATE_MASK||u>=INPUT_LIMIT)throw std::runtime_error("scenario bounds");
 V z=augmented(initial,u);unsigned mode=mode_id(u);U offset=offset_for(mode,u),cursor=0;
 std::array<std::array<U,2>,NQ> first{};for(auto& f:first)f.fill(NONE);
 size_t pending=2*NQ;
 auto sample=[&](V v,U t){for(size_t i=0;i<NQ;i++){bool hit=bool(__builtin_parityll(U(v)&Q[i].mask))==Q[i].value;U& f=first[i][hit?0:1];if(f==NONE){f=t;--pending;}}};
 sample(z,0);
 auto segment=[&](U end){
    U len=end-cursor;if(!len)return;
    if constexpr(FAST){
       U checked=0,bound=0;
       for(size_t q=0;q<NQ;q++)if(first[q][0]==NONE||first[q][1]==NONE)bound=std::max(bound,U(QB[mode][q]));
       U limit=std::min(len,bound);
       while(checked<limit&&pending){z=step_state(mode,z,offset);sample(z,cursor+(++checked));}
       z=jump_state(mode,z,offset,len-checked);
    }else for(U j=1;j<=len;j++){z=step_state(mode,z,offset);if(pending)sample(z,cursor+j);}
    cursor=end;
 };
 U prev=0;
 for(U i=0;i<events;i++){U t=read<U>(in);U v=read<U>(in);if(t>=ticks||(i&&t<=prev)||v>=INPUT_LIMIT)throw std::runtime_error("event order");prev=t;if(v!=u){segment(t);u=v;mode=mode_id(u);z=augmented(z,u);offset=offset_for(mode,u);}}
 if(in.peek()!=EOF)throw std::runtime_error("trailing input");segment(ticks);
 if(z!=augmented(z,u))throw std::runtime_error("augmented invariant");
 std::ostringstream out(std::ios::binary|std::ios::out);header_out(out,"GLYAFOUT");write(out,ticks);write(out,U(NQ));write(out,U(z)&STATE_MASK);
 for(auto r:first){write(out,r[0]);write(out,r[1]);}
 return out.str();
}
template<bool FAST>std::string simulate_batch(std::istream& in){
   header(in,"GLYAFBI1");U count=read<U>(in),reserved=read<U>(in),total=0;if(!count||count>256||reserved)throw std::runtime_error("batch count");
   std::ostringstream out(std::ios::binary|std::ios::out);header_out(out,"GLYAFBO1");write(out,count);write(out,U(0));
   for(U j=0;j<count;j++){
      U bytes=read<U>(in);if(bytes<72||bytes>64*1024*1024-total)throw std::runtime_error("batch byte budget");total+=bytes;
      std::string item(size_t(bytes),'\0');in.read(item.data(),std::streamsize(bytes));if(!in)throw std::runtime_error("batch truncation");
      std::istringstream local(item,std::ios::binary|std::ios::in);auto value=simulate<FAST>(local);write(out,U(value.size()));out.write(value.data(),std::streamsize(value.size()));
   }
   if(in.peek()!=EOF)throw std::runtime_error("batch trailing");return out.str();

}
template<bool FAST>int run(const char* path,const char* output,bool batch){
 std::ifstream in(path,std::ios::binary);if(!in)throw std::runtime_error("input open");
 std::string result=batch?simulate_batch<FAST>(in):simulate<FAST>(in);
 if(std::filesystem::exists(output))throw std::runtime_error("output exists");
 std::string tmp=std::string(output)+".partial."+std::to_string(getpid());
 if(std::filesystem::exists(tmp))throw std::runtime_error("partial exists");
 try{std::ofstream out(tmp,std::ios::binary);out.write(result.data(),std::streamsize(result.size()));out.flush();if(!out)throw std::runtime_error("write");out.close();std::filesystem::create_hard_link(tmp,output);std::filesystem::remove(tmp);}
 catch(...){std::filesystem::remove(tmp);throw;}return 0;
}

'''
    vals={'@NI@':str(len(p.columns)),'@L@':str(depth),'@NQ@':str(len(p.queries)),'@SMASK@':word(p.state_limit-1),'@ILIMIT@':word(1<<m),'@FP@':','.join(map(str,fp(p))),'@Q@':query,'@QB@':bounds,'@MODE@':mode,'@STATECODE@':statecode,'@TICKS@':str(MAX_TICKS),'@EVENTS@':str(MAX_EVENTS)}
    for k,v in vals.items():src=src.replace(k,v)
    if namespace is not None:
        import re
        if type(namespace) is not str or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',namespace):raise ValueError('invalid native namespace')
        return 'namespace '+namespace+' {\n'+src+'\n}\n'
    main=r'''int main(int argc,char**argv){try{if(argc!=4)throw std::runtime_error("usage INPUT OUTPUT [batch-]jump|tick");std::string mode=argv[3];bool batch=mode.starts_with("batch-");if(batch)mode.erase(0,6);if(mode=="jump")return run<true>(argv[1],argv[2],batch);if(mode=="tick")return run<false>(argv[1],argv[2],batch);throw std::runtime_error("mode");}catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 2;}}
'''
    return NATIVE_INCLUDES+src+main
