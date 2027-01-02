import json,random,statistics,time
from pathlib import Path
from glyph.verified_trace_session import Program,Runtime,Batch,EventBuffer
def run():
    rng=random.Random(128);rows=[];bufs=[];n=8
    for _ in range(n):
        st=rng.getrandbits(55);left=1000000;runs=[]
        while left:
            span=min(left,rng.randrange(1,301));runs.append((span,rng.randrange(64)));left-=span
        rows.append((st,Batch.runs(8,runs)));bufs.append(EventBuffer(len(runs)+1))
    source=Path('examples/verified_mixed_crc_timer_debounce.glyph')
    with Runtime() as rt,Program(rt,source,'step','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable'],'resident') as p:
        def measure(old):
            t=time.perf_counter_ns();result=[]
            for (st,b),buf in zip(rows,bufs):
                z=p.execute_into(st,b,buf)
                ev=tuple((v.tick,v.state) for v in buf._data[:buf._written]) if old else buf.events()
                result.append((z.final_state,ev))
            return (time.perf_counter_ns()-t)/1e6,result
        ref=measure(True)[1];times={'old':[],'new':[]}
        for i in range(15):
            for name in ('old','new')[::(-1 if i%2 else 1)]:
                ms,z=measure(name=='old');assert z==ref;times[name].append(ms)
        print(json.dumps(dict(exact=True,ticks=n*1000000,spans=sum(b.n for _,b in rows),events=sum(len(z[1]) for z in ref),median={k:statistics.median(v) for k,v in times.items()},samples=times),indent=2))
if __name__=='__main__':run()
