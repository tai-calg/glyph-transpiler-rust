"""Source-certified direct step lowering for dense/general pulse streaming.
Canonical affine bit roots are lowered together into XORs of grouped
constant shifts/masks, preserving every output bit. Conjunction/disjunction
of literal predicates becomes a mask comparison. Remaining BDD roots keep
exact Shannon evaluation. No speculative algebra or loss of observation.
"""
from .verified_rtl_source_bdd import Manager
from .verified_bit_wide_orbit import MAX_INLINE_NODES
from .verified_region import Unsupported

def literal_cube(m,r):
    vals={}
    while r>=2:
        j,l,h=m.nodes[r]
        if j in vals or (l!=0)==(h!=0):return None
        vals[j]=int(l==0);r=h if l==0 else l
    return vals if r==1 else None

def lower(p,g,table_lowering=False):
    sw,iw=p.cert['state_width'],p.cert['input_width'];source=p.manager;m=Manager(source.order);memo={0:0,1:1}
    def cp(r):
        if r not in memo:
            j,l,h=source.nodes[r];memo[r]=m.mk(j,cp(l),cp(h))
        return memo[r]
    roots=tuple(cp(r) for r in p.roots);variables=[m.variable(j) for j in range(sw+iw)]
    affine=[];pred=[];fallback=[];constant=0;groups=[{},{}]
    for out,r in enumerate(roots):
        c=int(m.evaluate(r,0));want=c;deps=[]
        for j in sorted(m.support((r,))):
            if int(m.evaluate(r,1<<j))!=c:deps.append(j);want=m.xor(want,variables[j])
        if want==r:
            affine.append(dict(output=out,constant=c,source_variables=deps));constant|=c<<out
            for j in deps:
                side=int(j>=sw);bit=j-sw if side else j;delta=out-bit
                groups[side][delta]=groups[side].get(delta,0)|(1<<bit)
            continue
        vals=literal_cube(m,r);invert=False
        if vals is None:vals=literal_cube(m,m.xor(r,1));invert=True
        if vals is not None:
            check=1;sm=sv=im=iv=0
            for j,val in sorted(vals.items()):
                x=variables[j];check=m.mul(check,x if val else m.xor(x,1))
                if j<sw:sm|=1<<j;sv|=val<<j
                else:im|=1<<(j-sw);iv|=val<<(j-sw)
            if (m.xor(check,1) if invert else check)!=r:raise AssertionError('literal predicate proof')
            pred.append(dict(output=out,state_mask=sm,state_value=sv,input_mask=im,input_value=iv,invert=invert));continue
        fallback.append(out)
    if not affine and not pred:raise Unsupported('no direct affine or literal root')
    def shifted(var,mask,delta):
        # Width-safe: output positions are <=63, so every shift is 0..63.
        s=f'({var}&UINT64_C({mask}))'
        return f'({s}<<{delta})' if delta>0 else f'({s}>>{-delta})' if delta<0 else s
    expr=[f'UINT64_C({constant})'];decl=[];table_plan=None
    actual_groups=groups;lookups=[]
    if table_lowering:
        decl,actual_groups,lookups,table_plan=column_tables(affine,groups,sw,shifted)
    for var,gr in zip(('x','u'),actual_groups):
        for delta,mask in sorted(gr.items()):expr.append(shifted(var,mask,delta))
    expr+=lookups
    body=['static U STEP_PROVED(U x,U u){',' U y='+'^'.join(expr)+';']
    for a in pred:
        terms=[]
        if a['state_mask']:terms.append(f'((x&UINT64_C({a["state_mask"]}))==UINT64_C({a["state_value"]}))')
        if a['input_mask']:terms.append(f'((u&UINT64_C({a["input_mask"]}))==UINT64_C({a["input_value"]}))')
        e='('+'&'.join(terms)+')' if terms else '1'
        if a['invert']:e=f'(!{e})'
        body.append(f' y|=(U){e}<<{a["output"]};')
    nodes,groots=g;needed=set()
    def visit(k):
        if k<2 or k in needed:return
        needed.add(k);_,l,h=nodes[k-2];visit(l);visit(h)
    for out in fallback:visit(groots[out])
    prefix=['typedef uint64_t U;',*decl];mode='inline'
    if len(needed)<=MAX_INLINE_NODES:
        name=lambda r: str(r)+'ULL' if r<2 else 'v'+str(r)
        for k in sorted(needed):
            j,l,h=nodes[k-2];value=f'((x>>{j})&1)' if j<sw else f'((u>>{j-sw})&1)'
            body.append(f' U v{k}={value}?{name(h)}:{name(l)};')
        for out in fallback:body.append(f' y|={name(groots[out])}<<{out};')
    else:
        mode='interpreter';prefix.append('typedef struct{uint32_t var,lo,hi;} WideNode;')
        prefix.append('static const WideNode STEP_NODES[]={'+','.join('{%d,%d,%d}'%x for x in nodes)+'};')
        prefix.append(f'static U eval_rest(uint32_t n,U x,U u){{while(n>=2){{WideNode a=STEP_NODES[n-2];U b=a.var<{sw}?(x>>a.var)&1:(u>>(a.var-{sw}))&1;n=b?a.hi:a.lo;}}return n;}}')
        for out in fallback:body.append(f' y|=eval_rest({groots[out]},x,u)<<{out};')
    body.append(' return y; }');body.append('#define STEP STEP_PROVED')
    plan=dict(mode='canonical-affine-shift-mask-literal-v1',affine_outputs=affine,constant_mask=constant,
             state_shift_groups=[dict(shift=d,mask=v) for d,v in sorted(groups[0].items())],input_shift_groups=[dict(shift=d,mask=v) for d,v in sorted(groups[1].items())],
             literal_predicates=pred,fallback_outputs=fallback,fallback_nodes=len(needed),fallback_mode=mode,
             scope='canonical BDD root equality; grouped XOR shifts preserve every affine output, proved cube predicates, remaining exact Shannon')
    if table_lowering:plan['column_table_lowering']=table_plan
    return '\n'.join((*prefix,*body))+'\n',plan


# Factor equal dense output columns before materializing up to 8 distinct
# contributions per table. A table index bit is the XOR of ALL original
# variables with the same column, not an approximation of their values.
# Remaining single-output columns retain the original shift/mask lowering.
def column_tables(affine,original,sw,shifted):
    def add(groups,j,out):
        side=int(j>=sw);bit=j-sw if side else j;delta=out-bit
        groups[side][delta]=groups[side].get(delta,0)|(1<<bit)
    columns={}
    for row in affine:
        for j in row['source_variables']:columns[j]=columns.get(j,0)|(1<<row['output'])
    sparse=[{},{}];dense={}
    for j,col in sorted(columns.items()):
        if col.bit_count()==1:add(sparse,j,col.bit_length()-1)
        else:dense.setdefault(col,[]).append(j)
    vectors=list(dense.items());old_cost=sum(map(len,original));cost=sum(map(len,sparse));chunks=[];storage=0
    for start in range(0,len(vectors),8):
        vec=vectors[start:start+8];gr=[{},{}]
        for i,(_,variables) in enumerate(vec):
            for j in variables:add(gr,j,i)
        # One index group is one mask/shift expression. Lookup and XOR
        # charge two estimated operations. This is a deterministic static
        # cost heuristic, NOT a claim of globally optimal native code.
        cost+=sum(map(len,gr))+2
        cols=[a for a,_ in vec];width=32 if max(cols)<1<<32 else 64
        storage+=(1<<len(cols))*(width//8)
        chunks.append((vec,gr,width))
    if not chunks or storage>65536 or cost+2>old_cost:
        return [],original,[],dict(mode='shift-mask',reason='column lookup not lower estimated cost or storage',original_groups=old_cost,estimated_lookup_cost=cost,table_bytes=storage)
    decl=[];lookups=[];proof=[]
    for k,(vec,gr,width) in enumerate(chunks):
        cols=[a for a,_ in vec];table=[0]
        for col in cols:table.extend(x^col for x in table[:])
        name=f'STEP_LUT{k}';decl.append(f'static const uint{width}_t {name}[]={{'+','.join(str(x)+'ULL' for x in table)+'};')
        index=[]
        for var,g in zip(('x','u'),gr):
            for delta,mask in sorted(g.items()):index.append(shifted(var,mask,delta))
        lookups.append(f'((U){name}[(unsigned)('+ '^'.join(index)+')])')
        proof.append(dict(columns=[dict(output_mask=a,source_variables=b) for a,b in vec],entry_bits=width,entries=len(table),index_state_groups=[dict(shift=d,mask=m) for d,m in sorted(gr[0].items())],index_input_groups=[dict(shift=d,mask=m) for d,m in sorted(gr[1].items())]))
    return decl,sparse,lookups,dict(mode='factored-dense-columns-v1',original_groups=old_cost,estimated_lookup_cost=cost,table_bytes=storage,
        sparse_state_groups=[dict(shift=d,mask=m) for d,m in sorted(sparse[0].items())],sparse_input_groups=[dict(shift=d,mask=m) for d,m in sorted(sparse[1].items())],chunks=proof,
        scope='equal linear output columns XOR their source bits; exact 2^k XOR entries for k<=8; sparse columns direct')
