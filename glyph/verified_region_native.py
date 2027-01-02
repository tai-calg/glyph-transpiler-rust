"""Native C++ backend for checked multi-counter region/affine-cycle plans.

Ordinary Glyph Rust codegen is unchanged. The native executor intentionally
has no real host effects; it produces exact finite-horizon observations.
"""
import struct,hashlib,json
from itertools import islice
from .verified_region import valid_state,MAX_TICKS,MAX_EVENTS,Unsupported
HEADER=struct.Struct('<8s32sQQ')
IN=b'GLYMREG1';OUT=b'GLYMRES1'
EVENT=struct.Struct('<QH')

def fingerprint(p):
    key=p.sha+':'+p.function+':multiregion_v1'
    if p.relations:key+=':order_relations_v1'
    if p.queries:key+=':'+json.dumps([q.spec(p) for q in p.queries],sort_keys=True,separators=(',',':'),ensure_ascii=True)
    return hashlib.sha256(key.encode()).digest()
def encode(p,mode,counters,input_,ticks,events):
    if type(ticks) is not int or not 0<=ticks<=MAX_TICKS:raise ValueError('invalid horizon')
    m,x=valid_state(p,mode,counters);iv=p.input_id(input_)
    ev=list(islice(events,MAX_EVENTS+1))
    if len(ev)>MAX_EVENTS:raise ValueError('event budget')
    out=bytearray(HEADER.pack(IN,fingerprint(p),ticks,len(ev)));out.extend(struct.pack('<HH',m,iv))
    for v in x:out.extend(struct.pack('<Q',v))
    last=-1
    for t,v in ev:
        if type(t) is not int or not last<t<ticks:raise ValueError('event order')
        out.extend(EVENT.pack(t,p.input_id(v)));last=t
    return bytes(out)
def decode(p,data,ticks):
    if len(data)!=HEADER.size+16*(len(p.modes)+len(p.queries))+2+8*len(p.maxima):raise ValueError('bad output length')
    magic,fp,h,n=HEADER.unpack_from(data)
    if (magic,fp,h,n)!=(OUT,fingerprint(p),ticks,len(p.modes)+len(p.queries)):raise ValueError('result identity')
    pos=HEADER.size;counts={};first={}
    for m in p.modes:
        c,f=struct.unpack_from('<QQ',data,pos);pos+=16
        if (c==0)!=(f==2**64-1) or c and f>ticks:raise ValueError('bad first boundary')
        counts[m]=c;first[m]=None if f==2**64-1 else f
    queries={}
    for q in p.queries:
        c,f=struct.unpack_from('<QQ',data,pos);pos+=16
        if c>ticks+1 or (c==0)!=(f==2**64-1) or c and (f>ticks or c>ticks-f+1):raise ValueError('bad query coverage')
        queries[q.name]={'count':c,'first_tick':None if f==2**64-1 else f}
    m=struct.unpack_from('<H',data,pos)[0];pos+=2
    x=struct.unpack_from('<'+'Q'*len(p.maxima),data,pos)
    if m>=len(p.modes) or sum(counts.values())!=ticks+1 or counts[p.modes[m]]==0 or any(a>b for a,b in zip(x,p.maxima)):raise ValueError('invalid coverage')
    result={'counts':counts,'first_tick':first,'last_state':{p.mode_name:p.modes[m],**dict(zip(p.counter_names,x))}}
    if p.queries:result['queries']=queries
    return result

def render(p):
    if p.relations:raise Unsupported('relational plans require resident runtime')
    def arr(values):return '{'+','.join(str(x)+'ULL' for x in values)+'}'
    ops={'keep':0,'set':1,'add':2,'sub':3}
    actions=[]
    for iv in p.table:
        for mode in iv:
            for a in mode:
                actions.append('Action{'+str(a.mode)+',{{'+','.join('Update{'+str(ops[o])+','+str(v)+'ULL}' for o,v in a.updates)+'}}}')
    upper='{{'+','.join('std::vector<U>'+arr(c-1 for c in cut[1:]) for cut in p.cuts)+'}}'
    template=r'''
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <sstream>
#include <type_traits>
#include <unordered_map>
#include <vector>
#include <unistd.h>
using U=uint64_t;
using Wide=__int128_t;
constexpr size_t N=@N@,NM=@NM@,NI=@NI@,NC=@NC@,NQ=@NQ@,OBS=NM+NQ;
constexpr U UNSET=std::numeric_limits<U>::max();
constexpr std::array<U,N> MAX=@MAX@;
constexpr std::array<uint8_t,32> FP=@FP@;
const std::array<std::vector<U>,N> UPPER=@UPPER@;
struct Update{unsigned op;U v;};
struct Action{unsigned mode;std::array<Update,N> u;};
static const std::array<Action,NI*NM*NC> TABLE={{@TABLE@}};
using Values=std::array<U,N>;
using Cells=std::array<size_t,N>;
using Counts=std::array<U,OBS>;
constexpr std::array<bool,N> QUERY_COUNTER=@QCOUNTERS@;
bool match(size_t q,unsigned m,const Values& x){switch(q){@QUERIES@ default:return false;}}
template<class T>T read(std::istream& in){static_assert(std::is_unsigned_v<T>);T v=0;for(size_t i=0;i<sizeof(T);i++){int ch=in.get();if(ch==EOF)throw std::runtime_error("truncated");v|=T(T(ch)<<(8*i));}return v;}
template<class T>void write(std::ostream& out,T v){static_assert(std::is_unsigned_v<T>);for(size_t i=0;i<sizeof(T);i++)out.put(char((v>>(8*i))&255));}
Cells cells(const Values& x){return Cells{@CELLS@};}
size_t region(const Cells& c){size_t i=0;for(size_t j=0;j<N;j++)i=i*UPPER[j].size()+c[j];return i;}
Values next(const Action& a,const Values& x,U n){
 Values out{};for(size_t j=0;j<N;j++){auto u=a.u[j];
#ifdef GLYPH_RUNTIME_CHECKS
  Wide z=u.op==1?Wide(u.v):Wide(x[j])+(u.op==2?Wide(n)*u.v:u.op==3?-Wide(n)*u.v:0);
  if(z<0||z>MAX[j])throw std::runtime_error("certified bound escaped");out[j]=U(z);
#else
  // Every active pre-state is proven in range. The region jump length
  // guarantees that all n additions/subtractions are valid, so the total
  // movement and final value fit u64; no per-iteration bound check needed.
  out[j]=u.op==1?u.v:u.op==2?x[j]+n*u.v:u.op==3?x[j]-n*u.v:x[j];
#endif
 }
 return out;
}
struct Key{unsigned m;Values x;bool operator==(const Key&)const=default;};
struct KeyHash{size_t operator()(const Key& k)const noexcept{size_t h=k.m+0x9e3779b97f4a7c15ULL;for(U v:k.x)h^=std::hash<U>{}(v)+0x9e3779b97f4a7c15ULL+(h<<6)+(h>>2);return h;}};
struct Snap{U cursor;Counts counts;Values x;size_t pos;};
struct Jump{Cells c;Values start;U n;const Action* a;};
U prove(const std::vector<Jump>& history,size_t pos,const std::array<Wide,N>& d,U limit){
 U q=limit;
 for(size_t i=pos;i<history.size();i++){
   const auto& h=history[i];
   for(size_t j=0;j<N;j++){
     if(d[j]==0)continue;
     auto u=h.a->u[j];if(u.op==1)return 0;
     Wide stride=u.op==2?Wide(u.v):u.op==3?-Wide(u.v):0;
     Wide tail=Wide(h.start[j])+Wide(h.n-1)*stride;
     Wide lo=std::min(Wide(h.start[j]),tail),hi=std::max(Wide(h.start[j]),tail);
     Wide lower=h.c[j]?Wide(UPPER[j][h.c[j]-1])+1:0,upper=UPPER[j][h.c[j]];
     if(lo<lower||hi>upper)throw std::runtime_error("history escaped region");
     Wide bound=d[j]>0?(upper-hi)/d[j]:(lo-lower)/(-d[j]);q=U(std::min(Wide(q),bound));
     if(!q)return 0;
     if(QUERY_COUNTER[j]){
       Wide post=Wide(h.start[j])+Wide(h.n)*stride;
       if(post<0||post>MAX[j])throw std::runtime_error("query post bound");
       size_t pc=std::lower_bound(UPPER[j].begin(),UPPER[j].end(),U(post))-UPPER[j].begin();
       Wide pl=pc?Wide(UPPER[j][pc-1])+1:0,ph=UPPER[j][pc];
       Wide pb=d[j]>0?(ph-post)/d[j]:(post-pl)/(-d[j]);
       q=U(std::min(Wide(q),pb));if(!q)return 0;
     }
   }
 }
 return q;
}
struct State{
 unsigned m;Values x;U cursor=0;Counts counts{},first{};U jumps=0,exact=0,drift=0,rejected=0;
 State(unsigned mode,Values values):m(mode),x(values){first.fill(UNSET);counts[m]=1;first[m]=0;for(size_t q=0;q<NQ;q++)if(match(q,m,x)){counts[NM+q]=1;first[NM+q]=0;}}
 void skip(const Snap& s,U q,U period,const std::array<Wide,N>& d,bool affine){
   for(size_t j=0;j<OBS;j++)counts[j]+=(counts[j]-s.counts[j])*q;
   for(size_t j=0;j<N;j++){Wide z=Wide(x[j])+d[j]*q;if(z<0||z>MAX[j])throw std::runtime_error("affine proof escaped bounds");x[j]=U(z);}
   U n=q*period;cursor+=n;(affine?drift:exact)+=n;
 }
 template<int M>void segment(U end,size_t iv){
   std::unordered_map<Key,Snap,KeyHash> exact_seen;std::unordered_map<U,Snap> region_seen;std::vector<Jump> history;U local_jumps=0;const bool long_segment=end-cursor>=32;
   while(cursor<end){
    U rem=end-cursor;Cells c=cells(x);size_t r=region(c);
    if constexpr(M>=2){
      if(rem>=32&&(M!=4||local_jumps>=4)){
       Key k{m,x};auto it=exact_seen.find(k);
       if(it!=exact_seen.end()){
         U period=cursor-it->second.cursor,q=rem/period;
         if(q){skip(it->second,q,period,{},false);exact_seen.clear();region_seen.clear();history.clear();continue;}
       }else if(exact_seen.size()<32768)exact_seen.emplace(k,Snap{cursor,counts,x,history.size()});
       if constexpr(M>=3){
         U key=m*NC+r;auto ri=region_seen.find(key);
         if(ri!=region_seen.end()){
           const auto& s=ri->second;U period=cursor-s.cursor;std::array<Wide,N> d{};bool changed=false;
           for(size_t j=0;j<N;j++){d[j]=Wide(x[j])-Wide(s.x[j]);changed|=d[j]!=0;}
           if(changed){
             U q=prove(history,s.pos,d,rem/period);
             if(q){skip(s,q,period,d,true);exact_seen.clear();region_seen.clear();history.clear();continue;}
             ++rejected;
           }
         }
         if(history.size()<32768)region_seen.insert_or_assign(key,Snap{cursor,counts,x,history.size()});
       }
      }
    }
    const Action& a=TABLE[(iv*NM+m)*NC+r];Values out=next(a,x,1);U n=1;
    if constexpr(M>=1){
      if(a.mode==m){
       if(out==x)n=rem;
       else {
        bool can=true;for(size_t j=0;j<N;j++)if(a.u[j].op==1&&out[j]!=x[j])can=false;
        if(can){n=rem;
          for(size_t j=0;j<N;j++){
            auto u=a.u[j];if(u.op==2&&u.v)n=std::min(n,(UPPER[j][c[j]]-x[j])/u.v+1);
            if(u.op==3&&u.v){U lo=c[j]?UPPER[j][c[j]-1]+1:0;n=std::min(n,(x[j]-lo)/u.v+1);}
          }
          out=next(a,x,n);
        }
       }
      }
    }
    if constexpr(M>=3){if(long_segment&&(M!=4||local_jumps>=4)){if(history.size()<32768)history.push_back({c,x,n,&a});else{history.clear();region_seen.clear();}}}
    if constexpr(NQ>0){
      Values interior{};if(n>1)interior=next(a,x,1);
      for(size_t q=0;q<NQ;q++){
        size_t j=NM+q;
        if(n>1&&match(q,a.mode,interior)){counts[j]+=n-1;first[j]=std::min(first[j],cursor+1);}
        if(match(q,a.mode,out)){++counts[j];first[j]=std::min(first[j],cursor+n);}
      }
    }
    m=a.mode;x=out;counts[m]+=n;first[m]=std::min(first[m],cursor+1);cursor+=n;++jumps;++local_jumps;
   }
 }
};
template<int M>std::string simulate(std::istream& in){
 char magic[8];std::array<uint8_t,32> fp{};in.read(magic,8);in.read((char*)fp.data(),32);
 if(!in||std::string(magic,8)!="GLYMREG1"||fp!=FP)throw std::runtime_error("identity");
 U ticks=read<U>(in),events=read<U>(in);unsigned m=read<uint16_t>(in);size_t iv=read<uint16_t>(in);Values x{};
 for(auto& v:x)v=read<U>(in);
 if(ticks>100000000||events>100000||m>=NM||iv>=NI)throw std::runtime_error("input budget");
 for(size_t j=0;j<N;j++)if(x[j]>MAX[j])throw std::runtime_error("initial counter bound");
 State s(m,x);U prev=0;
 for(U j=0;j<events;j++){
   U t=read<U>(in);auto v=read<uint16_t>(in);if(t>=ticks||(j&&t<=prev)||v>=NI)throw std::runtime_error("event sequence");prev=t;
   if(v!=iv){s.segment<M>(t,iv);iv=v;}
 }
 if(in.peek()!=EOF)throw std::runtime_error("trailing input");
 s.segment<M>(ticks,iv);
 U sum=0;for(size_t j=0;j<NM;j++)sum+=s.counts[j];if(sum!=ticks+1)throw std::runtime_error("coverage");
 std::ostringstream out(std::ios::binary|std::ios::out);
 out.write("GLYMRES1",8);out.write((const char*)FP.data(),32);write(out,ticks);write(out,U(OBS));
 for(size_t j=0;j<OBS;j++){write(out,s.counts[j]);write(out,s.first[j]);}
 write(out,uint16_t(s.m));for(U v:s.x)write(out,v);
 std::cerr<<"jumps="<<s.jumps<<" exact_skipped="<<s.exact<<" drift_skipped="<<s.drift<<" rejected="<<s.rejected<<"\n";
 return out.str();
}
template<int M>int run(const char* input,const char* output,bool batch){
 std::ifstream in(input,std::ios::binary);if(!in)throw std::runtime_error("input open");
 std::string result;
 if(batch){
   char magic[8];std::array<uint8_t,32> fp{};in.read(magic,8);in.read((char*)fp.data(),32);
   if(!in||std::string(magic,8)!="GLYMBAI1"||fp!=FP)throw std::runtime_error("batch identity");
   U n=read<U>(in);if(n==0||n>256)throw std::runtime_error("batch count");
   std::ostringstream out(std::ios::binary|std::ios::out);out.write("GLYMBAO1",8);out.write((const char*)FP.data(),32);write(out,n);
   U total=0;
   for(U j=0;j<n;j++){
     U bytes=read<U>(in);total+=bytes;
     if(bytes<56||bytes>1001000||total>64*1024*1024)throw std::runtime_error("batch size");
     std::string item(size_t(bytes),'\0');in.read(item.data(),std::streamsize(bytes));if(!in)throw std::runtime_error("batch truncated");
     std::istringstream local(item,std::ios::binary|std::ios::in);auto r=simulate<M>(local);write(out,U(r.size()));out.write(r.data(),std::streamsize(r.size()));
   }
   if(in.peek()!=EOF)throw std::runtime_error("batch trailing");result=out.str();
 }else result=simulate<M>(in);
 if(std::filesystem::exists(output))throw std::runtime_error("output exists");
 std::string tmp=std::string(output)+".partial."+std::to_string(getpid());
 if(std::filesystem::exists(tmp))throw std::runtime_error("partial exists");
 try{
   std::ofstream out(tmp,std::ios::binary);if(!out)throw std::runtime_error("output open");
   out.write(result.data(),std::streamsize(result.size()));out.flush();if(!out)throw std::runtime_error("output write");
   out.close();std::filesystem::create_hard_link(tmp,output);std::filesystem::remove(tmp);
 }catch(...){std::filesystem::remove(tmp);throw;}
 return 0;
}
int main(int argc,char**argv){
 try{if(argc!=4)throw std::runtime_error("usage INPUT OUTPUT auto|drift|cycle|region|tick");
  std::string m=argv[3];bool batch=m.starts_with("batch-");if(batch)m.erase(0,6);
  if(m=="auto")return run<4>(argv[1],argv[2],batch);if(m=="drift")return run<3>(argv[1],argv[2],batch);if(m=="cycle")return run<2>(argv[1],argv[2],batch);if(m=="region")return run<1>(argv[1],argv[2],batch);if(m=="tick")return run<0>(argv[1],argv[2],batch);
  throw std::runtime_error("engine");
 }catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 2;}
}
'''
    # uint8 fp initializer values are constants <=255 (suffix safe).
    def decision(j,lo,hi):
        if lo==hi:return str(lo)
        mid=(lo+hi)//2;bound=p.cuts[j][mid+1]-1
        return f'(x[{j}]<={bound}ULL?{decision(j,lo,mid)}:{decision(j,mid+1,hi)})'
    cell_code=','.join(decision(j,0,len(c)-2) for j,c in enumerate(p.cuts))
    query_code=''
    for i,q in enumerate(p.queries):
        terms=[] if q.mode is None else [f'm=={q.mode}']
        terms.extend(f'x[{j}] {"==" if op=="=" else op} {v}ULL' for j,op,v in q.terms)
        query_code+=f'case {i}:return '+(' && '.join(terms) or 'true')+';'
    observed={j for q in p.queries for j,_,_ in q.terms}
    flag_code='{'+','.join('true' if j in observed else 'false' for j in range(len(p.maxima)))+'}'
    return (template.replace('@NQ@',str(len(p.queries))).replace('@QCOUNTERS@',flag_code).replace('@QUERIES@',query_code).replace('@CELLS@' ,cell_code).replace('@N@',str(len(p.maxima))).replace('@NM@',str(len(p.modes))).replace('@NI@',str(len(p.inputs)))
            .replace('@NC@',str(len(p.table[0][0]))).replace('@MAX@',arr(p.maxima)).replace('@FP@',arr(fingerprint(p)))
            .replace('@UPPER@',upper).replace('@TABLE@',','.join(actions)))

BATCH=struct.Struct('<8s32sQ')
def encode_batch(p,items):
    if type(items) not in (list,tuple) or not 1<=len(items)<=256:raise ValueError('batch count')
    out=bytearray(BATCH.pack(b'GLYMBAI1',fingerprint(p),len(items)))
    total=0
    for b in items:
        if type(b) is not bytes or not HEADER.size<=len(b)<=1001000:raise ValueError('batch item length')
        magic,fp,_,_=HEADER.unpack_from(b)
        if (magic,fp)!=(IN,fingerprint(p)):raise ValueError('batch item identity')
        total+=len(b)
        if total>64*1024*1024:raise ValueError('batch byte budget')
        out.extend(struct.pack('<Q',len(b)));out.extend(b)
    return bytes(out)
def decode_batch(p,data,horizons):
    if len(data)<BATCH.size:raise ValueError('batch result truncated')
    magic,fp,n=BATCH.unpack_from(data)
    if (magic,fp,n)!=(b'GLYMBAO1',fingerprint(p),len(horizons)):raise ValueError('batch result identity')
    pos=BATCH.size;out=[]
    expected=HEADER.size+16*(len(p.modes)+len(p.queries))+2+8*len(p.maxima)
    for ticks in horizons:
        if pos+8>len(data):raise ValueError('truncated batch result')
        length=struct.unpack_from('<Q',data,pos)[0];pos+=8
        if length!=expected or pos+length>len(data):raise ValueError('bad batch result length')
        out.append(decode(p,data[pos:pos+length],ticks));pos+=length
    if pos!=len(data):raise ValueError('trailing batch bytes')
    return out
