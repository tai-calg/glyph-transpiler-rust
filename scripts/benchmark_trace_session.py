"""Uniform Python session against optimized independent C++ CRC baselines.
Timing excludes input generation and output validation for all engines. Native
buffers are reused, raw input is immutable bytes, and every event is checked.
Cold proof, compilation, runtime builds and calibration costs are separate.
"""
import argparse,ctypes as C,json,random,statistics,subprocess,tempfile,time
from array import array
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,Run,Event

CPP=r'''
#include <cstdint>
#include <cstddef>
#include <cstring>
#include <algorithm>
struct Run { uint32_t ticks;uint64_t input; };
struct Event { uint32_t tick;uint64_t state; };
static uint32_t CRC[256],D[27][5][256];
static inline uint32_t step(uint32_t x,uint8_t b){return (x>>8)^CRC[(x^b)&255];}
static inline uint32_t apply(unsigned k,uint32_t x,uint8_t b){return D[k][0][x&255]^D[k][1][x>>8&255]^D[k][2][x>>16&255]^D[k][3][x>>24]^D[k][4][b];}
extern "C" void prepare(){
 for(unsigned b=0;b<256;b++){uint32_t x=b;for(int i=0;i<8;i++)x=(x>>1)^(-(x&1)&0xedb88320u);CRC[b]=x;}
 for(unsigned j=0;j<5;j++)for(unsigned x=0;x<256;x++)D[0][j][x]=j<4?step(x<<(8*j),0):step(0,x);
 for(unsigned k=1;k<27;k++)for(unsigned j=0;j<5;j++)for(unsigned x=0;x<256;x++)D[k][j][x]=apply(k-1,D[k-1][j][x],j==4?x:0);
}
struct Replay{uint32_t x,p,t=0;Event*e;size_t cap,n=0;bool valid=true;
 Replay(uint64_t init,Event*a,size_t c):x(init),p(init>>32),e(a),cap(c){}
 inline void tick(uint16_t u){p=(u&256)&&(x==0x1234abcd);x=step(x,u&255);if(p){if(n==cap)valid=false;else e[n++]={t,uint64_t(x)|(UINT64_C(1)<<32)};}++t;}
 inline void span(uint16_t u,uint32_t n){if((u&256)||n<32){while(n--)tick(u);return;}t+=n;p=0;for(unsigned k=0;n;n>>=1,k++)if(n&1)x=apply(k,x,u&255);}
 int done(uint64_t*f,size_t*w){if(!valid)return 2;*f=uint64_t(x)|(uint64_t(p)<<32);*w=n;return 0;}
};
extern "C" int cpp_runs(uint64_t s,const Run*a,size_t n,Event*e,size_t cap,uint64_t*f,size_t*w,int fast){
 Replay h(s,e,cap);for(size_t i=0;i<n;i++){if(fast)h.span(a[i].input,a[i].ticks);else for(uint32_t j=0;j<a[i].ticks;j++)h.tick(a[i].input);}return h.done(f,w);
}
extern "C" int cpp_samples(uint64_t s,const uint16_t*a,size_t n,Event*e,size_t cap,uint64_t*f,size_t*w,int fast){
 Replay h(s,e,cap);
 if(!fast){for(size_t i=0;i<n;i++)h.tick(a[i]);}
 else for(size_t i=0;i<n;){
  size_t p=std::min<size_t>(64,n-i),ch=0;for(size_t j=1;j<p;j++)ch+=a[i+j]!=a[i+j-1];
  if(p<=16||ch*8>=p){size_t end=std::min(n,i+1024);for(;i<end;i++)h.tick(a[i]);}
  else{uint16_t u=a[i];size_t j=i+1;uint64_t pat=UINT64_MAX/65535*u;while(n-j>=4){uint64_t v;std::memcpy(&v,a+j,8);if(v!=pat)break;j+=4;}while(j<n&&a[j]==u)++j;h.span(u,j-i);i=j;}
 }
 return h.done(f,w);
}
'''
def run(path):
    rng=random.Random(10101);sources=Path(__file__).resolve().parents[1]/'examples'
    work={}
    t=time.perf_counter_ns()
    for name,horizon,cases in [('packed_long',100_000_000,8),('packed_short',50_000,8),('raw_sparse',2_000_000,8),('raw_dense',1_000_000,8),('raw_mixed',1_000_000,8)]:
        rows=[]
        for j in range(cases):
            s=0x1234abcd|(rng.randrange(2)<<32);runs=[(1,256)];left=horizon-1;k=0
            if name=='raw_dense':
                raw=array('H',[256]);raw.extend(rng.randrange(512) for _ in range(left));b=Batch.raw(16,raw.tobytes())
            else:
                while left:
                    if name=='packed_long':n=rng.randrange(1_000_000,4_000_001) if k%2==0 else rng.randrange(1,201);u=rng.randrange(256)|(256 if k%2 else 0)
                    elif name=='packed_short':n=rng.randrange(1,128);u=rng.randrange(512)
                    elif name=='raw_sparse':n=rng.randrange(50_000,100_001) if k%2==0 else rng.randrange(1,21);u=rng.randrange(256)|(256 if k%2 else 0)
                    else:n=rng.randrange(5000,10001) if k%8==0 else rng.randrange(1,14);u=rng.randrange(256) if k%8==0 else rng.randrange(512)
                    n=min(n,left);runs.append((n,u));left-=n;k+=1
                if name.startswith('packed'):b=Batch.runs(16,runs)
                else:
                    raw=array('H')
                    for n,u in runs:raw.extend(array('H',[u])*n)
                    b=Batch.raw(16,raw.tobytes())
            rows.append((s,b))
        work[name]=rows
    input_ms=(time.perf_counter_ns()-t)/1e6
    with tempfile.TemporaryDirectory() as tmp,Runtime() as rt:
        d=Path(tmp);(d/'ref.cpp').write_text(CPP)
        t=time.perf_counter_ns();subprocess.run(['c++','-O3','-std=c++17','-shared','-fPIC',str(d/'ref.cpp'),'-o',str(d/'ref.so')],check=True);ref_build=(time.perf_counter_ns()-t)/1e6
        ref=C.CDLL(str(d/'ref.so'));t=time.perf_counter_ns();ref.prepare();ref_prepare=(time.perf_counter_ns()-t)/1e6
        for m in ('runs','samples'):
            f=getattr(ref,'cpp_'+m);f.argtypes=[C.c_uint64,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t),C.c_int];f.restype=C.c_int
        rt.load()
        src=sources/'verified_gated_crc32_byte.glyph'
        t=time.perf_counter_ns();p=Program(rt,src,'step','p',['b0']);fresh=(time.perf_counter_ns()-t)/1e6
        assert p.preferred=='resident';assert 'compiled' not in p._engines
        with p:
            p.prepare_compiled();results={}
            for name,rows in work.items():
                modes=['tick_cpp','strong_cpp','resident','compiled','auto'];bufs=[EventBuffer(4096) for _ in rows]
                def compare(mode):
                    out=[];start=time.perf_counter_ns()
                    for (s,b),buf in zip(rows,bufs):
                        if mode in ('tick_cpp','strong_cpp'):
                            f=C.c_uint64();w=C.c_size_t();rc=getattr(ref,'cpp_'+b.mode)(s,C.c_char_p(b.data),b.n,buf._data,buf.capacity,C.byref(f),C.byref(w),int(mode=='strong_cpp'))
                            if rc:raise ValueError(rc)
                            buf._written=w.value;out.append(f.value)
                        else:
                            result=p.execute_into(s,b,buf,None if mode=='auto' else mode);out.append(result.final_state)
                    elapsed=(time.perf_counter_ns()-start)/1e6
                    return elapsed,[(f,buf.events()) for f,buf in zip(out,bufs)]
                gold=compare('tick_cpp')[1]
                t=time.perf_counter_ns();cal=p.calibrate(*rows[0],4096,5);cal_ms=(time.perf_counter_ns()-t)/1e6
                samples={m:[] for m in modes}
                for rep in range(3 if name=='packed_long' else 7):
                    for j in range(len(modes)):
                        m=modes[(rep+j)%len(modes)];ms,actual=compare(m);assert actual==gold,(name,m);samples[m].append(ms)
                med={m:statistics.median(v) for m,v in samples.items()}
                results[name]=dict(cases=len(rows),ticks=sum(b.ticks for _,b in rows),events=sum(len(e) for _,e in gold),calibration=cal,calibration_ms=cal_ms,selected_counts={m:sum(p.selected(b)==m for _,b in rows) for m in ('resident','compiled')},samples_ms=samples,median_ms=med)
                print(name,med,results[name]['selected_counts'],flush=True)
            path.write_text(json.dumps(dict(exact=True,input_generation_ms=input_ms,reference_compile_ms=ref_build,reference_table_ms=ref_prepare,runtime_build_ms=rt.build_ms,fresh_program_ms=fresh,proof_ms=p.proof_ms,init_ms=p.init_ms,specialized_prepare_ms=p.compiled_ms,workloads=results),indent=2)+'\n')
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--output',required=True,type=Path);run(a.parse_args().output)
