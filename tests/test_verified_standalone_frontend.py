from __future__ import annotations
import json,sys,subprocess,tempfile,unittest
from pathlib import Path
from glyph.compiler import GlyphError
from glyph.verified_standalone_frontend import parse_standalone,parse_source,surface_admitted,StrictSurfaceUnsupported
from glyph.assembly_frontend import parse_compilation_model

ROOT=Path(__file__).resolve().parents[1]

class StandaloneFrontendTests(unittest.TestCase):
    def test_repository_corpus(self):
        count=0
        for path in sorted(ROOT.rglob('*.glyph')):
            if any(p in ('.git','build') for p in path.parts):continue
            raw=path.read_text()
            if not surface_admitted(raw):continue
            # Compare errors as well as exact source and original AST.
            try:full=parse_compilation_model(raw,str(path))
            except GlyphError:
                with self.assertRaises(GlyphError):parse_standalone(raw)
                continue
            try:fast=parse_standalone(raw)
            except StrictSurfaceUnsupported:continue
            self.assertEqual(full.program,fast.program,path)
            self.assertEqual(full.preprocess,fast.preprocess,path)
            self.assertEqual(full.specs,fast.specs,path)
            self.assertEqual(full.machines,fast.machines,path)
            self.assertEqual(full.systems,fast.systems,path)
            self.assertEqual(full.inline_effects,fast.inline_effects,path)
            self.assertEqual(full.ast_macros,fast.ast_macros,path)
            count+=1
        self.assertGreaterEqual(count,5)
    def test_fail_closed_surface(self):
        base='+Mode=Idle|Run\n*State(mode:Mode,n:u32)\n*Input(go:B)\n>step(s:State,x:Input):State\n  x.go >> State(Run,s.n)\n  _ >> s\n'
        self.assertTrue(surface_admitted(base));self.assertEqual(parse_standalone(base).program,parse_compilation_model(base).program)
        exclusions=[
            '# no comment fast path\n'+base,base.replace('\n','\r\n'),base.replace('  x.go','\tx.go'),
            '@N=2\n'+base,base+'machine M(s:State,x:Input)\n  next step\n',
            'system Sys\n  entry step\n'+base,base+'!effect(s:State):State\n',
            base+'~opaque(s:State):State\n',base+'?test(*State)=@A test\n',
            base.replace('Mode=Idle|Run','Mode=Idle|Run(u32)'),base.replace('go:B','go:Fn<B,B>'),
            base.replace('  _ >> s','  value:=s\n  value'),base.replace('  _ >> s','  _ >> s /> step'),
            base.replace('  _ >> s','  _ >> s?'),base.replace('  _ >> s','  _ >> s as State'),
            base.replace('*State','*__glyph_State'),base.replace('  _ >> s','  _ >> s # extra'),
            base.replace('  x.go >>','    x.go >>').replace('  _ >> s','  _ >> s # indentation'),
        ]
        for raw in exclusions:
            with self.subTest(raw=raw):
                with self.assertRaises((StrictSurfaceUnsupported,GlyphError)):parse_standalone(raw)
        # Auto is allowed to invoke the existing compiler only for a
        # rejected surface, never an error in a matched parser/validation.
        commented='# exact full fallback\n'+base
        self.assertEqual(parse_source(commented,'auto',frontend='auto').program,parse_compilation_model(commented,'auto').program)
        invalid=base.replace('  _ >> s','  x.go >> s')
        self.assertTrue(surface_admitted(invalid))
        with self.assertRaises(GlyphError):parse_source(invalid,'auto',frontend='auto')
    def test_region_proof_and_certificate_exact(self):
        from glyph.verified_region_plan_cli import compile_plan
        for index in range(48):
            raw=f'+Mode=Idle|Run|Stop\n*State(mode:Mode,n:u32)\n*Input(go:B,reset:B)\n>step(s:State,x:Input):State\n  x.reset >> State(Idle,0)\n  s.mode==Idle & x.go >> State(Run,0)\n  s.mode==Run & s.n<{100+index} >> State(Run,s.n+1)\n  s.mode==Run >> State(Stop,s.n)\n  _ >> s\n'
            if index%3==1:raw=raw.replace('>>','=>')
            if index%3==2:raw=raw.rstrip('\n')
            q=[]
            _,full,fc=compile_plan(raw,'step',q,frontend='full')
            _,fast,sc=compile_plan(raw,'step',q,frontend='strict')
            self.assertEqual(fast,full)
            self.assertEqual(fc,sc)
    def test_multi_proof_and_certificate_exact(self):
        from glyph.verified_multi_plan_cli import compile_plan
        # Distinct finite roots and variable affine dimensions/phase modes.
        for width in (3,7,13,31,63):
            for tap in (0,width//2,width-1):
                fs=','.join(f'a{i}:B' for i in range(width))
                shifted=','.join([f's.a{i}' for i in range(1,width)]+[f'((s.a0!=s.a{tap})!=x.inject)'])
                raw='\n'.join([
                    '+Phase=Even|Odd',
                    '*Control(phase:Phase,gate:B)',
                    '*CtrlIn(reset:B)',
                    '>ctrl(s:Control,x:CtrlIn):Control',
                    '  x.reset >> Control(Even,false)',
                    '  s.phase==Even >> Control(Odd,true)',
                    '  _ >> Control(Even,false)',
                    '*Data('+fs+')','*Drive(enable:B,inject:B)','*Ext(inject:B)',
                    '>data(s:Data,x:Drive):Data','  x.enable >> Data('+shifted+')','  _ >> s',
                    '*Top(a:Control,b:Control,data:Data)','*Input(control:CtrlIn,ext:Ext)',
                    '>step(s:Top,x:Input):Top=Top(ctrl(s.a,x.control),ctrl(s.b,x.control),data(s.data,Drive(s.a.gate,x.ext.inject)))',''])
                specs={'a':{'backend':'finite','queries':[]},'b':{'backend':'finite','queries':[]},'data':{'backend':'affine','queries':[]}}
                _,full,fc=compile_plan(raw,'step',specs,frontend='full')
                _,fast,sc=compile_plan(raw,'step',specs,frontend='strict')
                self.assertEqual(fast,full);self.assertEqual(fc,sc)
    def test_fresh_strict_does_not_load_full_frontend(self):
        # subprocess avoids a false result due to imports by other tests.
        code='from glyph.verified_standalone_frontend import parse_standalone; import sys; parse_standalone("*State(n:u32)\\n>identity(s:State):State=s\\n"); assert "glyph.artifacts" not in sys.modules; assert "glyph.assembly_frontend" not in sys.modules'
        subprocess.run([sys.executable,'-c',code],check=True)
