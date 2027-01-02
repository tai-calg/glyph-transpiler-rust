"""Proof-gated Boolean RTL optimization via shared reduced decision DAGs.

Every Boolean polynomial is Shannon-decomposed with exact GF(2) cofactors;
the reconstitution witness is checked, equal branches removed, and identical
(var,low,high) nodes interned across all outputs. Evaluate deterministic
variable-order candidates, not names or target-specific heuristics that can
change semantics. SAT and generic synthesis remain independent checks.
"""
from dataclasses import dataclass
import json
from .verified_region import Unsupported
from .verified_affine import set_bits
from .verified_rtl import prepare_rtl,digest

MAX_NODES=20000
MAX_SUBPROBLEMS=100000

@dataclass(frozen=True)
class DecisionDag:
    order:tuple
    nodes:tuple # index+2 -> (variable index, false child, true child)
    roots:tuple
    depth:int


def build_dag(rows,order):
    order=tuple(order)
    if len(set(order))!=len(order) or sorted(order)!=list(range(len(order))):raise ValueError('decision variable permutation')
    rank={j:i for i,j in enumerate(order)};unique={};memo={};nodes=[];depth=[0,0]
    def visit(poly):
        poly=frozenset(poly)
        if not poly:return 0
        if poly==frozenset({0}):return 1
        if poly in memo:return memo[poly]
        if len(memo)>=MAX_SUBPROBLEMS:raise Unsupported('decision subproblem budget')
        support=0
        for term in poly:support|=term
        try:j=min(set_bits(support),key=lambda x:rank[x])
        except KeyError:raise Unsupported('decision variable outside layout')
        bit=1<<j
        low=frozenset(m for m in poly if not m&bit)
        delta=frozenset(m^bit for m in poly if m&bit)
        high=low^delta
        # P = P|x=0 XOR x*(P|x=0 XOR P|x=1). The two
        # cofactor polynomials omit this variable, guaranteeing termination.
        if low^frozenset(m|bit for m in low^high)!=poly or any(m&bit for m in low|high):raise AssertionError('Shannon cofactor witness')
        a,b=visit(low),visit(high)
        if a==b:node=a
        else:
            key=(j,a,b);node=unique.get(key)
            if node is None:
                if len(nodes)>=MAX_NODES:raise Unsupported('decision node budget')
                node=len(nodes)+2;unique[key]=node;nodes.append(key);depth.append(1+max(depth[a],depth[b]))
        memo[poly]=node;return node
    roots=tuple(visit(row) for row in rows)
    return DecisionDag(order,tuple(nodes),roots,max((depth[r] for r in roots),default=0))


def orders(cert):
    sw,iw=cert['state_width'],cert['input_width'];n=sw+iw;rows=cert['source_anf']
    frequency=[0]*n;terms=[0]*n
    for row in rows:
        support=0
        for m in row:
            support|=m
            for j in set_bits(m):terms[j]+=1
        for j in set_bits(support):frequency[j]+=1
    o={
       'state-first':tuple(range(n)),
       'input-first':tuple(range(sw,n))+tuple(range(sw)),
       'shared-support':tuple(sorted(range(n),key=lambda j:(-frequency[j],-terms[j],j))),
       'term-frequency':tuple(sorted(range(n),key=lambda j:(-terms[j],-frequency[j],j))),
       'input-reverse':tuple(reversed(range(sw,n)))+tuple(range(sw)),
       'state-reverse':tuple(reversed(range(sw)))+tuple(range(sw,n)),
    }
    return o


def render_dag(dag,sw,iw):
    def var(j):return f'current_state[{j}]' if j<sw else f'inputs[{j-sw}]'
    def node(j):return "1'b0" if not j else "1'b1" if j==1 else f'decision_{j}'
    rtl=f'''// Glyph source-proved Boolean decision DAG; LSB-first leaf layout.
module glyph_next(input logic [{sw-1}:0] current_state,
                  input logic [{iw-1}:0] inputs,
                  output logic [{sw-1}:0] next_state);
'''
    for j,(v,a,b) in enumerate(dag.nodes,2):
        if a>=j or b>=j:raise AssertionError('decision topological ordering')
        # Keep simple literal/negation form for common terminal cases.
        expr=var(v) if (a,b)==(0,1) else f'!{var(v)}' if (a,b)==(1,0) else f'{var(v)} ? {node(b)} : {node(a)}'
        rtl+=f'wire {node(j)} = {expr};\n'
    rtl+=''.join(f'assign next_state[{j}] = {node(v)};\n' for j,v in enumerate(dag.roots))
    rtl+=f'''endmodule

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
    return rtl


def candidate(base,reference,base_cert,label):
    if label not in orders(base_cert):raise ValueError('unknown decision strategy')
    d=build_dag(base_cert['source_anf'],orders(base_cert)[label])
    rtl=render_dag(d,base_cert['state_width'],base_cert['input_width'])
    cert={**base_cert,'mode':'glyph_boolean_rtl_decision_v1','strategy':label,'structural_rtl_sha256':digest(base),
          'rtl_sha256':digest(rtl),'decision_order':d.order,'decision_nodes':d.nodes,'decision_roots':d.roots,'decision_depth':d.depth}
    return rtl,reference,cert


def candidates(model,function):
    try:base,reference,cert=prepare_rtl(model,function)
    except Unsupported as e:
        if 'ANF term budget' not in str(e) and 'ANF product term budget' not in str(e):raise
        from .verified_rtl_partitioned import candidates as partitioned
        try:return partitioned(model,function),{'unpartitioned-source':str(e)}
        except Unsupported as pe:
            from .verified_rtl_source_bdd import candidate_portfolio as bdd
            options,reject=bdd(model,function)
            return options,{'unpartitioned-source':str(e),'partitioned-source':str(pe),**reject}
    out={'structural':(base,reference,cert)};reject={}
    for label in orders(cert):
        try:out[label]=candidate(base,reference,cert,label)
        except Unsupported as e:reject[label]=str(e)
    from .verified_rtl_arithmetic import LABEL,discover,candidate as arithmetic_candidate
    if discover(cert):out[LABEL]=arithmetic_candidate(base,reference,cert)
    from .verified_rtl_alu import LABELS,discover as discover_alu,candidate as alu_candidate
    if discover_alu(cert):
        for label in LABELS[:2]:out[label]=alu_candidate(base,reference,cert,label)
    return out,reject


def prepare_optimized(model,function,strategy='shared-support'):
    if strategy.startswith('bdd-'):
        from .verified_rtl_source_bdd import prepare
        return prepare(model,function,strategy)
    if strategy.startswith('partitioned-'):
        from .verified_rtl_partitioned import prepare
        return prepare(model,function,strategy)
    base,reference,c=prepare_rtl(model,function)
    if strategy=='structural':return base,reference,c
    from .verified_rtl_arithmetic import LABEL,candidate as arithmetic_candidate
    if strategy==LABEL:return arithmetic_candidate(base,reference,c)
    from .verified_rtl_alu import LABELS,candidate as alu_candidate
    if strategy in LABELS:return alu_candidate(base,reference,c,strategy)
    return candidate(base,reference,c,strategy)

def verify_optimized(model,cert,rtl,reference):
    if type(cert) is not dict or type(cert.get('function')) is not str or type(cert.get('strategy')) is not str:raise Unsupported('decision RTL certificate format')
    a,b,c=prepare_optimized(model,cert['function'],cert['strategy'])
    canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if a!=rtl or b!=reference or canonical(c)!=canonical(cert):raise Unsupported('decision RTL certificate/source/bytes mismatch')
    return c
