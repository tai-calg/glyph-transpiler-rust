"""End-to-end lossless output formats on actual independent replay workloads."""
import base64,json,struct,zlib,time,random,statistics
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program
from glyph.verified_trace_session_cli import run_manifest
from benchmark_cold_mixed_rust_cpp import make_manifest
def decode(c):
    if 'events' in c:ev=tuple(tuple(r) for r in c['events'])
    else:
        raw=base64.b64decode(c['events_base64'],validate=True)
        if c['event_encoding']=='little-endian-u32-u64-zlib-v1':raw=zlib.decompress(raw)
        assert len(raw)==12*c['written']
        ev=tuple(struct.iter_unpack('<IQ',raw))
    assert len(ev)==c['written']
    return c['final_state'],ev
def run():
    root=Path(__file__).resolve().parents[1];src=root/'examples/verified_mixed_crc_timer_debounce.glyph';rng=random.Random(132);out={}
    with Runtime() as rt,Program(rt,src,'step','control.deb.pulse',['crc.b15','control.timer.b31','control.deb.stable'],'resident') as p:
        for name,horizon,count,frag in [('sparse64',100000000,64,False),('fragmented8',1000000,8,True)]:
            obj=json.loads(make_manifest(rng,horizon,count,frag))
            for c in obj['cases']:
                c['mode']='packed-runs-zlib-base64';c['data']=base64.b64encode(zlib.compress(base64.b64decode(c['data']))).decode()
            manifest=json.dumps(obj,separators=(',',':')).encode()
            times={k:[] for k in ('json','packed-base64','packed-zlib-base64')};gold=None
            for i in range(15):
                modes=list(times);rng.shuffle(modes)
                for mode in modes:
                    t=time.perf_counter_ns();data=run_manifest(p,json.loads(manifest),root,False,mode)
                    payload=json.dumps(data,separators=(',',':')).encode();server_ms=(time.perf_counter_ns()-t)/1e6
                    t=time.perf_counter_ns();decoded=tuple(decode(c)for c in json.loads(payload)['cases']);client_ms=(time.perf_counter_ns()-t)/1e6
                    if gold is None:gold=decoded
                    assert decoded==gold
                    times[mode].append(dict(server_ms=server_ms,client_ms=client_ms,total_ms=server_ms+client_ms,bytes=len(payload)))
            out[name]=dict(total_ticks=count*horizon,events=sum(len(r[1])for r in gold),input_bytes=len(manifest),medians={k:{f:statistics.median(v[f]for v in vals)for f in vals[0]}for k,vals in times.items()},samples=times,exact=True)
            print(name,out[name]['medians'],flush=True)
    print(json.dumps(out,indent=2))
if __name__=='__main__':run()
