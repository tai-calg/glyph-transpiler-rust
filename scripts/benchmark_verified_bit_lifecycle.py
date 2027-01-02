"""Cold execution crossover for source-prepared packed events, not correctness policy."""
import json,random,statistics,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,run,PACKED_FORMAT
def main():
    rows=[]
    for model in ('verified_mixed_alu_queue','verified_transaction_queue'):
        p=prepare(parse_compilation_model(Path('examples',model+'.glyph').read_text()),'step')
        sw,iw=p.cert['state_width'],p.cert['input_width']
        for ne in (128,512,1024,2048,4096):
            rng=random.Random(6100+ne);ss=[]
            for i in range(4):
                s,u=rng.getrandbits(sw),rng.getrandbits(iw)
                es=[[2*t+1,rng.getrandbits(iw)] for t in range(ne)]
                ss.append(dict(name=str(i),ticks=2*ne+1,initial_state_bits=s,initial_input_bits=u,events=es,assertions=[]))
            c={'format':PACKED_FORMAT,'observe':['.'.join(x) for x in p.cert['state_leaves']],'scenarios':ss}
            times={'reference':[],'compiled':[]};ref=None
            for i in range(3):
                for mode in (('reference','compiled') if i%2==0 else ('compiled','reference')):
                    t=time.perf_counter();z=run(p,c,executor=mode);wall=(time.perf_counter()-t)*1000
                    if ref is None:ref=z['scenarios']
                    assert z['scenarios']==ref
                    times[mode].append({'wall_ms':wall,'build_ms':z['build_ms'],'execution_ms':z['execution_ms']})
            row=dict(model=model,cases=4,events=ne*4,finite_bits=sum(len(x) for x in p.orbits),times=times,medians={k:statistics.median(x['wall_ms'] for x in v) for k,v in times.items()})
            rows.append(row);print(row['model'],row['events'],row['finite_bits'],row['medians'],flush=True)
    Path('docs/research/recovered-bit-crossover-v61.json').write_text(json.dumps(rows,indent=2)+'\n')
if __name__=='__main__':main()
