"""Compare previous per-block ABI with one-call resident native composition.
Same validated input and exact final/all observed data, same prepared source.
"""
import argparse,json,random,statistics,subprocess,tempfile,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,pack
from glyph.verified_bit_blocks import FORMAT,parse_blocks,initial,merge,compiled_work_bound,MAX_NATIVE_WORK,run_blocks
from glyph.verified_bit_block_native import CompiledBlockSession
from glyph.verified_bit_compiled import CompiledBitSession
from glyph.verified_bit_periodic_compiled import CompiledPeriodicSession
from scripts.benchmark_verified_bit_blocks import cpp,BITS

def gen(p,profile):
    rnd=random.Random(6204 if profile=='long' else 6310);rows=[];payload=[]
    names=['.'.join(p.cert['state_leaves'][j]) for j in BITS]
    cases=16 if profile=='long' else 8
    for i in range(cases):
        s=rnd.getrandbits(47);blocks=[];nb=4 if profile=='long' else 128;line=[s,nb];n=100000000-i
        lengths=(n//4,n//3,n//5,n-n//4-n//3-n//5) if profile=='long' else [rnd.randrange(7,23) for _ in range(nb)]
        for j,m in enumerate(lengths):
            if j%2==0:
                u=[rnd.getrandbits(41) for _ in range(7+i%5+j if profile=='long' else 3)]
                blocks.append(dict(kind='periodic',ticks=m,period=[dict(ticks=1,input_bits=v) for v in u]));line.extend((1,m,len(u),*u))
            else:
                u=rnd.getrandbits(41);es=[[t,rnd.getrandbits(41)] for t in sorted(rnd.sample(range(1,m),9+i%5 if profile=='long' else 3))]
                blocks.append(dict(kind='events',ticks=m,initial_input_bits=u,events=es));line.extend((0,m,len(es),u,*(v for e in es for v in e)))
        rows.append(dict(name=str(i),initial_state_bits=s,blocks=blocks,assertions=[]));payload.append(' '.join(map(str,line)))
    return {'format':FORMAT,'observe':names,'scenarios':rows},'\n'.join(payload)+'\n'

def prev(p,conf,es,ps):
    st,names,bits,paths,items=parse_blocks(p,conf);rows=[];left=MAX_NATIVE_WORK
    for name,state,n,schedule,checks in items:
        stats=initial(state,bits);offset=0
        for kind,length,arg,events in schedule:
            before=state;session=es if kind=='events' else ps
            left-=compiled_work_bound(session,kind,length,arg,events)
            if left<0:raise ValueError('budget')
            state,part=session.run(state,arg,length,events,bits) if kind=='events' else session.run(state,length,arg,bits)
            merge(stats,part,before,offset);offset+=length
        rows.append((state,stats))
    return rows

def lines(rows,bits):
    v=[]
    for s,stats in rows:
        line=[s]
        for j in bits:
            o=stats[j];line.extend((o['count_true'],-1 if o['first_true'] is None else o['first_true'],-1 if o['first_false'] is None else o['first_false']))
        v.append(' '.join(map(str,line)))
    return '\n'.join(v)+'\n'

def main():
    a=argparse.ArgumentParser();a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    p=prepare(parse_compilation_model(Path('examples/verified_mixed_alu_queue.glyph').read_text()),'step')
    results={}
    with tempfile.TemporaryDirectory() as d:
        f=Path(d);(f/'x.cpp').write_text(cpp());subprocess.run(['g++','-O3','-std=c++20',str(f/'x.cpp'),'-o',str(f/'x')],check=True,capture_output=True)
        t=time.perf_counter()
        with CompiledBitSession(p) as es,CompiledPeriodicSession(p) as ps:
            old_build=(time.perf_counter()-t)*1000;t=time.perf_counter()
            with CompiledBlockSession(p) as native:
                new_build=(time.perf_counter()-t)*1000
                for profile in ('long','dense'):
                    conf,payload=gen(p,profile);st,names,bits,_,_=parse_blocks(p,conf);times={k:[] for k in ('old','native','hand')};expected=None
                    def new():
                        r=native.run(conf)
                        return [(pack(st,row['last_state']),{j:row['observations'][k] for j,k in zip(bits,names)}) for row in r['scenarios']]
                    for i in range(9):
                        modes=('old','native','hand')
                        for mode in modes[i%3:]+modes[:i%3]:
                            t=time.perf_counter()
                            if mode=='old':rows=prev(p,conf,es,ps);out=lines(rows,bits)
                            elif mode=='native':rows=new();out=lines(rows,bits)
                            else:out=subprocess.run([str(f/'x'),'hand'],input=payload,text=True,capture_output=True,check=True).stdout
                            times[mode].append((time.perf_counter()-t)*1000)
                            if expected is None:expected=out
                            assert out==expected
                    med={k:statistics.median(v) for k,v in times.items()};results[profile]=dict(cases=len(conf['scenarios']),blocks=sum(len(s['blocks']) for s in conf['scenarios']),times_ms=times,medians_ms=med,old_vs_native=med['old']/med['native'],hand_vs_native=med['hand']/med['native'])
                    print(profile,results[profile],flush=True)
    args.output.write_text(json.dumps(dict(exact=True,old_build_ms=old_build,new_build_ms=new_build,profiles=results),indent=2)+'\n')
if __name__=='__main__':main()
