"""Build/check recovered proof-directed virtual observation backend."""
import argparse,json,subprocess,sys
from pathlib import Path
from glyph.compilation import CompilationPipeline
from glyph.compiler import GlyphError
from glyph.verified_region import prepare,verify
from glyph.verified_region_native import render
from glyph.verified_finite import prepare_finite,verify_finite
from glyph.verified_finite_native import render as render_finite
from glyph.verified_sim_cli import strict_json
from glyph.verified_affine import prepare_affine,verify_affine
from glyph.verified_affine_native import render as render_affine
def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path)
    p.add_argument('--backend',choices=('region','finite','affine','hybrid','coupled','coupled-bank','graph','joint-affine','joint-partitioned','semantic-affine','multi-control'),default='region');p.add_argument('--function')
    p.add_argument('--queries',type=Path);p.add_argument('--affine-layout',choices=('separated','augmented'));p.add_argument('--mask-summaries',action='store_true');p.add_argument('--cpp-output',type=Path);p.add_argument('--certificate',type=Path);p.add_argument('--binary',type=Path);p.add_argument('--verify',type=Path)
    a=p.parse_args(argv)
    try:
        m=CompilationPipeline().compile_text(a.source.read_text(),str(a.source)).model
        if a.backend in ('hybrid','coupled','coupled-bank','graph','joint-affine','joint-partitioned','semantic-affine','multi-control'):
            if a.backend=='hybrid':
                from glyph.verified_hybrid import prepare_hybrid as prepare_composed,verify_hybrid as verify_composed
            elif a.backend=='coupled':
                from glyph.verified_coupled import prepare_coupled as prepare_composed,verify_coupled as verify_composed
            elif a.backend=='coupled-bank':
                from glyph.verified_coupled_bank import prepare_bank as prepare_composed,verify_bank as verify_composed
            elif a.backend=='graph':
                from glyph.verified_dependency_graph import prepare_graph as prepare_composed,verify_graph as verify_composed
            elif a.backend=='joint-affine':
                from glyph.verified_joint_affine import prepare_joint as prepare_composed,verify_joint as verify_composed
            elif a.backend=='joint-partitioned':
                from glyph.verified_joint_affine import prepare_partitioned as prepare_composed,verify_partitioned as verify_composed
            elif a.backend=='semantic-affine':
                from glyph.verified_joint_affine import prepare_semantic as prepare_composed,verify_semantic as verify_composed
            else:
                from glyph.verified_multi_control import prepare_multi as prepare_composed,verify_multi as verify_composed
            if a.verify:
                if any((a.function,a.cpp_output,a.certificate,a.binary,a.queries,a.mask_summaries,a.affine_layout)):raise ValueError('verify is standalone')
                verify_composed(m,strict_json(a.verify.read_text()));print('certificate OK');return 0
            if not all((a.function,a.queries,a.certificate)) or any((a.cpp_output,a.binary,a.affine_layout,a.mask_summaries)):
                raise ValueError('composed backend requires function, component contracts and certificate; use glyph-sim for native builds')
            if a.certificate.exists() or a.certificate.resolve() in (a.source.resolve(),a.queries.resolve()):raise ValueError('output exists')
            if a.queries.stat().st_size>1024*1024:raise ValueError('query file too large')
            plan=prepare_composed(m,a.function,strict_json(a.queries.read_text()))
            with a.certificate.open('x') as f:json.dump(plan.certificate(),f,indent=2);f.write('\n')
            print('checked composition');return 0
        prep,check,code={'region':(prepare,verify,render),'finite':(prepare_finite,verify_finite,render_finite),'affine':(prepare_affine,verify_affine,render_affine)}[a.backend]
        if a.verify:
            if any((a.function,a.cpp_output,a.certificate,a.binary,a.queries,a.mask_summaries,a.affine_layout)):raise ValueError('verify is standalone')
            check(m,strict_json(a.verify.read_text()));print('certificate OK');return 0
        if not all((a.function,a.cpp_output,a.certificate)):raise ValueError('function, cpp output, certificate required')
        paths=[a.cpp_output,a.certificate]+([a.binary] if a.binary else [])
        if any(x.exists() for x in paths) or len({x.resolve() for x in [a.source,*paths]})!=len(paths)+1:raise ValueError('output exists')
        if a.queries and a.queries.stat().st_size>1024*1024:raise ValueError('query file too large')
        plan=prep(m,a.function,strict_json(a.queries.read_text())) if a.queries else prep(m,a.function);
        if a.mask_summaries and a.backend!='finite':raise ValueError('mask summaries require finite backend')
        if a.affine_layout and a.backend!='affine':raise ValueError('affine layout requires affine backend')
        a.cpp_output.write_text(render_finite(plan,mask_summaries=a.mask_summaries) if a.backend=='finite' else render_affine(plan,layout=a.affine_layout or 'separated') if a.backend=='affine' else code(plan));a.certificate.write_text(json.dumps(plan.certificate(),indent=2)+'\n')
        if a.binary:subprocess.run(['g++','-std=c++20','-O3',str(a.cpp_output),'-o',str(a.binary)],check=True,timeout=120)
        print('checked native observer');return 0
    except (OSError,ValueError,GlyphError,subprocess.SubprocessError) as e:print(e,file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
