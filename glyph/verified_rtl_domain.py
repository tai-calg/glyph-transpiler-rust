"""Explicit RTL-only closed-controller domain, independent of simulator limits.

The existing temporal simulators' 63-bit affine lanes are not a hardware
design restriction. An explicit data backend 'rtl' asks only for actual
Boolean RTL equivalence, never claims a simulation/observation backend.
Verify closed finite root both syntactically and by comparing EVERY
finite root transition to the independent whole-source canonical ANF.
"""
from dataclasses import dataclass
import hashlib,json
from .compiler import FunctionDecl,ProductDecl,NameExpr,FieldExpr
from .verified_dependency_graph import discover
from .verified_finite import prepare_finite
from .verified_coupled import finite_step
from .verified_multi_control import Root
from .verified_region import Unsupported

@dataclass(frozen=True)
class RTLDomain:
    graph:object
    roots:tuple
    specs_json:str
    table_rows:int
    table_sha256:str
    def certificate(self):
        r=self.roots[0]
        return {'mode':'source_closed_rtl_domain_v1','graph':self.graph.certificate(),
                'observation_contract':json.loads(self.specs_json),'root':r.field,'root_input':r.input_field,
                'finite_root':r.plan.certificate(),'whole_source_anf_transition_rows':self.table_rows,
                'whole_source_anf_table_sha256':self.table_sha256,
                'scope':'RTL-only data path; no affine simulation or observation claim'}

def prepare_rtl_domain(model,function,specs,cert):
    g=discover(model,function)
    if type(specs) is not dict or set(specs)!=set(g.nodes) or any(
        type(v) is not dict or set(v)!={'backend','queries'} or v['backend'] not in ('finite','rtl') or type(v['queries']) is not list
        for v in specs.values()):raise Unsupported('RTL-only component contract')
    roots=[n for n in g.nodes if specs[n]['backend']=='finite']
    if len(roots)!=1 or len(g.nodes)<2 or any(v['queries'] for v in specs.values()):
        raise Unsupported('RTL-only requires one finite root, data rtl, no temporal queries')
    root=roots[0];fs={d.name:d for d in model.program.declarations if isinstance(d,FunctionDecl)}
    ps={d.name:d for d in model.program.declarations if isinstance(d,ProductDecl)}
    f=fs[function];sp,ip=f.params;st,it=ps[sp.ty.name],ps[ip.ty.name]
    e=f.expression if f.expression is not None else f.guards[0].value
    i=g.nodes.index(root);call=e.args[i];fn=fs[call.callee.name];arg=call.args[1]
    inputs={x.name:x.ty for x in it.fields}
    if (not isinstance(arg,FieldExpr) or arg.base!=NameExpr(ip.name) or arg.field not in inputs
        or fn.params[1].ty!=inputs[arg.field] or any(a!=root and b==root for a,b in g.edges)):
        raise Unsupported('RTL-only finite root not closed on its own state and direct request')
    p=prepare_finite(model,fn.name,[])
    if any(t.kind!='bool' for _,t in (*p.state.fields,*p.input.fields)):
        raise Unsupported('RTL-only Boolean controller')
    if p.state.size>256 or p.state.size*p.input.size>65536:raise Unsupported('RTL-only finite proof budget')
    leaves=[tuple(z) for z in cert['state_leaves']];ileaves=[tuple(z) for z in cert['input_leaves']]
    pos=tuple(leaves.index((root,name)) for name,_ in p.state.fields)
    req=tuple(ileaves.index((arg.field,name)) for name,_ in p.input.fields)
    sw=cert['state_width'];support=sum(1<<i for i in pos)+sum(1<<(sw+i) for i in req)
    polys=tuple(cert['source_anf'][i] for i in pos)
    if any(m&~support for poly in polys for m in poly):
        raise Unsupported('RTL-only root ANF depends on noncontroller state/input')
    if sum(map(len,polys))*p.state.size*p.input.size>4_000_000:raise Unsupported('RTL-only root ANF proof budget')
    rows=[]
    for s in p.state.domain():
        for u in p.input.domain():
            raw=sum(int(v)<<i for i,v in zip(pos,s))+sum(int(v)<<(sw+i) for i,v in zip(req,u))
            actual=tuple(bool(sum((raw&m)==m for m in poly)&1) for poly in polys)
            expect=finite_step(p,s,u)
            if actual!=expect:raise Unsupported('RTL-only root truth mismatch')
            rows.append((s,u,actual))
    canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    return RTLDomain(g,(Root(root,arg.field,p),),canonical(specs),len(rows),hashlib.sha256(canonical(rows).encode()).hexdigest())
