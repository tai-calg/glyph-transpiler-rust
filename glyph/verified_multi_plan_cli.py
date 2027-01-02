"""Compile a proved finite-root / affine composition to a native executable.

Compiler proof is performed before linking. The embedded plan and compiler
object must be trusted by independently supplied digests. Native checking
enforces structure and exact packet/result contracts, not arbitrary source proof.
"""
import argparse,hashlib,json,os,shutil,struct,subprocess,sys,tempfile,time
from pathlib import Path
from .verified_standalone_frontend import parse_source
from .compiler import GlyphError
from .verified_multi_control import prepare_multi,batch_meta
from .verified_multi_native import layout
from .verified_multi_resident import plan,FullSnapshotEncoder
from .verified_multi_packet_cli import schema,horizons
from .verified_region import Unsupported
from .verified_aot_wire import pinned_digest,bounded,MULTI_HEADER as HEADER,MULTI_MAGIC as MAGIC,MULTI_MAX_BYTES as MAX_BYTES
from .verified_aot_wire import write
from .verified_cli_json import strict_json


def compile_plan(raw,function,components,*,frontend='full'):
    p=prepare_multi(parse_source(raw,'<prepared-multi>',frontend=frontend),function,components,diagnostics='lanes')
    l=layout(p);w=plan(l)
    desc=[]
    for r in l.roots:
        dims=[b-a for a,b in zip(r.offsets,r.offsets[1:])]
        desc.extend([len(dims),*dims,len(r.pairs)])
    if not 0<=len(desc)<=2048:raise Unsupported('multi observation descriptor budget')
    original=hashlib.sha256(raw.encode()).digest()
    data=HEADER.pack(MAGIC,l.sha,bytes.fromhex(p.graph.source_sha256),original,len(w),len(desc))+struct.pack('<'+'Q'*(len(w)+len(desc)),*w,*desc)
    meta=dict(format='glyph.multi-prepared.v1',plan_sha256=hashlib.sha256(data).hexdigest(),plan_bytes=len(data),
              original_raw_sha256=original.hex(),source_sha256=p.graph.source_sha256,function=function,
              scope='finite state counts/first; affine parity first hit/miss; final state; no external side effects',
              proof=p.certificate(),schema=schema(l))
    return l,data,meta

def build_kit(output):
    cc=shutil.which('g++')
    if not cc:raise ValueError('g++ required')
    src=Path(__file__).with_name('resources')/'glyph_multi_prepared_runner.cpp'
    t=time.perf_counter()
    with tempfile.TemporaryDirectory(dir=output.parent) as d:
        obj=Path(d)/'entry.o'
        subprocess.run([cc,'-std=c++20','-O3','-c',str(src),'-o',str(obj)],check=True,capture_output=True,timeout=180)
        os.link(obj,output)
    return dict(format='glyph.multi-static-kit.v1',sha256=hashlib.sha256(output.read_bytes()).hexdigest(),build_ms=(time.perf_counter()-t)*1000)

def link_prepared(plan_path,pin,kit,kit_pin,output):
    raw=bounded(plan_path,MAX_BYTES);pinned_digest(raw,pin)
    if len(raw)<HEADER.size:raise ValueError('multi header')
    magic,fp,src,orig,n,d=HEADER.unpack_from(raw)
    if magic!=MAGIC or not 8<=n<=2_000_000 or not 0<=d<=2048 or len(raw)!=HEADER.size+8*(n+d):raise ValueError('multi prepared format')
    obj=bounded(kit,64*1024**2);pinned_digest(obj,kit_pin)
    cc=shutil.which('g++')
    if not cc:raise ValueError('g++ required')
    # Binary inclusion avoids rendering potentially megabytes of integer
    # literals as C++ source. The assembly contains only fixed filenames and
    # the validated lowercase hex pin. Linux ELF 64-bit GNU toolchain.
    asm=f'.section .rodata\n.balign 8\n.global glyph_multi_embedded_plan\nglyph_multi_embedded_plan:\n.incbin "plan.bin"\n.global glyph_multi_embedded_plan_end\nglyph_multi_embedded_plan_end:\n.global glyph_multi_embedded_pin\nglyph_multi_embedded_pin:\n.asciz "{pin}"\n.section .note.GNU-stack,"",%progbits\n'
    t=time.perf_counter()
    with tempfile.TemporaryDirectory(dir=output.parent) as d:
        d=Path(d).resolve();(d/'plan.bin').write_bytes(raw);(d/'entry.o').write_bytes(obj);(d/'data.S').write_text(asm)
        f=d/'program'
        subprocess.run([cc,'data.S','entry.o','-o','program'],cwd=d,check=True,capture_output=True,timeout=180)
        checked=strict_json(subprocess.run([str(f),'--verify-plan'],check=True,capture_output=True,timeout=30).stdout.decode())
        if checked!={'verified_native_structure':True,'plan_sha256':pin}:raise ValueError('linked proof identity')
        os.link(f,output)
    return dict(format='glyph.multi-compiled-executable.v1',sha256=hashlib.sha256(output.read_bytes()).hexdigest(),plan_sha256=pin,kit_sha256=kit_pin,link_ms=(time.perf_counter()-t)*1000,executable_bytes=output.stat().st_size)

def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);sub=a.add_subparsers(dest='command',required=True)
    for name in ('compile','verify'):
        q=sub.add_parser(name);q.add_argument('source',type=Path);q.add_argument('spec',type=Path);q.add_argument('--function',required=True);q.add_argument('--frontend',choices=('full','strict','auto'),default='full')
        if name=='compile':
            q.add_argument('--output',type=Path,required=True);q.add_argument('--certificate',type=Path,required=True);q.add_argument('--packet-output',type=Path)
        else:
            q.add_argument('--plan',type=Path,required=True);q.add_argument('--plan-sha256',required=True)
    q=sub.add_parser('build-kit');q.add_argument('--output',type=Path,required=True)
    q=sub.add_parser('link');q.add_argument('--plan',type=Path,required=True);q.add_argument('--plan-sha256',required=True);q.add_argument('--kit',type=Path,required=True);q.add_argument('--kit-sha256',required=True);q.add_argument('--output',type=Path,required=True)
    x=a.parse_args(argv)
    try:
        if x.command=='build-kit':
            if x.output.exists():raise ValueError('output exists')
            print(json.dumps(build_kit(x.output)));return 0
        if x.command=='link':
            if x.output.exists():raise ValueError('output exists')
            print(json.dumps(link_prepared(x.plan,x.plan_sha256,x.kit,x.kit_sha256,x.output)));return 0
        raw=bounded(x.source,4*1024**2).decode();spec=strict_json(bounded(x.spec,64*1024**2).decode())
        if type(spec) is not dict or type(spec.get('components')) is not dict:raise ValueError('components required')
        is_full=spec.get('format')=='glyph.verified-multi-control.scenarios.v1'
        if not is_full and set(spec)!={'components'}:raise ValueError('component-only specification fields')
        t=time.perf_counter();l,data,meta=compile_plan(raw,x.function,spec['components'],frontend=x.frontend);ms=(time.perf_counter()-t)*1000
        if x.command=='verify':
            original=bounded(x.plan,MAX_BYTES);pinned_digest(original,x.plan_sha256)
            if original!=data:raise ValueError('source proof differs from plan')
            print(json.dumps(dict(verified=True,plan_sha256=meta['plan_sha256'],prepare_ms=ms)));return 0
        outputs=[x.output,x.certificate]+([x.packet_output] if x.packet_output else [])
        if len({p.resolve() for p in outputs})!=len(outputs) or any(p.exists() for p in outputs):raise ValueError('output exists/conflicts')
        packet=None
        if x.packet_output:
            if not is_full:raise ValueError('packet requires scenario specification')
            batch_meta(l.plan,spec);packet=FullSnapshotEncoder(l).encode(spec['scenarios']);horizons(l,packet)
        write(x.output,data);write(x.certificate,(json.dumps(meta,ensure_ascii=False,indent=2)+'\n').encode())
        if packet is not None:write(x.packet_output,packet)
        print(json.dumps(dict(plan_sha256=meta['plan_sha256'],plan_bytes=len(data),prepare_ms=ms,packet_bytes=len(packet) if packet is not None else None)));return 0
    except (OSError,ValueError,GlyphError,subprocess.SubprocessError,RecursionError) as e:
        print(f'glyph-multi-plan: {e}',file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
