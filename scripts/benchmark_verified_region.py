"""Recovered native multi-counter backend versus independent C++.
A work/pause machine whose phase cycles while total increases; full state
does not repeat. All implementations produce the same boundary statistics.
"""
import hashlib,json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_region import prepare,observe
from glyph.verified_region_native import render,encode,decode,fingerprint
CPP=r'''
#include <array>
#include <cstdint>
#include <fstream>
#include <cstring>
#include <string>
#include <stdexcept>
#include <algorithm>
constexpr uint8_t FP[32]={@FP@};using U=uint64_t;constexpr U L=50000000,W=5,P=3,CYCLE=W+P+2;
template<class T>T read(std::ifstream& f){T v=0;for(size_t j=0;j<sizeof(T);j++){int x=f.get();if(x==EOF)throw std::runtime_error("read");v|=T(T(x)<<(8*j));}return v;}
template<class T>void write(std::ofstream& f,T x){for(size_t j=0;j<sizeof(T);j++)f.put(char((x>>(8*j))&255));}
int main(int argc,char**argv){
 if(argc!=4)return 2;std::string engine=argv[3];bool jump=engine!="tick",drift=engine=="drift";
 char ib[65536],ob[65536];std::ifstream in;std::ofstream out;in.rdbuf()->pubsetbuf(ib,sizeof(ib));out.rdbuf()->pubsetbuf(ob,sizeof(ob));in.open(argv[1],std::ios::binary);out.open(argv[2],std::ios::binary);
 char magic[8];uint8_t fp[32];in.read(magic,8);in.read((char*)fp,32);if(std::string(magic,8)!="GLYMREG1"||memcmp(fp,FP,32))return 2;
 U ticks=read<U>(in),events=read<U>(in);unsigned m=read<uint16_t>(in),iv=read<uint16_t>(in);U total=read<U>(in),phase=read<U>(in);
 if(ticks>100000000||events>100000||m>=4||iv>=8||total>UINT32_MAX||phase>UINT32_MAX)return 2;
 std::array<U,4> counts{},first;first.fill(UINT64_MAX);counts[m]=1;first[m]=0;U cursor=0;
 auto add=[&](U n){counts[m]+=n;first[m]=std::min(first[m],cursor+1);cursor+=n;};
 auto advance=[&](U end){bool reset=iv&4,start=iv&2,en=iv&1;
   while(cursor<end){U rem=end-cursor,n=1;
     if(drift&&!reset&&en&&m==1&&phase==0&&total<L){
       // Full work/pause cycle may be replayed only if the total remains
       // strictly below L at its final work boundary, before pause.
       U q=std::min(rem/CYCLE,(L-1-total)/W);
       if(q){counts[1]+=q*(W+1);counts[2]+=q*(P+1);first[2]=std::min(first[2],cursor+W+1);
         cursor+=q*CYCLE;total+=q*W;continue;}
     }
     if(reset){m=0;total=phase=0;n=jump?rem:1;}
     else if(m==0&&start){m=1;total=phase=0;}
     else if(m==1&&total>=L)m=3;
     else if(m==1&&phase>=W){m=2;phase=0;}
     else if(m==1&&en&&total<L&&phase<W){n=jump?std::min({rem,L-total,W-phase}):1;total+=n;phase+=n;}
     else if(m==2&&phase>=P){m=1;phase=0;}
     else if(m==2&&en&&phase<P){n=jump?std::min(rem,P-phase):1;phase+=n;}
     else n=jump?rem:1;
     add(n);
   }
 };
 U prev=0;for(U j=0;j<events;j++){U t=read<U>(in);auto v=read<uint16_t>(in);if(t>=ticks||v>=8||(j&&t<=prev))return 2;prev=t;
   if(v!=iv){advance(t);iv=v;}}
 if(in.peek()!=EOF)return 2;advance(ticks);
 out.write("GLYMRES1",8);out.write((char*)FP,32);write(out,ticks);write(out,U(4));
 for(int i=0;i<4;i++){write(out,counts[i]);write(out,first[i]);}write(out,uint16_t(m));write(out,total);write(out,phase);out.flush();return out?0:3;
}
'''
def main():
    src=ROOT/'examples/verified_drift_work_pause.glyph';t=time.perf_counter();p=prepare(CompilationPipeline().compile_text(src.read_text()).model,'step')
    result={'prepare_ms':(time.perf_counter()-t)*1000,'cells':len(p.table)*len(p.modes)*len(p.table[0][0]),'reference_cases':p.reference_cases,'workloads':{}}
    rng=random.Random(195);iv={'reset':False,'start':True,'enable':True};state={'total':0,'phase':0}
    with tempfile.TemporaryDirectory() as d:
        tmp=Path(d);gsrc=tmp/'g.cpp';gsrc.write_text(render(p));g=tmp/'g'
        t=time.perf_counter();subprocess.run(['g++','-std=c++20','-O3','-march=native','-s',str(gsrc),'-o',str(g)],check=True,capture_output=True);result['glyph_build_ms']=(time.perf_counter()-t)*1000
        csrc=tmp/'c.cpp';csrc.write_text(CPP.replace('@FP@',','.join(map(str,fingerprint(p)))));c=tmp/'c'
        t=time.perf_counter();subprocess.run(['g++','-std=c++20','-O3','-march=native','-s',str(csrc),'-o',str(c)],check=True,capture_output=True);result['cpp_build_ms']=(time.perf_counter()-t)*1000
        result['binary_bytes']={'glyph':g.stat().st_size,'cpp':c.stat().st_size}
        for ticks,n,label in [(100_000_000,0,'100M_constant'),(100_000_000,1000,'100M_varying'),(1_000_000,100_000,'1M_dense')]:
            ev=[(j*ticks//n,{'reset':rng.randrange(50)==0,'start':bool(rng.getrandbits(1)),'enable':bool(rng.getrandbits(1))}) for j in range(n)]
            expected=observe(p,'Idle',state,iv,ticks,ev);ip=tmp/'in';ip.write_bytes(encode(p,'Idle',state,iv,ticks,ev))
            cfg=[('glyph-auto',g,'auto'),('glyph-drift',g,'drift'),('glyph-region',g,'region'),('glyph-tick',g,'tick'),('cpp-tick',c,'tick'),('cpp-hand-drift',c,'drift')]
            raw={};ref=None;stats={}
            for rep in range(5):
                for name,exe,mode in cfg[rep%len(cfg):]+cfg[:rep%len(cfg)]:
                    out=tmp/'out';t=time.perf_counter();r=subprocess.run([str(exe),str(ip),str(out),mode],check=True,capture_output=True,timeout=120)
                    raw.setdefault(name,[]).append((time.perf_counter()-t)*1000);b=out.read_bytes();out.unlink()
                    if ref is None:ref=b
                    elif b!=ref:raise AssertionError(f'mismatch {name}')
                    if name.startswith('glyph'):stats[name]=r.stderr.decode().strip()
            assert decode(p,ref,ticks)==expected
            result['workloads'][label]={'ticks':ticks,'events':n,'result':expected,'sha256':hashlib.sha256(ref).hexdigest(),
                                        'median_ms':{k:statistics.median(v) for k,v in raw.items()},'raw_ms':raw,'stats':stats}
            print(label,'done',file=sys.stderr,flush=True)
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
