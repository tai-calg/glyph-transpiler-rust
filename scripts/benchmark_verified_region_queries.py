"""100M tick virtual mode/counter temporal assertions vs independent C++.

Hand baseline counts each of the 10 phase positions in a complete block
using arithmetic inequalities on cycle index, independently of Glyph's
guard-region refinement and generic drift proof.
"""
import hashlib,json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_region import prepare,observe
from glyph.verified_region_native import render,encode,decode,fingerprint
def term(field,op,value):return dict(field=field,op=op,value=value)
def q(name,mode,*terms):return dict(name=name,mode=mode,terms=list(terms))
L=50_000_000;A=L//3;B=L//2
QS=[q('warm_work','Work',term('total','>=',A),term('phase','!=',0)),
    q('cross',None,term('total','>=',B)),
    q('at_threshold',None,term('total','==',B)),
    q('pause_low','Pause',term('total','<',B),term('phase','<=',2)),
    q('unreachable','Idle',term('total','>',L)),q('done','Done')]
CPP=r'''
#include <array>
#include <cstdint>
#include <fstream>
#include <cstring>
#include <string>
#include <stdexcept>
#include <algorithm>
constexpr uint8_t FP[32]={@FP@};using U=uint64_t;constexpr U L=50000000,W=5,P=3,CYCLE=W+P+2,A=L/3,B=L/2;
template<class T>T read(std::istream& f){T v=0;for(size_t j=0;j<sizeof(T);j++){int x=f.get();if(x==EOF)throw std::runtime_error("read");v|=T(T(x)<<(8*j));}return v;}
template<class T>void write(std::ofstream& f,T x){for(size_t j=0;j<sizeof(T);j++)f.put(char((x>>(8*j))&255));}
int main(int argc,char**argv){
 if(argc!=4)return 2;bool fast=std::string(argv[3])=="drift";
 char ib[65536],ob[65536];std::ifstream in;std::ofstream out;in.rdbuf()->pubsetbuf(ib,sizeof(ib));out.rdbuf()->pubsetbuf(ob,sizeof(ob));in.open(argv[1],std::ios::binary);out.open(argv[2],std::ios::binary);
 char magic[8];uint8_t fp[32];in.read(magic,8);in.read((char*)fp,32);if(std::string(magic,8)!="GLYMREG1"||memcmp(fp,FP,32))return 2;
 U ticks=read<U>(in),events=read<U>(in);unsigned m=read<uint16_t>(in),iv=read<uint16_t>(in);U total=read<U>(in),phase=read<U>(in);
 if(ticks>100000000||events>100000||m>=4||iv>=8||total>UINT32_MAX||phase>UINT32_MAX)return 2;
 std::array<U,10> counts{},first;first.fill(UINT64_MAX);U cursor=0;
 auto add=[&](unsigned j,U count,U tick){counts[j]+=count;if(count)first[j]=std::min(first[j],tick);};
 // Independent closed-form range over phase position across repeated blocks.
 auto stats=[&](unsigned mode,U t,U p,U periods,U delta,U offset,U spacing){
   auto add_q=[&](unsigned id,U lo,U hi){lo=std::min(lo,periods);hi=std::min(hi,periods);if(hi>lo)add(id,hi-lo,offset+lo*spacing);};
   auto ge=[&](U threshold){if(t>=threshold)return U(0);return delta?(threshold-t+delta-1)/delta:periods;};
   auto eq=[&](unsigned id,U threshold){if(!delta){if(t==threshold)add_q(id,0,periods);}else if(threshold>=t&&(threshold-t)%delta==0){U r=(threshold-t)/delta;add_q(id,r,r+1);}};
   add_q(mode,0,periods);
   if(mode==1&&p!=0)add_q(4,ge(A),periods);
   add_q(5,ge(B),periods);eq(6,B);
   if(mode==2&&p<=2)add_q(7,0,ge(B));
   if(mode==0)add_q(8,ge(L+1),periods);
   if(mode==3)add_q(9,0,periods);
 };
 stats(m,total,phase,1,0,0,1);
 auto advance=[&](U end){bool reset=iv&4,start=iv&2,en=iv&1;
   while(cursor<end){U rem=end-cursor,n=1;
     if(fast&&!reset&&en&&m==1&&phase==0&&total<L){
       U q=std::min(rem/CYCLE,(L-1-total)/W);
       if(q){
         for(U j=1;j<=W;j++)stats(1,total+j,j,q,W,cursor+j,CYCLE);
         for(U j=0;j<=P;j++)stats(2,total+W,j,q,W,cursor+W+1+j,CYCLE);
         stats(1,total+W,0,q,W,cursor+CYCLE,CYCLE);
         cursor+=q*CYCLE;total+=q*W;continue;
       }
     }
     if(reset){m=0;total=phase=0;n=fast?rem:1;}
     else if(m==0&&start){m=1;total=phase=0;}
     else if(m==1&&total>=L)m=3;
     else if(m==1&&phase>=W){m=2;phase=0;}
     else if(m==1&&en&&total<L&&phase<W){++total;++phase;}
     else if(m==2&&phase>=P){m=1;phase=0;}
     else if(m==2&&en&&phase<P){++phase;}
     else n=fast?rem:1;
     stats(m,total,phase,n,0,cursor+1,1);cursor+=n;
   }
 };
 U prev=0;for(U j=0;j<events;j++){U t=read<U>(in);auto v=read<uint16_t>(in);if(t>=ticks||v>=8||(j&&t<=prev))return 2;prev=t;if(v!=iv){advance(t);iv=v;}}
 if(in.peek()!=EOF)return 2;advance(ticks);
 out.write("GLYMRES1",8);out.write((char*)FP,32);write(out,ticks);write(out,U(10));
 for(int i=0;i<10;i++){write(out,counts[i]);write(out,first[i]);}write(out,uint16_t(m));write(out,total);write(out,phase);out.flush();return out?0:3;
}
'''
def main():
    src=ROOT/'examples/verified_drift_work_pause.glyph';t=time.perf_counter();p=prepare(CompilationPipeline().compile_text(src.read_text()).model,'step',QS)
    result={'prepare_ms':(time.perf_counter()-t)*1000,'cells':len(p.table)*len(p.modes)*len(p.table[0][0]),'reference_cases':p.reference_cases,'queries':QS,'workloads':{}}
    rng=random.Random(124);iv={'reset':False,'start':True,'enable':True};state={'total':0,'phase':0}
    with tempfile.TemporaryDirectory() as d:
        r=Path(d);g=r/'g';c=r/'c';gp=r/'g.cpp';cp=r/'c.cpp';gp.write_text(render(p));cp.write_text(CPP.replace('@FP@',','.join(map(str,fingerprint(p)))))
        for name,source,exe in [('glyph',gp,g),('cpp',cp,c)]:
            t=time.perf_counter();subprocess.run(['g++','-std=c++20','-O3','-march=native','-s',str(source),'-o',str(exe)],check=True,capture_output=True);result[name+'_build_ms']=(time.perf_counter()-t)*1000
        for ticks,n,label in [(100_000_000,0,'100M_constant'),(100_000_000,1000,'100M_varying'),(1_000_000,100_000,'1M_dense')]:
            ev=[(j*ticks//n,{'reset':rng.randrange(50)==0,'start':bool(rng.getrandbits(1)),'enable':bool(rng.getrandbits(1))}) for j in range(n)]
            exp=observe(p,'Idle',state,iv,ticks,ev);ip=r/'in';ip.write_bytes(encode(p,'Idle',state,iv,ticks,ev))
            cfg=[('glyph-auto',g,'auto'),('glyph-drift',g,'drift'),('cpp-tick',c,'tick'),('cpp-hand-drift',c,'drift')]
            raw={};ref=None;stats={}
            for rep in range(5):
                for name,exe,eng in cfg[rep%4:]+cfg[:rep%4]:
                    out=r/'out';t=time.perf_counter();p_=subprocess.run([str(exe),str(ip),str(out),eng],capture_output=True,check=True,timeout=120);raw.setdefault(name,[]).append((time.perf_counter()-t)*1000)
                    b=out.read_bytes();out.unlink()
                    if ref is None:ref=b
                    elif ref!=b:raise AssertionError(f'mismatch {label} {name}')
                    if name.startswith('glyph'):stats[name]=p_.stderr.decode().strip()
            assert decode(p,ref,ticks)==exp
            result['workloads'][label]={'ticks':ticks,'events':n,'observed':exp,'output_sha256':hashlib.sha256(ref).hexdigest(),'median_ms':{k:statistics.median(v) for k,v in raw.items()},'raw_ms':raw,'stats':stats}
            print(label,'done',file=sys.stderr,flush=True)
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
