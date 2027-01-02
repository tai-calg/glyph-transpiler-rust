"""Recovered finite product factorization: independent C++ rotary phase bank."""
import json,random,statistics,subprocess,sys,tempfile,time,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_finite import prepare_finite,observe_finite
from glyph.verified_finite_native import render,encode,decode,fp
C=r'''
#include <array>
#include <cstdint>
#include <fstream>
#include <cstring>
#include <string>
#include <stdexcept>
#include <algorithm>
constexpr uint8_t FP[32]={@FP@};using U=uint64_t;constexpr size_t N=32,W=64;
template<class T>T read(std::istream& in){T v=0;for(size_t j=0;j<sizeof(T);j++){int x=in.get();if(x==EOF)throw std::runtime_error("read");v|=T(T(x)<<(8*j));}return v;}
template<class T>void write(std::ostream& f,T x){for(size_t j=0;j<sizeof(T);j++)f.put(char((x>>(8*j))&255));}
using D=std::array<unsigned,W>;
D digits(std::istream& in){D a;for(auto& v:a){v=read<uint16_t>(in);if(v>1)throw std::runtime_error("digit");}return a;}
unsigned step(unsigned s,unsigned iv){if(iv&1)return 0;if(iv&2)return ((!(s&1))<<1)|(s>>1);return s;}
struct Orbit{std::array<unsigned,4> path{};unsigned mu,length;};
auto table(){std::array<Orbit,16> out{};for(unsigned i=0;i<4;i++)for(unsigned s=0;s<4;s++){
 auto& o=out[i*4+s];std::array<int,4> seen;seen.fill(-1);unsigned k=0,v=s;
 while(seen[v]<0){seen[v]=k;o.path[k++]=v;v=step(v,i);}
 o.mu=seen[v];o.length=k;
}return out;}
int main(int argc,char**argv){
 if(argc!=4)return 2;bool fast=std::string(argv[3])=="routed";char ib[65536],ob[65536];std::ifstream in;std::ofstream out;
 in.rdbuf()->pubsetbuf(ib,sizeof(ib));out.rdbuf()->pubsetbuf(ob,sizeof(ob));in.open(argv[1],std::ios::binary);out.open(argv[2],std::ios::binary);
 char magic[8];uint8_t fp[32];in.read(magic,8);in.read((char*)fp,32);bool sparse=std::string(magic,8)=="GLYFINS1";
 if((!sparse&&std::string(magic,8)!="GLYFINI1")||memcmp(fp,FP,32))return 2;
 U ticks=read<U>(in),n=read<U>(in);if(ticks>100000000||n>100000)return 2;auto init=digits(in),input=digits(in);
 auto orbits=table();std::array<unsigned,N> s{};std::array<U,N> cursor{};
 std::array<std::array<U,2>,W> counts{},first;for(auto& f:first)f.fill(UINT64_MAX);
 for(size_t j=0;j<N;j++){s[j]=init[2*j]*2+init[2*j+1];counts[2*j][init[2*j]]=counts[2*j+1][init[2*j+1]]=1;first[2*j][init[2*j]]=first[2*j+1][init[2*j+1]]=0;}
 auto advance=[&](size_t i,U end){
   U n=end-cursor[i];if(!n)return;unsigned iv=input[2*i]*2+input[2*i+1];auto& state=s[i];
   auto add=[&](unsigned v,U count,U t){counts[2*i][v>>1]+=count;counts[2*i+1][v&1]+=count;first[2*i][v>>1]=std::min(first[2*i][v>>1],t);first[2*i+1][v&1]=std::min(first[2*i+1][v&1],t);};
   if(fast){const auto& o=orbits[iv*4+state];U per=o.length-o.mu;
     for(U j=1;j<o.mu&&j<=n;j++)add(o.path[j],1,cursor[i]+j);
     for(U j=o.mu;j<o.length;j++){U k=j?j:per;if(k<=n)add(o.path[j],1+(n-k)/per,cursor[i]+k);}
     state=o.path[n<o.mu?n:o.mu+(n-o.mu)%per];
   }else{for(U j=1;j<=n;j++){state=step(state,iv);add(state,1,cursor[i]+j);}}
   cursor[i]=end;
 };
 U prev=0;for(U j=0;j<n;j++){U t=read<U>(in);if(t>=ticks||(j&&t<=prev))return 2;prev=t;auto next=input;uint32_t dirty=0;
   if(sparse){unsigned k=read<uint16_t>(in);if(k>W)return 2;int last=-1;for(unsigned a=0;a<k;a++){unsigned i=read<uint16_t>(in),v=read<uint16_t>(in);if(i>=W||v>1||int(i)<=last||v==next[i])return 2;last=i;next[i]=v;dirty|=uint32_t(1)<<(i/2);}}
   else {next=digits(in);for(size_t i=0;i<N;i++)if(next[2*i]!=input[2*i]||next[2*i+1]!=input[2*i+1])dirty|=uint32_t(1)<<i;}
   while(dirty){unsigned i=__builtin_ctz(dirty);dirty&=dirty-1;advance(i,t);}input=next;
 }
 if(in.peek()!=EOF)return 2;
 for(size_t i=0;i<N;i++){advance(i,ticks);init[2*i]=s[i]>>1;init[2*i+1]=s[i]&1;}
 out.write("GLYFINO1",8);out.write((char*)FP,32);write(out,ticks);write(out,U(W));
 for(size_t i=0;i<W;i++){write(out,uint16_t(init[i]));for(int j=0;j<2;j++){write(out,counts[i][j]);write(out,first[i][j]);}}out.flush();return out?0:3;
}
'''
def main():
    src=ROOT/'examples/recovered_phase_monitor_bank.glyph';p=prepare_finite(CompilationPipeline().compile_text(src.read_text()).model,'step')
    rng=random.Random(42);state={n:bool(rng.getrandbits(1)) for n,_ in p.state.fields};iv={n:n.startswith('en') for n,_ in p.input.fields}
    result={'global_combinations':p.state.size*p.input.size,'local_transitions':sum(len(f.states)*len(f.input_values) for f in p.factors),'workloads':{}}
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);rs=root/'g.cpp';rs.write_text(render(p));g=root/'g';subprocess.run(['g++','-std=c++20','-O3','-march=native','-s',str(rs),'-o',str(g)],check=True,capture_output=True)
        cp=root/'c.cpp';cp.write_text(C.replace('@FP@',','.join(map(str,fp(p)))));c=root/'c';subprocess.run(['g++','-std=c++20','-O3','-march=native','-s',str(cp),'-o',str(c)],check=True,capture_output=True)
        for ticks,n,label in [(10000000,1000,'sparse10M'),(1000000,100000,'dense1M')]:
            ev=[];current=iv.copy()
            for j in range(n):
                ch=rng.randrange(32);current[f'en{ch}']=not current[f'en{ch}'];current[f'rst{ch}']=rng.randrange(8)==0
                ev.append((j*ticks//n,current.copy()))
            expected=observe_finite(p,state,iv,ticks,ev);full=root/'full';sp=root/'sp';full.write_bytes(encode(p,state,iv,ticks,ev,sparse=False));sp.write_bytes(encode(p,state,iv,ticks,ev,sparse=True))
            cfg=[('glyph-full',g,full,'routed'),('glyph-sparse',g,sp,'routed'),('cpp-tick',c,sp,'tick'),('cpp-hand-routed',c,sp,'routed')]
            raw={};ref=None
            for rep in range(5):
                for name,exe,ip,mode in cfg[rep%4:]+cfg[:rep%4]:
                    out=root/'out';t=time.perf_counter();subprocess.run([str(exe),str(ip),str(out),mode],check=True,capture_output=True,timeout=120)
                    raw.setdefault(name,[]).append((time.perf_counter()-t)*1000);b=out.read_bytes();out.unlink()
                    if ref is None:ref=b
                    elif ref!=b:raise AssertionError(f'mismatch {name}')
            assert decode(p,ref,ticks)==expected
            result['workloads'][label]={'ticks':ticks,'events':n,'input_full_bytes':full.stat().st_size,'input_sparse_bytes':sp.stat().st_size,
                                        'output_sha256':hashlib.sha256(ref).hexdigest(),'median_ms':{k:statistics.median(v) for k,v in raw.items()},'raw_ms':raw}
            print(label,'done',file=sys.stderr,flush=True)
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
