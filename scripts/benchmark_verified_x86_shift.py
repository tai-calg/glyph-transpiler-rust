"""Direct x86-64 bytes vs compiled shift-mask code and independent hand bit ops.

Validate exact linked symbol bytes from the executable, then check all
basis vectors and independent random inputs at runtime. Timing concerns
the one-step kernels, not the full Glyph simulator.
"""
import hashlib,json,os,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_affine import prepare_affine,apply
from glyph.verified_affine_native import shift_terms
from glyph.verified_x86 import machine_artifact,verify_artifact,kernel_columns,assembly,linked_symbol_bytes
from benchmark_verified_affine_wide import source

def expr(cols,width,var):
    terms=shift_terms(cols,width,max_groups=24)
    if terms is None:raise ValueError('group budget')
    parts=[]
    for d,m in terms:
        x=f'({var}&{hex(m)}ULL)'
        if d:x=f'({x}{"<<" if d>0 else ">>"}{abs(d)})'
        parts.append(x)
    return '('+'^'.join(parts)+')' if parts else '0ULL'
CPP=r'''
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
using U=uint64_t;using Fn=U(*)(U);constexpr U B=(1ULL<<31)-1;
extern "C" U glyph_x86_state(U);
extern "C" U glyph_x86_offset(U);
extern "C" __attribute__((noinline)) U glyph_cpp_state(U z){return @STATE@;}
extern "C" __attribute__((noinline)) U glyph_cpp_offset(U u){return @OFFSET@;}
extern "C" __attribute__((noinline)) U hand_state(U z){
 U a=z&B,b=(z>>31)&B,flag=(z>>62)&1;
 U na=(a>>1)|(((a^(a>>15))&1)<<30),nb=(b>>1)|(((b^(b>>15))&1)<<30);
 return na|(nb<<31)|((flag^((a^b)&1))<<62);
}
extern "C" __attribute__((noinline)) U hand_offset(U u){
 U d=u>>2,inj=(d^(d>>30))&B;return inj|(inj<<31);
}
int main(int argc,char**argv){
 if(argc==2&&!strcmp(argv[1],"verify")){
   unsigned long long x;
   while(scanf("%llx",&x)==1){
     U z=x;printf("%016llx %016llx %016llx %016llx %016llx %016llx\n",(unsigned long long)glyph_x86_state(z),(unsigned long long)glyph_cpp_state(z),(unsigned long long)hand_state(z),(unsigned long long)glyph_x86_offset(z),(unsigned long long)glyph_cpp_offset(z),(unsigned long long)hand_offset(z));
   }
   return 0;
 }
 if(argc!=4)return 2;Fn state,offset;
 if(!strcmp(argv[1],"x86")){state=glyph_x86_state;offset=glyph_x86_offset;}
 else if(!strcmp(argv[1],"cpp")){state=glyph_cpp_state;offset=glyph_cpp_offset;}
 else if(!strcmp(argv[1],"hand")){state=hand_state;offset=hand_offset;}
 else return 2;
 U n=strtoull(argv[3],nullptr,10),z=0x4123abcdef987654ULL,u=0x123456789abcdefULL;
 if(!strcmp(argv[2],"state")){
   for(U i=0;i<n;i++)z=state(z)^0x0123456789abcdefULL;
 }else if(!strcmp(argv[2],"mixed")){
   for(U i=0;i<n;i++){u^=u<<13;u^=u>>7;u^=u<<17;z=state(z)^offset(u);}
 }else return 2;
 printf("%016llx\n",(unsigned long long)z);return 0;
}
'''
def main():
    p=prepare_affine(CompilationPipeline().compile_text(source()).model,'step');mode=2
    entries=[('state','glyph_x86_state'),('input-offset','glyph_x86_offset')]
    proof=[machine_artifact(p,mode,k,s) for k,s in entries];cols=[kernel_columns(p,mode,k)[0] for k,_ in entries]
    result={'state_bits':len(p.state.fields),'input_bits':len(p.input.fields),'control_mode':mode,'cpu_affinity':sorted(os.sched_getaffinity(0)),
            'proofs':proof,'workloads':{},'compiled_symbol_bytes':{}}
    with tempfile.TemporaryDirectory() as d:
        r=Path(d);paths=[]
        for cert in proof:
            path=r/(cert['symbol']+'.S');path.write_text(assembly(cert['symbol'],bytes.fromhex(cert['proof']['code_hex'])));paths.append(path)
        cpp=r/'driver.cpp';exe=r/'driver';cpp.write_text(CPP.replace('@STATE@',expr(cols[0],63,'z')).replace('@OFFSET@',expr(cols[1],63,'u')))
        t=time.perf_counter();subprocess.run(['g++','-std=c++20','-O3','-march=native',str(cpp),*map(str,paths),'-o',str(exe)],capture_output=True,check=True);result['build_ms']=(time.perf_counter()-t)*1000
        for cert in proof:verify_artifact(p,cert,exe)
        for name in ('glyph_x86_state','glyph_x86_offset','glyph_cpp_state','glyph_cpp_offset','hand_state','hand_offset'):
            b=linked_symbol_bytes(exe,name);result['compiled_symbol_bytes'][name]={'size':len(b),'sha256':hashlib.sha256(b).hexdigest()}
        rng=random.Random(721);samples=[0,*(1<<i for i in range(64)),*[rng.getrandbits(64) for _ in range(5000)]]
        raw=subprocess.check_output([str(exe),'verify'],input=''.join(f'{x:x}\n' for x in samples),text=True)
        for x,row in zip(samples,raw.splitlines(),strict=True):
            a,b,c,d,e,f=map(lambda v:int(v,16),row.split())
            assert a==b==c==apply(cols[0],x&((1<<len(cols[0]))-1))
            assert d==e==f==apply(cols[1],x&((1<<len(cols[1]))-1))
        result['runtime_vectors_verified']=len(samples);result['runtime_output_sha256']=hashlib.sha256(raw.encode()).hexdigest()
        for label in ('state','mixed'):
            raw={};reference=None;n=100_000_000;order=['x86','cpp','hand']
            for j in range(7):
                for name in order[j%3:]+order[:j%3]:
                    t=time.perf_counter();b=subprocess.check_output([str(exe),name,label,str(n)]);raw.setdefault(name,[]).append((time.perf_counter()-t)*1000)
                    if reference is None:reference=b
                    elif b!=reference:raise AssertionError('kernel timing result mismatch')
            result['workloads'][label]={'steps':n,'result':reference.decode().strip(),'median_ms':{k:statistics.median(v) for k,v in raw.items()},'raw_ms':raw}
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
