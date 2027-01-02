"""Independent Verilator clocked HDL vs verified finite phase monitors.

Use local Verilator by passing its absolute path and VERILATOR_ROOT.
Only compile virtual logic; no hardware I/O or physical controller.
The C++ testbench observes the same inclusive tick samples and binary
result format as Glyph. No waveforms/traces enabled.
"""
import hashlib,json,random,statistics,subprocess,sys,tempfile,time,os,argparse
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_finite import prepare_finite,observe_finite
from glyph.verified_finite_native import render,encode,decode,fp
from benchmark_verified_joint_queries import PERIODS,BITS,PAIRS,source,query_spec
def sv(shared=False):
    n=len(PERIODS);b=BITS;w=n*b+int(shared);offset=int(shared)
    s=f'''module PhaseBank(input logic clk, input logic load, input logic [{w-1}:0] initial_state,
     input logic [{2*n+offset-1}:0] control, output logic [{w-1}:0] state);
'''
    if shared:s+="  always_ff @(posedge clk) begin\n    if(load) state[0] <= initial_state[0];\n    else state[0] <= state[0] ^ control[0];\n  end\n"
    for g,p in enumerate(PERIODS):
        x=f'state[{g*b+offset} +: {b}]'
        en=f'control[{2*g+offset}]'+(' && state[0]' if shared else '')
        s+=f'''  always_ff @(posedge clk) begin
    if(load) {x} <= initial_state[{g*b+offset} +: {b}];
    else if(control[{2*g+1+offset}]) {x} <= {b}'d0;
    else if({en}) begin
      if({x} >= {b}'d{p-1}) {x} <= {b}'d0;
      else {x} <= {x} + {b}'d1;
    end
  end
'''
    return s+'endmodule\n'
CPP=r'''
#include "VPhaseBank.h"
#include "verilated.h"
#include <array>
#include <cstdint>
#include <fstream>
#include <cstring>
#include <stdexcept>
#include <string>
#include <algorithm>
constexpr uint8_t FP[32]={@FP@};using U=uint64_t;constexpr size_t B=@B@,N=@N@,W=N*B+@OFFSET@,I=N*2+@OFFSET@,Q=@Q@;
constexpr unsigned bit(unsigned g,unsigned b){return @BIT@;}
struct Pair{unsigned a,j,x,b,k,y;};constexpr std::array<Pair,Q> PAIRS={{@PAIRS@}};
template<class T>T read(std::istream& in){T v=0;for(size_t j=0;j<sizeof(T);j++){int x=in.get();if(x==EOF)throw std::runtime_error("read");v|=T(T(x)<<(8*j));}return v;}
template<class T>void write(std::ostream& f,T x){for(size_t j=0;j<sizeof(T);j++)f.put(char((x>>(8*j))&255));}
template<size_t K>U digits(std::istream& in){U a=0;for(size_t i=0;i<K;i++){auto v=read<uint16_t>(in);if(v>1)throw std::runtime_error("digit");a|=U(v)<<i;}return a;}
int main(int argc,char**argv){
 if(argc!=3)return 2;
 char ib[65536],ob[65536];std::ifstream in;std::ofstream out;in.rdbuf()->pubsetbuf(ib,sizeof(ib));out.rdbuf()->pubsetbuf(ob,sizeof(ob));in.open(argv[1],std::ios::binary);out.open(argv[2],std::ios::binary);
 char magic[8];uint8_t fp[32];in.read(magic,8);in.read((char*)fp,32);bool sparse=std::string(magic,8)=="GLYFINS1";
 if((!sparse&&std::string(magic,8)!="GLYFINI1")||memcmp(fp,FP,32))return 2;
 U ticks=read<U>(in),events=read<U>(in);if(ticks>100000000||events>100000)return 2;
 U init=digits<W>(in),input=digits<I>(in);
 VerilatedContext ctx;ctx.threads(1);VPhaseBank top(&ctx);
 top.clk=0;top.load=1;top.initial_state=init;top.control=input;top.eval();top.clk=1;top.eval();top.clk=0;top.eval();top.load=0;
 std::array<std::array<U,2>,W> counts{},first;for(auto& f:first)f.fill(UINT64_MAX);
 std::array<U,Q> qc{},qf;qf.fill(UINT64_MAX);
 auto sample=[&](U t){U s=top.state;
   for(size_t i=0;i<W;i++){unsigned v=(s>>i)&1;counts[i][v]++;first[i][v]=std::min(first[i][v],t);}
   for(size_t i=0;i<Q;i++){auto p=PAIRS[i];if(((s>>(bit(p.a,p.j)))&1)==p.x&&((s>>(bit(p.b,p.k)))&1)==p.y){qc[i]++;qf[i]=std::min(qf[i],t);}}
 };
 U cursor=0;sample(0);
 auto advance=[&](U end){while(cursor<end){top.clk=1;top.eval();top.clk=0;top.eval();sample(++cursor);}};
 U prev=0;
 for(U j=0;j<events;j++){U t=read<U>(in);if(t>=ticks||(j&&t<=prev))return 2;prev=t;U next=input;
   if(sparse){unsigned k=read<uint16_t>(in);if(k>I)return 2;int last=-1;for(unsigned a=0;a<k;a++){unsigned i=read<uint16_t>(in),v=read<uint16_t>(in);if(i>=I||v>1||int(i)<=last||v==((next>>i)&1))return 2;last=i;next=(next&~(U(1)<<i))|(U(v)<<i);}}
   else next=digits<I>(in);
   if(next!=input){advance(t);input=next;top.control=input;}
 }
 if(in.peek()!=EOF)return 2;advance(ticks);U last=top.state;top.final();
 out.write("GLYFINO1",8);out.write((char*)FP,32);write(out,ticks);write(out,U(W+Q));
 for(size_t i=0;i<W;i++){write(out,uint16_t((last>>i)&1));for(int j=0;j<2;j++){write(out,counts[i][j]);write(out,first[i][j]);}}
 for(size_t i=0;i<Q;i++){write(out,qc[i]);write(out,qf[i]);}out.flush();return out?0:3;
}
'''
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--verilator',required=True);ap.add_argument('--reps',type=int,default=5);ap.add_argument('--shared-clock',action='store_true');args=ap.parse_args()
    if args.shared_clock:
        from benchmark_verified_shared_clock import source as model_source,query_spec as model_queries,PAIRS as pairs
    else:model_source,model_queries,pairs=source,query_spec,PAIRS
    version=subprocess.check_output([args.verilator,'--version'],text=True).strip()
    t=time.perf_counter();p=prepare_finite(CompilationPipeline().compile_text(model_source()).model,'step',model_queries());prep=(time.perf_counter()-t)*1000
    result={'verilator':version,'repetitions':args.reps,'prepare_ms':prep,'workloads':{},'periods':PERIODS,'query_count':len(pairs),'shared_clock':args.shared_clock,'state_bits':len(p.state.fields),'input_bits':len(p.input.fields),'cpu_affinity':sorted(os.sched_getaffinity(0))}
    rng=random.Random(386 if args.shared_clock else 9242);state={k:False for k,_ in p.state.fields};iv={k:k.startswith('en') or (args.shared_clock and k=='clock') for k,_ in p.input.fields}
    with tempfile.TemporaryDirectory() as d:
        r=Path(d);g=r/'g';gp=r/'g.cpp';gp.write_text(render(p));sp=r/'PhaseBank.sv';sp.write_text(sv(args.shared_clock));cp=r/'driver.cpp'
        cp.write_text(CPP.replace('@FP@',','.join(map(str,fp(p)))).replace('@N@',str(len(PERIODS))).replace('@B@',str(BITS)).replace('@Q@',str(len(pairs))).replace('@OFFSET@',str(int(args.shared_clock))).replace('@BIT@','b?g*B+b:0' if args.shared_clock else 'g*B+b').replace('@PAIRS@',','.join('Pair{'+','.join(map(str,x))+'}' for x in pairs)))
        t=time.perf_counter();subprocess.run(['g++','-std=c++20','-O3','-march=native','-s',str(gp),'-o',str(g)],check=True,capture_output=True);result['glyph_build_ms']=(time.perf_counter()-t)*1000
        t=time.perf_counter();cmd=[args.verilator,'--cc','--exe','--build','-j','2','--Mdir',str(r/'obj'),'--top-module','PhaseBank','-CFLAGS','-O3 -march=native',str(sp),str(cp)]
        proc=subprocess.run(cmd,capture_output=True,text=True,timeout=180)
        if proc.returncode:print(proc.stdout,proc.stderr,file=sys.stderr);proc.check_returncode()
        result['verilator_build_ms']=(time.perf_counter()-t)*1000;v=r/'obj'/'VPhaseBank'
        result['binary_bytes']={'glyph':g.stat().st_size,'verilator':v.stat().st_size}
        for ticks,n,label in ((100_000_000,0,'constant100M'),(100_000_000,1000,'sparse100M'),(1_000_000,100_000,'dense1M')):
            ev=[];cur=iv.copy()
            for j in range(n):
                ch=rng.randrange(len(PERIODS));cur[f'en{ch}']=not cur[f'en{ch}'];cur[f'rst{ch}']=rng.randrange(13)==0
                if args.shared_clock and j%97==0:cur['clock']=not cur['clock']
                ev.append((j*ticks//n,cur.copy()))
            exp=observe_finite(p,state,iv,ticks,ev);ip=r/'in';ip.write_bytes(encode(p,state,iv,ticks,ev))
            cfg=[('glyph',g,['routed']),('verilator',v,[])];raw={};ref=None
            for rep in range(args.reps):
                for name,exe,tail in cfg[rep%2:]+cfg[:rep%2]:
                    out=r/'out';t=time.perf_counter();subprocess.run([str(exe),str(ip),str(out),*tail],capture_output=True,check=True,timeout=180);raw.setdefault(name,[]).append((time.perf_counter()-t)*1000)
                    b=out.read_bytes();out.unlink()
                    if ref is None:ref=b
                    elif ref!=b:raise AssertionError(f'mismatch {label} {name}')
            assert decode(p,ref,ticks)==exp
            result['workloads'][label]={'ticks':ticks,'events':n,'observed':exp['queries'],'output_sha256':hashlib.sha256(ref).hexdigest(),'median_ms':{k:statistics.median(v) for k,v in raw.items()},'raw_ms':raw}
            print(label,'done',file=sys.stderr,flush=True)
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
