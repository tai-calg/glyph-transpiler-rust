"""Create/verify source-specific data; separately build reusable native runtime."""
import argparse,json,os,sys,tempfile,subprocess
from pathlib import Path
from .assembly_frontend import parse_compilation_model
from .verified_bit_portfolio import prepare,verify
from .verified_resident_trace import plan,digest
from .verified_cli_json import strict_json
from .verified_bit_compile_cli import compiler_id
from .compiler import GlyphError
from .verified_region import Unsupported
from .verified_resident_affine import plan as affine_plan
from .verified_resident_modular import plan as modular_plan
FORMAT='glyph.resident-finite-trace.v1';MIXED_FORMAT='glyph.resident-mixed-trace.v1';VAR_MIXED_FORMAT='glyph.resident-variable-mixed-trace.v1';AFF_MIXED_FORMAT='glyph.resident-affine-mixed-trace.v1';AFFINE_FORMAT='glyph.resident-affine-trace.v1';MOD_FORMAT='glyph.resident-modular-trace.v1';SYM_FORMAT='glyph.resident-symbolic-affine-trace.v1';SYM_FORMAT2='glyph.resident-symbolic-affine-trace.v2';RUNTIME='glyph.resident-trace-runtime.v1';RUNTIME2='glyph.resident-trace-runtime.v2';RUNTIME3='glyph.resident-trace-runtime.v3';RUNTIME4='glyph.resident-trace-runtime.v4';RUNTIME5='glyph.resident-trace-runtime.v5';RUNTIME6='glyph.resident-trace-runtime.v6';RUNTIME7='glyph.resident-trace-runtime.v7';RUNTIME8='glyph.resident-trace-runtime.v8';RUNTIME9='glyph.resident-trace-runtime.v9';RUNTIME10='glyph.resident-trace-runtime.v10';RUNTIME11='glyph.resident-trace-runtime.v11';RUNTIME12='glyph.resident-trace-runtime.v12';RUNTIME13='glyph.resident-trace-runtime.v13';RUNTIME14='glyph.resident-trace-runtime.v14';RUNTIME15='glyph.resident-trace-runtime.v15';RUNTIME16='glyph.resident-trace-runtime.v16';RUNTIME17='glyph.resident-trace-runtime.v17';RUNTIME18='glyph.resident-trace-runtime.v18';RUNTIME19='glyph.resident-trace-runtime.v19';RUNTIME20='glyph.resident-trace-runtime.v20';RUNTIME21='glyph.resident-trace-runtime.v21';RUNTIME22='glyph.resident-trace-runtime.v22';RUNTIME23='glyph.resident-trace-runtime.v23';RUNTIME24='glyph.resident-trace-runtime.v24';FLAGS=['-std=c11','-O3','-shared','-fPIC']
def canonical(x):return json.dumps(x,sort_keys=True)
def publish(output,files):
    if output.exists():raise ValueError('new output directory required')
    with tempfile.TemporaryDirectory(prefix='glyph-resident-',dir=output.parent) as td:
        d=Path(td)
        for k,v in files.items():(d/k).write_bytes(v)
        output.mkdir()
        for k in files:os.link(d/k,output/k)

def mark_dual(sc,proof,checked):
    sc['mode']='glyph.typed-affine-cube-source-v2';sc['cross_checked_at_prepare']=checked
    proof['scope']='exact direct typed affine/cube source algebra; regenerated data bytes; independent canonical BDD root equality on verification or cross-checked preparation; optional full BDD plan rebuild; native runtime checks internal identities; no machine-code proof'

def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('source',type=Path);a.add_argument('--function',required=True);a.add_argument('--pulse',required=True);a.add_argument('--project-field',action='append');a.add_argument('--output',type=Path,required=True);a.add_argument('--bdd-source',action='store_true',help='force canonical BDD preparation (diagnostic comparison)');a.add_argument('--cross-check',action='store_true',help='also independently check canonical BDD roots during fresh symbolic preparation');a.add_argument('--full-bdd-rebuild',action='store_true',help='verify by additionally reconstructing all plan bytes through BDD route');a.add_argument('--verify',action='store_true');a=a.parse_args(argv)
    try:
        if a.full_bdd_rebuild and not a.verify:raise ValueError('full BDD rebuild is a verification option')
        if a.bdd_source and a.cross_check:raise ValueError('cross-check needs symbolic source path')
        if a.source.stat().st_size>4*1024**2:raise ValueError('source size')
        raw=a.source.read_bytes();model=parse_compilation_model(raw.decode(),str(a.source))
        if a.verify:
            if (a.output/'certificate.json').stat().st_size>8*1024**2:raise ValueError('resident certificate size')
            c=strict_json((a.output/'certificate.json').read_text())
            if type(c) is not dict or set(c)!={'format','source_certificate','partition_certificate','plan'} or c['format'] not in (FORMAT,MIXED_FORMAT,VAR_MIXED_FORMAT,AFF_MIXED_FORMAT,AFFINE_FORMAT,MOD_FORMAT,SYM_FORMAT,SYM_FORMAT2) or c['source_certificate']['function']!=a.function:raise ValueError('resident certificate shape')
            fields=c['plan']['projection']['requested_fields'];fm=c['format']
            if a.project_field is not None and a.project_field!=fields:raise ValueError('projection mismatch')
            if fm in (SYM_FORMAT,SYM_FORMAT2):
                if a.bdd_source:raise ValueError('symbolic certificate source mode mismatch')
                from .verified_resident_symbolic import prepare as symbolic,cross_check_roots
                data,proof,sc,pc=symbolic(model,a.function,a.pulse,fields,raw)
                if fm==SYM_FORMAT2:
                    checked=c['source_certificate'].get('cross_checked_at_prepare')
                    if type(checked) is not bool:raise ValueError('symbolic generation proof mode')
                    mark_dual(sc,proof,checked);cross_check_roots(model,a.function,sc)
                if fm==SYM_FORMAT or a.full_bdd_rebuild:
                    p=prepare(model,a.function);bdd,_=affine_plan(p,a.pulse,fields)
                    if bdd!=data:raise ValueError('symbolic vs independent canonical BDD plan mismatch')
            else:
                p=verify(model,c['source_certificate'],c['partition_certificate'])
                if fm in (MIXED_FORMAT,VAR_MIXED_FORMAT,AFF_MIXED_FORMAT):data,proof=plan(p,a.pulse,fields,mixed=True,variable=fm!=MIXED_FORMAT,affine=fm==AFF_MIXED_FORMAT)
                else:data,proof=(plan if fm==FORMAT else modular_plan if fm==MOD_FORMAT else affine_plan)(p,a.pulse,fields)
                sc,pc=p.cert,p.partition_certificate()
        else:
            fields=a.project_field;fm=None
            if not a.bdd_source:
                from .verified_resident_symbolic import prepare as symbolic,cross_check_roots
                try:data,proof,sc,pc=symbolic(model,a.function,a.pulse,fields,raw)
                except Unsupported:
                    if a.cross_check:raise Unsupported('requested dual symbolic proof not admitted')
                else:
                    fm=SYM_FORMAT2;mark_dual(sc,proof,a.cross_check)
                    if a.cross_check:cross_check_roots(model,a.function,sc)
            if fm is None:
                p=prepare(model,a.function);sc,pc=p.cert,p.partition_certificate()
                from .verified_resident_dispatch import plan_bdd
                data,proof=plan_bdd(p,a.pulse,fields)
                fm=AFF_MIXED_FORMAT if data.startswith(b'GLYRES04') else VAR_MIXED_FORMAT if data.startswith(b'GLYRES03') else MIXED_FORMAT if data.startswith(b'GLYRES02') else MOD_FORMAT if data.startswith(b'GLYMOD01') else AFFINE_FORMAT if proof['mode'].startswith('resident-affine') else FORMAT
        actual=dict(format=fm,source_certificate=sc,partition_certificate=pc,plan=proof)
        if a.verify:
            if canonical(c)!=canonical(actual) or (a.output/'plan.bin').stat().st_size!=len(data) or (a.output/'plan.bin').read_bytes()!=data:raise ValueError('independent source/plan bytes mismatch')
            print('Verified exact resident plan from canonical source');return 0
        publish(a.output,{'certificate.json':(json.dumps(actual,indent=2)+'\n').encode(),'plan.bin':data});print('Prepared source-certified resident plan:',a.output);return 0
    except (ValueError,OSError,GlyphError,KeyError,TypeError) as e:print('error:',e,file=sys.stderr);return 2

def runtime_main(argv=None):
    a=argparse.ArgumentParser(description='Build once, independently verify reusable native runtime');a.add_argument('--output',type=Path,required=True);a.add_argument('--cc',default='cc');a.add_argument('--version',type=int,choices=(1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24));a.add_argument('--verify',action='store_true');a=a.parse_args(argv)
    try:
        root=Path(__file__).resolve().parent/'resources';version=a.version or 24
        if a.verify:
            stored=strict_json((a.output/'runtime.json').read_text());fm=stored.get('format')
            if fm not in (RUNTIME,RUNTIME2,RUNTIME3,RUNTIME4,RUNTIME5,RUNTIME6,RUNTIME7,RUNTIME8,RUNTIME9,RUNTIME10,RUNTIME11,RUNTIME12,RUNTIME13,RUNTIME14,RUNTIME15,RUNTIME16,RUNTIME17,RUNTIME18,RUNTIME19,RUNTIME20,RUNTIME21,RUNTIME22,RUNTIME23,RUNTIME24):raise ValueError('resident runtime version')
            version=24 if fm==RUNTIME24 else 23 if fm==RUNTIME23 else 22 if fm==RUNTIME22 else 21 if fm==RUNTIME21 else 20 if fm==RUNTIME20 else 19 if fm==RUNTIME19 else 18 if fm==RUNTIME18 else 17 if fm==RUNTIME17 else 16 if fm==RUNTIME16 else 15 if fm==RUNTIME15 else 14 if fm==RUNTIME14 else 13 if fm==RUNTIME13 else 12 if fm==RUNTIME12 else 11 if fm==RUNTIME11 else 10 if fm==RUNTIME10 else 9 if fm==RUNTIME9 else 8 if fm==RUNTIME8 else 7 if fm==RUNTIME7 else 6 if fm==RUNTIME6 else 5 if fm==RUNTIME5 else 4 if fm==RUNTIME4 else 3 if fm==RUNTIME3 else 2 if fm==RUNTIME2 else 1
            if a.version is not None and a.version!=version:raise ValueError('resident runtime version mismatch')
        src={k:(root/(k if version==1 else k.replace('trace.',f'trace_v{version}.'))).read_bytes() for k in ('glyph_resident_trace.c','glyph_resident_trace.h')}
        if version>=3:src['glyph_resident_affine.c']=(root/f'glyph_resident_affine_v{version}.c').read_bytes()
        if version>=8:src['glyph_resident_modular.c']=(root/f'glyph_resident_modular_v{version}.c').read_bytes()
        with tempfile.TemporaryDirectory(prefix='glyph-resident-runtime-',dir=a.output.parent) as td:
            d=Path(td)
            for k,v in src.items():(d/k).write_bytes(v)
            subprocess.run([a.cc,*FLAGS,*(str(d/k) for k in src if k.endswith('.c')),'-o',str(d/'resident.so')],check=True,capture_output=True,timeout=120)
            binary=(d/'resident.so').read_bytes();c=dict(format=RUNTIME24 if version==24 else RUNTIME23 if version==23 else RUNTIME22 if version==22 else RUNTIME21 if version==21 else RUNTIME20 if version==20 else RUNTIME19 if version==19 else RUNTIME18 if version==18 else RUNTIME17 if version==17 else RUNTIME16 if version==16 else RUNTIME15 if version==15 else RUNTIME14 if version==14 else RUNTIME13 if version==13 else RUNTIME12 if version==12 else RUNTIME11 if version==11 else RUNTIME10 if version==10 else RUNTIME9 if version==9 else RUNTIME8 if version==8 else RUNTIME7 if version==7 else RUNTIME6 if version==6 else RUNTIME5 if version==5 else RUNTIME4 if version==4 else RUNTIME3 if version==3 else RUNTIME2 if version==2 else RUNTIME,source_hashes={k:digest(v) for k,v in src.items()},compiler=compiler_id(a.cc),flags=FLAGS,binary_sha256=digest(binary),scope='trusted generic native runtime independently rebuilt; source-specific plan verified separately; no machine-code proof')
            if a.verify:
                if canonical(strict_json((a.output/'runtime.json').read_text()))!=canonical(c) or any((a.output/k).read_bytes()!=v for k,v in src.items()) or (a.output/'resident.so').read_bytes()!=binary:raise ValueError('runtime independent rebuild mismatch')
                print('Verified reusable resident runtime independent rebuild');return 0
            publish(a.output,{**src,'resident.so':binary,'runtime.json':(json.dumps(c,indent=2)+'\n').encode()});print('Built reusable resident runtime:',a.output);return 0
    except (ValueError,OSError,subprocess.SubprocessError,KeyError,TypeError) as e:print('error:',e,file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
