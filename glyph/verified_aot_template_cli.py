"""Prepare self-contained native ELF artifacts without per-source linking.

A separately pinned generic template is trusted executable code. Packing reads
the template and the compiler-proved pinned plan, appends data only, then runs
native structural validation before publishing. The resulting executable gets
its own digest. Linux /proc/self/exe supplies the plan on every run.
"""
import argparse,hashlib,json,os,shutil,struct,subprocess,sys,tempfile,time
from pathlib import Path
from .verified_crypto_link import crypto_link_flags
from .verified_aot_wire import REGION_HEADER as PLAN_HEADER,REGION_MAGIC as PLAN_MAGIC,REGION_MAX_WORDS as MAX_WORDS,bounded,pinned_digest,MULTI_HEADER as HEADER,MULTI_MAGIC as MAGIC,MULTI_MAX_BYTES as MAX_BYTES
from .verified_cli_json import strict_json
FOOTER=struct.Struct('<8sQ32s32s')
LIMITS={'region':PLAN_HEADER.size+8*MAX_WORDS,'multi':MAX_BYTES}
MAGICS={'region':PLAN_MAGIC,'multi':MAGIC}
def build_template(kind,output):
    if kind not in LIMITS:raise ValueError('template kind')
    if output.exists():raise ValueError('output exists')
    cc=shutil.which('g++')
    if not cc:raise ValueError('g++ required')
    root=Path(__file__).with_name('resources');t=time.perf_counter()
    with tempfile.TemporaryDirectory(dir=output.parent) as d:
        crypto,linkage=crypto_link_flags(cc,d)
        f=Path(d)/'template'
        args=([str(root/'glyph_region_prepared_runner.cpp'),str(root/'glyph_region_resident_v1.cpp'),'-DGLYPH_EMBEDDED_PLAN'] if kind=='region' else [str(root/'glyph_multi_prepared_runner.cpp')])
        subprocess.run([cc,'-std=c++20','-O3','-DGLYPH_TRAILER_PLAN',*args,'-o',str(f),*crypto],check=True,capture_output=True,timeout=180)
        # A template alone must reject execution as a prepared artifact.
        if subprocess.run([str(f),'--verify-plan'],capture_output=True,timeout=30).returncode==0:raise ValueError('template unexpectedly has a plan')
        os.link(f,output)
    return dict(format='glyph.aot-template.v1',kind=kind,crypto_linkage=linkage,sha256=hashlib.sha256(output.read_bytes()).hexdigest(),template_bytes=output.stat().st_size,build_ms=(time.perf_counter()-t)*1000)

def pack(kind,plan,pin,template,template_pin,output):
    if kind not in LIMITS:raise ValueError('template kind')
    if output.exists():raise ValueError('output exists')
    t=time.perf_counter()
    data=bounded(plan,LIMITS[kind]);pinned_digest(data,pin)
    if not data.startswith(MAGICS[kind]):raise ValueError('plan kind')
    code=bounded(template,64*1024**2);pinned_digest(code,template_pin)
    if not code.startswith(b'\x7fELF') or len(code)<64 or code[-FOOTER.size:-FOOTER.size+8]==b'GLYMAOT1':raise ValueError('unpacked ELF template required')
    # No user data becomes an ELF segment or source code; the appended
    # trailer is not loader-mapped. Runtime reads it as bounded data.
    payload=code+data+FOOTER.pack(b'GLYMAOT1',len(data),bytes.fromhex(pin),bytes.fromhex(template_pin))
    with tempfile.TemporaryDirectory(dir=output.parent) as d:
        f=Path(d)/'program';f.write_bytes(payload);f.chmod(0o700)
        info=strict_json(subprocess.run([str(f.resolve()),'--verify-plan'],check=True,capture_output=True,timeout=30).stdout.decode())
        if info.get('verified_native_structure') is not True or info.get('plan_sha256')!=pin or (kind=='region')!=('route' in info):raise ValueError('packed plan validation identity')
        os.link(f,output)
    return dict(format='glyph.aot-packed-executable.v1',kind=kind,sha256=hashlib.sha256(payload).hexdigest(),plan_sha256=pin,template_sha256=template_pin,pack_ms=(time.perf_counter()-t)*1000,executable_bytes=len(payload))

def compile_run(kind,source,spec,function,template,template_pin,outputs,*,pure_island=False,frontend='full'):
    """One actual invocation: source proof, typed input, artifact, run,
    independent observations/assertions and publication. No source cache."""
    keys=('program','plan','certificate','packet','result','report')
    if set(outputs)!=set(keys):raise ValueError('compile-run outputs')
    dest=[Path(outputs[k]) for k in keys]
    if len({p.resolve() for p in dest})!=len(dest) or any(p.exists() for p in dest):raise ValueError('output exists/conflicts')
    t=time.perf_counter()
    source_text=bounded(source,4*1024**2).decode()
    config=strict_json(bounded(spec,64*1024**2).decode())
    if type(config) is not dict:raise ValueError('typed scenario object required')
    if kind=='region':
        from .verified_region_plan_cli import compile_plan
        from .verified_region_packet_cli import config_packets
        from .verified_region_packet import RegionInputEncoder
        from .verified_region_resident import packet_horizons
        from .verified_region_native import decode_batch
        from .verified_observation_assertions import region_assertions
        p,data,cert=compile_plan(source_text,function,config.get('queries',[]),pure_island=pure_island,frontend=frontend)
        packet=config_packets(p,config,RegionInputEncoder(p));is_batch,hs=packet_horizons(p,packet)
        if not is_batch:raise ValueError("compile-run batch packet required")
    elif kind=='multi':
        from .verified_multi_plan_cli import compile_plan
        from .verified_multi_control import batch_meta,finish_batch
        from .verified_multi_resident import FullSnapshotEncoder
        from .verified_multi_native import decode
        from .verified_multi_packet_cli import horizons
        if pure_island:raise ValueError('pure-island applies to region only')
        if config.get('format')!='glyph.verified-multi-control.scenarios.v1' or type(config.get('components')) is not dict:raise ValueError('multi typed scenario format')
        p,data,cert=compile_plan(source_text,function,config['components'],frontend=frontend);batch_meta(p.plan,config)
        packet=FullSnapshotEncoder(p).encode(config['scenarios']);hs=horizons(p,packet)
    else:raise ValueError('template kind')
    prep=(time.perf_counter()-t)*1000
    with tempfile.TemporaryDirectory(dir=dest[0].parent) as work:
        work=Path(work).resolve();staged={k:work/k for k in keys}
        staged['plan'].write_bytes(data);staged['packet'].write_bytes(packet);pin=hashlib.sha256(data).hexdigest()
        staged['certificate'].write_text(json.dumps(cert,ensure_ascii=False,indent=2)+'\n')
        packed=pack(kind,staged['plan'],pin,template,template_pin,staged['program'])
        start=time.perf_counter()
        proc=subprocess.run([str(staged['program']),'--input',str(staged['packet']),'--output',str(staged['result'])],check=True,capture_output=True,timeout=180)
        runtime=(time.perf_counter()-start)*1000
        raw=staged['result'].read_bytes();stats=strict_json(proc.stdout.decode())
        if stats.get('plan_sha256')!=pin:raise ValueError('compiled run identity')
        if kind=='region':
            observations=decode_batch(p,raw,hs)
            rows=[]
            if len(observations)!=len(config['scenarios']):raise ValueError('result cardinality')
            for s,h,r in zip(config['scenarios'],hs,observations):
                checks=region_assertions(p,s['assertions'],r);rows.append(dict(name=s['name'],ticks=h,**r,assertions=checks))
            checked=dict(format='glyph.verified-region.results.v1',source_sha256=p.sha,function=function,all_pass=all(c['passed'] for r in rows for c in r['assertions']),scenarios=rows)
        else:
            observations=decode(p,raw,hs);checked=finish_batch(p.plan,config,observations,native_ms=runtime,packet_bytes=len(packet),mode='packed-aot')
        checked.update(native_process_count=1,native_validation_process_count=1,packed_aot=packed,native_diagnostics=stats,source_proof_and_encode_ms=prep,native_execution_ms=runtime,assertions_evaluated=True)
        staged['report'].write_text(json.dumps(checked,ensure_ascii=False,indent=2)+'\n')
        # Output paths are caller-provided, never overwritten. On a partial
        # publication failure unlink only entries still referencing our inode.
        # Cross-file-system destinations are staged in their own directory.
        from contextlib import ExitStack
        with ExitStack() as stack:
            published=[]
            try:
                for k,path in zip(keys,dest):
                    original=staged[k]
                    if original.stat().st_dev!=path.parent.stat().st_dev:
                        td=Path(stack.enter_context(tempfile.TemporaryDirectory(dir=path.parent)))
                        local=td/k;shutil.copyfile(original,local);local.chmod(original.stat().st_mode&0o777);original=local
                    os.link(original,path);published.append((path,original))
            except OSError:
                for path,original in published:
                    try:
                        if os.path.samestat(path.stat(),original.stat()):path.unlink()
                    except OSError:pass
                raise
    return dict(format='glyph.aot-compile-run.v1',kind=kind,frontend_policy=frontend,all_pass=checked['all_pass'],source_proof_and_encode_ms=prep,pack_ms=packed['pack_ms'],native_execution_ms=runtime,total_ms=(time.perf_counter()-t)*1000,executable_sha256=packed['sha256'],plan_sha256=pin,output_bytes=len(raw),packet_bytes=len(packet))

def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);s=a.add_subparsers(dest='command',required=True)
    b=s.add_parser('build');b.add_argument('--kind',required=True,choices=LIMITS);b.add_argument('--output',type=Path,required=True)
    p=s.add_parser('pack');p.add_argument('--kind',required=True,choices=LIMITS);p.add_argument('--plan',type=Path,required=True);p.add_argument('--plan-sha256',required=True);p.add_argument('--template',type=Path,required=True);p.add_argument('--template-sha256',required=True);p.add_argument('--output',type=Path,required=True)
    c=s.add_parser('compile-run');c.add_argument('--kind',required=True,choices=LIMITS);c.add_argument('source',type=Path);c.add_argument('spec',type=Path);c.add_argument('--function',required=True);c.add_argument('--pure-island',action='store_true');c.add_argument('--frontend',choices=('full','strict','auto'),default='full')
    c.add_argument('--template',type=Path,required=True);c.add_argument('--template-sha256',required=True)
    for k in ('program','plan','certificate','packet','result','report'):c.add_argument('--'+k+'-output',type=Path,required=True)
    x=a.parse_args(argv)
    try:
        if x.command=='compile-run':
            from .compiler import GlyphError
            try:r=compile_run(x.kind,x.source,x.spec,x.function,x.template,x.template_sha256,{k:getattr(x,k+'_output') for k in ('program','plan','certificate','packet','result','report')},pure_island=x.pure_island,frontend=x.frontend)
            except GlyphError as e:raise ValueError(str(e)) from e
            print(json.dumps(r));return 0 if r['all_pass'] else 1
        print(json.dumps(build_template(x.kind,x.output) if x.command=='build' else pack(x.kind,x.plan,x.plan_sha256,x.template,x.template_sha256,x.output)));return 0
    except (ValueError,OSError,subprocess.SubprocessError) as e:
        print(f'glyph-aot-template: {e}',file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
