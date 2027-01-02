"""Compile a source-proved typed region to a separately pinned native plan.

The standalone runner is an explicit AOT trust boundary: it accepts a
compiler-produced byte artifact only with its independently trusted SHA256.
It checks structure and safety in the pinned native runtime, not the source
proof itself. 'verify' reconstructs the exact artifact from original source.
No external system effects or whole-program execution are supported.
"""
import argparse,hashlib,json,os,shutil,struct,subprocess,sys,tempfile,time
from pathlib import Path
from .compiler import GlyphError
from .verified_cli_json import strict_json
from .verified_region import prepare
from .verified_region_native import fingerprint
from .verified_region_resident import plan_words,MAX_WORDS
from .verified_region_packet_cli import config_packets,schema,write
from .verified_region_packet import RegionInputEncoder

from .verified_aot_wire import REGION_HEADER as PLAN_HEADER, REGION_MAGIC as PLAN_MAGIC, pinned_digest, bounded
def compile_plan(raw,function,queries=(),*,pure_island=False,frontend='full'):
    original=hashlib.sha256(raw.encode()).digest();island=None
    if pure_island:
        if frontend!='full':raise ValueError('standalone frontend cannot extract a full-system pure island')
        from .verified_pure_island import prepare_region_island
        _,p,cert=prepare_region_island(raw,function,queries);island=cert['island']
    else:
        from .verified_standalone_frontend import parse_source
        p=prepare(parse_source(raw,'<prepared-region>',frontend=frontend),function,queries)
    words=plan_words(p);data=PLAN_HEADER.pack(PLAN_MAGIC,fingerprint(p),bytes.fromhex(p.sha),original,len(words))+struct.pack('<'+'Q'*len(words),*words)
    metadata=dict(format='glyph.region-prepared.v1',plan_sha256=hashlib.sha256(data).hexdigest(),
        plan_bytes=len(data),plan_words=len(words),original_raw_sha256=original.hex(),source_sha256=p.sha,
        fingerprint_hex=fingerprint(p).hex(),function=function,route='relational' if p.relations else 'ordinary',
        scope='pure selected function, aggregate observations; compiler proof at preparation, explicit pinned artifact at run',
        proof={'region':p.certificate(),'island':island},schema=schema(p,island))
    return p,data,metadata

def build_runner(path):
    cc=shutil.which('g++')
    if not cc:raise ValueError('g++ required to build native prepared runner')
    resource=Path(__file__).with_name('resources')/'glyph_region_prepared_runner.cpp'
    t=time.perf_counter()
    with tempfile.TemporaryDirectory(dir=path.parent) as d:
        f=Path(d)/'runner'
        subprocess.run([cc,'-std=c++20','-O3',str(resource),'-o',str(f),'-ldl','-lcrypto'],check=True,capture_output=True,timeout=180)
        os.link(f,path)
    return dict(format='glyph.region-prepared-runner.v1',path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),build_ms=(time.perf_counter()-t)*1000)

def build_static_kit(path, *, specialized=False):
    """Build common reusable runtime and entry objects once."""
    cc=shutil.which('g++')
    if not cc:raise ValueError('g++ required for static kit')
    root=Path(__file__).with_name('resources')
    t=time.perf_counter()
    with tempfile.TemporaryDirectory(dir=path.parent) as d:
        d=Path(d);runtime=d/'runtime.o';entry=d/'entry.o'
        start=time.perf_counter();subprocess.run([cc,'-std=c++20','-O3','-c',str(root/'glyph_region_resident_v1.cpp'),'-o',str(runtime)],check=True,capture_output=True,timeout=180);runtime_ms=(time.perf_counter()-start)*1000
        start=time.perf_counter();subprocess.run([cc,'-std=c++20','-O3','-DGLYPH_EMBEDDED_PLAN','-c',str(root/'glyph_region_prepared_runner.cpp'),'-o',str(entry)],check=True,capture_output=True,timeout=180);entry_ms=(time.perf_counter()-start)*1000
        manifest=dict(format='glyph.region-static-kit.v1',runtime=dict(path='runtime.o',sha256=hashlib.sha256(runtime.read_bytes()).hexdigest()),entry=dict(path='entry.o',sha256=hashlib.sha256(entry.read_bytes()).hexdigest()))
        if specialized:
            spec_entry=d/'specialized-entry.o';start=time.perf_counter()
            subprocess.run([cc,'-std=c++20','-O3','-DGLYPH_EMBEDDED_PLAN','-DGLYPH_SPECIALIZED_REGION','-c',str(root/'glyph_region_prepared_runner.cpp'),'-o',str(spec_entry)],check=True,capture_output=True,timeout=180)
            spec_entry_ms=(time.perf_counter()-start)*1000
            manifest.update(format='glyph.region-static-kit.v2',specialized_entry=dict(path='specialized-entry.o',sha256=hashlib.sha256(spec_entry.read_bytes()).hexdigest()))
        data=(json.dumps(manifest,indent=2)+'\n').encode()
        path.mkdir();os.link(runtime,path/'runtime.o');os.link(entry,path/'entry.o')
        if specialized:os.link(spec_entry,path/'specialized-entry.o')
        write(path/'kit.json',data)
    result=dict(kit_sha256=hashlib.sha256(data).hexdigest(),runtime_build_ms=runtime_ms,entry_build_ms=entry_ms,build_ms=(time.perf_counter()-t)*1000)
    if specialized:result['specialized_entry_build_ms']=spec_entry_ms
    return result
def _link_prepared(plan,plan_sha256,kit,kit_sha256,output,specialization=None):
    """Link constant plan bytes to two explicitly trusted reusable objects.
    No source proof is re-run: compile/verify performs it beforehand.
    The linked executable is itself the trusted compiled artifact.
    """
    raw=bounded(plan,PLAN_HEADER.size+MAX_WORDS*8);pinned_digest(raw,plan_sha256)
    if len(raw)<PLAN_HEADER.size:raise ValueError('prepared plan header')
    magic,fp,source,original,n=PLAN_HEADER.unpack_from(raw)
    if magic!=PLAN_MAGIC or not 5<=n<=MAX_WORDS or len(raw)!=PLAN_HEADER.size+8*n:raise ValueError('prepared plan format')
    manifest_data=bounded(kit,16384);pinned_digest(manifest_data,kit_sha256)
    manifest=strict_json(manifest_data.decode('utf-8'))
    if type(manifest) is not dict:raise ValueError('static kit format')
    version=manifest.get('format')
    names=('runtime','entry','specialized_entry') if version=='glyph.region-static-kit.v2' else ('runtime','entry')
    if version not in ('glyph.region-static-kit.v1','glyph.region-static-kit.v2') or set(manifest)!={'format',*names}:raise ValueError('static kit format')
    root=kit.resolve().parent;objects={}
    for name in names:
        item=manifest[name]
        if type(item) is not dict or set(item)!={'path','sha256'} or type(item['path']) is not str:raise ValueError('static kit entry')
        rel=Path(item['path'])
        if rel.is_absolute() or '..' in rel.parts or not rel.parts:raise ValueError('static kit relative path')
        path=(root/rel).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():raise ValueError('static kit artifact outside directory')
        data=bounded(path,64*1024*1024);pinned_digest(data,item['sha256']);objects[name]=data
    cc=shutil.which('g++')
    if not cc:raise ValueError('g++ required to link prepared executable')
    if output.exists():raise ValueError('output exists')
    t=time.perf_counter()
    with tempfile.TemporaryDirectory(dir=output.parent) as d:
        d=Path(d)
        for k,v in objects.items():
            if k!='specialized_entry' or specialization is not None:(d/(k+'.o')).write_bytes(v)
        # Byte literals and syntactically validated hex values only.
        # No raw source text or external data is rendered as executable code.
        payload='#include <cstddef>\nextern const unsigned char glyph_embedded_plan[] = {'+','.join(map(str,raw))+'};\n'
        payload+='extern const size_t glyph_embedded_plan_len = sizeof(glyph_embedded_plan);\n'
        payload+='extern const char glyph_embedded_plan_sha[] = "'+plan_sha256+'";\n'
        payload+='extern const char glyph_embedded_runtime_sha[] = "'+manifest['runtime']['sha256']+'";\n'
        src=d/'data.cpp';src.write_text(payload);f=d/'program'
        objects_to_link=[str(d/'entry.o'),str(d/'runtime.o')]
        if specialization is not None:
            code,proof=specialization
            # The generated source is derived only from the independently
            # checked plan. Do not accept external C++ in the public API.
            generated=d/'specialized.cpp';generated.write_text(code)
            if 'specialized_entry' in objects:
                specialized_entry=d/'specialized_entry.o'
            else:
                entry=Path(__file__).with_name('resources')/'glyph_region_prepared_runner.cpp'
                specialized_entry=d/'specialized-entry.o'
                subprocess.run([cc,'-std=c++20','-O3','-DGLYPH_EMBEDDED_PLAN','-DGLYPH_SPECIALIZED_REGION','-c',str(entry),'-o',str(specialized_entry)],check=True,capture_output=True,timeout=180)
            objects_to_link=[str(specialized_entry),str(d/'runtime.o'),str(generated)]
        subprocess.run([cc,'-std=c++20','-O3',str(src),*objects_to_link,'-o',str(f)],check=True,capture_output=True,timeout=180)
        checked=subprocess.run([str(f),'--verify-plan'],check=True,capture_output=True,timeout=30)
        data=strict_json(checked.stdout.decode('utf-8'))
        if data.get('verified_native_structure') is not True or data.get('plan_sha256')!=plan_sha256:raise ValueError('linked plan validation identity')
        if specialization is not None and data.get('verified_specialized_identity') is not True:raise ValueError('linked specialization validation identity')
        os.link(f,output)
    result=dict(format='glyph.region-compiled-executable.v1',sha256=hashlib.sha256(output.read_bytes()).hexdigest(),plan_sha256=plan_sha256,kit_sha256=kit_sha256,link_ms=(time.perf_counter()-t)*1000,executable_bytes=output.stat().st_size)
    if specialization is not None:result.update(specialized=True,specialization=specialization[1],reused_specialized_entry='specialized_entry' in objects)
    return result

def link_prepared(plan,plan_sha256,kit,kit_sha256,output):
    return _link_prepared(plan,plan_sha256,kit,kit_sha256,output)

def link_specialized(raw,function,queries,plan,plan_sha256,kit,kit_sha256,output):
    """Opt-in source-specific AOT; unsupported verified plans use the resident kit.

    Unlike link_prepared this explicitly rechecks the source proof before
    code generation. Build time is reported separately; no extra compile
    cost is imposed on ordinary links.
    """
    from .verified_region_specialized import render_specialized,UnsupportedSpecialization
    data=bounded(plan,PLAN_HEADER.size+MAX_WORDS*8);pinned_digest(data,plan_sha256)
    if output.exists():raise ValueError('output exists')
    t=time.perf_counter()
    try:
        code,proof=render_specialized(raw,function,queries,data)
    except UnsupportedSpecialization as ex:
        prep=(time.perf_counter()-t)*1000
        result=link_prepared(plan,plan_sha256,kit,kit_sha256,output)
        result.update(specialized=False,specialization_fallback=str(ex),source_proof_generation_ms=prep)
        return result
    prep=(time.perf_counter()-t)*1000
    result=_link_prepared(plan,plan_sha256,kit,kit_sha256,output,(code,proof))
    result['source_proof_generation_ms']=prep
    return result

def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__)
    sub=a.add_subparsers(dest='command',required=True)
    for name in ('compile','verify'):
        q=sub.add_parser(name);q.add_argument('source',type=Path);q.add_argument('--function',required=True);q.add_argument('--frontend',choices=('full','strict','auto'),default='full');q.add_argument('--queries',type=Path);q.add_argument('--pure-island',action='store_true')
        if name=='compile':
            q.add_argument('--output',type=Path,required=True);q.add_argument('--certificate',type=Path,required=True)
            q.add_argument('--scenarios',type=Path);q.add_argument('--packet-output',type=Path)
        else:q.add_argument('--plan',type=Path,required=True);q.add_argument('--plan-sha256',required=True)
    b=sub.add_parser('build-runner');b.add_argument('--output',type=Path,required=True)
    k=sub.add_parser('build-static-kit');k.add_argument('--output',type=Path,required=True);k.add_argument('--specialized',action='store_true',help='also compile an explicitly pinned reusable specialized entry')
    for name in ('link','link-specialized'):
        l=sub.add_parser(name);l.add_argument('--plan',type=Path,required=True);l.add_argument('--plan-sha256',required=True);l.add_argument('--kit',type=Path,required=True);l.add_argument('--kit-sha256',required=True);l.add_argument('--output',type=Path,required=True)
        if name=='link-specialized':
            l.add_argument('source',type=Path);l.add_argument('--function',required=True);l.add_argument('--queries',type=Path)
    x=a.parse_args(argv)
    try:
        if x.command=='build-runner':
            if x.output.exists():raise ValueError('output exists')
            print(json.dumps(build_runner(x.output)));return 0
        if x.command=='build-static-kit':
            if x.output.exists():raise ValueError('output exists')
            print(json.dumps(build_static_kit(x.output,specialized=x.specialized)));return 0
        if x.command=='link':
            print(json.dumps(link_prepared(x.plan,x.plan_sha256,x.kit,x.kit_sha256,x.output)));return 0
        raw=bounded(x.source,4*1024**2).decode('utf-8')
        qs=strict_json(bounded(x.queries,1024*1024).decode('utf-8')) if x.queries else []
        if x.command=='link-specialized':
            if type(qs) is not list:raise ValueError('query list required')
            print(json.dumps(link_specialized(raw,x.function,qs,x.plan,x.plan_sha256,x.kit,x.kit_sha256,x.output)));return 0
        config=None
        if x.command=='compile':
            if (x.scenarios is None)!=(x.packet_output is None):raise ValueError('scenarios and packet output must be supplied together')
            outputs=[x.output,x.certificate]+([x.packet_output] if x.packet_output else [])
            if len({o.resolve() for o in outputs})!=len(outputs) or any(o.exists() for o in outputs):raise ValueError('output exists/conflicts')
            if x.scenarios:
                config=strict_json(bounded(x.scenarios,64*1024**2).decode('utf-8'))
                if type(config) is not dict:raise ValueError('scenario object required')
                if x.queries and config.get('queries',[])!=qs:raise ValueError('query list differs')
                if not x.queries:qs=config.get('queries',[])
        if type(qs) is not list:raise ValueError('query list required')
        t=time.perf_counter();p,data,metadata=compile_plan(raw,x.function,qs,pure_island=x.pure_island,frontend=x.frontend);prep=(time.perf_counter()-t)*1000
        if x.command=='verify':
            old=bounded(x.plan,PLAN_HEADER.size+MAX_WORDS*8);pinned_digest(old,x.plan_sha256)
            if old!=data:raise ValueError('prepared plan differs from reconstructed source proof')
            print(json.dumps(dict(verified=True,plan_sha256=metadata['plan_sha256'],prepare_ms=prep,route=metadata['route'])));return 0
        packet=config_packets(p,config,RegionInputEncoder(p)) if config is not None else None
        write(x.output,data);write(x.certificate,(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n').encode())
        if packet is not None:write(x.packet_output,packet)
        print(json.dumps(dict(plan_sha256=metadata['plan_sha256'],route=metadata['route'],plan_bytes=len(data),prepare_ms=prep,packet_bytes=len(packet) if packet is not None else None)));return 0
    except (OSError,ValueError,GlyphError,subprocess.SubprocessError,RecursionError) as e:
        print(f'glyph-region-plan: {e}',file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
