"""Complete compositional equivalence for wide source-BDD load designs.

Normalize the actual RTL or exact actual mapped Verilog + bundled primitive
simulation definitions into positive-edge bit gates, without logic merging of
independent prior states. Compare each actual next-state Boolean function to
the independently derived source BDD in one canonical manager. Restrict the
induction relation to a bijection between observable state bits and actual
register Qs. No truth-table sampling, speculative partition, or partial
proof success. All unsupported gates/states/unknown bits fail closed.
"""
import json,subprocess,tempfile,time
from pathlib import Path
from .verified_region import Unsupported
from .verified_rtl import digest
from .verified_rtl_source_bdd import Manager

GATES={'$_NOT_','$_BUF_','$_AND_','$_OR_','$_XOR_','$_XNOR_','$_MUX_','$_NAND_','$_NOR_','$_ANDNOT_','$_ORNOT_'}
FFS={'$_DFF_P_','$_DFFE_PP_','$_SDFF_PP0_','$_SDFF_PP1_','$_SDFFE_PP0P_','$_SDFFE_PP1P_','$_SDFFCE_PP0P_','$_SDFFCE_PP1P_'}

def mux(m,s,a,b):return m.xor(a,m.mul(s,m.xor(a,b)))  # s?b:a

def or_(m,a,b):return m.xor(m.xor(a,b),m.mul(a,b))

def gate(m,k,p):
    if k=='$_BUF_':return p['A']
    if k=='$_NOT_':return m.xor(p['A'],1)
    if k=='$_MUX_':return mux(m,p['S'],p['A'],p['B'])
    a,b=p['A'],p['B']
    if k=='$_AND_':return m.mul(a,b)
    if k=='$_OR_':return or_(m,a,b)
    if k=='$_XOR_':return m.xor(a,b)
    if k=='$_XNOR_':return m.xor(m.xor(a,b),1)
    if k=='$_NAND_':return m.xor(m.mul(a,b),1)
    if k=='$_NOR_':return m.xor(or_(m,a,b),1)
    if k=='$_ANDNOT_':return m.mul(a,m.xor(b,1))
    if k=='$_ORNOT_':return or_(m,a,m.xor(b,1))
    raise Unsupported('unsupported Boolean gate '+k)

def ff_next(m,k,p,q):
    d=p['D']
    if k in ('$_SDFF_PP0_','$_SDFF_PP1_','$_SDFFE_PP0P_','$_SDFFE_PP1P_','$_SDFFCE_PP0P_','$_SDFFCE_PP1P_'):
        reset=0 if '0' in k else 1
        if k.startswith('$_SDFFE_'):
            # Synchronous reset has priority over clock enable.
            return mux(m,p['R'],mux(m,p['E'],q,d),reset)
        d=mux(m,p['R'],d,reset)
    if 'E' in p:d=mux(m,p['E'],q,d)
    return d

def normalize(yosys,rtl,top='glyph_clocked'):
    y=str(Path(yosys).resolve())
    with tempfile.TemporaryDirectory(prefix='glyph-exact-gates-') as d:
        q=Path(d);(q/'impl.sv').write_text(rtl)
        cmd=f'read_verilog -sv impl.sv; hierarchy -check -top {top}; proc; flatten; opt -keepdc; techmap; opt_clean; write_json gate.json'
        t=time.perf_counter()
        r=subprocess.run([y,'-Q','-T','-p',cmd],cwd=d,capture_output=True,text=True,timeout=120)
        if r.returncode:raise Unsupported('exact BDD gate normalization '+(r.stderr+r.stdout)[-1200:])
        m=json.loads((q/'gate.json').read_text())['modules'][top]
        elapsed=(time.perf_counter()-t)*1000
    return m,elapsed

def _interface(m,cert):
    sw,iw=cert['state_width'],cert['input_width']
    expected={'clk':('input',1),'load':('input',1),'initial_state':('input',sw),'inputs':('input',iw),'state':('output',sw)}
    actual={k:(v['direction'],len(v['bits'])) for k,v in m['ports'].items()}
    if actual!=expected:raise Unsupported('exact BDD register interface mismatch')
    return {k:v['bits'] for k,v in m['ports'].items()}

def _source_bdd(cert,man,shift):
    nodes=[0,1]
    for i,(v,l,h) in enumerate(cert['reference_bdd_nodes'],2):
        if not (0<=l<i and 0<=h<i):raise Unsupported('source BDD node ordering')
        nodes.append(man.mk(v+shift,nodes[l],nodes[h]))
    roots=cert['reference_bdd_roots']
    if any(type(n)!=int or not 0<=n<len(nodes) for n in roots):raise Unsupported('source BDD roots')
    return tuple(nodes[n] for n in roots)

def _prove_gates(m,cert,indices=None):
    if cert.get('mode')!='glyph_boolean_rtl_source_bdd_v1':raise Unsupported('exact BDD source certificate required')
    sw,iw=cert['state_width'],cert['input_width'];ports=_interface(m,cert)
    # Load first; preserve every source variable's relative order; append
    # independent initial state bits. Source BDD has no load/initial vars.
    # Treat every lowered x input occurrence as its own *arbitrary* bit.
    # Any observable dependence is rejected; never choose an x value.
    unknowns={}
    for name,c in m['cells'].items():
        for port,bits in c.get('connections',{}).items():
            if bits==['x'] and port not in ('Q','Y','C'):
                unknowns[id(c),port]=2*sw+iw+1+len(unknowns)
    order=(0,)+tuple(j+1 for j in cert['reference_bdd_order'])+tuple(range(sw+iw+1,2*sw+iw+1+len(unknowns)));mgr=Manager(order)
    src=_source_bdd(cert,mgr,1)
    if len(src)!=sw:raise Unsupported('source BDD state root count')
    allportbits=[j for v in ports.values() for j in v]
    if any(type(j)!=int for j in allportbits) or len(set(allportbits))!=len(allportbits):
        raise Unsupported('exact BDD port aliases/constants')
    values={'0':0,'1':1}
    for i in unknowns.values():values[('arbitrary-x',i)]=mgr.variable(i)
    values[ports['load'][0]]=mgr.variable(0)
    for i,j in enumerate(ports['state']):values[j]=mgr.variable(i+1)
    for i,j in enumerate(ports['inputs']):values[j]=mgr.variable(sw+i+1)
    for i,j in enumerate(ports['initial_state']):values[j]=mgr.variable(sw+iw+i+1)
    qmap={};drives={};counts={}
    def conn(c,p):
        x=c['connections'].get(p)
        if type(x)!=list or len(x)!=1:raise Unsupported('non-single-bit gate port '+p)
        n=x[0]
        if n=='x' and (id(c),p) in unknowns:return ('arbitrary-x',unknowns[id(c),p])
        if type(n)!=int and n not in ('0','1'):raise Unsupported('unknown non-Boolean gate value')
        return n
    for name,c in m['cells'].items():
        k=c['type']
        if k=='$scopeinfo':
            if c.get('connections'):raise Unsupported('unexpected scopeinfo connections')
            continue
        counts[k]=counts.get(k,0)+1
        if c.get('parameters'):raise Unsupported('unexpected parameterized bit gate')
        if k in FFS:
            cports={'C','D','Q'}
            if 'E' in c['connections']:cports.add('E')
            if 'R' in c['connections']:cports.add('R')
            expected={'C','D','Q'}|({'E'} if k in ('$_DFFE_PP_','$_SDFFE_PP0P_','$_SDFFE_PP1P_','$_SDFFCE_PP0P_','$_SDFFCE_PP1P_') else set())|({'R'} if k.startswith('$_SDFF') else set())
            if set(c['connections'])!=expected or cports!=expected:raise Unsupported('exact BDD FF port shape')
            q=conn(c,'Q')
            if q not in ports['state'] or q in qmap or conn(c,'C')!=ports['clk'][0]:raise Unsupported('FF/state bijection or source clock failure')
            qmap[q]=c
        elif k in GATES:
            expected=({'A','Y'} if k in ('$_NOT_','$_BUF_') else {'A','B','S','Y'} if k=='$_MUX_' else {'A','B','Y'})
            if set(c['connections'])!=expected:raise Unsupported('unexpected Boolean gate port shape')
            q=conn(c,'Y')
            if type(q)!=int or q in values or q in drives or q in ports['clk']:raise Unsupported('duplicate/port Boolean gate driver')
            drives[q]=c
        else:raise Unsupported('nonqualified exact bit gate '+k)
    if set(qmap)!=set(ports['state']):raise Unsupported('state register relation not bijective')
    visiting=set()
    def evaluate(n):
        if n in values:return values[n]
        if n in visiting or n not in drives:raise Unsupported('cyclic/undriven/clock-used-as-data gate')
        visiting.add(n);c=drives[n]
        p={name:evaluate(conn(c,name)) for name in c['connections'] if name!='Y'}
        z=gate(mgr,c['type'],p);values[n]=z;visiting.remove(n);return z
    # Validate every gate's structural dependencies even in a cone proof;
    # reject cycles, clock/data aliases, and unsupported unknowns globally.
    if indices is None:
        for n in drives:evaluate(n)
        indices=tuple(range(sw))
    else:
        checked=set();active=set()
        def check(n):
            if n in values or n in checked:return
            if n in active or n not in drives:raise Unsupported('cyclic/undriven/clock-used-as-data gate')
            active.add(n);c=drives[n]
            for port in c['connections']:
                if port!='Y':check(conn(c,port))
            active.remove(n);checked.add(n)
        for n in drives:check(n)
        for c in qmap.values():
            for p in c['connections']:
                if p not in ('Q','C'):check(conn(c,p))
    if len(set(indices))!=len(indices) or any(not 0<=i<sw for i in indices):raise AssertionError('invalid proof cone indices')
    for i in indices:
        q=ports['state'][i]
        c=qmap[q];p={name:evaluate(conn(c,name)) for name in c['connections'] if name not in ('C','Q')}
        actual=ff_next(mgr,c['type'],p,values[q])
        expected=mux(mgr,values[ports['load'][0]],src[i],values[ports['initial_state'][i]])
        if actual!=expected:raise Unsupported('exact BDD next-state counterexample at bit '+str(i))
    return {'equivalent':True,'proof_method':'canonical-compositional-BDD','all_state_bits':sw,'proved_state_indices':tuple(indices),'all_input_bits':iw,'arbitrary_prior_state':True,
            'load_base_and_equal_prior_induction':True,'state_register_bijection':True,'single_source_clock':True,'cell_types':counts,
            'canonical_bdd_nodes':len(mgr.nodes)-2,'arbitrary_lowered_x_occurrences':len(unknowns),'scope':'exact normalized Boolean gate transition under all load/state/input valuations'}

def prove_gates(m,cert):
    try:return _prove_gates(m,cert)
    except Unsupported as e:
        reason=str(e)
        if reason not in ('source BDD node budget','source BDD work budget'):raise
    # Exact decomposition: each disjoint output group is independently
    # proved under the complete arbitrary prior state/input/load valuation.
    # Reset the canonical manager between groups, not limits. A single
    # failing/unsupported group fails the entire proof.
    sw=cert['state_width'];proofs=[]
    def one(indices):
        try:proofs.append(_prove_gates(m,cert,indices))
        except Unsupported as e:
            if len(indices)<=1 or str(e) not in ('source BDD node budget','source BDD work budget'):raise
            k=len(indices)//2;one(indices[:k]);one(indices[k:])
    for i in range(0,sw,8):one(tuple(range(i,min(i+8,sw))))
    covered=tuple(j for p in proofs for j in p['proved_state_indices'])
    if covered!=tuple(range(sw)):raise AssertionError('incomplete exact BDD cone coverage')
    return {'equivalent':True,'proof_method':'canonical-compositional-BDD-disjoint-output-cones',
            'all_state_bits':sw,'all_input_bits':cert['input_width'],'arbitrary_prior_state':True,
            'load_base_and_equal_prior_induction':True,'state_register_bijection':True,'single_source_clock':True,
            'proved_state_indices':covered,'decomposition_reason':reason,'proof_cones':proofs,
            'max_cone_bdd_nodes':max(p['canonical_bdd_nodes'] for p in proofs),
            'scope':'all disjoint output cones, each under every source state/input/load valuation; no proof-budget relaxation'}

def prove(yosys,rtl,cert):
    basis=audit_gate_models(str(Path(yosys).resolve()))
    m,ms=normalize(yosys,rtl);t=time.perf_counter();p=prove_gates(m,cert)
    p.update(gate_basis_proof=basis,normalization_ms=ms,bdd_proof_ms=(time.perf_counter()-t)*1000,rtl_sha256=digest(rtl),tool=subprocess.check_output([str(Path(yosys).resolve()),'-V'],text=True).strip())
    return p

# Small, exhaustive local truth functions derived from the *same evaluator*
# are checked against the actual bundled Yosys simulation cell definitions.
# This is independent of source arithmetic and pins the trusted gate basis.
from functools import lru_cache

@lru_cache(maxsize=4)
def audit_gate_models(yosys):
    y=str(Path(yosys).resolve())
    cm=Manager((0,1,2));vs=[cm.variable(i) for i in range(3)]
    comb='module gatecheck(input [2:0] x, output mismatch);\n';checks=[]
    for i,k in enumerate(sorted(GATES)):
        ports={'A':vs[0],'B':vs[1],'S':vs[2]}
        n=gate(cm,k,ports);tt=sum(cm.evaluate(n,z)<<z for z in range(8))
        names=['A'] if k in ('$_NOT_','$_BUF_') else ['A','B','S'] if k=='$_MUX_' else ['A','B']
        args=','.join(f'.{p}(x[{["A","B","S"].index(p)}])' for p in names)
        comb+=f"wire y{i}; localparam [7:0] t{i}=8'h{tt:02x}; \\{k} u{i}({args},.Y(y{i}));\n"
        checks.append(f'(y{i} ^ t{i}[x])')
    comb+='assign mismatch='+' | '.join(checks)+';\nendmodule\n'
    fm=Manager((0,1,2,3));vv=[fm.variable(i) for i in range(4)]
    seq='module ffcheck(input clk,d,e,r, output mismatch);\n';checks=[]
    for i,k in enumerate(sorted(FFS)):
        p={'D':vv[1]};has_e=k in ('$_DFFE_PP_','$_SDFFE_PP0P_','$_SDFFE_PP1P_','$_SDFFCE_PP0P_','$_SDFFCE_PP1P_')
        has_r=k.startswith('$_SDFF')
        if has_e:p['E']=vv[2]
        if has_r:p['R']=vv[3]
        n=ff_next(fm,k,p,vv[0]);tt=sum(fm.evaluate(n,z)<<z for z in range(16))
        args='.C(clk),.D(d)'+(', .E(e)' if has_e else '')+(', .R(r)' if has_r else '')
        seq+=f"wire q{i}; reg p{i}; localparam [15:0] t{i}=16'h{tt:04x}; \\{k} u{i}({args},.Q(q{i})); always @(posedge clk) p{i} <= t{i}[{{r,e,d,p{i}}}];\n"
        checks.append(f'(q{i} ^ p{i})')
    seq+='assign mismatch='+' | '.join(checks)+';\nendmodule\n'
    with tempfile.TemporaryDirectory(prefix='glyph-gate-basis-proof-') as d:
        q=Path(d);(q/'check.sv').write_text(comb+seq);logs=[]
        cases=[('gatecheck','sat -verify -prove mismatch 0'),('ffcheck','sat -verify -seq 2 -set-at 1 mismatch 0 -prove-skip 1 -prove mismatch 0')]
        origin=None
        import re,hashlib
        for top,ob in cases:
            cmd=f'read_verilog +/simcells.v; read_verilog -sv check.sv; hierarchy -check -top {top}; proc; flatten; opt -keepdc; {ob}'
            r=subprocess.run([y,'-Q','-T','-p',cmd],cwd=d,capture_output=True,text=True,timeout=30)
            if r.returncode or 'SAT proof finished - no model found: SUCCESS!' not in r.stdout:raise Unsupported('gate basis SAT proof '+(r.stderr+r.stdout)[-1200:])
            paths=re.findall(r'Executing Verilog-2005 frontend: ([^\n]+/simcells\.v)',r.stdout)
            if not paths:raise Unsupported('bundled generic gate library path missing')
            h=hashlib.sha256(Path(paths[0]).read_bytes()).hexdigest()
            if origin is not None and h!=origin:raise Unsupported('generic gate library changed')
            origin=h;logs.append(r.stdout+r.stderr)
    return {'equivalent':True,'generic_library_sha256':origin,'checked_gate_types':sorted(GATES),
            'checked_ff_types':sorted(FFS),'generated_truth_spec_sha256':digest(comb+seq),
            'scope':'local exhaustive gate truth and arbitrary equal prior FF induction via actual bundled simulation cells','log': '\n'.join(logs)}
