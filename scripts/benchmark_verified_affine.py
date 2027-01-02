"""Independent C++ bit recurrence and hand matrix powers vs certified GF(2).

Two 31-bit linear phase/shift registers share enable/reset/inject; a
Boolean parity flag depends on both. Ordinary finite table enumeration
cannot admit these coupled 63 bits. No physical I/O.
"""
import argparse,hashlib,json,os,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_affine import prepare_affine,observe_affine
from glyph.verified_affine_native import render,encode,decode,fp

def source(n=31):
    names=[f'{a}{i}:B' for a in ('a','b') for i in range(n)]+['flag:B']
    expr=[]
    for a in ('a','b'):
        expr += [f's.{a}{i}' for i in range(1,n)]+[f'((s.{a}0!=s.{a}{n//2})!=x.inject)']
    expr.append('((s.flag!=s.a0)!=s.b0)')
    return f"*State({','.join(names)})\n*Input(reset:B,enable:B,inject:B)\n>step(s:State,x:Input):State\n  x.reset >> State({','.join('false' for _ in names)})\n  x.enable >> State({','.join(expr)})\n  _ >> s\n"
def query_spec(n=31):
    return [{'name':'equal_head','fields':['a0','b0'],'value':False},
            {'name':'flag_zero','fields':['flag'],'value':False},
            {'name':'mixed','fields':['a0',f'a{n-1}','b0'],'value':True}]
CPP=r'''
#include <array>
#include <cstdint>
#include <fstream>
#include <cstring>
#include <string>
#include <stdexcept>
#include <algorithm>
constexpr uint8_t FP[32]={@FP@};using U=uint64_t;constexpr U B=(U(1)<<31)-1,C=U(1)<<63,NONE=~U(0);
constexpr U masks[]={1ULL|(1ULL<<31),1ULL<<62,1ULL|(1ULL<<30)|(1ULL<<31)};constexpr bool target[]={false,false,true};
template<class T>T read(std::istream& in){T v=0;for(size_t j=0;j<sizeof(T);j++){int x=in.get();if(x==EOF)throw std::runtime_error("read");v|=T(T(x)<<(8*j));}return v;}
template<class T>void write(std::ostream& f,T x){for(size_t j=0;j<sizeof(T);j++)f.put(char((x>>(8*j))&255));}
inline U step(U z,unsigned u){
 if(u&1)return C;
 if(!(u&2))return z;
 U a=z&B,b=(z>>31)&B,flag=(z>>62)&1,inj=(u>>2)&1;
 U na=(a>>1)|(((a^(a>>15)^inj)&1)<<30),nb=(b>>1)|(((b^(b>>15)^inj)&1)<<30);
 return C|na|(nb<<31)|((flag^((a^b)&1))<<62);
}
using Mat=std::array<U,64>;
inline U mul(const Mat& m,U z){U r=0;while(z){unsigned b=__builtin_ctzll(z);r^=m[b];z&=z-1;}return r;}
struct Powers{std::array<std::array<Mat,27>,8> m{};bool ready[8]{};
 U jump(unsigned u,U z,U count){
   if(!count)return z;
   if(!ready[u]){
     U c=step(C,u);auto& r=m[u][0];r[63]=c;
     for(unsigned i=0;i<63;i++)r[i]=step(C|(U(1)<<i),u)^c;
     for(unsigned k=1;k<27;k++)for(unsigned i=0;i<64;i++)m[u][k][i]=mul(m[u][k-1],m[u][k-1][i]);
     ready[u]=true;
   }
   for(unsigned i=0;count;i++,count>>=1)if(count&1)z=mul(m[u][i],z);
   return z;
 }
};
int main(int argc,char**argv){
 if(argc!=4)return 2;bool fast=std::string(argv[3])=="jump";if(!fast&&std::string(argv[3])!="tick")return 2;
 char ib[65536],ob[65536];std::ifstream in;std::ofstream out;in.rdbuf()->pubsetbuf(ib,sizeof(ib));out.rdbuf()->pubsetbuf(ob,sizeof(ob));in.open(argv[1],std::ios::binary);out.open(argv[2],std::ios::binary);
 char magic[8];uint8_t fp[32];in.read(magic,8);in.read((char*)fp,32);if(memcmp(magic,"GLYAFIN1",8)||memcmp(fp,FP,32))return 2;
 U ticks=read<U>(in),events=read<U>(in),z=read<U>(in);unsigned u=read<U>(in);if(ticks>100000000||events>100000||z>=C||u>=8)return 2;
 z|=C;U cursor=0;std::array<std::array<U,2>,3> f{};for(auto& p:f)p.fill(NONE);unsigned pending=6;Powers mat;
 auto sample=[&](U t){for(unsigned q=0;q<3;q++){bool hit=bool(__builtin_parityll(z&masks[q]))==target[q];U& x=f[q][hit?0:1];if(x==NONE){x=t;--pending;}}};
 sample(0);
 auto seg=[&](U end){U len=end-cursor;if(!len)return;
   if(fast){U n=0;while(n<std::min(len,U(64))&&pending){z=step(z,u);sample(cursor+(++n));}z=mat.jump(u,z,len-n);}
   else{
     // Fixed input dispatch outside the sequential update loop. The
     // compiler optimizes reset/hold/enable branches in this bit model.
     if(u&1){z=C;for(U j=1;j<=len;j++)if(pending)sample(cursor+j);}
     else if(!(u&2)){for(U j=1;j<=len;j++)if(pending)sample(cursor+j);}
     else for(U j=1;j<=len;j++){z=step(z,u);if(pending)sample(cursor+j);}
   }
   cursor=end;
 };
 U prev=0;for(U j=0;j<events;j++){U t=read<U>(in);unsigned v=read<U>(in);if(t>=ticks||(j&&t<=prev)||v>=8)return 2;prev=t;if(v!=u){seg(t);u=v;}}
 if(in.peek()!=EOF)return 2;seg(ticks);out.write("GLYAFOUT",8);out.write((char*)FP,32);write(out,ticks);write(out,U(3));write(out,z&(C-1));for(auto p:f){write(out,p[0]);write(out,p[1]);}out.flush();return out?0:3;
}
'''
SV=r'''
module ShiftBank(input logic clk,load,input logic [62:0] initial_state,input logic [2:0] control,output logic [62:0] state);
always_ff @(posedge clk) begin
 if(load) state<=initial_state;
 else if(control[0]) state<=63'd0;
 else if(control[1]) begin
   state[29:0]<=state[30:1];
   state[30]<=state[0]^state[15]^control[2];
   state[60:31]<=state[61:32];
   state[61]<=state[31]^state[46]^control[2];
   state[62]<=state[62]^state[0]^state[31];
 end
end
endmodule
'''
# Testbench independent of matrix implementation, direct clock eval.
VCPP=r'''
#include "VShiftBank.h"
#include "verilated.h"
#include <array>
#include <cstdint>
#include <fstream>
#include <cstring>
#include <string>
#include <stdexcept>
constexpr uint8_t FP[32]={@FP@};using U=uint64_t;constexpr U C=U(1)<<63,NONE=~U(0);
constexpr U masks[]={1ULL|(1ULL<<31),1ULL<<62,1ULL|(1ULL<<30)|(1ULL<<31)};constexpr bool target[]={false,false,true};
template<class T>T read(std::istream& in){T v=0;for(size_t j=0;j<sizeof(T);j++){int x=in.get();if(x==EOF)throw std::runtime_error("read");v|=T(T(x)<<(8*j));}return v;}
template<class T>void write(std::ostream& f,T x){for(size_t j=0;j<sizeof(T);j++)f.put(char((x>>(8*j))&255));}
int main(int argc,char**argv){
 if(argc!=3)return 2;char ib[65536],ob[65536];std::ifstream in;std::ofstream out;in.rdbuf()->pubsetbuf(ib,sizeof(ib));out.rdbuf()->pubsetbuf(ob,sizeof(ob));in.open(argv[1],std::ios::binary);out.open(argv[2],std::ios::binary);
 char magic[8];uint8_t fp[32];in.read(magic,8);in.read((char*)fp,32);if(memcmp(magic,"GLYAFIN1",8)||memcmp(fp,FP,32))return 2;
 U ticks=read<U>(in),events=read<U>(in),init=read<U>(in);unsigned u=read<U>(in);if(ticks>100000000||events>100000||init>=C||u>=8)return 2;
 VerilatedContext ctx;ctx.threads(1);VShiftBank top(&ctx);
 top.clk=0;top.load=1;top.initial_state=init;top.control=u;top.eval();top.clk=1;top.eval();top.clk=0;top.eval();top.load=0;
 std::array<std::array<U,2>,3> f{};for(auto& p:f)p.fill(NONE);unsigned pending=6;U cursor=0;
 auto sample=[&](U t){U z=top.state;for(unsigned q=0;q<3;q++){bool hit=bool(__builtin_parityll(z&masks[q]))==target[q];U& x=f[q][hit?0:1];if(x==NONE){x=t;--pending;}}};
 sample(0);auto seg=[&](U end){while(cursor<end){top.clk=1;top.eval();top.clk=0;top.eval();++cursor;if(pending)sample(cursor);}};
 U prev=0;for(U j=0;j<events;j++){U t=read<U>(in);unsigned v=read<U>(in);if(t>=ticks||(j&&t<=prev)||v>=8)return 2;prev=t;if(v!=u){seg(t);u=v;top.control=u;}}
 if(in.peek()!=EOF)return 2;seg(ticks);U last=top.state;top.final();out.write("GLYAFOUT",8);out.write((char*)FP,32);write(out,ticks);write(out,U(3));write(out,last);for(auto p:f){write(out,p[0]);write(out,p[1]);}out.flush();return out?0:3;
}
'''
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--verilator');ap.add_argument('--reps',type=int,default=5);args=ap.parse_args()
    t=time.perf_counter();p=prepare_affine(CompilationPipeline().compile_text(source()).model,'step',query_spec());prep=(time.perf_counter()-t)*1000
    result={'state_bits':len(p.state.fields),'input_bits':len(p.input.fields),'queries':query_spec(),'prepare_ms':prep,'dimension':p.dimension,'cpu_affinity':sorted(os.sched_getaffinity(0)),'workloads':{},'builds':{}}
    rng=random.Random(20270101);seed=rng.getrandbits(31);state={f'{a}{i}':bool(seed>>i&1) for a in ('a','b') for i in range(31)};state['flag']=False
    iv={'reset':False,'enable':True,'inject':False}
    with tempfile.TemporaryDirectory() as d:
        r=Path(d);g=r/'g';c=r/'c';gp=r/'g.cpp';cp=r/'c.cpp';gp.write_text(render(p));cp.write_text(CPP.replace('@FP@',','.join(map(str,fp(p)))))
        for name,src,exe in [('glyph',gp,g),('cpp',cp,c)]:
            t=time.perf_counter();subprocess.run(['g++','-std=c++20','-O3','-march=native','-s',str(src),'-o',str(exe)],check=True,capture_output=True);result['builds'][name]={'ms':(time.perf_counter()-t)*1000,'binary_bytes':exe.stat().st_size,'source_bytes':src.stat().st_size}
        cfg=[('glyph-jump',g,['jump']),('cpp-tick',c,['tick']),('cpp-hand-jump',c,['jump'])]
        if args.verilator:
            result['verilator']=subprocess.check_output([args.verilator,'--version'],text=True).strip()
            sv=r/'ShiftBank.sv';driver=r/'driver.cpp';sv.write_text(SV);driver.write_text(VCPP.replace('@FP@',','.join(map(str,fp(p)))))
            t=time.perf_counter();cmd=[args.verilator,'--cc','--exe','--build','-j','2','--Mdir',str(r/'obj'),'--top-module','ShiftBank','-CFLAGS','-O3 -march=native',str(sv),str(driver)]
            proc=subprocess.run(cmd,capture_output=True,text=True,timeout=180)
            if proc.returncode:print(proc.stdout,proc.stderr,file=sys.stderr);proc.check_returncode()
            exe=r/'obj'/'VShiftBank';result['builds']['verilator']={'ms':(time.perf_counter()-t)*1000,'binary_bytes':exe.stat().st_size};cfg.append(('verilator',exe,[]))
        for ticks,n,label in ((100_000_000,0,'constant100M'),(100_000_000,1000,'sparse100M'),(1_000_000,100_000,'dense1M')):
            ev=[];v=iv.copy()
            for j in range(n):
                v={'reset':rng.randrange(101)==0,'enable':rng.randrange(4)!=0,'inject':bool(rng.getrandbits(1))}
                ev.append((j*ticks//n,v))
            exp=observe_affine(p,state,iv,ticks,ev);ip=r/'in';ip.write_bytes(encode(p,state,iv,ticks,ev));ref=None;raw={}
            for rep in range(args.reps):
                for name,exe,tail in cfg[rep%len(cfg):]+cfg[:rep%len(cfg)]:
                    out=r/'out';t=time.perf_counter();subprocess.run([str(exe),str(ip),str(out),*tail],capture_output=True,check=True,timeout=180);raw.setdefault(name,[]).append((time.perf_counter()-t)*1000)
                    b=out.read_bytes();out.unlink()
                    if ref is None:ref=b
                    elif ref!=b:raise AssertionError(f'mismatch {label} {name}')
            assert decode(p,ref,ticks)==exp
            result['workloads'][label]={'ticks':ticks,'events':n,'input_bytes':ip.stat().st_size,'output_sha256':hashlib.sha256(ref).hexdigest(),'observed':exp['queries'],'median_ms':{k:statistics.median(v) for k,v in raw.items()},'raw_ms':raw}
            print(label,'done',file=sys.stderr,flush=True)
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
