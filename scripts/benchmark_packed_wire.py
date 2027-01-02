"""Paired native-padded vs direct portable runs, identical outputs and wire."""
import base64,json,zlib,random,statistics,time
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,EventBuffer
from glyph.verified_trace_session_cli import parse_case
from benchmark_cold_mixed_rust_cpp import make_manifest
def run():
    root=Path(__file__).resolve().parents[1];src=root/'examples/verified_mixed_crc_timer_debounce.glyph';rng=random.Random(131)
    out={}
    with Runtime() as rt,Program(rt,src,'step','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable'],'resident') as p:
        for name,horizon,count,frag in [('sparse64',100000000,64,False),('fragmented8',1000000,8,True)]:
            raw=make_manifest(rng,horizon,count,frag);obj=json.loads(raw)
            for c in obj['cases']:
                c['mode']='packed-runs-zlib-base64';c['data']=base64.b64encode(zlib.compress(base64.b64decode(c['data']))).decode()
            packed=json.dumps(obj,separators=(',',':')).encode()
            times={k:[] for k in ('raw_repack','raw_direct','zlib_repack','zlib_direct')};gold=None
            for i in range(15):
                order=list(times);rng.shuffle(order)
                for mode in order:
                    blob=packed if mode.startswith('zlib') else raw
                    t=time.perf_counter_ns();rows=[parse_case(c,p.sample_bits,root,direct_wire=mode.endswith('direct')) for c in json.loads(blob)['cases']]
                    input_ms=(time.perf_counter_ns()-t)/1e6;t=time.perf_counter_ns();result=[]
                    for state,b,cap in rows:
                        buf=EventBuffer(cap);z=p.execute_into(state,b,buf);result.append((z.final_state,buf.events()))
                    execution_ms=(time.perf_counter_ns()-t)/1e6;t=time.perf_counter_ns();data=json.dumps(result,separators=(',',':')).encode()
                    serialize_ms=(time.perf_counter_ns()-t)/1e6
                    if gold is None:gold=data
                    assert data==gold
                    times[mode].append(dict(input_ms=input_ms,execute_output_ms=execution_ms,serialize_ms=serialize_ms,total_ms=input_ms+execution_ms+serialize_ms,internal_bytes=sum(len(b.data)for _,b,_ in rows)))
            out[name]=dict(wire_bytes={'raw':len(raw),'zlib':len(packed)},output_bytes=len(gold),cases=count,total_ticks=count*horizon,events=sum(len(r[1])for r in json.loads(gold)),medians={k:{f:statistics.median(v[f]for v in vals)for f in vals[0]}for k,vals in times.items()},samples=times,exact=True)
            print(name,out[name]['medians'],flush=True)
    print(json.dumps(out,indent=2))
if __name__=='__main__':run()
