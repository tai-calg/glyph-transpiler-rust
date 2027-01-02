"""Source-proved conditional ALU detection and shared add/sub carry candidate.

Recognize vector operations only by exact cofactored source ANF on a typed
adjacent leaf group. Unknown controls, operands, or functions are rejected.
The shared arithmetic implementation uses modular a + (b xor submask) + sub;
independent source and mapped SAT then verify it. Selection is empirical.
"""
from .verified_region import Unsupported
from .verified_affine import ANF,set_bits
from .verified_rtl import digest
from .verified_rtl_arithmetic import groups

LABELS=('modular-alu','modular-alu-shared','modular-alu-shared-dc')
MODE='glyph_boolean_rtl_alu_v1'

def polys(pos,off,w,sw):
    f=ANF();c=frozenset();borrow=frozenset()
    rows={k:[] for k in ('add','sub','hold','xor','and','or','input','zero')}
    for i in range(w):
        a=frozenset({1<<(pos+i)});b=frozenset({1<<(sw+off+i)})
        p=f.xor(a,b);ab=f.mul(a,b)
        for k,z in [('add',f.xor(p,c)),('sub',f.xor(p,borrow)),('hold',a),('xor',p),('and',ab),('or',f.xor(p,ab)),('input',b),('zero',frozenset())]:
            rows[k].append(z)
        if i==w-1:break # modular overflow is not a source output
        c=f.xor(ab,f.mul(p,c))
        # Borrow = (~a & b) XOR (~(a XOR b) & prior borrow).
        borrow=f.xor(f.mul(a^frozenset({0}),b),f.mul(p^frozenset({0}),borrow))
    return {k:tuple(v) for k,v in rows.items()}

def cofactor(row,controls,val):
    out=set();ones=sum(1<<j for i,j in enumerate(controls) if val>>i&1)
    allmask=sum(1<<j for j in controls);zeros=allmask^ones
    for t in row:
        if t&zeros:continue
        m=t&~allmask
        if m in out:out.remove(m)
        else:out.add(m)
    return frozenset(out)

def discover(cert):
    sw,iw=cert['state_width'],cert['input_width'];rows=tuple(frozenset(r) for r in cert['source_anf']);out=[]
    for pos,w in groups(cert['state_leaves']):
        support=0
        for r in rows[pos:pos+w]:
            for t in r:support|=t
        for off,q in groups(cert['input_leaves']):
            if w!=q:continue
            opmask=(((1<<w)-1)<<pos)|(((1<<w)-1)<<(sw+off))
            controls=tuple(set_bits(support&~opmask))
            if not 1<=len(controls)<=2 or any(j<sw or j>=sw+iw for j in controls):continue
            if (support&opmask)!=opmask:continue
            try:families=polys(pos,off,w,sw)
            except Unsupported:continue
            ops=[]
            for v in range(1<<len(controls)):
                got=tuple(cofactor(r,controls,v) for r in rows[pos:pos+w])
                matches=[k for k,z in families.items() if got==z]
                if len(matches)!=1:break
                ops.append(matches[0])
            if len(ops)!=1<<len(controls) or not {'add','sub'}<=set(ops):continue
            out.append({'state_offset':pos,'input_offset':off,'width':w,'controls':tuple(j-sw for j in controls),'operations':tuple(ops)})
            break
    return tuple(out)

def candidate(base,reference,cert,label):
    if label not in LABELS:raise ValueError('ALU strategy')
    plans=discover(cert)
    if not plans:raise Unsupported('no exact multi-operation add/sub ALU')
    return render_plans(base,reference,cert,label,plans)

def render_plans(base,reference,cert,label,plans):
    begin=base.index('assign next_state = ');end=base.index(';',begin)
    old=base[begin:end+1];sw=cert['state_width'];covered=set()
    body=f'wire [{sw-1}:0] alu_original;\n'+old.replace('assign next_state =','assign alu_original =')+'\n'
    dc_witness=[];use_dc=label.endswith('-dc')
    for n,p in enumerate(plans):
        a,b,w=p['state_offset'],p['input_offset'],p['width']
        s=f'current_state[{a+w-1}:{a}]';x=f'inputs[{b+w-1}:{b}]'
        ctl=p['controls'];k=len(ctl);op=p['operations']
        sel=f'alu_select_{n}';body+=f'wire [{k-1}:0] {sel} = '+'{'+','.join(f'inputs[{j}]' for j in reversed(ctl))+'};\n'
        add=f'({s} + {x})';sub=f'({s} - {x})'
        if label in ('modular-alu-shared','modular-alu-shared-dc'):
            neg=f'alu_subtract_{n}';rhs=f'alu_shared_sum_{n}'
            tests=' || '.join(f'({sel} == {k}\'d{i})' for i,z in enumerate(op) if z=='sub')
            if use_dc:
                from .verified_rtl_control_expr import minimize
                sub_ones=sum(1<<i for i,z in enumerate(op) if z=='sub')
                sub_zeros=sum(1<<i for i,z in enumerate(op) if z=='add')
                tests,table,cost=minimize(k,sel,sub_ones,sub_zeros)
                dc_witness.append({'plan':n,'subtract_ones':sub_ones,'subtract_zeros':sub_zeros,'subtract_table':table,'subtract_cost':cost})
            body+=f'wire {neg} = {tests};\nwire [{w-1}:0] {rhs} = {s} + ({x} ^ {{{w}{{{neg}}}}}) + {w}\'({neg});\n'
            add=sub=rhs
        values={'add':add,'sub':sub,'hold':s,'xor':f'({s} ^ {x})','and':f'({s} & {x})','or':f'({s} | {x})','input':x,'zero':f"{w}'d0"}
        if use_dc:
            # Group operations with identical implementation outputs (e.g.
            # both add and sub share the same sum), minimize exact control
            # predicates. Last group's value is the default; all others are
            # exact, disjoint selections. No output is discarded.
            from .verified_rtl_control_expr import minimize
            from itertools import permutations
            masks={}
            for i,z in enumerate(op):masks[values[z]]=masks.get(values[z],0)|(1<<i)
            allmask=(1<<(1<<k))-1
            choices=[]
            for order in permutations(masks):
                expr=order[-1];cost=0;selected=0
                # On each later branch, previous groups have been excluded:
                # predicates may be minimized only over reachable valuations.
                preds=[]
                for v in order[:-1]:
                    care=masks[v];zeros=allmask & ~(selected|care)
                    pred,table,cg=minimize(k,sel,care,zeros)
                    preds.append((v,pred,table,care,zeros));cost+=cg+1;selected|=care
                for v,pred,_,_,_ in reversed(preds):expr=f'({pred}) ? {v} : ({expr})'
                choices.append((cost,expr,tuple((care,zeros,table) for _,_,table,care,zeros in preds)))
            cost,expr,witness=min(choices)
            dc_witness[-1].update(output_cost=cost,output_controls=witness)
        else:
            expr=values[op[-1]]
            for i in reversed(range(len(op)-1)):expr=f"({sel} == {k}'d{i}) ? {values[op[i]]} : ({expr})"
        body+=f'assign next_state[{a+w-1}:{a}] = {expr};\n';covered.update(range(a,a+w))
    body+=''.join(f'assign next_state[{j}] = alu_original[{j}];\n' for j in range(sw) if j not in covered)
    rtl=base[:begin]+body+base[end+1:]
    out={**cert,'mode':MODE,'strategy':label,'alu_plans':plans,'structural_rtl_sha256':digest(base),'rtl_sha256':digest(rtl)}
    if use_dc:out['control_dc_witness']=tuple(dc_witness)
    return rtl,reference,out
