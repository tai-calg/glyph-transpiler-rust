"""Synthesizable synchronous RTL for the pure Boolean product fragment.

Two independent paths:
  * typed AST -> SystemVerilog functions and a clocked register wrapper;
  * original AST -> canonical Boolean ANF reference network.
A SAT miter may prove the emitted combinational next-state circuit against
the source reference for every bit assignment. This does not imply timing,
CDC/metastability, FPGA place-and-route, or full machine-code verification.
No host effects or physical control.
"""
from dataclasses import dataclass
import hashlib,itertools,json,random,subprocess,tempfile
from pathlib import Path
from .compiler import (ProductDecl,FunctionDecl,SumDecl,NameExpr,BoolExpr,
                       FieldExpr,CallExpr,UnaryExpr,BinaryExpr,TypeRef)
from .verified_region import Unsupported
from .verified_affine import ANF,set_bits
from .pure_runtime import PureGlyphProgram

MAX_BITS=256
MAX_FUNCTIONS=64
MAX_SOURCE_POLYNOMIAL_TERMS=131072


@dataclass(frozen=True)
class Layout:
    name:str
    width:int
    fields:tuple=() # name, layout, low bit
    def leaves(self,prefix=()):
        if not self.fields:return (prefix,)
        return tuple(v for name,t,_ in self.fields for v in t.leaves(prefix+(name,)))


BOOL=Layout('B',1)

def declarations(model):
    ds=model.program.declarations
    if (model.specs or model.systems or model.inline_effects or model.opaques or model.blocks or model.lambdas or getattr(model,'assemblies',()) or
        any(not isinstance(d,(ProductDecl,FunctionDecl,SumDecl)) for d in ds)):
        raise Unsupported('RTL requires standalone pure product source')
    if len({d.name for d in ds})!=len(ds):raise Unsupported('duplicate RTL source name')
    if len([d for d in ds if isinstance(d,FunctionDecl)])>MAX_FUNCTIONS:raise Unsupported('RTL function budget')
    return {d.name:d for d in ds if isinstance(d,ProductDecl)}, {d.name:d for d in ds if isinstance(d,FunctionDecl)}, {d.name for d in ds if isinstance(d,SumDecl)}


class Lower:
    """Typed structural renderer. The symbolic source evaluator below does
    not consume this renderer's output or IR."""
    def __init__(self,model):
        self.products,self.functions,self.sums=declarations(model)
        self.layouts={};self.visiting_types=set();self.visiting_functions=set();self.emitted={};self.order=[];self.slices={}
        self.ids={name:f'glyph_fn_{i}' for i,name in enumerate(self.functions)}
    def ty(self,ref):
        if ref.args:raise Unsupported('RTL generic type')
        name=ref.name
        if name in ('B','bool') and name not in self.products and name not in self.sums:return BOOL
        if name in self.layouts:return self.layouts[name]
        if name not in self.products or name in self.visiting_types:raise Unsupported('RTL only acyclic Boolean products; enum and integer need explicit encoding proof')
        self.visiting_types.add(name)
        try:
            ds=self.products[name].fields
            if not ds or len({f.name for f in ds})!=len(ds):raise Unsupported('RTL product fields')
            fields=[];width=0
            for f in ds:
                t=self.ty(f.ty);fields.append((f.name,t,width));width+=t.width
            if width>MAX_BITS:raise Unsupported('RTL product bit budget')
            t=Layout(name,width,tuple(fields));self.layouts[name]=t;return t
        finally:self.visiting_types.remove(name)
    def expr(self,e,env):
        if isinstance(e,NameExpr) and e.name in env:return env[e.name]
        if isinstance(e,BoolExpr):return BOOL,"1'b1" if e.value else "1'b0"
        if isinstance(e,FieldExpr):
            t,x=self.expr(e.base,env)
            for k,child,offset in t.fields:
                if k==e.field:
                    # Sized shift casts can be context-determined in HDL
                    # frontends. A typed slice function has explicit full
                    # input width and constant part-select, with no
                    # implicit truncation before a nested shift.
                    key=(t.width,offset,child.width)
                    fn=f'glyph_slice_{t.width}_{offset}_{child.width}'
                    self.slices[key]=f"function automatic logic [{child.width-1}:0] {fn}(input logic [{t.width-1}:0] v); {fn}=v[{offset+child.width-1}:{offset}]; endfunction"
                    return child,f'{fn}({x})'
            raise Unsupported('RTL unknown product field')
        if isinstance(e,UnaryExpr) and e.op=='!':
            t,x=self.expr(e.expr,env)
            if t==BOOL:return BOOL,f'(!({x}))'
        if isinstance(e,BinaryExpr):
            lt,l=self.expr(e.left,env);rt,r=self.expr(e.right,env)
            if lt==rt and e.op in ('=','==','!='):
                return BOOL,f'(({l}) {"!=" if e.op=="!=" else "=="} ({r}))'
            if lt==rt==BOOL and e.op in ('&','|'):return BOOL,f'(({l}) {e.op} ({r}))'
        if isinstance(e,CallExpr) and isinstance(e.callee,NameExpr):
            n=e.callee.name;args=[self.expr(a,env) for a in e.args]
            if n in self.products:
                t=self.ty(TypeRef(n))
                if tuple(x[0] for x in args)!=tuple(v for _,v,_ in t.fields):raise Unsupported('RTL constructor signature')
                return t,'{'+','.join(x[1] for x in reversed(args))+'}'
            if n in self.functions:
                f=self.functions[n];expected=tuple(self.ty(x.ty) for x in f.params)
                if tuple(x[0] for x in args)!=expected:raise Unsupported('RTL function signature')
                self.emit(n)
                return self.ty(f.return_type),self.ids[n]+'('+','.join(x[1] for x in args)+')'
        raise Unsupported('unsupported RTL expression')
    def emit(self,name):
        if name in self.emitted:return
        if name in self.visiting_functions:raise Unsupported('recursive RTL call')
        self.visiting_functions.add(name)
        try:
            f=self.functions[name];rt=self.ty(f.return_type)
            if not f.params or len({p.name for p in f.params})!=len(f.params):raise Unsupported('RTL function parameters')
            env={p.name:(self.ty(p.ty),f'p{i}') for i,p in enumerate(f.params)}
            ports=', '.join(f'input logic [{t.width-1}:0] {x}' for t,x in env.values())
            def value(e):
                t,x=self.expr(e,env)
                if t!=rt:raise Unsupported('RTL return type')
                return x
            if f.expression is not None and not f.guards:
                body=f'{self.ids[name]} = {value(f.expression)};'
            else:
                if f.expression is not None or not f.guards or f.guards[-1].condition is not None or any(g.condition is None for g in f.guards[:-1]):raise Unsupported('RTL ordered default')
                parts=[]
                for g in f.guards[:-1]:
                    t,c=self.expr(g.condition,env)
                    if t!=BOOL:raise Unsupported('RTL guard type')
                    parts.append(f'if ({c}) {self.ids[name]} = {value(g.value)};')
                parts.append(f'{self.ids[name]} = {value(f.guards[-1].value)};')
                body=' else '.join(parts)
            self.emitted[name]=f'function automatic logic [{rt.width-1}:0] {self.ids[name]}({ports});\n  begin\n    {body}\n  end\nendfunction\n'
            self.order.append(name)
        finally:self.visiting_functions.remove(name)


@dataclass(frozen=True)
class SymbolicProduct:
    name:str
    fields:tuple # name, symbolic value


class SymbolicSource:
    """Independent canonical Boolean algebra interpreter for actual source.
    It never uses the emitted RTL expressions or renderer's field offsets.
    """
    def __init__(self,model):
        self.products,self.functions,self.sums=declarations(model)
        self.anf=ANF();self.calls=set();self.memo={};self.memo_limit=1024;self.bit=0
    def constant(self,v):return frozenset({0}) if v else frozenset()
    def variable(self,i):return frozenset({1<<i})
    def is_boolean(self,x):return type(x) is frozenset
    def is_bool(self,ref):return not ref.args and ref.name in ('B','bool') and ref.name not in self.products and ref.name not in self.sums
    def input(self,ref,seen=(),prefix=()):
        if self.is_bool(ref):
            i=self.bit;self.bit+=1
            if self.bit>2*MAX_BITS:raise Unsupported('symbolic RTL input budget')
            return self.variable(i),(prefix,)
        if ref.args or ref.name not in self.products or ref.name in seen:raise Unsupported('symbolic Boolean product only')
        entries=[];leaves=[]
        for f in self.products[ref.name].fields:
            v,l=self.input(f.ty,(*seen,ref.name),prefix+(f.name,));entries.append((f.name,v));leaves.extend(l)
        return SymbolicProduct(ref.name,tuple(entries)),tuple(leaves)
    def shape(self,ref,x):
        if self.is_bool(ref):return self.is_boolean(x)
        if ref.args or ref.name not in self.products or not isinstance(x,SymbolicProduct) or x.name!=ref.name:return False
        fs=self.products[ref.name].fields
        return tuple(f.name for f in fs)==tuple(k for k,_ in x.fields) and all(self.shape(f.ty,v) for f,(_,v) in zip(fs,x.fields))
    def eq(self,a,b):
        if self.is_boolean(a) and self.is_boolean(b):return self.anf.xor(self.anf.xor(a,b),self.constant(True))
        if isinstance(a,SymbolicProduct) and isinstance(b,SymbolicProduct) and a.name==b.name and tuple(k for k,_ in a.fields)==tuple(k for k,_ in b.fields):
            out=self.constant(True)
            for (_,x),(_,y) in zip(a.fields,b.fields):out=self.anf.mul(out,self.eq(x,y))
            return out
        raise Unsupported('symbolic equality types')
    def select(self,c,a,b):
        if a==b:return a
        if self.is_boolean(a) and self.is_boolean(b):return self.anf.xor(b,self.anf.mul(c,self.anf.xor(a,b)))
        if isinstance(a,SymbolicProduct) and isinstance(b,SymbolicProduct) and a.name==b.name and tuple(k for k,_ in a.fields)==tuple(k for k,_ in b.fields):
            return SymbolicProduct(a.name,tuple((k,self.select(c,x,y)) for (k,x),(_,y) in zip(a.fields,b.fields)))
        raise Unsupported('symbolic mux types')
    def expr(self,e,env):
        self.anf.charge()
        if isinstance(e,NameExpr) and e.name in env:return env[e.name]
        if isinstance(e,BoolExpr):return self.constant(e.value)
        if isinstance(e,FieldExpr):
            v=self.expr(e.base,env)
            if isinstance(v,SymbolicProduct):
                for k,x in v.fields:
                    if k==e.field:return x
            raise Unsupported('symbolic unknown field')
        if isinstance(e,UnaryExpr) and e.op=='!':
            v=self.expr(e.expr,env)
            if self.is_boolean(v):return self.anf.xor(v,self.constant(True))
        if isinstance(e,BinaryExpr):
            a=self.expr(e.left,env);b=self.expr(e.right,env)
            if e.op in ('=','==','!='):
                v=self.eq(a,b);return self.anf.xor(v,self.constant(True)) if e.op=='!=' else v
            if self.is_boolean(a) and self.is_boolean(b):
                if e.op=='&':return self.anf.mul(a,b)
                if e.op=='|':return self.anf.xor(self.anf.xor(a,b),self.anf.mul(a,b))
        if isinstance(e,CallExpr) and isinstance(e.callee,NameExpr):
            n=e.callee.name;args=tuple(self.expr(v,env) for v in e.args)
            if n in self.products:
                f=self.products[n]
                if len(args)!=len(f.fields) or not all(self.shape(x.ty,v) for x,v in zip(f.fields,args)):raise Unsupported('symbolic constructor types')
                return SymbolicProduct(n,tuple((x.name,v) for x,v in zip(f.fields,args)))
            if n in self.functions:return self.call(n,args)
        raise Unsupported('symbolic RTL expression')
    def call(self,name,args):
        if name in self.calls:raise Unsupported('recursive symbolic RTL call')
        f=self.functions[name]
        if len(args)!=len(f.params) or not all(self.shape(p.ty,x) for p,x in zip(f.params,args)):raise Unsupported('symbolic function types')
        key=(name,args)
        if key in self.memo:return self.memo[key]
        self.calls.add(name)
        try:
            env={p.name:x for p,x in zip(f.params,args)}
            if f.expression is not None and not f.guards:v=self.expr(f.expression,env)
            else:
                if f.expression is not None or not f.guards or f.guards[-1].condition is not None or any(g.condition is None for g in f.guards[:-1]):raise Unsupported('symbolic ordered default')
                v=self.expr(f.guards[-1].value,env)
                for g in reversed(f.guards[:-1]):
                    c=self.expr(g.condition,env)
                    if not self.is_boolean(c):raise Unsupported('symbolic guard Boolean')
                    v=self.select(c,self.expr(g.value,env),v)
            if not self.shape(f.return_type,v):raise Unsupported('symbolic return type')
            if len(self.memo)<self.memo_limit:self.memo[key]=v
            return v
        finally:self.calls.remove(name)
    def bits(self,x):
        if self.is_boolean(x):return (x,)
        return tuple(v for _,a in x.fields for v in self.bits(a))


def truth(poly,z):return bool(sum(1 for term in poly if z&term==term)&1)

def digest(s):return hashlib.sha256(s.encode()).hexdigest()

def lower_rtl(model,function):
    lower=Lower(model)
    f=lower.functions.get(function)
    if f is None or len(f.params)!=2:raise Unsupported('RTL next-state function requires two params')
    st,it=(lower.ty(p.ty) for p in f.params)
    if not st.fields or not it.fields or lower.ty(f.return_type)!=st:raise Unsupported('RTL state/input/result product')
    lower.emit(function)
    sw,iw=st.width,it.width
    declarations_='\n'.join([*lower.slices.values(),*(lower.emitted[n] for n in lower.order)])
    rtl=f'''// Glyph pure Boolean product RTL: first declared leaf is LSB.
// No physical controller or target-specific timing assumptions.
module glyph_next(input logic [{sw-1}:0] current_state,
                  input logic [{iw-1}:0] inputs,
                  output logic [{sw-1}:0] next_state);
{declarations_}
assign next_state = {lower.ids[function]}(current_state, inputs);
endmodule

module glyph_clocked(input logic clk, input logic load,
                     input logic [{sw-1}:0] initial_state,
                     input logic [{iw-1}:0] inputs,
                     output logic [{sw-1}:0] state);
logic [{sw-1}:0] next_state;
glyph_next transition(.current_state(state),.inputs(inputs),.next_state(next_state));
always_ff @(posedge clk) begin
  if (load) state <= initial_state;
  else state <= next_state;
end
endmodule
'''
    return f,st,it,rtl

def prepare_rtl(model,function):
    f,st,it,rtl=lower_rtl(model,function)
    sw,iw=st.width,it.width
    sym=SymbolicSource(model);ss,sl=sym.input(f.params[0].ty);iv,il=sym.input(f.params[1].ty)
    if sl!=st.leaves() or il!=it.leaves() or sym.bit!=sw+iw:raise AssertionError('RTL layout cross-check')
    rows=tuple(tuple(sorted(x)) for x in sym.bits(sym.call(function,(ss,iv))))
    if len(rows)!=sw or sum(map(len,rows))>MAX_SOURCE_POLYNOMIAL_TERMS:raise Unsupported('RTL source polynomial budget')
    # Independent concrete original source checks bind bit layout and output.
    rt=PureGlyphProgram(model)
    def mapping(t,z,off=0):
        if t==BOOL:return bool(z>>off&1)
        return {k:mapping(v,z,off+lo) for k,v,lo in t.fields}
    def flatten(t,x):
        if t==BOOL:return int(x)
        return sum(flatten(v,x[k])<<lo for k,v,lo in t.fields)
    rng=random.Random(20270101);points=[0,(1<<(sw+iw))-1,*[1<<j for j in range(sw+iw)],*[rng.getrandbits(sw+iw) for _ in range(64)]]
    for z in points:
        actual=rt.invoke(function,{f.params[0].name:mapping(st,z),f.params[1].name:mapping(it,z>>sw)})
        got=sum(int(truth(row,z))<<j for j,row in enumerate(rows))
        if got!=flatten(st,actual):raise Unsupported('RTL symbolic source diagnostic mismatch')
    def var(j):return f'current_state[{j}]' if j<sw else f'inputs[{j-sw}]'
    def polynomial(row):
        return ' ^ '.join('('+(' & '.join(var(j) for j in set_bits(term)) or "1'b1")+')' for term in row) or "1'b0"
    reference=render_source_reference(sw,iw,''.join(f'assign next_state[{i}] = {polynomial(row)};\n' for i,row in enumerate(rows)))
    certificate={'mode':'glyph_boolean_rtl_anf_v1','function':function,'source_sha256':digest(model.preprocess.source),
                 'state_leaves':sl,'input_leaves':il,'state_width':sw,'input_width':iw,
                 'source_anf':rows,'diagnostic_points':len(points),'rtl_sha256':digest(rtl),'reference_sha256':digest(reference),
                 'proof_scope':'Boolean next-state and synchronous load/step equivalence; SAT verification separate; no analog timing/CDC'}
    return rtl,reference,certificate


def render_source_reference(sw,iw,body):
    return f'''// Independently derived canonical source Boolean ANF.
module glyph_reference(input wire [{sw-1}:0] current_state,
                       input wire [{iw-1}:0] inputs,
                       output wire [{sw-1}:0] next_state);
'''+body+f'''endmodule
module glyph_miter(input wire [{sw-1}:0] current_state,
                   input wire [{iw-1}:0] inputs,
                   output wire mismatch);
wire [{sw-1}:0] actual,expected;
glyph_next impl(.current_state(current_state),.inputs(inputs),.next_state(actual));
glyph_reference spec(.current_state(current_state),.inputs(inputs),.next_state(expected));
assign mismatch = |(actual ^ expected);
endmodule

module glyph_clock_miter(input wire clk, input wire load,
                         input wire [{sw-1}:0] initial_state,
                         input wire [{iw-1}:0] inputs,
                         output wire mismatch);
wire [{sw-1}:0] actual,expected_next;
reg [{sw-1}:0] expected_state;
glyph_clocked impl(.clk(clk),.load(load),.initial_state(initial_state),.inputs(inputs),.state(actual));
glyph_reference spec(.current_state(expected_state),.inputs(inputs),.next_state(expected_next));
always @(posedge clk) begin
  if (load) expected_state <= initial_state;
  else expected_state <= expected_next;
end
assign mismatch = |(actual ^ expected_state);
endmodule
'''

def verify_rtl(model,cert,rtl,reference):
    if type(cert) is not dict or type(cert.get('function')) is not str:raise Unsupported('RTL certificate format')
    a,b,c=prepare_rtl(model,cert['function'])
    canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if a!=rtl or b!=reference or canonical(c)!=canonical(cert):raise Unsupported('RTL certificate/source/bytes mismatch')
    return c


def sat_verify(yosys,rtl,reference,*,sequential=True,combinational=True):
    """Prove combinational equivalence and optionally synchronous register
    base (load) and induction step (equal pre-state -> equal next-state).
    Unconstrained initial Boolean registers, arbitrary held inputs.
    """
    import time
    exe=str(yosys)
    if '/' in exe:exe=str(Path(exe).resolve())
    with tempfile.TemporaryDirectory(prefix='glyph-rtl-sat-') as d:
        root=Path(d);(root/'impl.sv').write_text(rtl);(root/'ref.sv').write_text(reference)
        cases=[('combinational','glyph_miter','sat -verify -prove mismatch 0 -show-inputs -show-outputs')] if combinational else []
        if not sequential and not combinational:raise ValueError('no SAT obligation')
        if sequential:
            cases.extend([
                ('load_base','glyph_clock_miter','sat -verify -seq 2 -set-at 1 load 1 -prove-skip 1 -prove mismatch 0 -show-inputs -show-outputs'),
                ('one_step_induction','glyph_clock_miter','sat -verify -seq 2 -set-at 1 mismatch 0 -prove-skip 1 -prove mismatch 0 -show-inputs -show-outputs')])
        reports=[];logs=[]
        for name,top,proof in cases:
            cmd=[exe,'-Q','-T','-p',f'read_verilog -sv impl.sv ref.sv; hierarchy -check -top {top}; proc; flatten; opt -keepdc; {proof}']
            begin=time.perf_counter();r=subprocess.run(cmd,cwd=d,capture_output=True,text=True,timeout=120);elapsed=(time.perf_counter()-begin)*1000
            if r.returncode or 'SAT proof finished - no model found: SUCCESS!' not in r.stdout:
                raise Unsupported(f'RTL SAT equivalence {name} failed (exit {r.returncode}): '+(r.stderr+'\n'+r.stdout)[-1600:])
            reports.append({'case':name,'equivalent':True,'elapsed_ms':elapsed});logs.append(f'=== {name} ===\n'+r.stdout+r.stderr)
        version=subprocess.check_output([exe,'-V'],text=True,timeout=15).strip()
        return {'equivalent':True,'tool':version,'elapsed_ms':sum(r['elapsed_ms'] for r in reports),'rtl_sha256':digest(rtl),'reference_sha256':digest(reference),
                'result':'; '.join(x for x in ('combinational all Boolean inputs' if combinational else '', 'synchronous load base and equal-prestate induction' if sequential else '') if x),
                'proofs':reports,'log':'\n'.join(logs)}


def synthesize_rtl(yosys,rtl,reference,*,abc=None):
    """Generic gate mapping followed by actual equivalence proof of the
    clocked netlist. Generic cell counts are NOT technology area/timing.
    """
    import re,time
    exe=str(yosys)
    if '/' in exe:exe=str(Path(exe).resolve())
    mapping=''
    if abc is not None:
        path=str(Path(abc).resolve())
        # The path is interpolated into a Yosys command, never shell code.
        if not re.fullmatch(r'[A-Za-z0-9_./+\-]+',path):raise ValueError('unsupported ABC executable path')
        mapping=f'; abc -exe {path} -g simple'
    with tempfile.TemporaryDirectory(prefix='glyph-rtl-synth-') as d:
        root=Path(d);(root/'impl.sv').write_text(rtl)
        command='read_verilog -sv impl.sv; synth -top glyph_clocked -flatten -noabc'+mapping+'; clean; tee -o stat.json stat -json; ltp -noff; write_verilog -noattr netlist.v'
        t=time.perf_counter();r=subprocess.run([exe,'-Q','-T','-p',command],cwd=d,capture_output=True,text=True,timeout=120);elapsed=(time.perf_counter()-t)*1000
        if r.returncode:raise Unsupported(f'RTL synthesis failed (exit {r.returncode}): '+(r.stderr+'\n'+r.stdout)[-1600:])
        net=(root/'netlist.v').read_text();stats=json.loads((root/'stat.json').read_text())
        if stats.get('design',{}).get('num_cells',0)<1:raise Unsupported('missing generic synthesis statistics')
        proof=sat_verify(exe,net,reference,sequential=True,combinational=False)
        return net,{'synthesis_ms':elapsed,'generic_mapping':'ABC simple gates' if abc else 'Yosys generic techmap',
                    'stats':stats,'logic_depth_proxy':int(re.search(r'length=(\d+)',r.stdout)[1]) if re.search(r'length=(\d+)',r.stdout) else None,'netlist_sha256':digest(net),'netlist_proof':proof,
                    'synthesis_log':r.stdout+r.stderr}
