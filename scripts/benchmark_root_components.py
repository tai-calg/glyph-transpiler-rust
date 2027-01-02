import time,json,statistics,random
from pathlib import Path
from glyph.verified_trace_session import Program,Runtime,Batch,EventBuffer
ROOT=Path(__file__).resolve().parents[1]/'examples'
rng=random.Random(130)
rows={}
with Runtime() as rt:
    rt.load()
    for name,pulse,fields,pat in [
        ('verified_debounce_timer_composite.glyph','deb.pulse',['deb.stable','timer.b31'],[1,9,9,9]),
        ('verified_mixed_crc_timer_debounce.glyph','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable'],[3,19,19,19])]:
        src=ROOT/name;b=Batch.periodic(8,bytes(pat),25000000,0)
        times={k:[] for k in ('canonical','typed','roots','roots_dual')};ref=None
        for i in range(9):
            order=list(times);rng.shuffle(order)
            for mode in order:
                t=time.perf_counter_ns()
                p=Program(rt,src,'step',pulse,fields,'resident') if mode=='canonical' else Program.from_typed_composition(rt,src,'step',pulse,fields,cross_check=False) if mode=='typed' else Program.from_root_components(rt,src,'step',pulse,fields,cross_check=mode=='roots_dual')
                with p:
                    prep=(time.perf_counter_ns()-t)/1e6;buf=EventBuffer(10);z=p.execute_into(123,b,buf);current=(p._plan_bytes,z.final_state,buf.events())
                    if ref is None:ref=current
                    assert current==ref
                    times[mode].append(dict(prep_ms=prep,proof_ms=p.proof_ms))
        rows[name]=dict(median={k:{f:statistics.median(v[f] for v in vals) for f in vals[0]} for k,vals in times.items()},samples=times,exact=True)
        print(name,rows[name]['median'],flush=True)
print(json.dumps(rows,indent=2))
