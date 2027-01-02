"""Fast exact typed source algebra for the resident wide profile.

No BDD construction for admitted affine/literal programs. Algebraic domain
contains affine Boolean XOR forms and conjunctions of literals (optionally
negated); every admitted operator is an exact identity, otherwise reject.
The normal compiler model is still parsed/validated. Independent verify
additionally rebuilds the canonical BDD implementation and requires the
same resident data bytes, so this is not sampled or a trust-on-first-use cache.
"""
from dataclasses import dataclass
from .compiler import BinaryExpr
from .verified_rtl import SymbolicSource,Lower
from .verified_region import Unsupported
from .verified_bit_trace_step import column_tables
from .verified_resident_affine import encode
from .verified_resident_trace import digest

@dataclass(frozen=True)
class Value:
    kind:str
    mask:int
    value:int # affine: constant 0/1; cube: required positive bits
    inv:bool=False

def affine(mask=0,const=0):return Value('affine',mask,int(bool(const)))
def cube(mask,value,inv=False):
    if value&~mask:raise AssertionError('cube mask')
    if not mask:return affine(0,not inv)
    if mask.bit_count()==1:return affine(mask,(value==0)^inv)
    return Value('cube',mask,value,inv)
def neg(a):return affine(a.mask,a.value^1) if a.kind=='affine' else cube(a.mask,a.value,not a.inv)
def literal(a):
    if a.kind=='cube' and not a.inv:return a.mask,a.value
    if a.kind=='affine' and a.mask.bit_count()==1:return a.mask,0 if a.value else a.mask
    return None
class Algebra:
    def __init__(self):self.remaining=2000000
    def charge(self,n=1):
        self.remaining-=n
        if self.remaining<0:raise Unsupported('direct symbolic proof budget')
    def xor(self,a,b):
        self.charge()
        if a.kind==b.kind=='affine':return affine(a.mask^b.mask,a.value^b.value)
        if a==b:return affine()
        if a==neg(b):return affine(0,1)
        if a.kind=='affine' and not a.mask:return neg(b) if a.value else b
        if b.kind=='affine' and not b.mask:return neg(a) if b.value else a
        raise Unsupported('nonaffine symbolic XOR')
    def mul(self,a,b):
        self.charge()
        if a==b:return a
        if a==neg(b):return affine()
        if a.kind=='affine' and not a.mask:return b if a.value else a
        if b.kind=='affine' and not b.mask:return a if b.value else b
        x,y=literal(a),literal(b)
        if x is None or y is None:raise Unsupported('noncube symbolic AND')
        am,av=x;bm,bv=y
        if (av^bv)&am&bm:return affine()
        return cube(am|bm,av|bv)
    def either(self,a,b):return neg(self.mul(neg(a),neg(b)))
class DirectSymbolic(SymbolicSource):
    def __init__(self,model):super().__init__(model);self.anf=Algebra()
    def constant(self,v):return affine(0,v)
    def variable(self,i):return affine(1<<i)
    def is_boolean(self,x):return isinstance(x,Value)
    def expr(self,e,env):
        if isinstance(e,BinaryExpr) and e.op=='|':
            self.anf.charge();a=self.expr(e.left,env);b=self.expr(e.right,env)
            if not self.is_boolean(a) or not self.is_boolean(b):raise Unsupported('symbolic OR types')
            return self.anf.either(a,b)
        return super().expr(e,env)
    def select(self,c,a,b):
        if c.kind=='affine' and not c.mask:return a if c.value else b
        return super().select(c,a,b)

def bits(mask):
    while mask:
        b=mask&-mask;yield b.bit_length()-1;mask^=b

def prepare(model,function,pulse,fields,raw):
    lower=Lower(model);f=lower.functions.get(function)
    if f is None or len(f.params)!=2:raise Unsupported('symbolic source two parameters required')
    st,it=(lower.ty(q.ty) for q in f.params);sw,iw=st.width,it.width
    if not st.fields or not it.fields or lower.ty(f.return_type)!=st or not 10<sw<=64 or not 1<=iw<=64:raise Unsupported('symbolic wide Boolean product profile')
    sym=DirectSymbolic(model);ss,sl=sym.input(f.params[0].ty);iv,il=sym.input(f.params[1].ty)
    if sl!=st.leaves() or il!=it.leaves() or sym.bit!=sw+iw:raise AssertionError('symbolic source leaf layout')
    values=sym.bits(sym.call(function,(ss,iv)))
    if len(values)!=sw:raise AssertionError('symbolic result width')
    names=['.'.join(x) for x in sl]
    if type(fields) not in (list,tuple) or any(type(v) is not str or v not in names for v in fields) or len(set(fields))!=len(fields) or pulse not in names:raise ValueError('projected pulse/payload leaves')
    pb=names.index(pulse);sm=(1<<sw)-1;pv=values[pb]
    if pv.kind!='cube' or pv.inv or not pv.mask>>sw or any(v.kind!='affine' for j,v in enumerate(values) if j!=pb):raise Unsupported('symbolic source requires global affine data and gated literal pulse')
    states={names.index(v) for v in fields}|{pb}
    while True:
        support=0
        for j in states:support|=values[j].mask
        closed=states|set(bits(support&sm))
        if closed==states:break
        states=closed
    sp=sorted(states);ip=list(bits(support>>sw)) or [0]
    pr=dict(mode='closed-source-observation-projection-v1',requested_fields=list(fields),source_state_width=sw,source_input_width=iw,source_state_positions=sp,source_input_positions=ip,state_leaves=[names[j] for j in sp],source_input_leaves=['.'.join(il[j]) for j in ip],complete_source_support=list(bits(support)),scope='pulse and projected post-state trace only; unselected source state is not returned')
    outputs=[];groups=[{},{}];constant=0
    for j,v in enumerate(values):
        if j==pb:continue
        deps=list(bits(v.mask));outputs.append(dict(output=j,constant=v.value,source_variables=deps));constant|=v.value<<j
        for b in deps:
            side=int(b>=sw);k=b-sw if side else b;delta=j-k;groups[side][delta]=groups[side].get(delta,0)|(1<<k)
    _,_,_,col=column_tables(outputs,groups,sw,lambda x,m,d:f'{x}:{m}:{d}')
    pred=dict(output=pb,state_mask=pv.mask&sm,state_value=pv.value&sm,input_mask=pv.mask>>sw,input_value=pv.value>>sw,invert=False)
    step=dict(mode='typed-affine-cube-algebra-v1',affine_outputs=outputs,constant_mask=constant,state_shift_groups=[dict(shift=d,mask=m) for d,m in sorted(groups[0].items())],input_shift_groups=[dict(shift=d,mask=m) for d,m in sorted(groups[1].items())],literal_predicates=[pred],fallback_outputs=[],fallback_nodes=0,fallback_mode='none',column_table_lowering=col,scope='exact Boolean affine XOR and literal cube identities through typed source interpreter')
    data,proof=encode(sw,iw,pb,pulse,pr,step);proof['scope']='exact direct typed affine/cube source algebra; independent verification also requires canonical source BDD plan bytes; resident runtime checks identities and structure, not machine-code proof'
    sc=dict(mode='glyph.typed-affine-cube-source-v1',function=function,source_sha256=digest(raw),preprocessed_sha256=digest(model.preprocess.source.encode()),state_leaves=sl,input_leaves=il,output_forms=[dict(kind=v.kind,mask=v.mask,value=v.value,invert=v.inv) for v in values],proof_scope='exact symbolic Boolean identities; any operation outside the domain rejects and normal BDD route remains')
    pc=dict(mode='global-affine-data-gated-literal-pulse',state_width=sw,input_width=iw,pulse_position=pb)
    return data,proof,sc,pc


def cross_check_roots(model,function,source):
    """Independently evaluate typed source in canonical Shannon algebra.
    Compare each root directly to freshly proved affine/cube forms. No
    duplicate source-specific code/table/lifting generation is necessary:
    the first proof already reconstructed those data bytes, and native
    initialization separately checks matrix/table identities. Optional
    full BDD plan byte reconstruction remains available.
    """
    from .verified_rtl_source_bdd import Manager,BDDSource,_order
    lower=Lower(model);f=lower.functions.get(function)
    if f is None or len(f.params)!=2:raise Unsupported('cross-check source function')
    st,it=(lower.ty(p.ty) for p in f.params);sw,iw=st.width,it.width
    if not st.fields or not it.fields or lower.ty(f.return_type)!=st:raise Unsupported('cross-check source layout')
    m=Manager(_order(sw,iw,()));sym=BDDSource(model,m,direct_mux=True,direct_logic=True);s,sl=sym.input(f.params[0].ty);u,il=sym.input(f.params[1].ty)
    if sl!=tuple(tuple(x) for x in source['state_leaves']) or il!=tuple(tuple(x) for x in source['input_leaves']):raise ValueError('symbolic/BDD leaf layout mismatch')
    roots=sym.bits(sym.call(function,(s,u)));forms=source['output_forms']
    if len(roots)!=len(forms):raise ValueError('symbolic/BDD output count mismatch')
    # Recover exact affine/cube forms from independently evaluated BDD
    # cofactors instead of synthesizing a second BDD for each proposed form.
    # In a reduced BDD, an affine root has equal low/high support and
    # opposite constant, and a literal cube has one rejecting child.
    affine_cache={0:(0,0),1:(0,1)}
    def affine(root):
        if root not in affine_cache:
            k,l,h=m.nodes[root];a,b=affine(l),affine(h)
            affine_cache[root]=(a[0]|(1<<k),a[1]) if a is not None and b is not None and a[0]==b[0] and a[1]!=b[1] else None
        return affine_cache[root]
    def cube(root,inv):
        accept,reject=(0,1) if inv else (1,0);mask=value=0
        while root>1:
            k,l,h=m.nodes[root];mask|=1<<k
            if l==reject:root=h;value|=1<<k
            elif h==reject:root=l
            else:return None
        return (mask,value) if root==accept else None
    for root,a in zip(roots,forms):
        mask=a['mask'];v=a['value'];kind=a['kind'];inv=a['invert']
        if mask>>(sw+iw):raise ValueError('symbolic form variable outside source')
        if kind=='affine':
            if v not in (0,1) or inv:raise ValueError('affine form malformed')
            actual=affine(root)
        elif kind=='cube':
            if v&~mask:raise ValueError('cube form malformed')
            actual=cube(root,inv)
        else:raise ValueError('symbolic form kind')
        if actual!=(mask,v):raise ValueError('symbolic vs independent canonical BDD root mismatch')
    return True
