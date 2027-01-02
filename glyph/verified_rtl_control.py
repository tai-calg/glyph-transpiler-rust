"""Exact request-conditioned FSM code transforms.

Discover arithmetic/bitwise or Boolean map semantics on the source
reachable-state graph. Group request valuations by identical transform,
then derive a minimized selector tree. All admitted rows are checked;
source/RTL and netlist SAT remain the independent qualification.
"""
from collections import defaultdict
from .verified_rtl_compact import pack,literal,decoder_expr
from .verified_region import Unsupported

def request_mux(dom,encode,width):
    uw=len(dom.input_fields);mask=(1<<width)-1
    if uw>10 or width+uw>12:raise Unsupported('request transform budget')
    tables=defaultdict(dict)
    for s,u,t in dom.transitions:tables[pack(u)][encode[s]]=encode[t]
    for u,s in dom.sync_inputs:
        row=tables[pack(u)];seed=encode[s]
        for x in range(1<<width):
            if x in row and row[x]!=seed:raise AssertionError('request sync transform')
            row[x]=seed
    if set(tables)!=set(range(1<<uw)):raise AssertionError('request transform coverage')
    groups=defaultdict(set);details=[]
    for u,table in sorted(tables.items()):
        vals=set(table.values())
        if len(vals)==1:
            value=next(iter(vals));kind='constant';rhs=literal(width,value)
            eval_fn=lambda x:value
        elif all(x==v for x,v in table.items()):
            kind='identity';rhs='code';eval_fn=lambda x:x
        else:
            xo={x^v for x,v in table.items()};delta={(v-x)&mask for x,v in table.items()}
            if len(xo)==1:
                kind='xor';value=next(iter(xo));rhs=f'(code ^ {literal(width,value)})';eval_fn=lambda x:x^value
            elif len(delta)==1:
                value=next(iter(delta))
                if value>1<<(width-1):
                    kind='subtract';value=(1<<width)-value;rhs=f'(code - {literal(width,value)})';eval_fn=lambda x:(x-value)&mask
                else:
                    kind='add';rhs=f'(code + {literal(width,value)})';eval_fn=lambda x:(x+value)&mask
            else:
                kind='boolean';exprs=[]
                for bit in range(width):
                    expr,_=decoder_expr({x for x,v in table.items() if v>>bit&1},
                                       {x for x,v in table.items() if not v>>bit&1},width)
                    exprs.append(expr.replace('v[','code['))
                rhs='{'+','.join(reversed(exprs))+'}';eval_fn=None
        if eval_fn is not None and any(eval_fn(x)!=v for x,v in table.items()):raise AssertionError('request transform witness')
        groups[(kind,rhs)].add(u)
        details.append({'request':u,'kind':kind,'expression':rhs,'codes':sorted(table.items())})
    def tree(g):
        if len(g)==1:
            k=next(iter(g));return k[1],{'kind':k[0],'expression':k[1]}
        if len(g)>64:raise Unsupported('request transform group budget')
        all_rows=set().union(*g.values());cand=[]
        for k,on in g.items():
            off=all_rows-on;e,c=decoder_expr(on,off,uw)
            cand.append((c,0 if k[0]=='constant' else 1,k,e))
        _,_,k,e=min(cand);on=g[k];other,cert=tree({j:v for j,v in g.items() if j!=k})
        return f'({e.replace("v[","req[")} ? {k[1]} : {other})',{'on':sorted(on),'yes':{'kind':k[0],'expression':k[1]},'no':cert,'predicate':e}
    expr,witness=tree(groups)
    function=(f'function automatic logic [{width-1}:0] next_request(input logic [{width-1}:0] code, '
              f'input logic [{uw-1}:0] req);\n  next_request={expr};\nendfunction\n')
    return function,{'mode':'request_transforms_v1','rows':details,'tree':witness}
