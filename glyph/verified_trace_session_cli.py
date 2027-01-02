"""Run a manifest of trace workloads through one source-certified session."""
import argparse,contextlib,json,os,sys,tempfile,time,subprocess
from pathlib import Path
from .verified_trace_session import Runtime,Program,Batch,EventBuffer,MAX_TICKS,checked_int
from .verified_cli_json import strict_json

def exact_keys(case,keys):
    if set(case)!=set(keys):raise ValueError('manifest case keys')
def parse_case(case,bits,folder,*,direct_wire=False):
    if type(case) is not dict:raise ValueError('manifest case')
    mode=case.get('mode')
    common=['mode','state','event_capacity']
    if mode=='runs':
        exact_keys(case,common+['values']);batch=Batch.runs(bits,case['values'])
    elif mode in ('packed-runs-base64','packed-runs-zlib-base64'):
        import base64,zlib
        exact_keys(case,common+['data'])
        if type(case['data']) is not str:raise ValueError('packed run encoding')
        data=base64.b64decode(case['data'],validate=True)
        limit=64*1024**2
        if mode=='packed-runs-zlib-base64':
            dec=zlib.decompressobj()
            try:data=dec.decompress(data,limit+1)
            except zlib.error as e:raise ValueError('invalid packed run compression') from e
            if len(data)>limit or dec.unconsumed_tail or not dec.eof or dec.unused_data:raise ValueError('packed run decompression limit or trailing data')
        if len(data)>limit:raise ValueError('packed run size')
        batch=(Batch.packed_wire_runs if direct_wire else Batch.packed_runs)(bits,data)
    elif mode=='samples':
        exact_keys(case,common+['values']);batch=Batch.samples(bits,case['values'])
    elif mode=='periodic':
        exact_keys(case,common+['values','repeats','tail']);b=Batch.samples(bits,case['values'])
        batch=Batch.periodic(bits,b.data,case['repeats'],case['tail'])
    elif mode=='raw-file':
        exact_keys(case,common+['file'])
        name=case['file']
        if type(name) is not str:raise ValueError('raw file path')
        p=(folder/name).resolve()
        if not p.is_relative_to(folder) or Path(name).is_absolute():raise ValueError('raw file must be inside manifest directory')
        limit=min(MAX_TICKS*(bits//8),512*1024**2)
        if p.stat().st_size>limit:raise ValueError('raw file size')
        raw=p.read_bytes()
        if len(raw)>limit:raise ValueError('raw file size')
        batch=Batch.raw(bits,raw)
    else:raise ValueError('manifest mode')
    cap=checked_int(case['event_capacity'],2_000_000,'CLI event capacity')
    return case['state'],batch,cap

def write(path,text):
    if path is None:sys.stdout.write(text);return
    if path.exists():raise ValueError('new output file required')
    handle=tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,prefix='.glyph-result-',delete=False)
    tmp=Path(handle.name)
    try:
        with handle:handle.write(text)
        os.link(tmp,path)
    finally:tmp.unlink(missing_ok=True)

def parse_manifest(text):
    manifest=strict_json(text)
    if type(manifest) is not dict or set(manifest)!={'cases'} or type(manifest['cases']) is not list or not 1<=len(manifest['cases'])<=256:raise ValueError('manifest must contain 1 to 256 cases')
    return manifest

def run_manifest(p,manifest,folder,calibrate,event_format="json"):
    t=time.perf_counter_ns();cases=[];total_bytes=total_cap=0
    for item in manifest['cases']:
        case=parse_case(item,p.sample_bits,folder,direct_wire=True);cases.append(case)
        total_bytes+=len(case[1].data);total_cap+=case[2]
        if total_bytes>512*1024**2 or total_cap>2_000_000:raise ValueError('CLI total input/event buffer resource limit')
    input_ms=(time.perf_counter_ns()-t)/1e6;calibrations=[]
    if calibrate:
        groups={}
        for c in cases:groups.setdefault(c[1].signature(),[]).append(c)
        for group in groups.values():
            t=time.perf_counter_ns();r=p.calibrate_group(group[:8]);r['wall_ms']=(time.perf_counter_ns()-t)/1e6;calibrations.append(r)
    results=[]
    for state,b,capacity in cases:
        buf=EventBuffer(capacity);t=time.perf_counter_ns();r=p.execute_into(state,b,buf);elapsed=(time.perf_counter_ns()-t)/1e6
        result=dict(final_state=r.final_state,written=r.written,engine=r.engine,ticks=b.ticks,execute_ms=elapsed)
        if event_format in ('packed-base64','packed-zlib-base64'):
            import base64
            packed=buf.packed_events();encoding='little-endian-u32-u64-v1'
            if event_format=='packed-zlib-base64':
                import zlib
                packed=zlib.compress(packed,level=1)
                encoding='little-endian-u32-u64-zlib-v1'
            result.update(events_base64=base64.b64encode(packed).decode('ascii'),event_encoding=encoding)
        else:result['events']=buf.events()
        results.append(result)
    return dict(manifest_input_ms=input_ms,calibrations=calibrations,cases=results)

def stream(p,folder,calibrate,metadata,wire,source,event_format="json"):
    # A private local process transport: no network listener and no
    # cross-request state or previous results in the program inputs.
    def send(obj):wire.write(json.dumps(obj,separators=(',',':'))+'\n');wire.flush()
    send(dict(format='glyph.trace-stream-ready.v1',**metadata))
    index=0;limit=16*1024**2
    while True:
        line=source.readline(limit+1)
        if not line:return 0
        index+=1
        if len(line)>limit:
            send(dict(format='glyph.trace-stream-error.v1',request=index,error='manifest size'));return 2
        try:
            data=run_manifest(p,parse_manifest(line.decode('utf-8')),folder,calibrate,event_format)
        except (ValueError,OSError,KeyError,TypeError) as e:
            send(dict(format='glyph.trace-stream-error.v1',request=index,error=str(e)))
        else:send(dict(format='glyph.trace-stream-result.v1',request=index,**data))

def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('source',type=Path);a.add_argument('--function',required=True);a.add_argument('--pulse',required=True);a.add_argument('--project-field',action='append',required=True)
    m=a.add_mutually_exclusive_group(required=True);m.add_argument('--batch',type=Path);m.add_argument('--stream-dir',type=Path,help='read bounded JSON-line manifests from stdin; raw files confined to this directory');a.add_argument('--output',type=Path);a.add_argument('--engine',choices=('auto','resident','compiled','dual'),default='auto')
    a.add_argument('--runtime',type=Path,help='previously verified current-ABI runtime installation');a.add_argument('--runtime-sha256',help='separately trusted native binary SHA-256')
    a.add_argument('--plan',type=Path,help='previously verified source plan bundle');a.add_argument('--plan-sha256',help='separately trusted proof manifest SHA-256')
    a.add_argument('--export-plan',type=Path,help='write the verified resident bundle to a new directory')
    a.add_argument('--calibrate',action='store_true',help='explicitly compare both prepared engines on comparable groups; requires dual')
    a.add_argument('--event-format',choices=('json','packed-base64','packed-zlib-base64'),default='json',help='portable packed 12-byte event records, optional lossless zlib compression for high-volume clients');a.add_argument('--dag-modular',choices=('cross-check','direct-only'),help='experimental exact typed modular DAG proof; cross-check additionally rebuilds canonical BDD plan');a.add_argument('--typed-composition',choices=('cross-check','direct-only'),help='experimental exact typed product composition proof');a.add_argument('--root-components',choices=('cross-check','direct-only'),help='experimental exact source BDD root components without full portfolio');a.add_argument('--cc',default='cc');a=a.parse_args(argv)
    try:
        if (a.runtime is None)!=(a.runtime_sha256 is None):raise ValueError('runtime directory requires a separate trusted SHA-256')
        if (a.plan is None)!=(a.plan_sha256 is None):raise ValueError('plan directory requires a separately trusted SHA-256')
        if a.plan and a.engine=='compiled':raise ValueError('pinned resident plan conflicts with compiled-only mode')
        if a.root_components and (a.typed_composition or a.dag_modular or a.plan or a.engine not in ('auto','resident')):raise ValueError('root component proof requires fresh resident mode')
        if a.typed_composition and (a.dag_modular or a.plan or a.engine not in ('auto','resident')):raise ValueError('typed composition requires fresh resident mode')
        if a.dag_modular and (a.plan or a.engine not in ('auto','resident')):raise ValueError('DAG modular proof requires fresh resident mode')
        if a.export_plan and a.export_plan.exists():raise ValueError('new plan directory required')
        if a.calibrate and a.engine!='dual':raise ValueError('calibration requires dual mode')
        if a.output and a.output.exists():raise ValueError('new output file required')
        if a.stream_dir and (a.output or not a.stream_dir.is_dir()):raise ValueError('stream directory must exist; output is stdout only')
        t=time.perf_counter_ns()
        if a.batch:
            if a.batch.stat().st_size>16*1024**2:raise ValueError('manifest size')
            manifest=parse_manifest(a.batch.read_text())
        wire=sys.stdout
        # Runtime build/status diagnostics are stderr, result stdout is JSON.
        with contextlib.redirect_stdout(sys.stderr):
            rt=Runtime.from_pinned(a.runtime,a.runtime_sha256,a.cc) if a.runtime else Runtime(a.cc)
            with rt:
                if a.plan:program=Program.from_pinned_plan(rt,a.source,a.function,a.pulse,a.project_field,a.plan,a.plan_sha256)
                elif a.root_components:program=Program.from_root_components(rt,a.source,a.function,a.pulse,a.project_field,cross_check=a.root_components=='cross-check')
                elif a.typed_composition:program=Program.from_typed_composition(rt,a.source,a.function,a.pulse,a.project_field,cross_check=a.typed_composition=='cross-check')
                elif a.dag_modular:program=Program.from_dag_modular(rt,a.source,a.function,a.pulse,a.project_field,cross_check=a.dag_modular=='cross-check')
                else:program=Program(rt,a.source,a.function,a.pulse,a.project_field,a.engine)
                with program as p:
                    if a.plan and a.engine=='dual':p.prepare_compiled()
                    prepare_ms=(time.perf_counter_ns()-t)/1e6
                    data=None if a.stream_dir else run_manifest(p,manifest,a.batch.resolve().parent,a.calibrate,a.event_format)
                    exported_pin=p.export_pinned_plan(a.export_plan) if a.export_plan else None
                    metadata=dict(state_bits=p.state_bits,input_bits=p.input_bits,sample_bits=p.sample_bits,projection=p.projection,
                                source_preparation_wall_ms=prepare_ms,runtime_build_ms=rt.build_ms,runtime_load_ms=rt.load_ms,runtime_binary_pin=rt.artifact_pin,
                                source_proof_ms=p.proof_ms,pinned_plan_load_ms=p.pinned_load_ms,source_plan_pin=p.plan_pin,exported_plan_pin=exported_pin,native_init_ms=getattr(p,'init_ms',None),compiled_prepare_ms=p.compiled_ms,resident_rejection=p.resident_rejection,source_proof_mode=getattr(p,'source_proof_mode',None))
                    if a.stream_dir:return stream(p,a.stream_dir.resolve(),a.calibrate,metadata,wire,sys.stdin.buffer,a.event_format)
                    result=dict(format='glyph.trace-session-result.v1',**metadata,**data)
        write(a.output,json.dumps(result,indent=2)+'\n');return 0
    except Exception as e:
        # Do not import the DSL compiler on successful cached execution.
        from .compiler import GlyphError
        if not isinstance(e,(ValueError,OSError,RuntimeError,GlyphError,KeyError,TypeError,subprocess.SubprocessError)):raise
        print('error:',e,file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
