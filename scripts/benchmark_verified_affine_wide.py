"""Wide data/control partition: 63 state bits, 63 external input bits.

Independent handwritten bit-level recurrence, hand separated state/offset
powers, reference Verilator HDL; compare augmented vs separated native
layouts on the same certificate and observation bytes.
"""
import argparse,hashlib,json,os,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_affine import prepare_affine,observe_affine
from glyph.verified_affine_native import render,encode,decode,fp,powers,separated_powers
from benchmark_verified_affine import query_spec,VCPP

def source(n=31):
    names=[f'{a}{i}:B' for a in ('a','b') for i in range(n)]+['flag:B']
    inputs=['reset:B','enable:B']+[f'd{i}:B' for i in range(2*n-1)]
    expr=[]
    for a in ('a','b'):
        for i in range(n):
            base=f's.{a}{i+1}' if i<n-1 else f'(s.{a}0!=s.{a}{n//2})'
            expr.append(f'(({base}!=x.d{i})!=x.d{i+n-1})')
    expr.append('((s.flag!=s.a0)!=s.b0)')
    return f"*State({','.join(names)})\n*Input({','.join(inputs)})\n>step(s:State,x:Input):State\n  x.reset >> State({','.join('false' for _ in names)})\n  x.enable >> State({','.join(expr)})\n  _ >> s\n"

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
inline U step(U z,U u){
 if(u&1)return 0;
 if(!(u&2))return z;
 U a=z&B,b=(z>>31)&B,flag=(z>>62)&1,data=u>>2,inj=(data^(data>>30))&B;
 U na=((a>>1)|(((a^(a>>15))&1)<<30))^inj;
 U nb=((b>>1)|(((b^(b>>15))&1)<<30))^inj;
 return na|(nb<<31)|((flag^((a^b)&1))<<62);
}
using Mat=std::array<U,63>;
inline U mul(const Mat& m,U z){U r=0;while(z){unsigned b=__builtin_ctzll(z);r^=m[b];z&=z-1;}return r;}
struct Powers{
 std::array<Mat,27> a{},s{};bool ready=false;
 U jump(U u,U z,U count){
   if(!count)return z;if(u&1)return 0;if(!(u&2))return z;
   if(!ready){
     for(unsigned i=0;i<63;i++){a[0][i]=step(U(1)<<i,2);s[0][i]=U(1)<<i;}
     for(unsigned k=1;k<27;k++)for(unsigned i=0;i<63;i++){a[k][i]=mul(a[k-1],a[k-1][i]);s[k][i]=s[k-1][i]^mul(a[k-1],s[k-1][i]);}
     ready=true;
   }
   U b=step(0,u);for(unsigned i=0;count;i++,count>>=1)if(count&1)z=mul(a[i],z)^(b?mul(s[i],b):0);
   return z;
 }
};
int main(int argc,char**argv){
 if(argc!=4)return 2;bool fast=std::string(argv[3])=="jump";if(!fast&&std::string(argv[3])!="tick")return 2;
 char ib[65536],ob[65536];std::ifstream in;std::ofstream out;in.rdbuf()->pubsetbuf(ib,sizeof(ib));out.rdbuf()->pubsetbuf(ob,sizeof(ob));in.open(argv[1],std::ios::binary);out.open(argv[2],std::ios::binary);
 char magic[8];uint8_t fp[32];in.read(magic,8);in.read((char*)fp,32);if(memcmp(magic,"GLYAFIN1",8)||memcmp(fp,FP,32))return 2;
 U ticks=read<U>(in),events=read<U>(in),z=read<U>(in),u=read<U>(in);if(ticks>100000000||events>100000||z>=C||u>=C)return 2;
 U cursor=0;std::array<std::array<U,2>,3> f{};for(auto& p:f)p.fill(NONE);unsigned pending=6;Powers mat;
 auto sample=[&](U t){for(unsigned q=0;q<3;q++){bool hit=bool(__builtin_parityll(z&masks[q]))==target[q];U& x=f[q][hit?0:1];if(x==NONE){x=t;--pending;}}};
 sample(0);
 auto seg=[&](U end){U len=end-cursor;if(!len)return;
   if(fast){U n=0;while(n<std::min(len,(u&1)||!(u&2)?U(1):U(64))&&pending){z=step(z,u);sample(cursor+(++n));}z=mat.jump(u,z,len-n);}
   else{
     if(u&1){z=0;for(U j=1;j<=len;j++)if(pending)sample(cursor+j);}
     else if(!(u&2)){for(U j=1;j<=len;j++)if(pending)sample(cursor+j);}
     else for(U j=1;j<=len;j++){z=step(z,u);if(pending)sample(cursor+j);}
   }
   cursor=end;
 };
 U prev=0;for(U j=0;j<events;j++){U t=read<U>(in),v=read<U>(in);if(t>=ticks||(j&&t<=prev)||v>=C)return 2;prev=t;if(v!=u){seg(t);u=v;}}
 if(in.peek()!=EOF)return 2;seg(ticks);out.write("GLYAFOUT",8);out.write((char*)FP,32);write(out,ticks);write(out,U(3));write(out,z);for(auto p:f){write(out,p[0]);write(out,p[1]);}out.flush();return out?0:3;
}
'''
SV=r'''
module ShiftBank(input logic clk,load,input logic [62:0] initial_state,input logic [62:0] control,output logic [62:0] state);
wire [60:0] data=control[62:2];
wire [30:0] injection=data[30:0]^data[60:30];
always_ff @(posedge clk) begin
 if(load) state<=initial_state;
 else if(control[0]) state<=63'd0;
 else if(control[1]) begin
   state[30:0]<={state[0]^state[15],state[30:1]} ^ injection;
   state[61:31]<={state[31]^state[46],state[61:32]} ^ injection;
   state[62]<=state[62]^state[0]^state[31];
 end
end
endmodule
'''
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--verilator');ap.add_argument('--reps',type=int,default=5);args=ap.parse_args()
    t=time.perf_counter();p=prepare_affine(CompilationPipeline().compile_text(source()).model,'step',query_spec());prep=(time.perf_counter()-t)*1000
    result={'state_bits':len(p.state.fields),'input_bits':len(p.input.fields),'control_bits':len(p.controls),'data_bits':len(p.data),
            'control_modes':len(p.columns),'query_bounds':[[v.bit_length() for v in r] for r in p.query_recurrences],
            'queries':query_spec(),'prepare_ms':prep,'dimension':p.dimension,'cpu_affinity':sorted(os.sched_getaffinity(0)),'workloads':{},'builds':{}}
    rng=random.Random(20270101);seed=rng.getrandbits(31);state={f'{a}{i}':bool(seed>>i&1) for a in ('a','b') for i in range(31)};state['flag']=False
    iv={'reset':False,'enable':True,**{f'd{i}':bool(rng.getrandbits(1)) for i in range(61)}}
    with tempfile.TemporaryDirectory() as d:
        r=Path(d);cfg=[]
        for name,layout in [('glyph-augmented','augmented'),('glyph-separated','separated')]:
            exe=r/name;src=r/(name+'.cpp');t=time.perf_counter();src.write_text(render(p,layout=layout));emit=(time.perf_counter()-t)*1000
            t=time.perf_counter();subprocess.run(['g++','-std=c++20','-O3','-march=native','-s',str(src),'-o',str(exe)],check=True,capture_output=True)
            result['builds'][name]={'ms':(time.perf_counter()-t)*1000,'emit_ms':emit,'binary_bytes':exe.stat().st_size,'source_bytes':src.stat().st_size};cfg.append((name,exe,['jump']))
        c=r/'c';cp=r/'c.cpp';cp.write_text(CPP.replace('@FP@',','.join(map(str,fp(p)))))
        t=time.perf_counter();subprocess.run(['g++','-std=c++20','-O3','-march=native','-s',str(cp),'-o',str(c)],check=True,capture_output=True)
        result['builds']['cpp']={'ms':(time.perf_counter()-t)*1000,'binary_bytes':c.stat().st_size,'source_bytes':cp.stat().st_size};cfg.extend([('cpp-tick',c,['tick']),('cpp-hand-jump',c,['jump'])])
        if args.verilator:
            result['verilator']=subprocess.check_output([args.verilator,'--version'],text=True).strip()
            sv=r/'ShiftBank.sv';driver=r/'driver.cpp';sv.write_text(SV)
            driver.write_text(VCPP.replace('unsigned u=read<U>','U u=read<U>').replace('unsigned v=read<U>','U v=read<U>').replace('u>=8','u>=C').replace('v>=8','v>=C').replace('@FP@',','.join(map(str,fp(p)))))
            t=time.perf_counter();cmd=[args.verilator,'--cc','--exe','--build','-j','2','--Mdir',str(r/'obj'),'--top-module','ShiftBank','-CFLAGS','-O3 -march=native',str(sv),str(driver)]
            proc=subprocess.run(cmd,capture_output=True,text=True,timeout=180)
            if proc.returncode:print(proc.stdout,proc.stderr,file=sys.stderr);proc.check_returncode()
            exe=r/'obj'/'VShiftBank';result['builds']['verilator']={'ms':(time.perf_counter()-t)*1000,'binary_bytes':exe.stat().st_size};cfg.append(('verilator',exe,[]))
        for ticks,n,label in ((100_000_000,0,'constant100M'),(100_000_000,1000,'sparse100M'),(1_000_000,100_000,'dense1M')):
            ev=[]
            for j in range(n):
                bits=rng.getrandbits(61);v={'reset':rng.randrange(101)==0,'enable':rng.randrange(4)!=0,**{f'd{i}':bool(bits>>i&1) for i in range(61)}}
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
