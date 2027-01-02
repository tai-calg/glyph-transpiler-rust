"""Compile a source-certified Boolean portfolio to a standalone native executable."""
import argparse,hashlib,json,os,subprocess,sys,tempfile
from pathlib import Path
from .assembly_frontend import parse_compilation_model
from .verified_bit_portfolio import prepare,verify
from .verified_bit_compiled import render
from .verified_cli_json import strict_json
from .compiler import GlyphError

OPTIMIZATIONS={'speed':'-O3','balanced':'-O2','size':'-Os'}
def flags_for(mode):return ['-std=c11',OPTIMIZATIONS[mode],'-DGLYPH_EXEC_MAIN']
SCOPE='exact source partition and generated algorithm; locally reproducible binary, not verified machine code'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def compile_c(cc,src,binary,flags):
    subprocess.run([cc,*flags,str(src),'-o',str(binary)],check=True,capture_output=True,timeout=120)
def compiler_id(cc):
    return subprocess.run([cc,'--version'],capture_output=True,text=True,check=True,timeout=10).stdout.splitlines()[0]

def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('source',type=Path);a.add_argument('--function',required=True);a.add_argument('--output',type=Path,required=True,help='new directory, or existing directory with --verify');a.add_argument('--verify',action='store_true');a.add_argument('--periodic',action='store_true',help='compile periodic translation input stream');a.add_argument('--cc',default='cc');a.add_argument('--optimization',choices=tuple(OPTIMIZATIONS),help='native compiler optimization; default speed, verify reads certificate');a=a.parse_args(argv)
    try:
        if a.source.stat().st_size>4*1024**2:raise ValueError('source size')
        m=parse_compilation_model(a.source.read_text(),str(a.source))
        if a.verify:
            c=strict_json((a.output/'certificate.json').read_text())
            base={'format','source_certificate','partition_certificate','c_sha256','executable_sha256','compiler_flags','compiler_id','proof_scope'}
            if type(c) is not dict or c.get('format') not in ('glyph.compiled-bit.v1','glyph.compiled-bit.v2','glyph.compiled-bit.v3','glyph.compiled-bit.v4','glyph.compiled-bit.v5','glyph.compiled-bit.v6','glyph.compiled-bit.v7','glyph.compiled-bit-periodic.v1','glyph.compiled-bit-periodic.v2','glyph.compiled-bit-periodic.v3','glyph.compiled-bit-periodic.v4','glyph.compiled-bit-periodic.v5','glyph.compiled-bit-periodic.v6') or set(c)!=(base|{'native_plan'} if c['format'].endswith(('.v2','.v3','.v4','.v5','.v6','.v7')) else base) or a.periodic and not c['format'].startswith('glyph.compiled-bit-periodic.') or c['source_certificate']['function']!=a.function:raise ValueError('compiled certificate shape')
            p=verify(m,c['source_certificate'],c['partition_certificate'])
            emit=render
            if c['format']=='glyph.compiled-bit-periodic.v1':
                from .verified_bit_periodic_compiled import render_periodic
                emit=lambda p:render_periodic(p,legacy=True)
            elif c['format'] in ('glyph.compiled-bit-periodic.v2','glyph.compiled-bit-periodic.v3','glyph.compiled-bit-periodic.v4','glyph.compiled-bit-periodic.v5','glyph.compiled-bit-periodic.v6'):
                from .verified_bit_hybrid_compiled import compile_plan,render_hybrid
                plan=compile_plan(p,wide_orbits=c['format'].endswith(('.v3','.v4','.v5','.v6')),wide_inline=c['format'].endswith(('.v4','.v5','.v6')),constant_words=c['format'].endswith(('.v5','.v6')),saturating_words=c['format'].endswith('.v6'))
                if c['format'].endswith('.v6') and not plan[2].get('saturating_words'):raise ValueError('saturating artifact requires a proved saturating word')
                if c['format'].endswith('.v5') and not plan[2].get('constant_words'):raise ValueError('constant artifact requires a proved constant word')
                if c['format'].endswith(('.v3','.v4')) and 'wide_graphs' not in plan[2]:raise ValueError('wide artifact requires a wide BDD orbit')
                if json.dumps(plan[2],sort_keys=True,separators=(',',':'))!=json.dumps(c['native_plan'],sort_keys=True,separators=(',',':')):raise ValueError('native hybrid plan mismatch')
                emit=lambda p:render_hybrid(p,plan)
            elif c['format'] in ('glyph.compiled-bit.v2','glyph.compiled-bit.v3','glyph.compiled-bit.v4','glyph.compiled-bit.v5','glyph.compiled-bit.v6','glyph.compiled-bit.v7'):
                from .verified_bit_hybrid_compiled import compile_plan
                from .verified_bit_hybrid_events import render_events
                plan=compile_plan(p,mode='events',short_spans=c['format']!='glyph.compiled-bit.v2',wide_orbits=c['format'].endswith(('.v4','.v5','.v6','.v7')),wide_inline=c['format'].endswith(('.v5','.v6','.v7')),constant_words=c['format'].endswith(('.v6','.v7')),saturating_words=c['format'].endswith('.v7'))
                if c['format'].endswith('.v7') and not plan[2].get('saturating_words'):raise ValueError('saturating artifact requires a proved saturating word')
                if c['format'].endswith('.v6') and not plan[2].get('constant_words'):raise ValueError('constant artifact requires a proved constant word')
                if c['format'].endswith(('.v4','.v5')) and 'wide_graphs' not in plan[2]:raise ValueError('wide artifact requires a wide BDD orbit')
                if json.dumps(plan[2],sort_keys=True,separators=(',',':'))!=json.dumps(c['native_plan'],sort_keys=True,separators=(',',':')):raise ValueError('native hybrid event plan mismatch')
                emit=lambda p:render_events(p,plan)
            if (a.output/'engine.c').read_text()!=emit(p) or sha(a.output/'engine.c')!=c['c_sha256'] or sha(a.output/'engine')!=c['executable_sha256'] or c['compiler_flags'] not in [flags_for(k) for k in OPTIMIZATIONS] or (a.optimization and c['compiler_flags']!=flags_for(a.optimization)) or c['proof_scope']!=SCOPE or c['compiler_id']!=compiler_id(a.cc):raise ValueError('compiled artifact mismatch')
            with tempfile.TemporaryDirectory(prefix='glyph-bit-audit-') as d:
                d=Path(d);(d/'engine.c').write_text(emit(p));compile_c(a.cc,d/'engine.c',d/'engine',c['compiler_flags'])
                if sha(d/'engine')!=c['executable_sha256']:raise ValueError('independent native rebuild mismatch')
            print('Source partition, generated C and independently rebuilt binary matched (not machine-code proof)')
            return 0
        if a.output.exists():raise ValueError('new output directory required')
        p=prepare(m,a.function);emit=render;fmt='glyph.compiled-bit.v1';native_plan=None
        from .verified_bit_block_native import _event,_period
        strategy,plan,code=(_period if a.periodic else _event)(p)
        if a.periodic:
            fmt={'partitioned-hybrid-saturating':'glyph.compiled-bit-periodic.v6','partitioned-hybrid-constant':'glyph.compiled-bit-periodic.v5','partitioned-hybrid-wide':'glyph.compiled-bit-periodic.v4','partitioned-hybrid':'glyph.compiled-bit-periodic.v2'}.get(strategy,'glyph.compiled-bit-periodic.v1')
        else:
            fmt={'partitioned-hybrid-events-saturating':'glyph.compiled-bit.v7','partitioned-hybrid-events-constant':'glyph.compiled-bit.v6','partitioned-hybrid-events-wide':'glyph.compiled-bit.v5','partitioned-hybrid-events':'glyph.compiled-bit.v3'}.get(strategy,'glyph.compiled-bit.v1')
        if fmt.endswith(('.v2','.v3','.v4','.v5','.v6','.v7')):native_plan=plan
        emit=lambda p:code
        with tempfile.TemporaryDirectory(prefix='glyph-bit-build-',dir=a.output.parent) as d:
            d=Path(d);(d/'engine.c').write_text(emit(p))
            flags=flags_for(a.optimization or 'speed');compile_c(a.cc,d/'engine.c',d/'engine',flags)
            c={'format':fmt,'source_certificate':p.cert,'partition_certificate':p.partition_certificate(),'c_sha256':sha(d/'engine.c'),'executable_sha256':sha(d/'engine'),'compiler_flags':flags,'compiler_id':compiler_id(a.cc),'proof_scope':SCOPE}
            if native_plan is not None:c['native_plan']=native_plan
            (d/'certificate.json').write_text(json.dumps(c,indent=2)+'\n')
            a.output.mkdir(exist_ok=False)
            for k in ('engine.c','engine','certificate.json'):os.link(d/k,a.output/k)
        print('Compiled standalone bit engine:',a.output/'engine')
        return 0
    except (ValueError,OSError,GlyphError,subprocess.SubprocessError,KeyError,TypeError) as e:print('error:',e,file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
