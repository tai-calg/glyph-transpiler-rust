#!/usr/bin/env python3
"""Prebuilt periodic standalone vs strong independent C++ same decimal stream."""
import argparse,json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from scripts.benchmark_verified_bit_periodic import CPP
from scripts.benchmark_verified_alu_sim import BITS
def main():
    a=argparse.ArgumentParser();a.add_argument('--cases',type=int,default=64);a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    if not 1<=args.cases<=128:raise ValueError('cases')
    root=Path(__file__).resolve().parents[1];src=root/'examples/verified_nested_alu32.glyph';rng=random.Random(781);rows=[];mask=sum(1<<j for j in BITS)
    for i in range(args.cases):
        s=rng.getrandbits(33);n=100_000_000-i;length=7+i%13;pattern=[rng.getrandbits(35) for _ in range(length)];rows.append((s,n,length,mask,*pattern))
    payload=''.join(' '.join(map(str,r))+'\n' for r in rows)
    cpp=CPP.replace('U s,n,k,u;','U s,n,k,u,mask;').replace('std::cin>>s>>n>>k','std::cin>>s>>n>>k>>mask').replace('if(!k||k>4096)return 2;','if(!k||k>4096||mask!=UINT64_C('+str(mask)+'))return 2;')
    # Strengthen handwritten search and avoid computing later-phase first hits
    # when an earlier observed phase already proves the global earliest hit.
    cpp=cpp.replace('U lo=1,hi=n-1;while(lo<hi)', 'U lo=1,hi=n>1?1:0;while(hi<n-1){U k=ones(hi+1,s,d,j);if(want?k>0:k<hi+1)break;lo=hi+1;hi=hi*2+1<n?hi*2+1:n-1;}while(lo<hi)')
    cpp=cpp.replace('auto a=first(q,s+offset,D,bit,c,true),b=first(q,s+offset,D,bit,c,false);','auto a=o.on<0||U(o.on)>i+1?first(q,s+offset,D,bit,c,true):-1,b=o.off<0||U(o.off)>i+1?first(q,s+offset,D,bit,c,false):-1;')
    with tempfile.TemporaryDirectory() as d:
        f=Path(d);(f/'x.cpp').write_text(cpp);t=time.perf_counter();subprocess.run(['g++','-O3','-std=c++20',str(f/'x.cpp'),'-o',str(f/'x')],check=True,capture_output=True);cpp_build=(time.perf_counter()-t)*1000
        builds=[];binary=None
        for k in range(3):
            dest=f/f'g-{k}';t=time.perf_counter()
            subprocess.run([sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--output',str(dest),'--periodic','--optimization','size'],check=True,capture_output=True,cwd=root);builds.append((time.perf_counter()-t)*1000);binary=dest/'engine'
        subprocess.run([sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--output',str(binary.parent),'--verify'],check=True,capture_output=True,cwd=root)
        times={'glyph':[],'hand':[],'seq':[]};ref=None
        for rep in range(9):
            for mode in ('glyph','hand') if rep%2==0 else ('hand','glyph'):
                cmd=[str(binary)] if mode=='glyph' else [str(f/'x'),'hand']
                t=time.perf_counter();r=subprocess.run(cmd,input=payload,text=True,capture_output=True,check=True);times[mode].append((time.perf_counter()-t)*1000)
                if ref is None:ref=r.stdout
                if r.stdout!=ref:raise RuntimeError('periodic compiled/hand mismatch')
        print('builds',builds,'prebuilt',times,flush=True)
        t=time.perf_counter();r=subprocess.run([str(f/'x'),'seq'],input=payload,text=True,capture_output=True,check=True);times['seq'].append((time.perf_counter()-t)*1000)
        if r.stdout!=ref:raise RuntimeError('periodic compiled/seq mismatch')
    med={k:statistics.median(v) for k,v in times.items()};b=statistics.median(builds)
    out={'exact':True,'cases':len(rows),'period_range':[min(r[2] for r in rows),max(r[2] for r in rows)],'observe_bits':BITS,'runtime_ms':times,'runtime_median_ms':med,'glyph_compile_ms':builds,'glyph_compile_median_ms':b,'cpp_build_ms':cpp_build,'prebuilt_vs_seq':med['seq']/med['glyph'],'prebuilt_vs_hand':med['hand']/med['glyph'],'cold_vs_prebuilt_seq':med['seq']/(b+med['glyph']),'scope':'prebuilt periodic native and C++ -O3 same decimal stream, byte exact all six observations/final; 3 builds, 9 runs alternating, one seq; no generic app/machine proof claim'}
    args.output.write_text(json.dumps(out,indent=2)+'\n');print(out,flush=True)
if __name__=='__main__':main()
