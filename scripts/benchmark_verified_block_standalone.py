"""Standalone native mixed-block artifact vs two independent C++ sequential
routes and hand analytical route, same input schedule and full observations."""
import argparse,json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,pack
from glyph.verified_bit_blocks import FORMAT,parse_blocks
from scripts.benchmark_verified_bit_blocks import cpp,BITS
def main():
    a=argparse.ArgumentParser();a.add_argument('--cases',type=int,default=32);a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    src=Path('examples/verified_mixed_alu_queue.glyph').resolve();p=prepare(parse_compilation_model(src.read_text()),'step');names=['.'.join(p.cert['state_leaves'][j]) for j in BITS];rng=random.Random(6204)
    rows=[];hand=[]
    for i in range(args.cases):
        s=rng.getrandbits(47);blocks=[];line=[s,4];n=100000000-i
        for j,m in enumerate((n//4,n//3,n//5,n-n//4-n//3-n//5)):
            if j%2==0:
                u=[rng.getrandbits(41) for _ in range(7+i%5+j)]
                blocks.append(dict(kind='periodic',ticks=m,period=[dict(ticks=1,input_bits=v) for v in u]));line.extend((1,m,len(u),*u))
            else:
                u=rng.getrandbits(41);es=[[t,rng.getrandbits(41)] for t in sorted(rng.sample(range(1,m),9+i%5))]
                blocks.append(dict(kind='events',ticks=m,initial_input_bits=u,events=es));line.extend((0,m,len(es),u,*(v for e in es for v in e)))
        rows.append(dict(name=str(i),initial_state_bits=s,blocks=blocks,assertions=[]));hand.append(' '.join(map(str,line)))
    cfg=dict(format=FORMAT,observe=names,scenarios=rows);st,_,bits,_,items=parse_blocks(p,cfg);native=[]
    for name,s,n,blocks,checks in items:
        words=[]
        for kind,length,arg,es in blocks:
            if kind=='events':words.extend((0,length,arg,len(es),*(v for e in es for v in e)))
            else:words.extend((1,length,0,len(arg),*arg))
        native.append(' '.join(map(str,(s,sum(1<<j for j in bits),len(words),*words))))
    native='\n'.join(native)+'\n';hand='\n'.join(hand)+'\n'
    with tempfile.TemporaryDirectory() as d:
        f=Path(d);(f/'x.cpp').write_text(cpp());(f/'cfg.json').write_text(json.dumps(cfg,separators=(',',':')))
        t=time.perf_counter();subprocess.run(['g++','-O3','-std=c++20',str(f/'x.cpp'),'-o',str(f/'x')],check=True,capture_output=True);cb=(time.perf_counter()-t)*1000
        builds=[];cold=[];ref=None
        for i in range(3):
            dest=f/f'g{i}';t=time.perf_counter();subprocess.run([sys.executable,'-m','glyph.verified_bit_block_compile_cli',str(src),'--function','step','--output',str(dest),'--optimization','size'],check=True,capture_output=True);builds.append((time.perf_counter()-t)*1000)
            out=f/f'auto{i}.json';t=time.perf_counter();subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(f/'cfg.json'),'--function','step','--output',str(out)],check=True,capture_output=True)
            wall=(time.perf_counter()-t)*1000;z=json.loads(out.read_text());actual=[]
            for r in z['scenarios']:
                line=[pack(st,r['last_state'])]
                for k in names:
                    o=r['observations'][k];line.extend((o['count_true'],-1 if o['first_true'] is None else o['first_true'],-1 if o['first_false'] is None else o['first_false']))
                actual.append(' '.join(map(str,line)))
            actual='\n'.join(actual)+'\n'
            if ref is None:ref=actual
            assert actual==ref;cold.append(dict(wall_ms=wall,prepare_ms=z['prepare_ms'],execution_ms=z['execution_ms']))
            print('cold',builds,cold,flush=True)
        subprocess.run([sys.executable,'-m','glyph.verified_bit_block_compile_cli',str(src),'--function','step','--output',str(dest),'--verify'],check=True,capture_output=True)
        times={k:[] for k in ('glyph','hand','split','fused')}
        for i in range(9):
            for mode in (('glyph','hand') if i%2==0 else ('hand','glyph')):
                cmd=[str(dest/'engine')] if mode=='glyph' else [str(f/'x'),mode];t=time.perf_counter()
                r=subprocess.run(cmd,input=native if mode=='glyph' else hand,text=True,capture_output=True,check=True);times[mode].append((time.perf_counter()-t)*1000);assert r.stdout==ref
        print('prebuilt',times,flush=True)
        for mode in ('split','fused'):
            t=time.perf_counter();r=subprocess.run([str(f/'x'),mode],input=hand,text=True,capture_output=True,check=True);times[mode].append((time.perf_counter()-t)*1000);assert r.stdout==ref;print(mode,times[mode],flush=True)
    med={k:statistics.median(v) for k,v in times.items()};seq=min(med['split'],med['fused']);bm=statistics.median(builds);cm=statistics.median(v['wall_ms'] for v in cold)
    result=dict(exact=True,cases=len(rows),blocks=4*len(rows),ticks_per_case=100000000,observed_bits=BITS,native_input_bytes=len(native),hand_input_bytes=len(hand),artifact_build_ms=builds,cpp_build_ms=cb,cold=cold,cold_median_ms=cm,run_ms=times,run_medians_ms=med,prebuilt_vs_seq=seq/med['glyph'],build_vs_seq=seq/(bm+med['glyph']),cold_vs_seq=seq/cm,hand_vs_native=med['hand']/med['glyph'])
    args.output.write_text(json.dumps(result,indent=2)+'\n');print(result,flush=True)
if __name__=='__main__':main()
