#!/usr/bin/env python3
"""Same-stream, standalone prebuilt native executable vs optimized C++.
No Python in either measured runtime; independent source+compiler setup timed.
"""
import argparse,json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from scripts.benchmark_verified_alu_sim import CPP,BITS

def main():
    a=argparse.ArgumentParser();a.add_argument('--cases',type=int,default=64);a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    if not 1<=args.cases<=128:raise ValueError('cases')
    root=Path(__file__).resolve().parents[1];src=root/'examples/verified_nested_alu32.glyph'
    rng=random.Random(715);rows=[]
    for i in range(args.cases):
        s=rng.getrandbits(33);x=rng.getrandbits(32)|(i%2<<34);y=rng.getrandbits(32)|(1<<32)|((1-i%2)<<34);n=100_000_000;e=rng.randrange(10_000_000,90_000_000)
        rows.append((s,x,n,1,sum(1<<j for j in BITS),e,y))
    payload=''.join(' '.join(map(str,r))+'\n' for r in rows)
    cpp=CPP.replace('U lo=1,hi=n;while(lo<hi)', 'if(((W(s+d)>>bit)&1)==want)return l+1;U lo=2,hi=n<2?n:2;while(hi<n){U k=bitcount(hi,s,d,bit);if(want?k>0:k<hi)break;lo=hi+1;hi=hi*2<n?hi*2:n;}while(lo<hi)')
    cpp=cpp.split('int main()')[0]+r'''
int main(int argc,char**argv){std::ios::sync_with_stdio(false);std::cin.tie(nullptr);
 if(argc!=2)return 2;bool sequential=std::string(argv[1])=="seq";Case c;U ne,mask;
 while(std::cin>>c.state>>c.in>>c.n>>ne>>mask>>c.event>>c.next){
 if(ne!=1||mask!=((U(1)<<0)|(U(1)<<7)|(U(1)<<15)|(U(1)<<23)|(U(1)<<31)|(U(1)<<32)))return 2;
 auto r=sequential?seq(c):hand(c);std::cout<<r.state;for(auto o:r.o)std::cout<<" "<<o.count<<" "<<o.on<<" "<<o.off;std::cout<<std::endl;}}
'''
    with tempfile.TemporaryDirectory() as d:
        f=Path(d);(f/'x.cpp').write_text(cpp);t=time.perf_counter()
        subprocess.run(['g++','-O3','-std=c++20',str(f/'x.cpp'),'-o',str(f/'x')],check=True,capture_output=True);cpp_compile=(time.perf_counter()-t)*1000
        t=time.perf_counter();subprocess.run([sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--output',str(f/'glyph')],check=True,capture_output=True,cwd=root)
        glyph_compile=(time.perf_counter()-t)*1000
        subprocess.run([sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--output',str(f/'glyph'),'--verify'],check=True,capture_output=True,cwd=root)
        timings={'glyph':[],'hand':[],'seq':[]};reference=None
        for i in range(9):
            for mode in ('glyph','hand') if i%2==0 else ('hand','glyph'):
                cmd=[str(f/'glyph/engine')] if mode=='glyph' else [str(f/'x'),'hand']
                t=time.perf_counter();r=subprocess.run(cmd,input=payload,text=True,capture_output=True,check=True);timings[mode].append((time.perf_counter()-t)*1000)
                if reference is None:reference=r.stdout
                if r.stdout!=reference:raise RuntimeError('compiled/hand mismatch')
        t=time.perf_counter();r=subprocess.run([str(f/'x'),'seq'],input=payload,text=True,capture_output=True,check=True);timings['seq'].append((time.perf_counter()-t)*1000)
        if r.stdout!=reference or len(reference.splitlines())!=len(rows):raise RuntimeError('sequential mismatch')
        med={k:statistics.median(v) for k,v in timings.items()}
        out={'exact':True,'cases':len(rows),'ticks_each':100000000,'observe_bits':BITS,'runtime_ms':timings,'medians_ms':med,'glyph_compile_source_proof_and_c_ms':glyph_compile,'cpp_compile_ms':cpp_compile,'prebuilt_vs_seq':med['seq']/med['glyph'],'prebuilt_vs_hand':med['hand']/med['glyph'],'glyph_cold_vs_prebuilt_seq':med['seq']/(glyph_compile+med['glyph']),'same_lifecycle_cold_ratio':(cpp_compile+med['seq'])/(glyph_compile+med['glyph']),'scope':'standalone compiled executable, identical packed decimal stream, exact final state and six bit counts plus earliest true/false; C++ hand floor-sum strengthened; not generic app or formal machine proof'}
        args.output.write_text(json.dumps(out,indent=2)+'\n');print(out,flush=True)
if __name__=='__main__':main()
