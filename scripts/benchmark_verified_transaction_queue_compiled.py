#!/usr/bin/env python3
"""Identical packed stream for compiled arbitrary finite state and C++ baseline."""
import argparse,json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from scripts.benchmark_verified_transaction_queue import CPP
def main():
    a=argparse.ArgumentParser();a.add_argument('--cases',type=int,default=64);a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    if not 1<=args.cases<=128:raise ValueError('cases')
    root=Path(__file__).resolve().parents[1];src=root/'examples/verified_transaction_queue.glyph';rng=random.Random(1944);rows=[]
    for i in range(args.cases):
        s=rng.randrange(128);n=100000000-i;L=7+i%13;pat=[rng.randrange(4) for _ in range(L)]
        if i%5==0:pat[rng.randrange(L)]|=4
        rows.append((s,n,L,127,*pat))
    payload=''.join(' '.join(map(str,r))+'\n' for r in rows)
    cpp=CPP.replace('U n,k;','U n,k,mask;').replace('std::cin>>s>>n>>k','std::cin>>s>>n>>k>>mask').replace('if(!k||k>4096)return 2;','if(!k||k>4096||mask!=127)return 2;')
    with tempfile.TemporaryDirectory() as d:
        f=Path(d);(f/'x.cpp').write_text(cpp);t=time.perf_counter();subprocess.run(['g++','-O3','-std=c++20',str(f/'x.cpp'),'-o',str(f/'x')],check=True,capture_output=True);cpp_build=(time.perf_counter()-t)*1000
        build=[];binary=None
        for i in range(3):
            dest=f/f'g-{i}';t=time.perf_counter();subprocess.run([sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--output',str(dest),'--periodic','--optimization','size'],check=True,capture_output=True,cwd=root);build.append((time.perf_counter()-t)*1000);binary=dest/'engine'
        subprocess.run([sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--output',str(binary.parent),'--verify'],check=True,capture_output=True,cwd=root)
        times={'glyph':[],'hand':[],'seq':[]};ref=None
        for i in range(9):
            for mode in ('glyph','hand') if i%2==0 else ('hand','glyph'):
                cmd=[str(binary)] if mode=='glyph' else [str(f/'x'),'hand']
                t=time.perf_counter();r=subprocess.run(cmd,input=payload,text=True,capture_output=True,check=True);times[mode].append((time.perf_counter()-t)*1000)
                if ref is None:ref=r.stdout
                if r.stdout!=ref:raise RuntimeError('queue standalone/hand mismatch')
        print('build',build,'warm',times,flush=True)
        t=time.perf_counter();r=subprocess.run([str(f/'x'),'seq'],input=payload,text=True,capture_output=True,check=True);times['seq'].append((time.perf_counter()-t)*1000)
        if r.stdout!=ref:raise RuntimeError('queue standalone sequential mismatch')
    med={k:statistics.median(v) for k,v in times.items()};b=statistics.median(build)
    out={'exact':True,'cases':len(rows),'runtime_ms':times,'runtime_median_ms':med,'glyph_compile_ms':build,'glyph_compile_median_ms':b,'cpp_compile_ms':cpp_build,'warm_vs_seq':med['seq']/med['glyph'],'warm_vs_hand':med['hand']/med['glyph'],'cold_vs_prebuilt_seq':med['seq']/(b+med['glyph']),'scope':'non-arithmetic software queue complete transition table, same packed input and output bytes, all 7 Boolean state bits, 3 builds, 9 runs, 1 sequential; no general app/machine proof claim'}
    args.output.write_text(json.dumps(out,indent=2)+'\n');print(out,flush=True)
if __name__=='__main__':main()
