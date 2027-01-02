import base64,json,os,random,statistics,struct,subprocess,sys,tempfile,time
from pathlib import Path
from glyph.verified_trace_session import Runtime,Program,digest
from glyph.verified_resident_trace_cli import runtime_main
root=Path(__file__).resolve().parents[1];src=root/'examples/verified_wide_variable_pulse32.glyph'
rng=random.Random(116);cases=[]
for i in range(16):
    u=(rng.getrandbits(32)|1)|(rng.randrange(2)<<32)|(1<<34);s=rng.getrandbits(33)
    cases.append(dict(mode='runs',state=s,event_capacity=5000,values=[[100_000_000,u]]))
wire=json.dumps(dict(cases=cases),separators=(',',':'))+'\n'
def decode(data,mode):
    return [(c['final_state'],tuple(tuple(e) for e in c['events']) if mode=='json' else tuple(struct.iter_unpack('<IQ',base64.b64decode(c['events_base64'],validate=True)))) for c in data['cases']]
with tempfile.TemporaryDirectory() as td:
    d=Path(td);rt=d/'rt';assert runtime_main(['--output',str(rt)])==0;assert runtime_main(['--output',str(rt),'--verify'])==0;pin=digest((rt/'resident.so').read_bytes())
    with Runtime.from_pinned(rt,pin) as r,Program.from_dag_modular(r,src,'step','pulse',['word.p0.q0']) as p:
        pp=p.export_pinned_plan(d/'plan')
    cmd=[sys.executable,'-m','glyph.verified_trace_session_cli',str(src),'--function','step','--pulse','pulse','--project-field','word.p0.q0','--stream-dir',str(d),'--runtime',str(rt),'--runtime-sha256',pin,'--plan',str(d/'plan'),'--plan-sha256',pp]
    env=dict(os.environ,PYTHONPATH=str(root));procs={};startups={};samples={'json':[],'packed-base64':[]};sizes={};gold=None
    try:
        for mode in samples:
            t=time.perf_counter_ns();p=subprocess.Popen(cmd+['--event-format',mode],env=env,cwd=d,text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL);procs[mode]=p
            assert json.loads(p.stdout.readline())['format']=='glyph.trace-stream-ready.v1';startups[mode]=(time.perf_counter_ns()-t)/1e6
        for i in range(11):
            for mode in samples if i%2==0 else reversed(samples):
                p=procs[mode];t=time.perf_counter_ns();p.stdin.write(wire);p.stdin.flush();line=p.stdout.readline();data=json.loads(line);actual=decode(data,mode)
                ms=(time.perf_counter_ns()-t)/1e6
                if gold is None:gold=actual
                assert actual==gold and all(c['written']==len(z[1]) for c,z in zip(data['cases'],actual))
                samples[mode].append(ms);sizes.setdefault(mode,[]).append(len(line.encode()))
    finally:
        for p in procs.values():
            p.stdin.close();p.wait(timeout=30)
    print(json.dumps(dict(exact=True,ticks=1_600_000_000,events=sum(len(x[1]) for x in gold),input_bytes=len(wire.encode()),startup_ms=startups,median_ms={k:statistics.median(v) for k,v in samples.items()},samples_ms=samples,median_output_bytes={k:statistics.median(v) for k,v in sizes.items()},scope='actual warmed pipe roundtrip including complete client decoding to same event tuples; preinstalled trusted plan and runtime'),indent=2))
