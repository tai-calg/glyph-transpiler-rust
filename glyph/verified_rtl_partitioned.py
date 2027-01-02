"""Exact independent source control partition before Boolean ANF expansion.

Automatically derive top-level guard support from the symbolic source, split
only input bits (not state), and enumerate every control valuation. The
independent reference is a complete mux of bounded restricted ANFs, not a
flattened exponential polynomial. No inferred arithmetic used in reference.
"""
import random
from .verified_region import Unsupported
from .verified_affine import set_bits
from .verified_rtl import (lower_rtl,render_source_reference,SymbolicSource,BOOL,truth,digest,MAX_SOURCE_POLYNOMIAL_TERMS)
from .pure_runtime import PureGlyphProgram
from .verified_rtl_arithmetic import groups
from .verified_rtl_alu import polys,render_plans

MODE='glyph_boolean_rtl_partitioned_v1'
LABELS=('partitioned-structural','partitioned-alu','partitioned-alu-shared')
MAX_CONTROLS=3

class FixedSource(SymbolicSource):
    def __init__(self,model,fixed):
        super().__init__(model);self.fixed=fixed
    def input(self,ref,seen=(),prefix=()):
        at=self.bit
        v,l=super().input(ref,seen,prefix)
        if self.is_bool(ref) and at in self.fixed:
            v=frozenset({0}) if self.fixed[at] else frozenset()
        return v,l
    def select(self,c,a,b):
        if c==frozenset():return b
        if c==frozenset({0}):return a
        return super().select(c,a,b)

def source_partition(model,function):
    f,st,it,rtl=lower_rtl(model,function);sw,iw=st.width,it.width
    # Analyze original guard expressions, not renderer output/names.
    probe=SymbolicSource(model);ss,sl=probe.input(f.params[0].ty);iv,il=probe.input(f.params[1].ty)
    if sl!=st.leaves() or il!=it.leaves():raise AssertionError('partition layout')
    env={f.params[0].name:ss,f.params[1].name:iv};support=0
    for g in f.guards:
        if g.condition is None:continue
        c=probe.expr(g.condition,env)
        if type(c)!=frozenset:raise Unsupported('partition Boolean guards')
        for t in c:support|=t
    controls=tuple(set_bits(support))
    if not 1<=len(controls)<=MAX_CONTROLS or any(j<sw or j>=sw+iw for j in controls):
        raise Unsupported('bounded input-only top-level control partition required')
    tables=[]
    mask=sum(1<<j for j in controls)
    for k in range(1<<len(controls)):
        sym=FixedSource(model,{j:bool(k>>i&1) for i,j in enumerate(controls)})
        s,sleaves=sym.input(f.params[0].ty);x,xleaves=sym.input(f.params[1].ty)
        if (sleaves,xleaves,sym.bit)!=(sl,il,sw+iw):raise AssertionError('fixed source layout')
        rows=tuple(tuple(sorted(r)) for r in sym.bits(sym.call(function,(s,x))))
        if len(rows)!=sw or any(t&mask for r in rows for t in r):raise AssertionError('partition leaked fixed control')
        tables.append(rows)
    if sum(len(r) for tab in tables for r in tab)>MAX_SOURCE_POLYNOMIAL_TERMS:raise Unsupported('partition source term budget')
    def var(j):return f'current_state[{j}]' if j<sw else f'inputs[{j-sw}]'
    # Independently build a shared reduced decision DAG from the already
    # fixed-source canonical ANFs, checking every Shannon identity. Interleave
    # declared state/input bit positions (not candidate arithmetic metadata).
    # Unlike the exponential expanded ANF string this reference is compact.
    from .verified_rtl_opt import build_dag
    order=tuple(j for i in range(max(sw,iw)) for j in ((i,) if i<sw else ())+((sw+i,) if i<iw else ()))
    rows=tuple(r for tab in tables for r in tab)
    dag=build_dag(rows,order)
    def node(j):return "1'b0" if j==0 else "1'b1" if j==1 else f'reference_node_{j}'
    body=''
    for j,(v,a,b) in enumerate(dag.nodes,2):
        if a>=j or b>=j:raise AssertionError('reference DAG ordering')
        body+=f'wire {node(j)} = {var(v)} ? {node(b)} : {node(a)};\n'
    selector='{'+','.join(var(j) for j in reversed(controls))+'}'
    for j in range(sw):
        expr=node(dag.roots[(len(tables)-1)*sw+j])
        for k in reversed(range(len(tables)-1)):expr=f"({selector} == {len(controls)}'d{k}) ? {node(dag.roots[k*sw+j])} : ({expr})"
        body+=f'assign next_state[{j}] = {expr};\n'
    ref=render_source_reference(sw,iw,body)
    # Independent concrete source checks per partition, same layout.
    program=PureGlyphProgram(model);rng=random.Random(20270101)
    def mapping(t,z,off=0):
        if t==BOOL:return bool(z>>off&1)
        return {k:mapping(v,z,off+lo) for k,v,lo in t.fields}
    def flatten(t,x):
        if t==BOOL:return int(x)
        return sum(flatten(v,x[k])<<lo for k,v,lo in t.fields)
    checked=0
    for k,tab in enumerate(tables):
        ctl=sum(1<<j for i,j in enumerate(controls) if k>>i&1)
        points=[0,(1<<(sw+iw))-1,*[1<<j for j in range(sw+iw)],*[rng.getrandbits(sw+iw) for _ in range(32)]]
        for z in points:
            z=(z&~mask)|ctl;actual=program.invoke(function,{f.params[0].name:mapping(st,z),f.params[1].name:mapping(it,z>>sw)})
            got=sum(int(truth(row,z))<<i for i,row in enumerate(tab))
            if got!=flatten(st,actual):raise Unsupported('partition concrete source diagnostic mismatch')
            checked+=1
    cert={'mode':MODE,'function':function,'source_sha256':digest(model.preprocess.source),'state_leaves':sl,'input_leaves':il,
          'state_width':sw,'input_width':iw,'controls':controls,'partition_anf':tuple(tables),'reference_dag_order':dag.order,'reference_dag_nodes':dag.nodes,'reference_dag_roots':dag.roots,'diagnostic_points':checked,
          'proof_scope':'all input-only control valuations, independently specialized source ANF, synchronous load/induction; no physical timing',
          'rtl_sha256':digest(rtl),'reference_sha256':digest(ref)}
    return rtl,ref,cert

def discover(cert):
    sw,iw=cert['state_width'],cert['input_width'];controls=cert['controls'];out=[]
    if len(controls)>2:return ()
    for pos,w in groups(cert['state_leaves']):
        for off,q in groups(cert['input_leaves']):
            if q!=w or any(sw+off<=j<sw+off+w for j in controls):continue
            try:fam=polys(pos,off,w,sw)
            except Unsupported:continue
            ops=[]
            for tab in cert['partition_anf']:
                got=tuple(frozenset(r) for r in tab[pos:pos+w]);matches=[k for k,v in fam.items() if v==got]
                if len(matches)!=1:break
                ops.append(matches[0])
            if len(ops)!=len(cert['partition_anf']) or not {'add','sub'}<=set(ops):continue
            out.append({'state_offset':pos,'input_offset':off,'width':w,'controls':tuple(j-sw for j in controls),'operations':tuple(ops)})
            break
    return tuple(out)

def from_partition(rtl,ref,cert,label):
    if label not in LABELS:raise ValueError('partition strategy')
    if label==LABELS[0]:return rtl,ref,{**cert,'strategy':label}
    plans=discover(cert)
    if not plans:raise Unsupported('no exact partitioned conditional ALU')
    a,b,c=render_plans(rtl,ref,cert,label.replace('partitioned','modular'),plans)
    return a,b,{**c,'mode':MODE,'strategy':label}

def prepare(model,function,label):
    return from_partition(*source_partition(model,function),label)

def candidates(model,function):
    r,q,c=source_partition(model,function);results={}
    for label in LABELS:
        try:results[label]=from_partition(r,q,c,label)
        except Unsupported:pass
    return results
