#!/usr/bin/env python3
"""Unified cold compiler/CLI and warm executable benchmark on the same inputs."""
import argparse,json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from scripts.benchmark_verified_alu_sim import CPP,BITS
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,_tree,unpack,pack,FORMAT

def main():
    a=argparse.ArgumentParser();a.add_argument('--cases',type=int,default=64);a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    if not 1<=args.cases<=128:raise ValueError('cases')
    root=Path(__file__).resolve().parents[1];src=root/'examples/verified_nested_alu32.glyph'
    p=prepare(parse_compilation_model(src.read_text()),'step');st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves'])
    paths=['.'.join(p.cert['state_leaves'][j]) for j in BITS]
    rng=random.Random(715);rows=[];cases=[]
    for i in range(args.cases):
        s=rng.getrandbits(33);x=rng.getrandbits(32)|(i%2<<34);y=rng.getrandbits(32)|(1<<32)|((1-i%2)<<34);n=100_000_000;e=rng.randrange(10_000_000,90_000_000)
        rows.append((s,x,n,1,sum(1<<j for j in BITS),e,y))
        cases.append({'name':str(i),'ticks':n,'initial_state':unpack(st,s),'initial_input':unpack(it,x),'events':[{'tick':e,'input':unpack(it,y)}],'assertions':[]})
    payload=''.join(' '.join(map(str,r))+'\n' for r in rows)
    config={'format':FORMAT,'observe':paths,'scenarios':cases}
    cpp=CPP.replace('U lo=1,hi=n;while(lo<hi)', 'if(((W(s+d)>>bit)&1)==want)return l+1;U lo=2,hi=n<2?n:2;while(hi<n){U k=bitcount(hi,s,d,bit);if(want?k>0:k<hi)break;lo=hi+1;hi=hi*2<n?hi*2:n;}while(lo<hi)')
    cpp=cpp.split('int main()')[0]+r'''
int main(int argc,char**argv){std::ios::sync_with_stdio(false);std::cin.tie(nullptr);
 if(argc!=2)return 2;bool sequential=std::string(argv[1])=="seq";Case c;U ne,mask;
 while(std::cin>>c.state>>c.in>>c.n>>ne>>mask>>c.event>>c.next){
 if(ne!=1||mask!=((U(1)<<0)|(U(1)<<7)|(U(1)<<15)|(U(1)<<23)|(U(1)<<31)|(U(1)<<32)))return 2;
 auto r=sequential?seq(c):hand(c);std::cout<<r.state;for(auto o:r.o)std::cout<<" "<<o.count<<" "<<o.on<<" "<<o.off;std::cout<<std::endl;}}
'''
    with tempfile.TemporaryDirectory() as d:
        f=Path(d);(f/'x.cpp').write_text(cpp);(f/'config.json').write_text(json.dumps(config))
        t=time.perf_counter();subprocess.run(['g++','-O3','-std=c++20',str(f/'x.cpp'),'-o',str(f/'x')],check=True,capture_output=True);cpp_compile=(time.perf_counter()-t)*1000
        modes=('speed','balanced','size')
        compile_times={k:[] for k in modes};run_times={k:[] for k in (*modes,'hand','seq')};cli=[];generic_outputs=[];bins={}
        for rep in range(3):
            # Alternate order to avoid systematic warming/CPU drift.
            for mode in modes[rep:]+modes[:rep]:
                dest=f/f'{mode}-{rep}';cmd=[sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--output',str(dest),'--optimization',mode]
                t=time.perf_counter();subprocess.run(cmd,check=True,capture_output=True,cwd=root);compile_times[mode].append((time.perf_counter()-t)*1000)
                bins[mode]=dest/'engine'
            result=f/f'cli-{rep}.json';t=time.perf_counter()
            subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(f/'config.json'),'--function','step','--output',str(result)],check=True,capture_output=True,cwd=root)
            wall=(time.perf_counter()-t)*1000;z=json.loads(result.read_text())
            cli.append({'wall_ms':wall,'prepare_ms':z['prepare_ms'],'execution_ms':z['execution_ms'],'build_ms':z['build_ms']})
            flat=[]
            for r in z['scenarios']:
                line=[pack(st,r['last_state'])]
                for k in paths:
                    v=r['observations'][k];line.extend((v['count_true'],-1 if v['first_true'] is None else v['first_true'],-1 if v['first_false'] is None else v['first_false']))
                flat.append(' '.join(map(str,line)))
            generic_outputs.append('\n'.join(flat)+'\n')
        print('builds',compile_times,'generic',cli,flush=True)
        for k in modes:subprocess.run([sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--output',str(bins[k].parent),'--verify'],check=True,capture_output=True,cwd=root)
        reference=generic_outputs[0]
        if any(v!=reference for v in generic_outputs):raise RuntimeError('generic output mismatch')
        order=(*modes,'hand')
        for rep in range(9):
            for mode in order[rep%4:]+order[:rep%4]:
                cmd=[str(bins[mode])] if mode!='hand' else [str(f/'x'),'hand']
                t=time.perf_counter();r=subprocess.run(cmd,input=payload,text=True,capture_output=True,check=True);run_times[mode].append((time.perf_counter()-t)*1000)
                if r.stdout!=reference:raise RuntimeError('standalone mismatch '+mode)
        t=time.perf_counter();r=subprocess.run([str(f/'x'),'seq'],input=payload,text=True,capture_output=True,check=True);run_times['seq'].append((time.perf_counter()-t)*1000)
        if r.stdout!=reference:raise RuntimeError('sequential mismatch')
        med={k:statistics.median(v) for k,v in run_times.items()};bmed={k:statistics.median(v) for k,v in compile_times.items()};generic=statistics.median(x['wall_ms'] for x in cli)
        out={'exact':True,'cases':len(rows),'ticks_each':100000000,'observations':paths,'glyph_compile_ms':compile_times,'glyph_compile_median_ms':bmed,'cpp_compile_ms':cpp_compile,'runtime_ms':run_times,'runtime_median_ms':med,'generic_cold_ms':cli,'generic_cold_median_ms':generic,'generic_cold_vs_prebuilt_seq':med['seq']/generic,'compiled_cold_vs_prebuilt_seq':{k:med['seq']/(bmed[k]+med[k]) for k in modes},'prebuilt_vs_seq':{k:med['seq']/med[k] for k in modes},'prebuilt_vs_hand':{k:med['hand']/med[k] for k in modes},'scope':'same independent 64-case comparison, complete generic typed output and standalone stream results equal; 3 fresh builds each, 9 prebuilt runs, 1 sequential baseline; no generic application or machine-code proof claim'}
        args.output.write_text(json.dumps(out,indent=2)+'\n');print(out,flush=True)
if __name__=='__main__':main()
