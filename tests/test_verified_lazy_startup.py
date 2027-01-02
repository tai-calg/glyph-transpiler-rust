"""Fresh-process compatibility checks: no desktop dependency on headless path."""
import json,subprocess,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
BASE=json.loads((Path(__file__).with_name('glyph_v54_facade_snapshot.json')).read_text())
def execute(s):
    return subprocess.run([sys.executable,'-c',s],cwd=ROOT,capture_output=True,text=True,check=True).stdout

class LazyStartup(unittest.TestCase):
    def test_headless_compile_does_not_import_unrelated_desktop(self):
        x=execute("""
import sys
from glyph.verified_bit_compile_cli import main
from glyph.verified_bit_portfolio import prepare
from glyph.assembly_frontend import parse_compilation_model
m=parse_compilation_model(open('examples/verified_nested_alu32.glyph').read())
p=prepare(m,'step')
assert p.alu and p.cert['diagnostic_points']==408
for m in ('glyph.studio','glyph.compilation','glyph.editor_completion','glyph.incremental','glyph.compiled_live_image'):
    assert m not in sys.modules,m
print('pass')
""")
        self.assertEqual(x.strip(),'pass')
    def test_native_public_facade_and_ui_import_order_same_bytes(self):
        for first in ('glyph.studio_ui','glyph.studio','glyph.tooling_delivery_v2','glyph.editor_lexical_runtime','glyph.editor_completion','glyph.editor_lexical_index','glyph.live_studio_ui'):
            src=f'import {first}\n'+"""
import hashlib,json,glyph
from glyph import studio_ui,studio,editor_lexical_index,editor_lexical_runtime,editor_completion,compilation
h=lambda x:hashlib.sha256(x.encode()).hexdigest()
print(json.dumps({'exports':{k:[getattr(glyph,k).__module__,getattr(glyph,k).__name__] for k in glyph.__all__},'studio':h(studio.STUDIO_HTML),'studio_ui':h(studio_ui.STUDIO_HTML),'lex_worker':h(editor_lexical_index.LEXICAL_WORKER_JS),'lex_runtime':h(editor_lexical_runtime._SCRIPT),'completion':h(editor_completion._SCRIPT),'tooling_patch':getattr(compilation.build_diagram_bundle,'_glyph_tooling_delivery_v2',False)}))
"""
            with self.subTest(first=first):self.assertEqual(json.loads(execute(src)),BASE)
    def test_public_star_and_preprocess(self):
        x=execute("""
import glyph
from glyph import *
assert set(glyph.__all__)<=set(globals())
assert all(x in dir(glyph) for x in glyph.__all__)
assert preprocess_source('*State(x:B)').source
print('pass')
""")
        self.assertEqual(x.strip(),'pass')

    def test_canonical_primitive_equivalence_and_v54_certificate_replay(self):
        from glyph.verified_bit_portfolio import prepare,verify
        from glyph.assembly_frontend import parse_compilation_model
        def signature(c,unique):
            ids=[0,1]
            for v,l,h in c['reference_bdd_nodes']:
                key=v,ids[l],ids[h]
                if key not in unique:unique[key]=len(unique)+2
                ids.append(unique[key])
            return c['reference_bdd_order'],tuple(ids[i] for i in c['reference_bdd_roots'])
        for w in (32,64):
            m=parse_compilation_model((ROOT/f'examples/verified_nested_alu{w}.glyph').read_text())
            a=prepare(m,'step',direct_logic=False,packed_diagnostics=False,semantic_dispatch=False);b=prepare(m,'step')
            unique={};self.assertEqual(signature(a.cert,unique),signature(b.cert,unique))
            self.assertEqual(a.cert['diagnostic_points'],b.cert['diagnostic_points'])
            self.assertLessEqual(b.cert['source_bdd_created_nodes'],a.cert['source_bdd_created_nodes'])
            self.assertEqual(verify(m,a.cert,a.partition_certificate()).partition_certificate(),a.partition_certificate())

    def test_concrete_lanes_all_points_against_original_interpreter(self):
        import random
        from glyph.assembly_frontend import parse_compilation_model
        from glyph.verified_boolean_diagnostics import ConcreteLanes
        from glyph.verified_bit_portfolio import _tree,unpack,pack
        from glyph.verified_rtl_source_bdd import _source
        from glyph.pure_runtime import PureGlyphProgram
        from scripts.generate_verified_nested_alu import source
        # Random and exhaustive small assignments plus actual typed product equality.
        text=source(8,4).replace('x.marker)','((s.word==x.arg)|x.marker))')
        m=parse_compilation_model(text);_,_,c,*_=_source(m,'step')
        st=_tree(c['state_leaves']);it=_tree(c['input_leaves']);sw=c['state_width'];iw=c['input_width']
        r=random.Random(9001);samples=[0,(1<<(sw+iw))-1,*[1<<j for j in range(sw+iw)],*[r.getrandbits(sw+iw) for i in range(240)]]
        got=ConcreteLanes(m,samples).results('step',sw,iw);pure=PureGlyphProgram(m)
        want=tuple(pack(st,pure.invoke('step',{'s':unpack(st,z&((1<<sw)-1)),'x':unpack(it,z>>sw)}).to_dict()) for z in samples)
        self.assertEqual(got,want)
