"""Pair ABI10/11 on varying-input workloads, against tick and tailored C++.
Independent C++ specializes the same slicing-by-eight identity as the new
generic runtime. Raw data are immutable native-endian uint16 buffers.
"""
import argparse,ctypes as C,json,random,statistics,subprocess,tempfile,time
from array import array
from pathlib import Path
from glyph.verified_resident_trace_cli import main,runtime_main
from glyph.verified_trace_session import EventBuffer,Event
from scripts.benchmark_trace_session import CPP

REF=CPP+r'''
static uint32_t SL[8][256];
extern "C" void prepare_slice(){
 for(unsigned j=0;j<8;j++)for(unsigned b=0;b<256;b++){uint32_t v=CRC[b];for(unsigned k=j+1;k<8;k++)v=step(v,0);SL[j][b]=v;}
}
extern "C" int cpp_slice(uint64_t s,const uint16_t*a,size_t n,Event*e,size_t cap,uint64_t*f,size_t*w){
 Replay h(s,e,cap);size_t i=0;
 // Same mathematical algorithm, direct source-specific C++ with fixed
 // standard polynomial and marker predicate, no dynamic proof metadata.
 for(;n-i>=8;){
  uint64_t v,z;std::memcpy(&v,a+i,8);std::memcpy(&z,a+i+4,8);
  if(!((v|z)&UINT64_C(0xff00ff00ff00ff00))){
    uint32_t x=h.x;
    h.x=SL[0][(x&255)^(a[i]&255)]^SL[1][(x>>8&255)^(a[i+1]&255)]^SL[2][(x>>16&255)^(a[i+2]&255)]^SL[3][(x>>24)^(a[i+3]&255)]^SL[4][a[i+4]&255]^SL[5][a[i+5]&255]^SL[6][a[i+6]&255]^SL[7][a[i+7]&255];
    h.t+=8;h.p=0;i+=8;
  }else{size_t end=i+8;for(;i<end;i++)h.tick(a[i]);}
 }
 for(;i<n;i++)h.tick(a[i]);return h.done(f,w);
}
'''
def run(out):
    rng=random.Random(10303);t0=time.perf_counter_ns();root0=Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);a=[str(root0/'examples/verified_gated_crc32_byte.glyph'),'--function','step','--pulse','p','--project-field','b0','--output',str(d/'plan'),'--cross-check'];t=time.perf_counter_ns();assert main(a)==0;proof_ms=(time.perf_counter_ns()-t)/1e6
        (d/'ref.cpp').write_text(REF);subprocess.run(['c++','-O3','-std=c++17','-shared','-fPIC',str(d/'ref.cpp'),'-o',str(d/'ref.so')],check=True)
        ref=C.CDLL(str(d/'ref.so'));t=time.perf_counter_ns();ref.prepare();ref.prepare_slice();hand_init=(time.perf_counter_ns()-t)/1e6
        types=[C.c_uint64,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.POINTER(C.c_uint64),C.POINTER(C.c_size_t)]
        ref.cpp_samples.argtypes=types+[C.c_int];ref.cpp_samples.restype=C.c_int;ref.cpp_slice.argtypes=types;ref.cpp_slice.restype=C.c_int
        data=(d/'plan'/'plan.bin').read_bytes();blob=C.create_string_buffer(data)
        native={};cold={}
        for ver in (10,11):
            td=d/f'rt{ver}';t=time.perf_counter_ns();assert runtime_main(['--version',str(ver),'--output',str(td)])==0;build=(time.perf_counter_ns()-t)/1e6
            l=C.CDLL(str(td/'resident.so'));l.glyph_resident_context_size.restype=C.c_size_t;l.glyph_resident_init.argtypes=[C.c_void_p,C.c_void_p,C.c_size_t];l.glyph_resident_samples.argtypes=[C.c_void_p]+types;l.glyph_resident_samples.restype=C.c_int
            times=[]
            for _ in range(7):
                c=(C.c_uint64*((l.glyph_resident_context_size()+7)//8))();t=time.perf_counter_ns();assert l.glyph_resident_init(c,blob,len(data))==0;times.append((time.perf_counter_ns()-t)/1e6)
            native[f'abi{ver}']=l,c;cold[f'abi{ver}']={'runtime_build_ms':build,'init_samples_ms':times,'init_median_ms':statistics.median(times)}
        modes=('tick_cpp','strong_run_cpp','strong_slice_cpp','abi10','abi11');results={}
        for name,denom in [('guard_free',0),('marker_0.1pct',1000),('marker_1pct',100),('marker_10pct',10),('marker_50pct',2)]:
            rows=[];count=0;t=time.perf_counter_ns()
            for j in range(4):
                n=2_000_000;xs=array('H',(rng.randrange(256) for _ in range(n)))
                if denom:
                    for k in range(n):
                        if rng.randrange(denom)==0:xs[k]|=256;count+=1
                rows.append((0x1234abcd|(rng.randrange(2)<<32),xs.tobytes(),n))
            generation=(time.perf_counter_ns()-t)/1e6
            buffers=[EventBuffer(4096) for _ in rows]
            def batch(mode):
                finals=[];start=time.perf_counter_ns()
                for (s,x,n),buf in zip(rows,buffers):
                    f=C.c_uint64();w=C.c_size_t();args=[s,C.c_char_p(x),n,buf._data,buf.capacity,C.byref(f),C.byref(w)]
                    if mode in ('tick_cpp','strong_run_cpp'):rc=ref.cpp_samples(*args,int(mode=='strong_run_cpp'))
                    elif mode=='strong_slice_cpp':rc=ref.cpp_slice(*args)
                    else:l,c=native[mode];rc=l.glyph_resident_samples(c,*args)
                    assert rc==0;buf._written=w.value;finals.append(f.value)
                return (time.perf_counter_ns()-start)/1e6,[(f,b.events()) for f,b in zip(finals,buffers)]
            gold=batch('tick_cpp')[1];samples={m:[] for m in modes}
            for rep in range(9):
                for j in range(len(modes)):
                    mode=modes[(rep+j)%len(modes)];ms,actual=batch(mode);assert actual==gold,(name,mode);samples[mode].append(ms)
            med={m:statistics.median(v) for m,v in samples.items()}
            results[name]=dict(ticks=sum(n for _,_,n in rows),marker_count=count,events=sum(len(e) for _,e in gold),input_generation_ms=generation,samples_ms=samples,median_ms=med)
            print(name,med,flush=True)
        out.write_text(json.dumps(dict(exact=True,proof_ms=proof_ms,reference_table_init_ms=hand_init,native_cold=cold,workloads=results),indent=2)+'\n')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);run(p.parse_args().output)
