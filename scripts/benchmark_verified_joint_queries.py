"""Cross-domain periodic phase verification with independent C++ baselines.

Synthesizes ordinary Glyph Boolean transition functions for independent
clock-domain phase counters (no host effects). Each pair query counts
overlap and first occurrence; reference C++ directly uses phase arithmetic,
with an additional best-effort hand period observation kernel.
"""
import hashlib,json,random,statistics,subprocess,sys,tempfile,time,os
from math import lcm
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_finite import prepare_finite,observe_finite
from glyph.verified_finite_native import render,encode,decode,fp
PERIODS=(13,17,19,23,29,31,4,6);BITS=5
# Normalize the tuple structure: domain0, bit0, value0, domain1, bit1, value1.
PAIRS=((0,3,1,3,4,1),(1,2,1,4,1,0),(2,4,1,5,4,1),(6,0,1,7,1,1),(2,0,1,2,4,1))
def source():
    fields=[f'c{g}b{j}' for g in range(len(PERIODS)) for j in range(BITS)]
    inputs=[f'{kind}{g}' for g in range(len(PERIODS)) for kind in ('en','rst')]
    outputs=[]
    for g,p in enumerate(PERIODS):
        for j in range(BITS):
            mins=[]
            for v in range(1<<BITS):
                y=(v+1)%p if v<p else 0
                if y>>j&1:mins.append('('+'&'.join(('' if v>>k&1 else '!')+f's.c{g}b{k}' for k in range(BITS))+')')
            move='('+'|'.join(mins)+')' if mins else 'false'
            outputs.append(f'!x.rst{g}&((x.en{g}&{move})|(!x.en{g}&s.c{g}b{j}))')
    return '*State('+','.join(n+':B' for n in fields)+')\n*Input('+','.join(n+':B' for n in inputs)+')\n>step(s:State,x:Input):State\n  _ >> State('+','.join(outputs)+')\n'
def query_spec():
    return [{'name':f'overlap{i}','terms':[{'field':f'c{a}b{j}','value':bool(x)},{'field':f'c{b}b{k}','value':bool(y)}]} for i,(a,j,x,b,k,y) in enumerate(PAIRS)]
CPP=r'''
#include <array>
#include <cstdint>
#include <fstream>
#include <cstring>
#include <string>
#include <stdexcept>
#include <algorithm>
#include <numeric>
constexpr uint8_t FP[32]={@FP@};using U=uint64_t;constexpr size_t N=@N@,B=@B@,W=N*B,I=N*2,Q=@Q@;
constexpr std::array<unsigned,N> PER={@PER@};
struct Pair{unsigned a,j,x,b,k,y;};constexpr std::array<Pair,Q> PAIRS={{@PAIRS@}};
template<class T>T read(std::istream& in){T v=0;for(size_t j=0;j<sizeof(T);j++){int x=in.get();if(x==EOF)throw std::runtime_error("read");v|=T(T(x)<<(8*j));}return v;}
template<class T>void write(std::ostream& f,T x){for(size_t j=0;j<sizeof(T);j++)f.put(char((x>>(8*j))&255));}
template<size_t K>std::array<unsigned,K> digits(std::istream& in){std::array<unsigned,K> a;for(auto& v:a){v=read<uint16_t>(in);if(v>1)throw std::runtime_error("digit");}return a;}
unsigned step(unsigned g,unsigned s,bool en,bool rst){if(rst)return 0;if(!en)return s;return s>=PER[g]-1?0:s+1;}
struct Orbit{std::array<unsigned,1<<B> path{};unsigned mu,len;unsigned at(U t)const{return path[t<mu?t:mu+(t-mu)%(len-mu)];}};
Orbit orbit(unsigned g,unsigned s,bool en,bool rst){Orbit o;std::array<int,1<<B> seen;seen.fill(-1);unsigned k=0;while(seen[s]<0){seen[s]=k;o.path[k++]=s;s=step(g,s,en,rst);}o.mu=seen[s];o.len=k;return o;}
bool hit(const Pair& p,unsigned a,unsigned b){return ((a>>p.j)&1)==p.x&&((b>>p.k)&1)==p.y;}
int main(int argc,char**argv){
 if(argc!=4)return 2;bool fast=std::string(argv[3])=="routed";char ib[65536],ob[65536];std::ifstream in;std::ofstream out;
 in.rdbuf()->pubsetbuf(ib,sizeof(ib));out.rdbuf()->pubsetbuf(ob,sizeof(ob));in.open(argv[1],std::ios::binary);out.open(argv[2],std::ios::binary);
 char magic[8];uint8_t fp[32];in.read(magic,8);in.read((char*)fp,32);bool sparse=std::string(magic,8)=="GLYFINS1";
 if((!sparse&&std::string(magic,8)!="GLYFINI1")||memcmp(fp,FP,32))return 2;
 U ticks=read<U>(in),n=read<U>(in);if(ticks>100000000||n>100000)return 2;auto init=digits<W>(in);auto input=digits<I>(in);
 std::array<unsigned,N> s{};std::array<U,N> cursor{};
 std::array<std::array<U,2>,W> counts{},first;for(auto& f:first)f.fill(UINT64_MAX);
 for(size_t g=0;g<N;g++)for(size_t j=0;j<B;j++){auto v=init[g*B+j];s[g]|=v<<j;counts[g*B+j][v]=1;first[g*B+j][v]=0;}
 struct QS{unsigned a,b;U cur,count,first;};std::array<QS,Q> qs{};
 for(size_t i=0;i<Q;i++){auto p=PAIRS[i];bool h=hit(p,s[p.a],s[p.b]);qs[i]={s[p.a],s[p.b],0,U(h),h?0:UINT64_MAX};}
 auto advance=[&](size_t g,U end){
   U n=end-cursor[g];if(!n)return;bool en=input[g*2],rst=input[g*2+1];auto& state=s[g];
   auto add=[&](unsigned v,U count,U t){for(size_t j=0;j<B;j++){unsigned d=(v>>j)&1;counts[g*B+j][d]+=count;first[g*B+j][d]=std::min(first[g*B+j][d],t);}};
   if(fast){auto o=orbit(g,state,en,rst);U per=o.len-o.mu;
     for(U j=1;j<o.mu&&j<=n;j++)add(o.path[j],1,cursor[g]+j);
     for(U j=o.mu;j<o.len;j++){U k=j?j:per;if(k<=n)add(o.path[j],1+(n-k)/per,cursor[g]+k);}
     state=o.at(n);
   }else{for(U j=1;j<=n;j++){state=step(g,state,en,rst);add(state,1,cursor[g]+j);}}
   cursor[g]=end;
 };
 auto aq=[&](size_t i,U end){
   auto p=PAIRS[i];auto& r=qs[i];U n=end-r.cur;if(!n)return;
   auto add=[&](U k,U c){r.count+=c;r.first=std::min(r.first,r.cur+k);};
   bool ae=input[2*p.a],ar=input[2*p.a+1],be=input[2*p.b],br=input[2*p.b+1];
   if(fast){
     auto a=orbit(p.a,r.a,ae,ar),b=orbit(p.b,r.b,be,br);
     U start=std::max(U(1),U(std::max(a.mu,b.mu))),period=std::lcm(a.len-a.mu,b.len-b.mu);
     for(U j=1;j<start&&j<=n;j++)if(hit(p,a.at(j),b.at(j)))add(j,1);
     for(U j=start;j<start+period&&j<=n;j++)if(hit(p,a.at(j),b.at(j)))add(j,1+(n-j)/period);
     r.a=a.at(n);r.b=b.at(n);
   }else for(U j=1;j<=n;j++){r.a=step(p.a,r.a,ae,ar);r.b=step(p.b,r.b,be,br);if(hit(p,r.a,r.b))add(j,1);}
   r.cur=end;
 };
 U prev=0;for(U j=0;j<n;j++){U t=read<U>(in);if(t>=ticks||(j&&t<=prev))return 2;prev=t;auto next=input;unsigned dirty=0;
   if(sparse){unsigned k=read<uint16_t>(in);if(k>I)return 2;int last=-1;for(unsigned a=0;a<k;a++){unsigned i=read<uint16_t>(in),v=read<uint16_t>(in);if(i>=I||v>1||int(i)<=last||v==next[i])return 2;last=i;next[i]=v;dirty|=1u<<(i/2);}}
   else {next=digits<I>(in);for(size_t i=0;i<N;i++)if(next[2*i]!=input[2*i]||next[2*i+1]!=input[2*i+1])dirty|=1u<<i;}
   for(size_t i=0;i<Q;i++){auto p=PAIRS[i];if(dirty&((1u<<p.a)|(1u<<p.b)))aq(i,t);}
   while(dirty){unsigned i=__builtin_ctz(dirty);dirty&=dirty-1;advance(i,t);}input=next;
 }
 if(in.peek()!=EOF)return 2;
 for(size_t i=0;i<N;i++)advance(i,ticks);for(size_t i=0;i<Q;i++)aq(i,ticks);
 out.write("GLYFINO1",8);out.write((char*)FP,32);write(out,ticks);write(out,U(W+Q));
 for(size_t i=0;i<W;i++){write(out,uint16_t((s[i/B]>>(i%B))&1));for(int j=0;j<2;j++){write(out,counts[i][j]);write(out,first[i][j]);}}
 for(auto r:qs){write(out,r.count);write(out,r.first);}out.flush();return out?0:3;
}
'''
def main():
    t=time.perf_counter();p=prepare_finite(CompilationPipeline().compile_text(source()).model,'step',query_spec());prep=(time.perf_counter()-t)*1000
    result={'periods':PERIODS,'state_bits':len(p.state.fields),'factors':len(p.factors),'global_period':lcm(*PERIODS),'global_state_input_combinations':p.state.size*p.input.size,'local_transitions':sum(len(f.states)*len(f.input_values) for f in p.factors),'prepare_ms':prep,'queries':query_spec(),'workloads':{}}
    rng=random.Random(9242);state={k:False for k,_ in p.state.fields};iv={k:k.startswith('en') for k,_ in p.input.fields}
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
