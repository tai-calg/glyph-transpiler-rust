"""Compare fresh source proof (same ABI16, prebuilt runtime) with exact states/events."""
import json,time,statistics,random
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer
ROOT=Path(__file__).resolve().parents[1]/'examples'
rng=random.Random(124)
out={}
with Runtime() as rt:
    rt.load()
    for name,pulse,fields,initial in [('verified_debounce_timer_composite.glyph','deb.pulse',['deb.stable','timer.b31'],123),('verified_mixed_crc_timer_debounce.glyph','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable'],123)]:
        src=ROOT/name
        pats=bytes([1,9,9,9] if name.startswith('verified_debounce') else [3,19,19,19])
        batch=Batch.periodic(8,pats,25_000_000,0);raw=Batch.samples(8,[rng.randrange(32 if name.startswith('verified_debounce') else 64) for _ in range(2000)])
        rows={key:[] for key in ('canonical','direct','dual')}
        ref=None
        for _ in range(7):
            order=list(rows);rng.shuffle(order)
            for mode in order:
                t=time.perf_counter_ns()
                p=Program(rt,src,'step',pulse,fields,'resident') if mode=='canonical' else Program.from_typed_composition(rt,src,'step',pulse,fields,cross_check=mode=='dual')
                with p:
                    prep=(time.perf_counter_ns()-t)/1e6
                    buf=EventBuffer(2001);t=time.perf_counter_ns();z=p.execute_into(initial,batch,buf);warm=(time.perf_counter_ns()-t)/1e6
                    long=(z.final_state,buf.events())
                    z=p.execute_into(initial,raw,buf);ans=(p._plan_bytes,long,(z.final_state,buf.events()))
                    if ref is None:ref=ans
                    assert ans==ref
                    rows[mode].append(dict(prep_ms=prep,proof_ms=p.proof_ms,warm_ms=warm))
        out[name]=dict(samples=rows,median={k:{f:statistics.median(row[f] for row in v) for f in v[0]} for k,v in rows.items()},exact=True)
        print(name,out[name]['median'],flush=True)
print(json.dumps(dict(runtime_build_ms=rt.build_ms,scope='same source/ABI/preinstalled runtime; exact plan bytes, final state, all long and irregular input events; randomized paired order',workloads=out),indent=2))
