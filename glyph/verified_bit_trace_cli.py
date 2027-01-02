"""Build or independently audit an exact source-certified finite pulse trace engine."""
import argparse,json,os,sys,tempfile,subprocess
from pathlib import Path
from .assembly_frontend import parse_compilation_model
from .verified_bit_portfolio import prepare,verify
from .verified_bit_trace import render
from .verified_bit_block_compile_cli import sha
from .verified_bit_compile_cli import compiler_id
from .verified_cli_json import strict_json
from .compiler import GlyphError

FORMAT='glyph.finite-pulse-trace.v1'
FLAGS=['-std=c11','-O3','-shared','-fPIC']

def build(cc,root,sources):
    for name,text in sources.items():(root/name).write_text(text)
    subprocess.run([cc,*FLAGS,str(root/'trace.c'),'-o',str(root/'trace.so')],capture_output=True,check=True,timeout=120)

def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('source',type=Path);a.add_argument('--function',required=True);a.add_argument('--pulse',required=True);a.add_argument('--output',type=Path,required=True);a.add_argument('--cc',default='cc');a.add_argument('--project-field',action='append',help='explicit source state payload leaf; dependency cone is selected from pulse plus payload');a.add_argument('--verify',action='store_true');a=a.parse_args(argv)
    try:
        if a.source.stat().st_size>4*1024**2:raise ValueError('source size')
        model=parse_compilation_model(a.source.read_text(),str(a.source))
        if a.verify:
            c=strict_json((a.output/'certificate.json').read_text())
            if type(c) is not dict or set(c)!={'format','source_certificate','partition_certificate','plan','source_hashes','compiler','flags','binary_sha256'} or c['format']!=FORMAT or c['source_certificate']['function']!=a.function:raise ValueError('trace certificate shape')
            p=verify(model,c['source_certificate'],c['partition_certificate'])
            saved=c['plan'].get('projection')
            fields=None if saved is None else saved['requested_fields']
            if a.project_field is not None and a.project_field!=fields:raise ValueError('projection payload mismatch')
        else:p=prepare(model,a.function);fields=a.project_field
        sources,plan=render(p,a.pulse,project_fields=fields)
        with tempfile.TemporaryDirectory(prefix='glyph-trace-',dir=a.output.parent) as d:
            d=Path(d);build(a.cc,d,sources)
            actual=dict(format=FORMAT,source_certificate=p.cert,partition_certificate=p.partition_certificate(),plan=plan,source_hashes={k:sha(v.encode()) for k,v in sources.items()},compiler=compiler_id(a.cc),flags=FLAGS,binary_sha256=sha((d/'trace.so').read_bytes()))
            if a.verify:
                if json.dumps(c,sort_keys=True)!=json.dumps(actual,sort_keys=True):raise ValueError('independent trace plan/binary mismatch')
                if any((a.output/k).read_text()!=v for k,v in sources.items()) or sha((a.output/'trace.so').read_bytes())!=actual['binary_sha256']:raise ValueError('trace artifact mismatch')
                print('Verified complete trace source, tables and independent binary rebuild');return 0
            if a.output.exists():raise ValueError('new output directory required')
            (d/'certificate.json').write_text(json.dumps(actual,indent=2)+'\n');a.output.mkdir()
            for k in (*sources,'trace.so','certificate.json'):os.link(d/k,a.output/k)
        print('Compiled chronological pulse trace:',a.output);return 0
    except (ValueError,OSError,GlyphError,subprocess.SubprocessError,KeyError,TypeError) as e:print('error:',e,file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
