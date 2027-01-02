"""Native recovered finite-product observer with sparse event routing."""
import hashlib,struct,json
from itertools import islice
from .verified_region import MAX_TICKS,MAX_EVENTS
HDR=struct.Struct('<8s32sQQ')
def fp(p):
    k=p.sha+':'+p.function+':finite-v1'
    if p.queries:k+=':'+json.dumps([q.spec(p) for q in p.queries],sort_keys=True,separators=(',',':'),ensure_ascii=True)
    return hashlib.sha256(k.encode()).digest()
def encode(p,state,input_,ticks,events,*,sparse=True):
    if type(ticks) is not int or not 0<=ticks<=MAX_TICKS:raise ValueError('horizon')
    ev=list(islice(events,MAX_EVENTS+1))
    if len(ev)>MAX_EVENTS:raise ValueError('event budget')
    def digits(t,v):return tuple(ty.domain().index(x) for (_,ty),x in zip(t.fields,t.value(v)))
    prev=digits(p.input,input_);out=bytearray(HDR.pack(b'GLYFINS1' if sparse else b'GLYFINI1',fp(p),ticks,len(ev)))
    for v in (*digits(p.state,state),*prev):out.extend(struct.pack('<H',v))
    last=-1
    for t,x in ev:
        if type(t) is not int or not last<t<ticks:raise ValueError('event order')
        cur=digits(p.input,x);out.extend(struct.pack('<Q',t))
        if sparse:
            changes=[(j,b) for j,(a,b) in enumerate(zip(prev,cur)) if a!=b];out.extend(struct.pack('<H',len(changes)))
            for j,b in changes:out.extend(struct.pack('<HH',j,b))
        else:
            for v in cur:out.extend(struct.pack('<H',v))
        prev=cur;last=t
    return bytes(out)
def decode(p,data,ticks):
    if len(data)!=HDR.size+sum(2+16*t.size for _,t in p.state.fields)+16*len(p.queries):raise ValueError('output size')
    magic,f,h,n=HDR.unpack_from(data)
    if (magic,f,h,n)!=(b'GLYFINO1',fp(p),ticks,len(p.state.fields)+len(p.queries)):raise ValueError('output identity')
    pos=HDR.size;counts=[];first=[];last={}
    for name,ty in p.state.fields:
        d=struct.unpack_from('<H',data,pos)[0];pos+=2
        if d>=ty.size:raise ValueError('last digit')
        last[name]=ty.domain()[d];c=[];f=[]
        for _ in range(ty.size):
            n,t=struct.unpack_from('<QQ',data,pos);pos+=16
            if (n==0)!=(t==2**64-1) or n and t>ticks:raise ValueError('first occurrence')
            c.append(n);f.append(None if t==2**64-1 else t)
        if sum(c)!=ticks+1 or c[d]==0:raise ValueError('coverage')
        counts.append(c);first.append(f)
    result={'counts':counts,'first_tick':first,'last_state':last}
    if p.queries:
        queries={}
        for q in p.queries:
            c,t=struct.unpack_from('<QQ',data,pos);pos+=16
            if c>ticks+1 or (c==0)!=(t==2**64-1) or c and (t>ticks or c>ticks-t+1):raise ValueError('query coverage')
            queries[q.name]={'count':c,'first_tick':None if t==2**64-1 else t}
        result['queries']=queries
    return result

def render(p,*,mask_summaries=False):
    def arr(v):return '{'+','.join(map(str,v))+'}'
    defs=[];path_pool={};path_data=[];factor_defs=[];mask_defs=[];mask_pool={};mask_budget=16384
    def intern_path(seq):
        if seq not in path_pool:path_pool[seq]=len(path_data);path_data.extend(seq)
        return path_pool[seq]
    def static_array(name,ty,values):
        factor_defs.append('static constexpr std::array<'+ty+','+str(len(values))+'> '+name+'={{'+','.join(map(str,values))+'}};')
        return name
    # use checked canonical cycles + rotation offset, reducing repeated paths
    for factor_idx,f in enumerate(p.factors):
        states=[p.state.fields[i][1].domain().index(v) for sv in f.states for i,v in zip(f.fields,sv)]
        rows=[v for row in f.table for v in row];ws=[]
        for row in f.orbits:
            for w in row:
                pre=w.path[:w.mu];cycle=w.path[w.mu:];j=cycle.index(min(cycle));cy=cycle[j:]+cycle[:j];off=(len(cy)-j)%len(cy)
                if pre+tuple(cy[(k+off)%len(cy)] for k in range(len(cy)))!=w.path:raise ValueError("orbit representation mismatch")
                po,co=intern_path(pre),intern_path(cy)
                if not (len(pre)<=256 and 1<=len(cy)<=256 and off<len(cy)):raise ValueError("orbit index width")
                ws.append('Orbit{'+','.join(map(str,(po,co,len(pre),len(cy),off)))+'}')
        radices=[p.state.fields[i][1].size for i in f.fields]
        offsets=[sum(radices[:i]) for i in range(len(radices))];stride=sum(radices)
        size=stride*len(ws);mask_ptr='nullptr'
        if mask_summaries and size<=mask_budget and all(w.mu<=64 and w.period<=64 for row in f.orbits for w in row):
            masks=[]
            for row in f.orbits:
                for w in row:
                    pre=[0]*stride;cycle=[0]*stride
                    for k,st in enumerate(w.path):
                        a=pre if k<w.mu else cycle;bit=k if k<w.mu else k-w.mu
                        for j,digit in enumerate(states[st*len(f.fields):(st+1)*len(f.fields)]):a[offsets[j]+digit]|=1<<bit
                    # Recheck disjoint and exhaustive coverage for each typed field.
                    for field_j,(lo,r) in enumerate(zip(offsets,radices)):
                        if sum(x.bit_count() for x in pre[lo:lo+r])!=w.mu or sum(x.bit_count() for x in cycle[lo:lo+r])!=w.period:raise ValueError("observation partition mismatch")
                        for k in range(w.mu+w.period):
                            a=pre if k<w.mu else cycle;bit=k if k<w.mu else k-w.mu
                            expected=states[w.path[k]*len(f.fields)+field_j]
                            if not (a[lo+expected]>>bit&1):raise ValueError("observation bit mismatch")
                    masks.extend(zip(pre,cycle))
            mask_ptr='OM'+str(factor_idx);mask_budget-=size
            ids=[]
            for pair in masks:
                if pair not in mask_pool:mask_pool[pair]=len(mask_pool)
                ids.append(mask_pool[pair])
            mask_defs.append('static constexpr uint16_t '+mask_ptr+'[]={'+','.join(map(str,ids))+'};')
        if not all(0<=v<=255 for v in (*states,*rows,*f.fields,*f.inputs,*f.owned_positions)) or not all(0<=v<=65535 for v in offsets):raise ValueError("packed field index width")
        prefix='F'+str(factor_idx)+'_'
        names=[static_array(prefix+'fields','uint8_t',f.fields),static_array(prefix+'inputs','uint8_t',f.inputs),str(len(f.states)),
               static_array(prefix+'states','uint8_t',states),static_array(prefix+'table','uint8_t',rows),static_array(prefix+'orbits','Orbit',ws),
               str(stride),static_array(prefix+'offsets','uint16_t',offsets),mask_ptr,static_array(prefix+'owned','uint8_t',f.owned_positions)]
        defs.append('Factor{'+','.join(names)+'}')
    route=[]
    for i in range(len(p.input.fields)):
        mask=sum(1<<j for j,f in enumerate(p.factors) if i in f.inputs)
        route.append(f'((Mask({mask>>64}ULL)<<64)|Mask({mask&((1<<64)-1)}ULL))')
    query_defs=[]
    for q in p.queries:
        terms=[]
        for g,j,v in q.terms:
            digit=p.state.fields[p.factors[g].fields[j]][1].domain().index(v)
            terms.append('Term{'+','.join(map(str,(g,j,digit)))+'}')
        query_defs.append('Query{{'+','.join(terms)+'}}')
    template=r'''
#include <array>
#include <cstdint>
#include <fstream>
#include <string>
#include <vector>
#include <span>
#include <sstream>
#include <stdexcept>
#include <algorithm>
#include <limits>
#include <numeric>
#include <iostream>
#include <filesystem>
#include <unistd.h>
using U=uint64_t;using Mask=__uint128_t;
constexpr U NONE=std::numeric_limits<U>::max();
constexpr size_t NS=@NS@,NI=@NI@,NF=@NF@,NQ=@NQ@;
constexpr std::array<unsigned,NS> SD=@SD@;constexpr std::array<unsigned,NI> ID=@ID@;
constexpr std::array<uint8_t,32> FP=@FP@;constexpr std::array<Mask,NI> ROUTE={@ROUTE@};
static constexpr uint8_t PATH_DATA[]={@PATHDATA@};
struct Orbit{uint32_t pre_off,cycle_off;uint16_t mu,per,off;
 unsigned at(U n)const{if(n<mu)return PATH_DATA[pre_off+n];size_t j=(n-mu)%per+off;return PATH_DATA[cycle_off+(j<per?j:j-per)];}
};
struct MaskObs{U pre,cycle;};
@MASKDEFS@
struct Factor{std::span<const uint8_t> fields,inputs;size_t ns;std::span<const uint8_t> states,table;std::span<const Orbit> orbits;size_t stride;std::span<const uint16_t> offsets;const uint16_t* masks;std::span<const uint8_t> owned;};
@FACTORDEFS@
U low_bits(U n){return n>=64?~U(0):(U(1)<<n)-1;}
// Exact truth bits from local post-state indices begin..begin+len-1.
// Mask paths are certified against the ordinary finite orbit in render().
U window(const MaskObs& m,const Orbit& o,U begin,U len){
 if(!len)return 0;U result=0,mu=o.mu,per=o.per;
 if(begin<mu){U k=std::min(len,mu-begin);result=(m.pre>>begin)&low_bits(k);}
 U start=std::max(begin,mu);
 if(start-begin>=len)return result;
 U phase=(start-mu)%per;
 U cycle=phase?((m.cycle>>phase)|(m.cycle<<(per-phase)))&low_bits(per):m.cycle;
 U needed=len-(start-begin);
 for(U span=per;span<needed;span*=2)cycle|=cycle<<span;
 return result|((cycle&low_bits(needed))<<(start-begin));
}
struct HitCount{U count,first;};
HitCount mask_stats(const MaskObs& m,const Orbit& o,U n){
 U mu=o.mu,per=o.per;
 if(n<=64){U word=window(m,o,1,n);return {U(__builtin_popcountll(word)),word?U(__builtin_ctzll(word))+1:NONE};}
 U pre_len=mu?std::min(n,mu-1):0,pre=window(m,o,1,pre_len),start=pre_len+1;
 U total=n-start+1,cy=window(m,o,start,per),tail=cy&low_bits(total%per);
 U c=__builtin_popcountll(pre)+total/per*U(__builtin_popcountll(cy))+__builtin_popcountll(tail);
 U first=pre?U(__builtin_ctzll(pre))+1:cy?start+U(__builtin_ctzll(cy)):NONE;
 return {c,c?first:NONE};
}
static constexpr std::array<Factor,NF> F={{@FACTORS@}};
struct Term{size_t group,field;unsigned value;};
struct Query{std::array<Term,2> terms;};
const std::array<Query,NQ> Q={{@QUERIES@}};
bool hit(const Term& t,size_t state){const auto& f=F[t.group];return f.states[state*f.fields.size()+t.field]==t.value;}
struct QueryState{std::array<size_t,2> state,input;U cursor=0,count=0,first=NONE;};
int64_t mod(int64_t x,int64_t n){x%=n;return x<0?x+n:x;}
int64_t inv(int64_t a,int64_t m){
 if(m==1)return 0;
 int64_t r=m,s=a,x=0,y=1;
 while(s){int64_t q=r/s;auto a1=r-q*s,b1=x-q*y;r=s;s=a1;x=y;y=b1;}
 if(r!=1)throw std::runtime_error("CRT coprime invariant");return mod(x,m);
}
template<bool FAST>void advance_query(size_t i,QueryState& r,U end){
 const auto& q=Q[i];U n=end-r.cursor;if(!n)return;
 auto add=[&](U k,U amount){r.count+=amount;r.first=std::min(r.first,r.cursor+k);};
 if constexpr(!FAST){
   for(U k=1;k<=n;k++){
     for(size_t j=0;j<2;j++){auto& f=F[q.terms[j].group];r.state[j]=f.table[r.input[j]*f.ns+r.state[j]];}
     if(hit(q.terms[0],r.state[0])&&hit(q.terms[1],r.state[1]))add(k,1);
   }
 }else{
   const auto& f0=F[q.terms[0].group];const auto& f1=F[q.terms[1].group];
   const auto& o0=f0.orbits[r.input[0]*f0.ns+r.state[0]];const auto& o1=f1.orbits[r.input[1]*f1.ns+r.state[1]];
   U mu=std::max(o0.mu,o1.mu),a=o0.per,b=o1.per;
   auto both=[&](U k){return hit(q.terms[0],o0.at(k))&&hit(q.terms[1],o1.at(k));};
   bool masked=false;
   if(f0.masks&&f1.masks){
     const auto& m0=MASK_POOL[f0.masks[(r.input[0]*f0.ns+r.state[0])*f0.stride+f0.offsets[q.terms[0].field]+q.terms[0].value]];
     const auto& m1=MASK_POOL[f1.masks[(r.input[1]*f1.ns+r.state[1])*f1.stride+f1.offsets[q.terms[1].field]+q.terms[1].value]];
     auto word=[&](U begin,U len){return window(m0,o0,begin,len)&window(m1,o1,begin,len);};
     if(n<=64){U w=word(1,n);if(w)add(U(__builtin_ctzll(w))+1,__builtin_popcountll(w));masked=true;}
     else if(U per=std::lcm(a,b);per<=64){
       U plen=mu?mu-1:0,w=word(1,plen);if(w)add(U(__builtin_ctzll(w))+1,__builtin_popcountll(w));
       U start=plen+1,total=n-plen,cy=word(start,per);
       U c=total/per*U(__builtin_popcountll(cy))+__builtin_popcountll(cy&low_bits(total%per));
       if(c)add(start+U(__builtin_ctzll(cy)),c);masked=true;
     }
   }
   if(masked){}
   else if(n<=mu+std::min(a*b,U(64))){
     for(U k=1;k<=n;k++)if(both(k))add(k,1);
   }else{
     for(U k=1;k<mu;k++)if(both(k))add(k,1);
     U start=std::max(U(1),mu),d=std::gcd(a,b),lcm=a/d*b;
     int64_t inverse=inv(a/d,b/d);
     for(U k=o0.mu;k<o0.mu+a;k++)if(hit(q.terms[0],o0.at(k))){
       for(U j=o1.mu;j<o1.mu+b;j++)if(hit(q.terms[1],o1.at(j))){
         int64_t diff=int64_t(j%b)-int64_t(k%a);if(diff%int64_t(d))continue;
         U residue=((k%a)+a*U(mod(diff/int64_t(d)*inverse,b/d)))%lcm;
         U first=start+U(mod(int64_t(residue)-int64_t(start),lcm));
         if(first<=n)add(first,1+(n-first)/lcm);
       }
     }
   }
   r.state={o0.at(n),o1.at(n)};
 }
 r.cursor=end;
}
template<class T>T read(std::istream& in){T v=0;for(size_t i=0;i<sizeof(T);i++){int ch=in.get();if(ch==EOF)throw std::runtime_error("read");v|=T(T(ch)<<(i*8));}return v;}
template<class T>void write(std::ostream& out,T v){for(size_t i=0;i<sizeof(T);i++)out.put(char((v>>(8*i))&255));}
template<size_t N>std::array<unsigned,N> digits(std::istream& in,const std::array<unsigned,N>& radix){std::array<unsigned,N> a{};
 for(size_t i=0;i<N;i++){a[i]=read<uint16_t>(in);if(a[i]>=radix[i])throw std::runtime_error("bad digit");}return a;}
template<size_t N>size_t index(const std::array<unsigned,N>& d,const std::array<unsigned,N>& radix,std::span<const uint8_t> fields){
 size_t n=0;for(auto i:fields)n=n*radix[i]+d[i];return n;
}
struct Group{size_t state,input;U cursor=0;};
template<bool FAST>std::string simulate(std::istream& in){
 char magic[8];std::array<uint8_t,32> fp{};in.read(magic,8);in.read((char*)fp.data(),32);
 bool sparse=std::string(magic,8)=="GLYFINS1";
 if(!in||(!sparse&&std::string(magic,8)!="GLYFINI1")||fp!=FP)throw std::runtime_error("identity");
 U ticks=read<U>(in),n=read<U>(in);if(ticks>100000000||n>100000)throw std::runtime_error("budget");
 auto init=digits(in,SD);auto input=digits(in,ID);
 std::array<Group,NF> groups{};std::array<QueryState,NQ> query_states{};
 std::array<std::vector<U>,NS> counts,first;
 for(size_t j=0;j<NS;j++){counts[j].assign(SD[j],0);first[j].assign(SD[j],NONE);counts[j][init[j]]=1;first[j][init[j]]=0;}
 for(size_t i=0;i<NF;i++)groups[i]={index(init,SD,F[i].fields),index(input,ID,F[i].inputs),0};
 for(size_t i=0;i<NQ;i++){
   auto& r=query_states[i];for(size_t j=0;j<2;j++){auto g=Q[i].terms[j].group;r.state[j]=groups[g].state;r.input[j]=groups[g].input;}
   if(hit(Q[i].terms[0],r.state[0])&&hit(Q[i].terms[1],r.state[1])){r.count=1;r.first=0;}
 }
 auto advance=[&](size_t i,U end){
   auto& g=groups[i];const auto& f=F[i];U n=end-g.cursor;if(!n)return;
   auto add=[&](size_t state,U amount,U tick){
     for(size_t j:f.owned){unsigned field=f.fields[j],v=f.states[state*f.fields.size()+j];counts[field][v]+=amount;first[field][v]=std::min(first[field][v],tick);}
   };
   if constexpr(FAST){
     const auto& o=f.orbits[g.input*f.ns+g.state];U mu=o.mu,per=o.per;
     if(f.masks){
       const auto* base=f.masks+(g.input*f.ns+g.state)*f.stride;
       for(size_t j:f.owned){
         unsigned field=f.fields[j];
         for(unsigned d=0;d<SD[field];d++){auto h=mask_stats(MASK_POOL[base[f.offsets[j]+d]],o,n);counts[field][d]+=h.count;if(h.count)first[field][d]=std::min(first[field][d],g.cursor+h.first);}
       }
     }else{
       for(U j=1;j<mu&&j<=n;j++)add(o.at(j),1,g.cursor+j);
       for(U j=mu;j<mu+per;j++){U k=j?j:per;if(k<=n)add(o.at(j),1+(n-k)/per,g.cursor+k);}
     }
     g.state=o.at(n);
   }else{for(U j=1;j<=n;j++){g.state=f.table[g.input*f.ns+g.state];add(g.state,1,g.cursor+j);}}
   g.cursor=end;
 };
 U prev=0;
 for(U j=0;j<n;j++){
   U t=read<U>(in);if(t>=ticks||(j&&t<=prev))throw std::runtime_error("event order");prev=t;Mask dirty=0;
   if(sparse){unsigned k=read<uint16_t>(in);if(k>NI)throw std::runtime_error("sparse count");int last=-1;
     for(unsigned a=0;a<k;a++){unsigned i=read<uint16_t>(in),v=read<uint16_t>(in);if(i>=NI||int(i)<=last||v>=ID[i]||v==input[i])throw std::runtime_error("bad sparse field");last=i;input[i]=v;dirty|=ROUTE[i];}
   }else{for(size_t i=0;i<NI;i++){auto v=read<uint16_t>(in);if(v>=ID[i])throw std::runtime_error("bad digit");if(v!=input[i]){input[i]=v;dirty|=ROUTE[i];}}}
   for(size_t i=0;i<NQ;i++){
     const auto& q=Q[i];Mask watch=(Mask(1)<<q.terms[0].group)|(Mask(1)<<q.terms[1].group);
     if(dirty&watch){auto& r=query_states[i];advance_query<FAST>(i,r,t);for(size_t j=0;j<2;j++)r.input[j]=index(input,ID,F[q.terms[j].group].inputs);}
   }
   while(dirty){U lo=U(dirty);size_t i=lo?__builtin_ctzll(lo):64+__builtin_ctzll(U(dirty>>64));dirty&=dirty-1;advance(i,t);groups[i].input=index(input,ID,F[i].inputs);}
 }
 if(in.peek()!=EOF)throw std::runtime_error("trailing input");
 for(size_t i=0;i<NQ;i++)advance_query<FAST>(i,query_states[i],ticks);
 auto last=init;for(size_t i=0;i<NF;i++){advance(i,ticks);for(size_t j:F[i].owned)last[F[i].fields[j]]=F[i].states[groups[i].state*F[i].fields.size()+j];}
 for(size_t i=0;i<NF;i++)for(size_t j=0;j<F[i].fields.size();j++)if(last[F[i].fields[j]]!=F[i].states[groups[i].state*F[i].fields.size()+j])throw std::runtime_error("overlapping projection disagreement");
 std::ostringstream out(std::ios::binary|std::ios::out);
 out.write("GLYFINO1",8);out.write((const char*)FP.data(),32);write(out,ticks);write(out,U(NS+NQ));
 for(size_t i=0;i<NS;i++){
   U sum=0;for(U c:counts[i])sum+=c;if(sum!=ticks+1)throw std::runtime_error("coverage");
   write(out,uint16_t(last[i]));for(size_t j=0;j<SD[i];j++){write(out,counts[i][j]);write(out,first[i][j]);}}
 for(auto& r:query_states){write(out,r.count);write(out,r.first);}
 return out.str();
}
template<bool FAST>int run(const char* file,const char* output,bool batch){
 std::ifstream in(file,std::ios::binary);if(!in)throw std::runtime_error("input open");
 std::string result;
 if(batch){
   char magic[8];std::array<uint8_t,32> fp{};in.read(magic,8);in.read((char*)fp.data(),32);
   if(!in||std::string(magic,8)!="GLYFBAI1"||fp!=FP)throw std::runtime_error("batch identity");
   U count=read<U>(in),total=0;if(!count||count>256)throw std::runtime_error("batch count");
   std::ostringstream out(std::ios::binary|std::ios::out);out.write("GLYFBAO1",8);out.write((const char*)FP.data(),32);write(out,count);
   for(U j=0;j<count;j++){
     U bytes=read<U>(in);if(bytes<56||bytes>64*1024*1024-total)throw std::runtime_error("batch byte budget");total+=bytes;
     std::string item(size_t(bytes),'\0');in.read(item.data(),std::streamsize(bytes));if(!in)throw std::runtime_error("batch truncation");
     std::istringstream local(item,std::ios::binary|std::ios::in);auto value=simulate<FAST>(local);
     write(out,U(value.size()));out.write(value.data(),std::streamsize(value.size()));
   }
   if(in.peek()!=EOF)throw std::runtime_error("batch trailing input");result=out.str();
 }else result=simulate<FAST>(in);
 if(std::filesystem::exists(output))throw std::runtime_error("output exists");
 std::string tmp=std::string(output)+".partial."+std::to_string(getpid());
 if(std::filesystem::exists(tmp))throw std::runtime_error("partial exists");
 try{
   std::ofstream out(tmp,std::ios::binary);if(!out)throw std::runtime_error("output open");
   out.write(result.data(),std::streamsize(result.size()));out.flush();if(!out)throw std::runtime_error("write");
   out.close();std::filesystem::create_hard_link(tmp,output);std::filesystem::remove(tmp);
 }catch(...){std::filesystem::remove(tmp);throw;}
 return 0;
}
int main(int argc,char**argv){try{if(argc!=4)throw std::runtime_error("usage INPUT OUTPUT [batch-]routed|tick");
 std::string mode=argv[3];bool batch=mode.starts_with("batch-");if(batch)mode.erase(0,6);
 if(mode=="routed")return run<true>(argv[1],argv[2],batch);if(mode=="tick")return run<false>(argv[1],argv[2],batch);throw std::runtime_error("mode");}
 catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 2;}}
'''
    return (template.replace('@NQ@',str(len(p.queries))).replace('@QUERIES@',','.join(query_defs)).replace('@NS@',str(len(p.state.fields))).replace('@NI@',str(len(p.input.fields))).replace('@NF@',str(len(p.factors)))
            .replace('@SD@',arr(t.size for _,t in p.state.fields)).replace('@ID@',arr(t.size for _,t in p.input.fields))
            .replace('@FP@',arr(fp(p))).replace('@ROUTE@',','.join(route))
            .replace('@PATHDATA@',','.join(map(str,path_data))).replace('@FACTORDEFS@','\n'.join(factor_defs))
            .replace('@MASKDEFS@','static constexpr MaskObs MASK_POOL[]={'+(','.join('MaskObs{'+str(a)+'ULL,'+str(b)+'ULL}' for a,b in mask_pool) or 'MaskObs{0,0}')+'};\n'+'\n'.join(mask_defs)).replace('@FACTORS@',','.join(defs)))

BATCH=struct.Struct('<8s32sQ')
MAX_BATCH_BYTES=64*1024*1024
def encode_batch(p,items):
    if type(items) not in (list,tuple) or not 1<=len(items)<=256:raise ValueError('batch count')
    out=bytearray(BATCH.pack(b'GLYFBAI1',fp(p),len(items)));total=0
    for b in items:
        if type(b) is not bytes or len(b)<HDR.size:raise ValueError('batch item size')
        magic,identity,_,_=HDR.unpack_from(b)
        if magic not in (b'GLYFINS1',b'GLYFINI1') or identity!=fp(p):raise ValueError('batch item identity')
        total+=len(b)
        if total>MAX_BATCH_BYTES:raise ValueError('batch byte budget')
        out.extend(struct.pack('<Q',len(b)));out.extend(b)
    return bytes(out)
def decode_batch(p,data,horizons):
    if len(data)<BATCH.size:raise ValueError('truncated batch output')
    if BATCH.unpack_from(data)!=(b'GLYFBAO1',fp(p),len(horizons)):raise ValueError('batch identity')
    pos=BATCH.size;result=[];expected=HDR.size+sum(2+16*t.size for _,t in p.state.fields)+16*len(p.queries)
    for ticks in horizons:
        if pos+8>len(data):raise ValueError('truncated batch item')
        size=struct.unpack_from('<Q',data,pos)[0];pos+=8
        if size!=expected or pos+size>len(data):raise ValueError('bad batch item length')
        result.append(decode(p,data[pos:pos+size],ticks));pos+=size
    if pos!=len(data):raise ValueError('trailing batch output')
    return result
