#!/usr/bin/env python3
"""Cold installed-style glyph-sim vs prebuilt C++ exact identical batch.
64 distinct 100M-clock case inputs, same six bit counts/first hit/miss.
Reference and native dispatch also compared with forced, same source plan.
"""
import argparse,json,random,subprocess,sys,tempfile,time,statistics
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,run,_tree,unpack,pack,FORMAT
from scripts.benchmark_verified_alu_sim import CPP,BITS

def main():
    a=argparse.ArgumentParser();a.add_argument('--cases',type=int,default=64);a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    if not 1<=args.cases<=128:raise ValueError('case range')
    root=Path(__file__).resolve().parents[1];src=root/'examples/verified_nested_alu32.glyph';text=src.read_text()
    p=prepare(parse_compilation_model(text),'step')
    st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);paths=['.'.join(p.cert['state_leaves'][j]) for j in BITS]
    rng=random.Random(715);rows=[];ss=[]
    for i in range(args.cases):
        s=rng.getrandbits(33);x=rng.getrandbits(32)|(i%2<<34);y=rng.getrandbits(32)|(1<<32)|((1-i%2)<<34);n=100_000_000;e=rng.randrange(10_000_000,90_000_000)
        rows.append((s,x,n,e,y))
        ss.append({'name':str(i),'ticks':n,'initial_state':unpack(st,s),'initial_input':unpack(it,x),'events':[{'tick':e,'input':unpack(it,y)}],'assertions':[]})
    cfg={'format':FORMAT,'observe':paths,'scenarios':ss}
    def flatten(o):
        out=[pack(st,o['last_state'])]
        for j in paths:
            r=o['observations'][j];out.extend([r['count_true'],-1 if r['first_true'] is None else r['first_true'],-1 if r['first_false'] is None else r['first_false']])
        return out
    with tempfile.TemporaryDirectory() as d:
        f=Path(d);(f/'scenarios.json').write_text(json.dumps(cfg))
        # Independently written hand baseline strengthened with early/exponential
        # first-hit brackets; no change in its independent floor-sum formula.
        cpp=CPP.replace('U lo=1,hi=n;while(lo<hi)', 'if(((W(s+d)>>bit)&1)==want)return l+1;U lo=2,hi=n<2?n:2;while(hi<n){U k=bitcount(hi,s,d,bit);if(want?k>0:k<hi)break;lo=hi+1;hi=hi*2<n?hi*2:n;}while(lo<hi)')
        (f/'x.cpp').write_text(cpp);t=time.perf_counter();subprocess.run(['g++','-O3','-std=c++20',str(f/'x.cpp'),'-o',str(f/'x')],check=True);cpp_compile=(time.perf_counter()-t)*1000
        times={};observed={};native_routes={}
        for mode in ('reference','native','auto'):
            cold=[]
            for rep in range(3):
                out=f/f'{mode}-{rep}.json';t=time.perf_counter()
                subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(f/'scenarios.json'),'--function','step','--output',str(out),'--bit-executor',mode],check=True,capture_output=True,cwd=root)
                wall=(time.perf_counter()-t)*1000;z=json.loads(out.read_text());cold.append({'wall_ms':wall,'prepare_ms':z['prepare_ms'],'build_ms':z['build_ms'],'execution_ms':z['execution_ms'],'native':z['selected_engines']['native_modular']})
                actual=[flatten(r) for r in z['scenarios']]
                if observed and actual!=next(iter(observed.values())):raise RuntimeError('Glyph mode mismatch')
                observed[mode]=actual;native_routes[mode]=z['selected_engines']
            times[mode]=cold
            print(mode,cold,flush=True)
        # Same input payload from memory for each compiled process; include all
        # stdout construction/transfer. Source proof/build/file output counted
        # in Glyph wall time, so not biased towards Glyph.
        for mode in ('hand','seq'):
            u=''.join(mode+' '+' '.join(map(str,r))+'\n' for r in rows);t=time.perf_counter()
            q=subprocess.run([str(f/'x')],input=u,text=True,capture_output=True,check=True);wall=(time.perf_counter()-t)*1000
            a=[x.split() for x in q.stdout.splitlines()]
            if [list(map(int,r[:-1])) for r in a]!=observed['auto']:raise RuntimeError('independent C++ mismatch '+mode)
            times[mode]={'wall_ms':wall,'kernel_sum_ms':sum(float(r[-1]) for r in a),'kernel_median_ms':statistics.median(float(r[-1]) for r in a)}
            print(mode,times[mode],flush=True)
    median={k:statistics.median(x['wall_ms'] for x in times[k]) for k in ('reference','native','auto')}
    out={'exact':True,'cases':len(rows),'ticks_each':100_000_000,'observations':paths,'cold_times':times,'glyph_cold_median_ms':median,'cpp_build_ms':cpp_compile,'cold_auto_vs_prebuilt_cpp':times['seq']['wall_ms']/median['auto'],'cold_reference_vs_prebuilt_cpp':times['seq']['wall_ms']/median['reference'],'cold_native_vs_prebuilt_cpp':times['seq']['wall_ms']/median['native'],'cold_auto_vs_hand':times['hand']['wall_ms']/median['auto'],'routes':native_routes,'scope':'fresh CLI, independent C++ sequential and closed form, not whole app; file input/output included only for Glyph'}
    args.output.write_text(json.dumps(out,indent=2)+'\n');print('RESULT',out['cold_auto_vs_prebuilt_cpp'],flush=True)
if __name__=='__main__':main()
