"""Build or independently audit a composed source-certified projected trace and full state engine."""
import argparse,json,os,sys,tempfile,subprocess
from pathlib import Path
from .assembly_frontend import parse_compilation_model
from .verified_bit_portfolio import prepare,verify
from .verified_bit_trace_composed import render
from .verified_bit_block_compile_cli import sha
from .verified_bit_compile_cli import compiler_id
from .verified_cli_json import strict_json
from .compiler import GlyphError

FORMAT='glyph.composed-pulse-trace.v1'
FLAGS=['-std=c11','-O3','-shared','-fPIC','-DEVENT','-DPERIOD']

def build(cc,root,sources):
    for name,text in sources.items():(root/name).write_text(text)
    subprocess.run([cc,*FLAGS,*(str(root/k) for k in sources if k.endswith('.c')),'-o',str(root/'trace.so')],capture_output=True,check=True,timeout=120)

def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('source',type=Path);a.add_argument('--function',required=True);a.add_argument('--pulse',required=True);a.add_argument('--output',type=Path,required=True);a.add_argument('--cc',default='cc');a.add_argument('--project-field',action='append',help='explicit source state payload leaf; dependency cone is selected from pulse plus payload');a.add_argument('--force-full-block',action='store_true');a.add_argument('--stream',action='store_true',help='fused raw and packed scratch replay without workspace, proved algebra complement only');a.add_argument('--wide-pulse',action='store_true',help='explicit wide congruence pulse profile; implies stream');a.add_argument('--wide-variable',action='store_true',help='wide congruence pulse with runtime variable modular operand');a.add_argument('--direct-stream',action='store_true',help='generic exact native BDD streaming with bounded held-input cycle search; no algebra required');a.add_argument('--auto-stream',action='store_true',help='automatically choose a source-proved stream engine with a common wide event ABI');a.add_argument('--verify',action='store_true');a=a.parse_args(argv)
    try:
        if a.source.stat().st_size>4*1024**2:raise ValueError('source size')
        model=parse_compilation_model(a.source.read_text(),str(a.source))
        if a.verify:
            c=strict_json((a.output/'certificate.json').read_text())
            if type(c) is not dict or set(c)!={'format','source_certificate','partition_certificate','plan','source_hashes','compiler','flags','binary_sha256'} or c['format']!=FORMAT or c['source_certificate']['function']!=a.function:raise ValueError('trace certificate shape')
            p=verify(model,c['source_certificate'],c['partition_certificate'])
            saved=c['plan']['trace'].get('projection')
            fields=None if saved is None else saved['requested_fields']
            if a.project_field is not None and a.project_field!=fields:raise ValueError('projection payload mismatch')
        else:p=prepare(model,a.function);fields=a.project_field
        force=a.force_full_block if not a.verify else c['plan']['blocks'] is not None
        if a.verify and a.force_full_block and not force:raise ValueError('composition mode mismatch')
        auto=a.auto_stream if not a.verify else c['plan'].get('mode') in ('pulse-cone-auto-stream-v1','pulse-cone-auto-stream-v2','pulse-cone-auto-stream-v3','pulse-cone-auto-stream-v4','pulse-cone-auto-stream-v5','pulse-cone-auto-stream-v6','pulse-cone-auto-stream-v7','pulse-cone-auto-stream-v8','pulse-cone-auto-stream-v9','pulse-cone-auto-stream-v10','pulse-cone-auto-stream-v11')
        if a.auto_stream and not auto:raise ValueError('auto stream profile mismatch')
        if auto and (a.force_full_block or a.stream or a.wide_pulse or a.wide_variable or a.direct_stream):raise ValueError('auto stream is distinct from explicit engine profiles')
        direct=a.direct_stream if not a.verify else c['plan'].get('mode') in ('pulse-cone-direct-bdd-stream-v1','pulse-cone-direct-bdd-stream-v2','pulse-cone-direct-bdd-stream-v3')
        if a.direct_stream and not direct:raise ValueError('direct stream profile mismatch')
        if direct and (a.wide_pulse or a.wide_variable):raise ValueError('direct and wide modes are distinct')
        variable=a.wide_variable if not a.verify else c['plan'].get('mode')=='pulse-cone-wide-variable-congruence-v1'
        if a.wide_variable and not variable:raise ValueError('variable wide profile mismatch')
        wide=(a.wide_pulse or a.wide_variable) if not a.verify else c['plan'].get('mode') in ('pulse-cone-wide-congruence-stream-v1','pulse-cone-wide-congruence-stream-v2','pulse-cone-wide-variable-congruence-v1')
        if a.wide_pulse and not wide:raise ValueError('wide pulse profile mismatch')
        stream=(a.stream or a.wide_pulse or a.wide_variable or a.direct_stream) if not a.verify else c['plan'].get('mode') in ('pulse-cone-native-stream-v1','pulse-cone-native-stream-v2','pulse-cone-native-stream-v3','pulse-cone-wide-congruence-stream-v1','pulse-cone-wide-congruence-stream-v2','pulse-cone-wide-variable-congruence-v1','pulse-cone-direct-bdd-stream-v1','pulse-cone-direct-bdd-stream-v2','pulse-cone-direct-bdd-stream-v3')
        if a.stream and not stream or stream and (force or a.force_full_block):raise ValueError('stream/full profile mismatch')
        if auto:
            from .verified_bit_trace_auto import render as auto_render
            sources,plan=auto_render(p,a.pulse,fields,version={'pulse-cone-auto-stream-v1':1,'pulse-cone-auto-stream-v2':2,'pulse-cone-auto-stream-v3':3,'pulse-cone-auto-stream-v4':4,'pulse-cone-auto-stream-v5':5,'pulse-cone-auto-stream-v6':6,'pulse-cone-auto-stream-v7':7,'pulse-cone-auto-stream-v8':8,'pulse-cone-auto-stream-v9':9,'pulse-cone-auto-stream-v10':10,'pulse-cone-auto-stream-v11':11}[c['plan']['mode']] if a.verify else 11)
        elif direct:
            from .verified_bit_trace_direct import render as direct_render
            sources,plan=direct_render(p,a.pulse,fields,optimized=2 if not a.verify or c['plan'].get('mode')=='pulse-cone-direct-bdd-stream-v3' else c['plan'].get('mode')=='pulse-cone-direct-bdd-stream-v2')
        elif variable:
            from .verified_bit_trace_wide_variable import render as variable_render
            sources,plan=variable_render(p,a.pulse,fields)
        elif wide:
            from .verified_bit_trace_wide import render as wide_render
            sources,plan=wide_render(p,a.pulse,fields,optimized=not a.verify or c['plan'].get('mode')=='pulse-cone-wide-congruence-stream-v2')
        elif stream:
            from .verified_bit_trace_stream import render as stream_render
            sources,plan=stream_render(p,a.pulse,fields,optimized=not a.verify or c['plan'].get('mode') in ('pulse-cone-native-stream-v2','pulse-cone-native-stream-v3'),allow_finite=not a.verify or c['plan'].get('mode')=='pulse-cone-native-stream-v3')
        else:sources,plan=render(p,a.pulse,fields,force_full=force)
        with tempfile.TemporaryDirectory(prefix='glyph-trace-',dir=a.output.parent) as d:
            d=Path(d);build(a.cc,d,sources)
            actual=dict(format=FORMAT,source_certificate=p.cert,partition_certificate=p.partition_certificate(),plan=plan,source_hashes={k:sha(v.encode()) for k,v in sources.items()},compiler=compiler_id(a.cc),flags=FLAGS,binary_sha256=sha((d/'trace.so').read_bytes()))
            if a.verify:
                if json.dumps(c,sort_keys=True)!=json.dumps(actual,sort_keys=True):raise ValueError('independent trace plan/binary mismatch')
                if any((a.output/k).read_text()!=v for k,v in sources.items()) or sha((a.output/'trace.so').read_bytes())!=actual['binary_sha256']:raise ValueError('trace artifact mismatch')
                print('Verified composed source, both source-certified plans and independent binary rebuild');return 0
            if a.output.exists():raise ValueError('new output directory required')
            (d/'certificate.json').write_text(json.dumps(actual,indent=2)+'\n');a.output.mkdir()
            for k in (*sources,'trace.so','certificate.json'):os.link(d/k,a.output/k)
        print('Compiled composed pulse trace and full state:',a.output);return 0
    except (ValueError,OSError,GlyphError,subprocess.SubprocessError,KeyError,TypeError) as e:print('error:',e,file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
