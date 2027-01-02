"""One shared stateful clock controller drives independent phase domains.

The old undirected dependency factorization rejects this connected
41-bit state. Directed closed ancestor projections admit it without
enumerating all states. C++ baseline has a direct global sequential
implementation and a hand-routed local periodic observer.
"""
import hashlib,json,random,statistics,subprocess,sys,tempfile,time,os
from math import lcm
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_finite import prepare_finite,observe_finite,groups
from glyph.verified_finite_native import render,encode,decode,fp
from benchmark_verified_joint_queries import PERIODS,BITS,source as independent
# Local state word = (phase << 1) | shared_root. Root equality uses bit 0.
PAIRS=((0,0,1,3,5,1),(1,3,1,4,2,0),(2,5,1,5,5,1),(6,1,1,7,2,1),(2,1,1,2,5,1))
def field(g,b):return 'root' if b==0 else f'c{g}b{b-1}'
def query_spec():
    return [{'name':f'overlap{i}','terms':[{'field':field(a,j),'value':bool(x)},{'field':field(b,k),'value':bool(y)}]} for i,(a,j,x,b,k,y) in enumerate(PAIRS)]
def source():
    s=independent().replace('*State(','*State(root:B,',1).replace('*Input(','*Input(clock:B,',1).replace('_ >> State(','_ >> State(s.root!=x.clock,',1)
    import re
    return re.sub(r'x\.en(\d+)',r'(s.root&x.en\1)',s)
CPP=r'''
#include <array>
#include <cstdint>
#include <fstream>
#include <cstring>
#include <string>
#include <stdexcept>
#include <algorithm>
#include <numeric>
constexpr uint8_t FP[32]={@FP@};using U=uint64_t;constexpr size_t N=@N@,B=@B@,W=N*B+1,I=N*2+1,Q=@Q@;
constexpr std::array<unsigned,N> PER={@PER@};
struct Pair{unsigned a,j,x,b,k,y;};constexpr std::array<Pair,Q> PAIRS={{@PAIRS@}};
template<class T>T read(std::istream& in){T v=0;for(size_t j=0;j<sizeof(T);j++){int x=in.get();if(x==EOF)throw std::runtime_error("read");v|=T(T(x)<<(8*j));}return v;}
template<class T>void write(std::ostream& f,T x){for(size_t j=0;j<sizeof(T);j++)f.put(char((x>>(8*j))&255));}
template<size_t K>U digits(std::istream& in){U a=0;for(size_t i=0;i<K;i++){auto v=read<uint16_t>(in);if(v>1)throw std::runtime_error("digit");a|=U(v)<<i;}return a;}
unsigned phase_step(unsigned g,unsigned s,bool active,bool rst){if(rst)return 0;if(!active)return s;return s>=PER[g]-1?0:s+1;}
unsigned step(unsigned g,unsigned s,U iv){bool clock=iv&1,en=(iv>>(1+g*2))&1,rst=(iv>>(2+g*2))&1,root=s&1;return (phase_step(g,s>>1,root&&en,rst)<<1)|(root!=clock);}
struct Orbit{std::array<unsigned,1<<(B+1)> path{};unsigned mu,len;unsigned at(U t)const{return path[t<mu?t:mu+(t-mu)%(len-mu)];}};
Orbit orbit(unsigned g,unsigned s,U iv){Orbit o;std::array<int,1<<(B+1)> seen;seen.fill(-1);unsigned k=0;while(seen[s]<0){seen[s]=k;o.path[k++]=s;s=step(g,s,iv);}o.mu=seen[s];o.len=k;return o;}
bool hit(const Pair& p,unsigned a,unsigned b){return ((a>>p.j)&1)==p.x&&((b>>p.k)&1)==p.y;}
int main(int argc,char**argv){
 if(argc!=4)return 2;bool fast=std::string(argv[3])=="routed";char ib[65536],ob[65536];std::ifstream in;std::ofstream out;
 in.rdbuf()->pubsetbuf(ib,sizeof(ib));out.rdbuf()->pubsetbuf(ob,sizeof(ob));in.open(argv[1],std::ios::binary);out.open(argv[2],std::ios::binary);
 char magic[8];uint8_t fp[32];in.read(magic,8);in.read((char*)fp,32);bool sparse=std::string(magic,8)=="GLYFINS1";
 if((!sparse&&std::string(magic,8)!="GLYFINI1")||memcmp(fp,FP,32))return 2;
 U ticks=read<U>(in),n=read<U>(in);if(ticks>100000000||n>100000)return 2;U init=digits<W>(in),input=digits<I>(in);
 std::array<unsigned,N> s{};std::array<U,N> cursor{};
 std::array<std::array<U,2>,W> counts{},first;for(auto& f:first)f.fill(UINT64_MAX);
 for(size_t g=0;g<N;g++)s[g]=(((init>>(1+g*B))&((1u<<B)-1))<<1)|(init&1);
 for(size_t j=0;j<W;j++){auto v=(init>>j)&1;counts[j][v]=1;first[j][v]=0;}
 struct QS{unsigned a,b;U cur,count,first;};std::array<QS,Q> qs{};
 for(size_t i=0;i<Q;i++){auto p=PAIRS[i];bool h=hit(p,s[p.a],s[p.b]);qs[i]={s[p.a],s[p.b],0,U(h),h?0:UINT64_MAX};}
 auto add=[&](size_t g,unsigned v,U count,U t){
   if(g==0){auto d=v&1;counts[0][d]+=count;first[0][d]=std::min(first[0][d],t);}
   for(size_t j=0;j<B;j++){unsigned d=(v>>(j+1))&1;counts[1+g*B+j][d]+=count;first[1+g*B+j][d]=std::min(first[1+g*B+j][d],t);}
 };
 auto advance=[&](size_t g,U end){
   U n=end-cursor[g];if(!n)return;auto& state=s[g];auto o=orbit(g,state,input);U per=o.len-o.mu;
   for(U j=1;j<o.mu&&j<=n;j++)add(g,o.path[j],1,cursor[g]+j);
   for(U j=o.mu;j<o.len;j++){U k=j?j:per;if(k<=n)add(g,o.path[j],1+(n-k)/per,cursor[g]+k);}
   state=o.at(n);cursor[g]=end;
 };
 auto aq=[&](size_t i,U end){
   auto p=PAIRS[i];auto& r=qs[i];U n=end-r.cur;if(!n)return;
   auto addq=[&](U k,U c){r.count+=c;r.first=std::min(r.first,r.cur+k);};
   auto a=orbit(p.a,r.a,input),b=orbit(p.b,r.b,input);
   U start=std::max(U(1),U(std::max(a.mu,b.mu))),period=std::lcm(a.len-a.mu,b.len-b.mu);
   for(U j=1;j<start&&j<=n;j++)if(hit(p,a.at(j),b.at(j)))addq(j,1);
   for(U j=start;j<start+period&&j<=n;j++)if(hit(p,a.at(j),b.at(j)))addq(j,1+(n-j)/period);
   r.a=a.at(n);r.b=b.at(n);r.cur=end;
 };
 U global=0;
 auto tick=[&](U end){
   bool clock=input&1;
   while(global<end){
     bool root=s[0]&1,next=root!=clock; ++global;
     for(size_t g=0;g<N;g++){bool en=(input>>(1+g*2))&1,rst=(input>>(2+g*2))&1;s[g]=(phase_step(g,s[g]>>1,root&&en,rst)<<1)|next;add(g,s[g],1,global);}
     for(size_t i=0;i<Q;i++){auto p=PAIRS[i];if(hit(p,s[p.a],s[p.b])){qs[i].count++;qs[i].first=std::min(qs[i].first,global);}}
   }
 };
 U prev=0;for(U j=0;j<n;j++){U t=read<U>(in);if(t>=ticks||(j&&t<=prev))return 2;prev=t;U next=input;
   if(sparse){unsigned k=read<uint16_t>(in);if(k>I)return 2;int last=-1;for(unsigned a=0;a<k;a++){unsigned i=read<uint16_t>(in),v=read<uint16_t>(in);if(i>=I||v>1||int(i)<=last||v==((next>>i)&1))return 2;last=i;next=(next&~(U(1)<<i))|(U(v)<<i);}}
   else next=digits<I>(in);
   if(next!=input){
     if(fast){unsigned dirty=(next^input)&1?(1u<<N)-1:0;for(size_t g=0;g<N;g++)if(((next^input)>>(1+g*2))&3)dirty|=1u<<g;
       for(size_t i=0;i<Q;i++){auto p=PAIRS[i];if(dirty&((1u<<p.a)|(1u<<p.b)))aq(i,t);}
       while(dirty){unsigned i=__builtin_ctz(dirty);dirty&=dirty-1;advance(i,t);}
     }else tick(t);
     input=next;
   }
 }
 if(in.peek()!=EOF)return 2;
 if(fast){for(size_t i=0;i<N;i++)advance(i,ticks);for(size_t i=0;i<Q;i++)aq(i,ticks);}else tick(ticks);
 U last=s[0]&1;for(size_t g=0;g<N;g++){if((s[g]&1)!=(last&1))return 4;last|=U(s[g]>>1)<<(1+g*B);}
 out.write("GLYFINO1",8);out.write((char*)FP,32);write(out,ticks);write(out,U(W+Q));
 for(size_t i=0;i<W;i++){write(out,uint16_t((last>>i)&1));for(int j=0;j<2;j++){write(out,counts[i][j]);write(out,first[i][j]);}}
 for(auto r:qs){write(out,r.count);write(out,r.first);}out.flush();return out?0:3;
}
'''
def main():
    t=time.perf_counter();p=prepare_finite(CompilationPipeline().compile_text(source()).model,'step',query_spec());prep=(time.perf_counter()-t)*1000
    result={'periods':PERIODS,'state_bits':len(p.state.fields),'input_bits':len(p.input.fields),'old_undirected_groups':len(groups(p.state_deps)),'closed_projections':len(p.factors),'root_copies':sum(0 in f.fields for f in p.factors),'root_owners':sum(0 in f.owned_fields for f in p.factors),'global_period':2*lcm(*PERIODS),'global_state_input_combinations':p.state.size*p.input.size,'local_transitions':sum(len(f.states)*len(f.input_values) for f in p.factors),'prepare_ms':prep,'queries':query_spec(),'workloads':{}}
    rng=random.Random(386);state={k:False for k,_ in p.state.fields};iv={k:k=='clock' or k.startswith('en') for k,_ in p.input.fields}
    with tempfile.TemporaryDirectory() as d:
        r=Path(d);g=r/'g';c=r/'c';gp=r/'g.cpp';cp=r/'c.cpp';gp.write_text(render(p))
        cp.write_text(CPP.replace('@FP@',','.join(map(str,fp(p)))).replace('@N@',str(len(PERIODS))).replace('@B@',str(BITS)).replace('@Q@',str(len(PAIRS))).replace('@PER@',','.join(map(str,PERIODS))).replace('@PAIRS@',','.join('Pair{'+','.join(map(str,x))+'}' for x in PAIRS)))
        for name,src,exe in [('glyph',gp,g),('cpp',cp,c)]:
            t=time.perf_counter();subprocess.run(['g++','-std=c++20','-O3','-march=native','-s',str(src),'-o',str(exe)],check=True,capture_output=True);result[name+'_build_ms']=(time.perf_counter()-t)*1000
            result[name+'_binary_bytes']=exe.stat().st_size
        for ticks,n,label in ((100_000_000,0,'constant100M'),(100_000_000,1000,'sparse100M'),(1_000_000,100_000,'dense1M')):
            ev=[];v=iv.copy()
            for j in range(n):
                ch=rng.randrange(len(PERIODS));v[f'en{ch}']=not v[f'en{ch}'];v[f'rst{ch}']=rng.randrange(13)==0
                if j%97==0:v['clock']=not v['clock']
                ev.append((j*ticks//n,v.copy()))
            exp=observe_finite(p,state,iv,ticks,ev);ip=r/'in';ip.write_bytes(encode(p,state,iv,ticks,ev));full=r/'full';full.write_bytes(encode(p,state,iv,ticks,ev,sparse=False))
            cfg=[('glyph-sparse',g,ip,'routed'),('glyph-full',g,full,'routed'),('cpp-tick',c,ip,'tick'),('cpp-hand-routed',c,ip,'routed')]
            raw={};ref=None
            for rep in range(5):
                for name,exe,f,eng in cfg[rep%4:]+cfg[:rep%4]:
                    out=r/'out';t=time.perf_counter();subprocess.run([str(exe),str(f),str(out),eng],capture_output=True,check=True,timeout=120);raw.setdefault(name,[]).append((time.perf_counter()-t)*1000)
                    b=out.read_bytes();out.unlink()
                    if ref is None:ref=b
                    elif ref!=b:raise AssertionError(f'mismatch {label} {name}')
            assert decode(p,ref,ticks)==exp
            result['workloads'][label]={'ticks':ticks,'events':n,'observed':exp['queries'],'full_bytes':full.stat().st_size,'sparse_bytes':ip.stat().st_size,'output_sha256':hashlib.sha256(ref).hexdigest(),'median_ms':{k:statistics.median(v) for k,v in raw.items()},'raw_ms':raw}
            print(label,'done',file=sys.stderr,flush=True)
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
