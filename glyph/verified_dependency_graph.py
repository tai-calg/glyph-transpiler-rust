"""Conservative source dependency graph and proof-backend dispatcher.

Graph discovery is not itself an equivalence proof. It over-approximates
every syntactic old-state read in top-level child input expressions.
Dispatch is allowed only after the chosen specialized source verifier
independently proves its exact accepted structure and observation contract.
"""
from dataclasses import dataclass
import json
from .compiler import FunctionDecl,ProductDecl,SumDecl,CallExpr,NameExpr,FieldExpr,BinaryExpr,UnaryExpr,BoolExpr,NumberExpr
from .verified_region import Unsupported
from .verified_hybrid import prepare_hybrid
from .verified_coupled import prepare_coupled
from .verified_coupled_bank import prepare_bank

@dataclass(frozen=True)
class DependencyGraph:
    function:str
    nodes:tuple
    source_sha256:str
    reads:tuple # (destination, state-field paths, external-field paths)
    edges:tuple # old-state source -> destination (including self)
    sccs:tuple
    def certificate(self):
        return {'function':self.function,'source_sha256':self.source_sha256,'nodes':self.nodes,
                'reads':self.reads,'edges':self.edges,'sccs':self.sccs}
def strongly_connected(nodes,edges):
    # Deterministic reachability closure is small and auditable at this
    # component granularity (<=17). No false acyclic classification.
    reach={v:{v} for v in nodes}
    for a,b in edges:reach[a].add(b)
    for k in nodes:
        for a in nodes:
            if k in reach[a]:reach[a]|=reach[k]
    pending=set(nodes);out=[]
    for v in nodes:
        if v not in pending:continue
        group=tuple(w for w in nodes if w in reach[v] and v in reach[w])
        pending.difference_update(group);out.append(group)
    if pending:raise AssertionError('graph SCC coverage')
    return tuple(out)
def discover(model,function):
    import hashlib
    ds=model.program.declarations
    if (model.specs or model.systems or model.inline_effects or model.opaques or model.blocks or model.lambdas or
        any(not isinstance(d,(FunctionDecl,ProductDecl,SumDecl)) for d in ds)):raise Unsupported('dependency graph pure standalone source')
    fs={d.name:d for d in ds if isinstance(d,FunctionDecl)};ps={d.name:d for d in ds if isinstance(d,ProductDecl)}
    f=fs.get(function)
    if f is None or len(f.params)!=2:raise Unsupported('graph next function requires two arguments')
    sp,ip=f.params;st=ps.get(sp.ty.name);it=ps.get(ip.ty.name)
    reserved={d.name for d in ds}|{v.name for d in ds if isinstance(d,SumDecl) for v in d.variants}
    if (st is None or it is None or sp.ty.args or ip.ty.args or f.return_type!=sp.ty or
        sp.name==ip.name or {sp.name,ip.name}&reserved or not 1<=len(st.fields)<=17):
        raise Unsupported('graph typed product shape')
    if f.expression is not None and not f.guards:e=f.expression
    elif f.expression is None and len(f.guards)==1 and f.guards[0].condition is None:e=f.guards[0].value
    else:raise Unsupported('graph unconditional top-level constructor')
    if not isinstance(e,CallExpr) or e.callee!=NameExpr(st.name) or len(e.args)!=len(st.fields):raise Unsupported('graph product construction')
    nodes=tuple(x.name for x in st.fields);inputs={x.name for x in it.fields}
    def paths(expr):
        # Paths are complete raw syntactic top-level reads; constructor,
        # unary/binary operands are traversed conservatively. Unknown calls
        # and whole-product aliases are rejected, not silently ignored.
        if isinstance(expr,FieldExpr):
            parts=[];base=expr
            while isinstance(base,FieldExpr):parts.append(base.field);base=base.base
            parts=tuple(reversed(parts))
            if base==NameExpr(sp.name) and parts[0] in nodes:return {(0,parts)}
            if base==NameExpr(ip.name) and parts[0] in inputs:return {(1,parts)}
            raise Unsupported('graph unrecognized field path')
        if isinstance(expr,(BoolExpr,NumberExpr)):return set()
        if isinstance(expr,NameExpr) and expr.name in reserved and expr.name not in ps and expr.name not in fs:return set()
        if isinstance(expr,UnaryExpr):return paths(expr.expr)
        if isinstance(expr,BinaryExpr):return paths(expr.left)|paths(expr.right)
        if isinstance(expr,CallExpr) and isinstance(expr.callee,NameExpr) and expr.callee.name in ps:
            return set().union(*(paths(x) for x in expr.args))
        raise Unsupported('graph unrecognized input expression')
    reads=[];edges=set()
    for field,call in zip(st.fields,e.args):
        if not isinstance(call,CallExpr) or not isinstance(call.callee,NameExpr) or len(call.args)!=2:
            raise Unsupported('graph child call')
        fn=fs.get(call.callee.name)
        if fn is None or fn==f or len(fn.params)!=2 or fn.params[0].ty!=field.ty or fn.return_type!=field.ty:
            raise Unsupported('graph child state type')
        # Existing backend equivalence proofs require own-state first param.
        # Even if a programmer swaps equivalent-typed fields, refuse rather
        # than infer independent children.
        if call.args[0]!=FieldExpr(NameExpr(sp.name),field.name):raise Unsupported('graph child state projection')
        raw=paths(call.args[1])|{(0,(field.name,))}
        state=tuple(sorted(k for t,k in raw if t==0));external=tuple(sorted(k for t,k in raw if t==1))
        reads.append((field.name,state,external));edges.update((k[0],field.name) for k in state)
    ordered=tuple(sorted(edges));sha=hashlib.sha256(model.preprocess.source.encode()).hexdigest()
    return DependencyGraph(function,nodes,sha,tuple(reads),ordered,strongly_connected(nodes,ordered))

@dataclass(frozen=True)
class GraphPlan:
    graph:DependencyGraph
    backend:str
    plan:object
    specs_json:str
    def certificate(self):
        return {'mode':'verified_dependency_dispatch_v1','graph':self.graph.certificate(),
                'backend':self.backend,'observation_contract':json.loads(self.specs_json),'certificate':self.plan.certificate()}
def prepare_graph(model,function,specs,*,_allow_mixed=True):
    try:
        return _prepare_graph_single(model,function,specs)
    except Unsupported as original:
        if not _allow_mixed:raise
        g=discover(model,function)
        from .verified_joint_affine import weak_components
        if len(weak_components(g.nodes,g.edges))<2:raise original
        from .verified_mixed_partition import prepare_mixed
        return GraphPlan(g,'mixed-partition',prepare_mixed(model,function,specs),
                         json.dumps(specs,sort_keys=True,separators=(',',':'),allow_nan=False))

def _prepare_graph_single(model,function,specs):
    g=discover(model,function)
    if type(specs) is not dict or set(specs)!=set(g.nodes):raise Unsupported('graph observation contracts')
    if any(type(v) is not dict or set(v)!={'backend','queries'} for v in specs.values()):raise Unsupported('graph component specs')
    spec_json=json.dumps(specs,sort_keys=True,separators=(',',':'),allow_nan=False)
    cross=[(a,b) for a,b in g.edges if a!=b]
    if not cross:
        try:return GraphPlan(g,'hybrid',prepare_hybrid(model,function,specs),spec_json)
        except Unsupported:
            if not all(v['backend']=='affine' for v in specs.values()):raise
            from .verified_joint_affine import prepare_semantic
            return GraphPlan(g,'semantic-affine',prepare_semantic(model,function,specs),spec_json)
    if all(v['backend']=='affine' for v in specs.values()):
        from .verified_joint_affine import prepare_joint,prepare_partitioned,prepare_semantic,weak_components
        try:
            if len(weak_components(g.nodes,g.edges))>1:return GraphPlan(g,'joint-partitioned',prepare_partitioned(model,function,specs),spec_json)
            return GraphPlan(g,'joint-affine',prepare_joint(model,function,specs),spec_json)
        except Unsupported:
            # A syntactically connected graph can become disconnected after
            # exact alias/substitution cancellation. The canonical ANF
            # partition independently proves that, never assumes it.
            return GraphPlan(g,'semantic-affine',prepare_semantic(model,function,specs),spec_json)
    roots=[n for n in g.nodes if specs[n]['backend']=='finite']
    if len(roots)>1 and not any(len(c)>1 for c in g.sccs) and all(a in roots and specs[b]['backend']=='affine' for a,b in cross):
        from .verified_multi_control import prepare_multi
        return GraphPlan(g,'multi-control',prepare_multi(model,function,specs),spec_json)
    if len(roots)!=1 or any(len(c)>1 for c in g.sccs) or any(a!=roots[0] or specs[b]['backend']!='affine' for a,b in cross):
        raise Unsupported('graph coupling not yet admitted by any proof backend')
    # Select the generalized wire proof before running expensive legacy
    # proofs when the actual syntax already includes combinational wiring.
    # This is ONLY backend selection; prepare_multi independently verifies
    # all typed wire expressions and child transitions.
    f=next(d for d in model.program.declarations if isinstance(d,FunctionDecl) and d.name==function)
    e=f.expression if f.expression is not None else f.guards[0].value
    for node,call in zip(g.nodes,e.args):
        if specs[node]['backend']!='affine':continue
        w=call.args[1]
        if isinstance(w,CallExpr) and any(not isinstance(v,FieldExpr) or not isinstance(v.base,FieldExpr) for v in w.args):
            from .verified_multi_control import prepare_multi
            return GraphPlan(g,'multi-control',prepare_multi(model,function,specs),spec_json)
    # Bank verifier supports arbitrary direct external input leaves and all
    # same-root affine consumers. Preserve separate two-child native route
    # where its narrower source proof applies.
    if len(g.nodes)==2:
        try:return GraphPlan(g,'coupled',prepare_coupled(model,function,specs),spec_json)
        except Unsupported:pass
    try:return GraphPlan(g,'coupled-bank',prepare_bank(model,function,specs),spec_json)
    except Unsupported:
        from .verified_multi_control import prepare_multi
        return GraphPlan(g,'multi-control',prepare_multi(model,function,specs),spec_json)
def verify_graph(model,cert):
    if type(cert) is not dict or type(cert.get('graph')) is not dict or type(cert['graph'].get('function')) is not str:
        raise Unsupported('dependency graph certificate shape')
    fresh=prepare_graph(model,cert['graph']['function'],cert.get('observation_contract'))
    canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if canonical(fresh.certificate())!=canonical(cert):raise Unsupported('dependency dispatch certificate mismatch')
    return fresh


def run_graph(p,config,*,multi_executor="reference",cache_dir=None):
    import tempfile
    from pathlib import Path
    from .verified_observation_assertions import fields
    from .verified_hybrid_native import run_hybrid
    from .verified_coupled import run_coupled
    from .verified_coupled_bank import run_bank
    fields(config,['format','components','scenarios'])
    if multi_executor not in ('reference','native-tick','auto') or cache_dir is not None and multi_executor=='reference':raise ValueError('graph multi executor')
    if config['format']!='glyph.verified-graph.scenarios.v1':raise ValueError('graph scenario format')
    if json.dumps(config['components'],sort_keys=True,separators=(',',':'),allow_nan=False)!=p.specs_json:raise ValueError('graph observation contract changed')
    child={**config,'format':f'glyph.verified-{p.backend}.scenarios.v1'}
    if p.backend=='hybrid':
        with tempfile.TemporaryDirectory() as d:r=run_hybrid(p.plan,child,Path(d),executor='reference')
    elif p.backend=='coupled':r=run_coupled(p.plan,child)
    elif p.backend=='coupled-bank':r=run_bank(p.plan,child)
    elif p.backend=='joint-affine':
        from .verified_joint_affine import run_joint
        r=run_joint(p.plan,child)
    elif p.backend=='multi-control':
        from .verified_multi_control import MultiAutoSession
        with MultiAutoSession(p.plan,executor=multi_executor,cache_dir=cache_dir) as session:r=session.run(child)
    elif p.backend=='mixed-partition':
        from .verified_mixed_partition import run_mixed
        r=run_mixed(p.plan,child,multi_executor=multi_executor,cache_dir=cache_dir)
    elif p.backend in ('joint-partitioned','semantic-affine'):
        from .verified_joint_affine import run_partitioned
        r=run_partitioned(p.plan,child)
    else:raise AssertionError('unproved graph backend')
    r['format']='glyph.verified-graph.results.v1';r['selected_backend']=p.backend;r['dependency_graph']=p.graph.certificate()
    return r
