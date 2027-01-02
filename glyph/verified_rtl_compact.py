"""Qualified finite-controller register compression for synchronous RTL.

The full-state default remains unchanged. This separate module derives a
reachable subset from *proved synchronizing input valuations*, proves
closure under every legal controller input, and finds an injective subset
of original state bits. It rejects invalid initial-state loads explicitly
(load_valid). No arbitrary invalid source state is silently recoded.
"""
from dataclasses import dataclass
from itertools import combinations
from functools import lru_cache
import hashlib,json,re,subprocess,tempfile,time
from pathlib import Path
from .verified_region import Unsupported
from .verified_coupled import finite_step
from .verified_dependency_graph import prepare_graph
from .verified_rtl_opt import prepare_optimized
from .verified_rtl import digest

@dataclass(frozen=True)
class CompactDomain:
    root:str
    fields:tuple
    input_field:str
    input_fields:tuple
    transitions:tuple
    reachable:tuple
    sync_inputs:tuple
    subsets:tuple


def domain(plan,*,allow_nonprojective=False):
    if len(plan.roots)!=1:raise Unsupported('compact RTL requires one closed finite controller root')
    r=plan.roots[0];p=r.plan
    if any(t.kind!='bool' for _,t in (*p.state.fields,*p.input.fields)):raise Unsupported('compact RTL Boolean controller')
    states=p.state.domain();inputs=p.input.domain()
    if len(states)>256 or len(states)*len(inputs)>65536:raise Unsupported('compact finite proof budget')
    table={u:{s:finite_step(p,s,u) for s in states} for u in inputs}
    sync=tuple((u,next(iter(set(row.values())))) for u,row in table.items() if len(set(row.values()))==1)
    if not sync:raise Unsupported('no proved synchronizing input valuation')
    reachable={v for _,v in sync};todo=list(reachable)
    while todo:
        s=todo.pop()
        for u in inputs:
            t=table[u][s]
            if t not in reachable:reachable.add(t);todo.append(t)
    if not all(table[u][s] in reachable for u in inputs for s in reachable):raise AssertionError('compact closure witness')
    if len(reachable)==len(states):raise Unsupported('no strict reachable subset')
    rows=tuple(sorted(reachable));n=len(p.state.fields);sub=[]
    for k in range(1,n):
        for bits in combinations(range(n),k):
            if len({tuple(s[j] for j in bits) for s in rows})==len(rows):sub.append(bits)
        if sub:break
    if not sub and not allow_nonprojective:raise Unsupported('no injective bit subset')
    return CompactDomain(r.field,tuple(k for k,_ in p.state.fields),r.input_field,tuple(k for k,_ in p.input.fields),tuple((s,u,table[u][s]) for s in rows for u in inputs),rows,sync,tuple(sub))


def pack(bits):return sum(1<<j for j,x in enumerate(bits) if x)
def literal(width,value):return f"{width}'h{value:x}"
def concat_slice(name,positions):return '{'+','.join(f'{name}[{j}]' for j in reversed(positions))+'}'


@lru_cache(maxsize=2)
def _cube_truth(width):
    """Truth masks for all ternary cubes, bounded by width <= 8."""
    full=(1<<(1<<width))-1
    ones=[sum(1<<x for x in range(1<<width) if x>>j&1) for j in range(width)]
    cubes=[(0,0,full)]
    for j,positive in enumerate(ones):
        bit=1<<j
        cubes += [(m|bit,v,t&(full^positive)) for m,v,t in cubes] + [
            (m|bit,v|bit,t&positive) for m,v,t in cubes]
    return tuple(cubes)


def _cube_cover_mask(on,off,width):
    onmask=sum(1<<x for x in on);offmask=sum(1<<x for x in off)
    covers=[(m,v,t&onmask) for m,v,t in _cube_truth(width) if t&onmask and not t&offmask]
    left=onmask;chosen=[]
    while left:
        m,v,h=min(((m,v,h&left) for m,v,h in covers if h&left),
                  key=lambda x:((x[0].bit_count()+1)/x[2].bit_count(),x[0].bit_count(),x[0],x[1]))
        chosen.append((m,v));left^=h
    for m,v in tuple(chosen):
        other=[x for x in chosen if x!=(m,v)]
        if all(any(x&a==b for a,b in other) for x in on):chosen=other
    if any(not any(x&m==v for m,v in chosen) for x in on) or any(any(x&m==v for m,v in chosen) for x in off):
        raise AssertionError('decoder implicant witness')
    return tuple(chosen),sum(m.bit_count()+1 for m,_ in chosen)


def cube_cover(on,off,width):
    """Bounded deterministic implicant cover. Invalid (non-admitted) codes
    can choose either defined Boolean output; every valid code is checked.
    Returns a literal-count heuristic, not a minimality claim.
    """
    on=set(on);off=set(off)
    if on&off:raise AssertionError('inconsistent decoder constraints')
    if not on:return (),0
    if width<=8 and all(0<=x<(1<<width) for x in on|off):
        return _cube_cover_mask(on,off,width)
    covers=[]
    for mask in range(1<<width):
        groups={}
        for x in on:groups.setdefault(x&mask,set()).add(x)
        prohibited={x&mask for x in off}
        covers.extend((mask,value,hit) for value,hit in groups.items() if value not in prohibited)
    left=set(on);chosen=[]
    while left:
        possible=[(m,v,h&left) for m,v,h in covers if h&left]
        if not possible:raise AssertionError('decoder cover impossible')
        m,v,h=min(possible,key=lambda x:((x[0].bit_count()+1)/len(x[2]),x[0].bit_count(),x[0],x[1]))
        chosen.append((m,v));left-=h
    for m,v in tuple(chosen):
        other=[x for x in chosen if x!=(m,v)]
        if all(any(x&a==b for a,b in other) for x in on):chosen=other
    if any(not any(x&m==v for m,v in chosen) for x in on) or any(any(x&m==v for m,v in chosen) for x in off):
        raise AssertionError('decoder implicant witness')
    return tuple(chosen),sum(m.bit_count()+1 for m,_ in chosen)

def decoder_expr(on,off,width):
    a,ac=cube_cover(on,off,width);b,bc=cube_cover(off,on,width)
    invert=bc+1<ac;cover=b if invert else a;cost=bc+1 if invert else ac
    def cube(m,v):
        return '('+(' & '.join((f'v[{j}]' if v>>j&1 else f'!v[{j}]') for j in range(width) if m>>j&1) or "1'b1")+')'
    s='(' + (' | '.join(cube(m,v) for m,v in cover) or "1'b0") + ')'
    return ('!'+s if invert else s),cost


def render_compact(base,reference,cert,dom,bits,*,decoder="minimized",transition="project"):
    """Generate compressed root and unchanged other bits. Source-visible
    state is decoded in the exact original leaf order."""
    n=len(dom.fields);k=len(bits)
    if tuple(bits) not in dom.subsets:raise Unsupported('unproved compact projection')
    sw,iw=cert['state_width'],cert['input_width'];leaves=cert['state_leaves']
    pos=tuple(leaves.index((dom.root,f)) for f in dom.fields)
    others=tuple(j for j in range(sw) if j not in pos)
    if not others:raise Unsupported('compact experiment requires data path')
    code={pack(tuple(row[j] for j in bits)):pack(row) for row in dom.reachable}
    if len(code)!=len(dom.reachable):raise AssertionError('compact projection collision')
    reset=pack(dom.sync_inputs[0][1])
    # Exact decoder on ALL admitted codes; invalid codes receive defined
    # values, but are outside the qualified state equivalence domain.
    valid,cost=decoder_expr(set(code),set(range(1<<k))-set(code),k)
    if decoder=='table':
        rows='\n'.join(f'    {literal(k,x)}: decode_root={literal(n,v)};' for x,v in sorted(code.items()))
        decbody=f'  case(v)\n{rows}\n    default: decode_root={literal(n,reset)};\n  endcase'
        dec_cost=None
    elif decoder=='minimized':
        exprs=[];dec_cost=cost
        for i in range(n):
            e,c=decoder_expr({x for x,v in code.items() if v>>i&1},{x for x,v in code.items() if not v>>i&1},k)
            exprs.append(e);dec_cost+=c
        decbody='  decode_root={'+','.join(reversed(exprs))+'};'
    else:raise ValueError('compact decoder strategy')
    positions=tuple(pos[j] for j in bits)
    transition_cost=None;transition_fn='';next_expr=concat_slice("next_state",positions)
    if transition=='minimized':
        iw0=len(dom.input_fields);width=k+iw0
        if width>12:raise Unsupported('compact transition minimization budget')
        inp_positions=tuple(cert['input_leaves'].index((dom.input_field,f)) for f in dom.input_fields)
        tab={pack(tuple(s[j] for j in bits))|(pack(u)<<k):pack(tuple(t[j] for j in bits)) for s,u,t in dom.transitions}
        if len(tab)!=len(dom.transitions):raise AssertionError('compact transition injectivity')
        exprs=[];transition_cost=0
        for j in range(k):
            e,c=decoder_expr({x for x,v in tab.items() if v>>j&1},{x for x,v in tab.items() if not v>>j&1},width)
            exprs.append(e);transition_cost+=c
        transition_fn=f"function automatic logic [{k-1}:0] next_compact(input logic [{width-1}:0] v); next_compact={{"+','.join(reversed(exprs))+"}; endfunction"
        next_expr=f'next_compact({{{concat_slice("inputs",inp_positions)},compact_root}})'
    elif transition!='project':raise ValueError('compact transition strategy')
    rtl=base+f'''
// Qualified compressed root; invalid loads explicitly hold the current
// state. Source equivalence holds after a valid load under legal inputs.
module glyph_clocked_compact(input logic clk,load,
                              input logic [{sw-1}:0] initial_state,
                              input logic [{iw-1}:0] inputs,
                              output logic [{sw-1}:0] state,
                              output logic load_valid,valid_code);
logic [{k-1}:0] compact_root;
logic [{len(others)-1}:0] other_state;
wire [{sw-1}:0] next_state;
function automatic logic [{n-1}:0] decode_root(input logic [{k-1}:0] v);
{decbody}
endfunction
function automatic logic valid_root(input logic [{k-1}:0] v);
  valid_root={valid};
endfunction
wire [{k-1}:0] initial_code={concat_slice("initial_state",positions)};
wire [{n-1}:0] initial_root={concat_slice("initial_state",pos)};
wire [{n-1}:0] decoded=decode_root(compact_root);
{transition_fn}
assign load_valid=valid_root(initial_code) && (decode_root(initial_code)==initial_root);
assign valid_code=valid_root(compact_root);
'''
    rtl+=''.join(f'assign state[{p}]=decoded[{j}];\n' for j,p in enumerate(pos))
    rtl+=''.join(f'assign state[{p}]=other_state[{j}];\n' for j,p in enumerate(others))
    rtl+=f'''glyph_next transition(.current_state(state),.inputs(inputs),.next_state(next_state));
always_ff @(posedge clk) begin
  if(load) begin
    if(load_valid) begin
      compact_root<=initial_code;
      other_state<={concat_slice("initial_state",others)};
    end
  end else begin
    compact_root<={next_expr};
    other_state<={concat_slice("next_state",others)};
  end
end
endmodule
'''
    ref=reference+f'''
module glyph_compact_miter(input wire clk,load,
                           input wire [{sw-1}:0] initial_state,
                           input wire [{iw-1}:0] inputs,
                           output wire mismatch,legal,valid_code,load_valid_error,hold_error);
wire [{sw-1}:0] actual,expected_next;
wire load_valid;
reg [{sw-1}:0] expected_state;
reg [{sw-1}:0] prior_actual;
glyph_clocked_compact impl(.clk(clk),.load(load),.initial_state(initial_state),.inputs(inputs),.state(actual),.load_valid(load_valid),.valid_code(valid_code));
glyph_reference spec(.current_state(expected_state),.inputs(inputs),.next_state(expected_next));
always @(posedge clk) begin
  prior_actual<=actual;
  if(load) expected_state<=initial_state;
  else expected_state<=expected_next;
end
assign mismatch=|(actual^expected_state);
assign legal=(!load)||load_valid;
wire [{n-1}:0] initial_control={concat_slice("initial_state",pos)};
wire expected_load_valid={' | '.join(f'(initial_control=={literal(n,v)})' for v in sorted(code.values()))};
assign load_valid_error=load_valid^expected_load_valid;
assign hold_error=|(actual^prior_actual);
endmodule
'''
    compact_cert={'mode':'glyph_compact_controller_v1','base_certificate':cert,'root':dom.root,'root_fields':dom.fields,
                  'reachable_states':dom.reachable,'synchronizing_inputs':dom.sync_inputs,'projection_bits':tuple(bits),
                  'root_original_width':n,'root_compact_width':k,'total_register_bits':sw-n+k,
                  'decoder':sorted(code.items()),'decoder_strategy':decoder,'decoder_cost_proxy':dec_cost,'transition_strategy':transition,'transition_cost_proxy':transition_cost,'rtl_sha256':digest(rtl),'reference_sha256':digest(ref),
                  'domain':'valid initial load; equal source-visible state and valid code preserved under non-load or valid load'}
    return rtl,ref,compact_cert


def prepare_compact(model,function,specs,strategy='shared-support',transition='project'):
    g=prepare_graph(model,function,specs)
    if g.backend=='multi-control':mp=g.plan
    elif g.backend in ('coupled','coupled-bank'):
        from .verified_multi_control import prepare_multi
        mp=prepare_multi(model,function,specs)
    else:raise Unsupported('compact requires finite controller/data plan')
    dom=domain(mp);base,reference,cert=prepare_optimized(model,function,strategy)
    out=[]
    for bits in dom.subsets:
        rtl,ref,c=render_compact(base,reference,cert,dom,bits,transition=transition)
        c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function=function,strategy=strategy)
        out.append((bits,rtl,ref,c))
    return out

def verify_compact(model,cert,rtl,reference):
    if type(cert) is not dict or type(cert.get('function')) is not str or type(cert.get('strategy')) is not str or type(cert.get('projection_bits')) not in (list,tuple) or cert.get('transition_strategy','project') not in ('project','minimized'):raise Unsupported('compact certificate format')
    for bits,actual,ref,c in prepare_compact(model,cert['function'],cert.get('observation_contract'),cert['strategy'],cert.get('transition_strategy','project')):
        if list(bits)==list(cert.get('projection_bits',())):
            canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
            if actual!=rtl or ref!=reference or canonical(c)!=canonical(cert):raise Unsupported('compact certificate/source/bytes mismatch')
            return c
    raise Unsupported('compact projection absent from independently proved candidates')


def sat_compact(yosys,rtl,reference):
    exe=str(Path(yosys).resolve()) if '/' in str(yosys) else str(yosys)
    with tempfile.TemporaryDirectory(prefix='glyph-compact-proof-') as d:
        q=Path(d);(q/'impl.sv').write_text(rtl);(q/'ref.sv').write_text(reference)
        cases=[('valid_load_base','-set-at 1 load 1 -set-at 1 legal 1','-prove mismatch 0 -prove valid_code 1'),
               ('valid_code_induction','-set-at 1 mismatch 0 -set-at 1 valid_code 1 -set-at 1 legal 1','-prove mismatch 0 -prove valid_code 1'),
               ('invalid_load_hold','-set-at 1 load 1 -set-at 1 legal 0 -set-at 1 valid_code 1','-prove hold_error 0 -prove valid_code 1')]
        results=[]
        prefix='read_verilog -sv impl.sv ref.sv; hierarchy -check -top glyph_compact_miter; proc; memory_map -keepdc; flatten; opt -keepdc; '
        for name,constraints,goal in [('load_membership','','-prove load_valid_error 0'),*cases]:
            opts='-seq 1' if name=='load_membership' else f'-seq 2 {constraints} -prove-skip 1'
            cmd=prefix+f'sat -verify {opts} {goal} -show-inputs -show-outputs'
            t=time.perf_counter();r=subprocess.run([exe,'-Q','-T','-p',cmd],cwd=d,capture_output=True,text=True,timeout=120)
            if r.returncode or 'SAT proof finished - no model found: SUCCESS!' not in r.stdout:raise Unsupported(f'compact {name} proof failed: '+(r.stderr+'\n'+r.stdout)[-1200:])
            results.append({'case':name,'proved':True,'elapsed_ms':(time.perf_counter()-t)*1000})
        return {'proved':True,'cases':results,'rtl_sha256':digest(rtl),'reference_sha256':digest(reference),
                'scope':'conditional valid load and valid-code induction, not arbitrary invalid state equivalence'}


def synth_compact(yosys,abc,rtl,reference,*,verify=True):
    y=str(Path(yosys).resolve());a=str(Path(abc).resolve())
    if not re.fullmatch(r'[A-Za-z0-9_./+\-]+',a):raise ValueError('ABC path')
    with tempfile.TemporaryDirectory(prefix='glyph-compact-gates-') as d:
        q=Path(d);(q/'impl.sv').write_text(rtl)
        cmd=f'read_verilog -sv impl.sv; synth -top glyph_clocked_compact -flatten -noabc; abc -exe {a} -g simple; clean; tee -o stat.json stat -json; ltp -noff; write_verilog -noattr netlist.v'
        t=time.perf_counter();r=subprocess.run([y,'-Q','-T','-p',cmd],cwd=d,capture_output=True,text=True,timeout=120);ms=(time.perf_counter()-t)*1000
        if r.returncode:raise Unsupported('compact synthesis failure: '+r.stderr[-1000:])
        stat=json.loads((q/'stat.json').read_text());net=(q/'netlist.v').read_text()
        proof=sat_compact(y,net,reference) if verify else None
        return net,{'stats':stat['design'],'logic_depth_proxy':int(re.search(r'length=(\d+)',r.stdout)[1]) if re.search(r'length=(\d+)',r.stdout) else None,
                    'synthesis_ms':ms,'netlist_proof':proof}
