"""Reset-only, proof-gated finite-controller compression.

The source and implementation must synchronize under a source-derived
valuation, including an explicit pre-reset data contract. Unlike the
qualified-load path, no external full-state load exists. No claims are
made about behavior before a qualifying reset edge, or about analog
reset/timing. The complete source-visible state remains observable.
"""
from pathlib import Path
import json,subprocess,tempfile,time

from .verified_region import Unsupported
from .verified_dependency_graph import prepare_graph
from .verified_rtl_opt import prepare_optimized
from .verified_rtl_compact import (
    domain,pack,literal,concat_slice,decoder_expr,synth_compact,
)
from .verified_rtl import digest

MODES=('equal-data','arbitrary')
TRANSITIONS=('project','project-sync','minimized','request-mux')


def _components(model,function,specs,strategy,*,allow_nonprojective=False):
    # Explicit hardware-only path: do not weaken any temporal simulator
    # contract or silently treat an unsupported affine path as proved.
    if type(specs) is dict and any(type(x) is dict and x.get('backend')=='rtl' for x in specs.values()):
        from .verified_rtl_domain import prepare_rtl_domain
        base,reference,cert=prepare_optimized(model,function,strategy)
        g=prepare_rtl_domain(model,function,specs,cert)
        dom=domain(g,allow_nonprojective=allow_nonprojective)
        return g,dom,base,reference,cert
    g=prepare_graph(model,function,specs)
    if g.backend=='multi-control':mp=g.plan
    elif g.backend in ('coupled','coupled-bank'):
        from .verified_multi_control import prepare_multi
        mp=prepare_multi(model,function,specs)
    else:raise Unsupported('reset compression requires finite controller/data plan')
    dom=domain(mp,allow_nonprojective=allow_nonprojective)
    base,reference,cert=prepare_optimized(model,function,strategy)
    return g,dom,base,reference,cert


def _membership(name,values,width):
    return '('+' | '.join(f'({name}=={literal(width,v)})' for v in sorted(values))+')'


def _function(name,out_width,in_width,exprs):
    return (f'function automatic logic [{out_width-1}:0] {name}'
            f'(input logic [{in_width-1}:0] v);\n  {name}={{'
            +','.join(reversed(exprs))+'};\nendfunction\n')


def _vector_expr(table,width,outputs):
    exprs=[];cost=0
    for j in range(outputs):
        e,c=decoder_expr({x for x,v in table.items() if v>>j&1},
                         {x for x,v in table.items() if not v>>j&1},width)
        exprs.append(e);cost+=c
    return exprs,cost


def render_reset(base,reference,cert,dom,bits,*,transition='project',initial_data='equal-data',datapath='source',datapath_cache=None,legacy_memory_tree=False):
    if initial_data not in MODES or transition not in TRANSITIONS:raise ValueError('reset contract/strategy')
    n=len(dom.fields);k=len(bits)
    if tuple(bits) not in dom.subsets:raise Unsupported('unproved reset projection')
    sw,iw=cert['state_width'],cert['input_width']
    pos=tuple(cert['state_leaves'].index((dom.root,f)) for f in dom.fields)
    others=tuple(j for j in range(sw) if j not in pos)
    if not others:raise Unsupported('reset compression requires data path')
    ip=tuple(cert['input_leaves'].index((dom.input_field,f)) for f in dom.input_fields)
    uwidth=len(ip)
    if uwidth>10 or k+uwidth>12:raise Unsupported('reset minimization budget')
    project=lambda s:pack(tuple(s[j] for j in bits))
    codes={project(s):pack(s) for s in dom.reachable}
    if len(codes)!=len(dom.reachable):raise AssertionError('reset projection collision')
    sync={pack(u):project(v) for u,v in dom.sync_inputs}
    if not sync or any(v not in codes for v in sync.values()):raise AssertionError('reset synchronization witness')
    valid,valid_cost=decoder_expr(set(codes),set(range(1<<k))-set(codes),k)
    exprs,dec_cost=_vector_expr(codes,k,n)
    decoder_fn=_function('decode_root',n,k,exprs)
    positions=tuple(pos[j] for j in bits)
    next_expr=concat_slice('next_state',positions)
    request=concat_slice('inputs',ip)
    transition_fn='';transition_cost=None;control_witness=None
    if transition=='project-sync':
        # Explicit reset override; exact on all synchronization valuations.
        # A minimized predicate is implementation-only; reference below uses
        # equality enumeration independently.
        sync_pred,_=decoder_expr(set(sync),set(range(1<<uwidth))-set(sync),uwidth)
        exprs,transition_cost=_vector_expr(sync,uwidth,k)
        transition_fn=_function('sync_code',k,uwidth,exprs)
        transition_fn+=f'function automatic logic is_sync(input logic [{uwidth-1}:0] v); is_sync={sync_pred}; endfunction\n'
        next_expr=f'is_sync({request}) ? sync_code({request}) : {next_expr}'
    elif transition=='request-mux':
        from .verified_rtl_control import request_mux
        transition_fn,control_witness=request_mux(dom,{s:project(s) for s in dom.reachable},k)
        next_expr=f'next_request(compact_root,{request})'
    elif transition=='minimized':
        # Do not constrain invalid codes under ordinary inputs; DO constrain
        # all invalid codes under each proved synchronization valuation.
        # This avoids an unnecessary separate reset mux when minimization
        # can incorporate the reset relationship directly.
        tab={project(s)|(pack(u)<<k):project(t) for s,u,t in dom.transitions}
        if len(tab)!=len(dom.transitions):raise AssertionError('reset transition collision')
        for u,seed in sync.items():
            for c in range(1<<k):
                x=c|(u<<k)
                if x in tab and tab[x]!=seed:raise AssertionError('reset seed witness')
                tab[x]=seed
        exprs,transition_cost=_vector_expr(tab,k+uwidth,k)
        transition_fn=_function('next_compact',k,k+uwidth,exprs)
        next_expr=f'next_compact({{{request},compact_root}})'
    other_decl=f'logic [{len(others)-1}:0] other_state;'
    data_assign=''.join(f'assign state[{p}]=other_state[{j}];\n' for j,p in enumerate(others))
    data_witness=None;memory_witness=None;data_decl=''
    data_expr=concat_slice('next_state',others)
    data_seq=f'  other_state<={data_expr};'
    if datapath in ('residual-mux','memory-array','memory-banks','memory-masked'):
        from .verified_rtl_datapath import cached_specialize_data
        data_decl,data_witness=cached_specialize_data(cert,dom,{s:project(s) for s in dom.reachable},k,datapath_cache,
                                                  partition_only=datapath in ('memory-array','memory-banks','memory-masked') and not legacy_memory_tree)
        if datapath in ('memory-array','memory-banks','memory-masked'):
            if datapath=='memory-array':
                from .verified_rtl_memory import lower_memory as lower
            elif datapath=='memory-banks':
                from .verified_rtl_memory_banks import lower_banks as lower
            else:
                from .verified_rtl_memory_masked import lower_masked as lower
            other_decl,data_assign,data_seq,memory_witness=lower(cert,dom,k,others,data_witness)
            other_decl=other_decl.rstrip('\n');data_decl=''
        else:data_seq='  other_state<=specialized_data;'
    elif datapath!='source':raise ValueError('reset datapath strategy')
    rtl=base+f'''
// Reset-only compressed controller; qualified on an actual synchronizing
// edge under the documented initial data contract, not on power-up.
module glyph_clocked_compact(input logic clk,
                              input logic [{iw-1}:0] inputs,
                              output logic [{sw-1}:0] state,
                              output logic valid_code);
logic [{k-1}:0] compact_root;
{other_decl}
wire [{sw-1}:0] next_state;
{decoder_fn}{transition_fn}function automatic logic valid_root(input logic [{k-1}:0] v);
  valid_root={valid};
endfunction
wire [{n-1}:0] decoded=decode_root(compact_root);
assign valid_code=valid_root(compact_root);
'''
    rtl+=''.join(f'assign state[{p}]=decoded[{j}];\n' for j,p in enumerate(pos))
    rtl+=data_assign+data_decl
    rtl+=f'''glyph_next transition(.current_state(state),.inputs(inputs),.next_state(next_state));
always_ff @(posedge clk) begin
  compact_root<={next_expr};
{data_seq}
end
endmodule
'''
    ref=render_reset_reference(reference,sw,iw,pos,others,ip,sync,codes.values())
    stamp={'mode':'glyph_reset_controller_v1','base_certificate':cert,
           'root':dom.root,'root_fields':dom.fields,'root_input_field':dom.input_field,
           'root_input_fields':dom.input_fields,'reachable_states':dom.reachable,
           'synchronizing_inputs':dom.sync_inputs,'projection_bits':tuple(bits),
           'root_original_width':n,'root_compact_width':k,'total_register_bits':sw-n+k,
           'decoder':sorted(codes.items()),'decoder_cost_proxy':dec_cost+valid_cost,
           'transition_strategy':transition,'transition_cost_proxy':transition_cost,
           'initial_data':initial_data,'rtl_sha256':digest(rtl),'reference_sha256':digest(ref),
           'domain':('after a source-derived synchronizing input edge, '
                     +('assuming equal pre-edge noncontroller bits' if initial_data=='equal-data'
                       else 'with independently arbitrary pre-edge states')
                     +'; equal full source-visible state and valid compact code preserved under all subsequent Boolean inputs')}
    if control_witness is not None:stamp['control_witness']=control_witness
    if data_witness is not None:stamp.update(datapath_strategy=datapath,datapath_witness=data_witness)
    if memory_witness is not None:stamp['memory_witness']=memory_witness
    return rtl,ref,stamp


def render_reset_reference(reference,sw,iw,pos,others,ip,sync,valid_states):
    # Both sync and state membership are enumerated from the source
    # transition table, not the implementation's minimized functions.
    return reference+f'''
module glyph_reset_miter(input wire clk,
                        input wire [{iw-1}:0] inputs,
                        output wire mismatch,valid_code,equal_data,sync,expected_valid);
wire [{sw-1}:0] actual,expected_next;
reg [{sw-1}:0] expected_state;
glyph_clocked_compact impl(.clk(clk),.inputs(inputs),.state(actual),.valid_code(valid_code));
glyph_reference spec(.current_state(expected_state),.inputs(inputs),.next_state(expected_next));
always @(posedge clk) expected_state<=expected_next;
assign mismatch=|(actual^expected_state);
assign equal_data=({concat_slice('actual',others)}=={concat_slice('expected_state',others)});
wire [{len(ip)-1}:0] request={concat_slice('inputs',ip)};
assign sync={_membership('request',sync,len(ip))};
wire [{len(pos)-1}:0] expected_control={concat_slice('expected_state',pos)};
assign expected_valid={_membership('expected_control',valid_states,len(pos))};
endmodule
'''


def prepare_reset(model,function,specs,strategy='shared-support',transition='project',initial_data='equal-data',datapath='source',datapath_cache=None,legacy_memory_tree=False):
    g,dom,base,reference,cert=_components(model,function,specs,strategy)
    out=[]
    for bits in dom.subsets:
        rtl,ref,c=render_reset(base,reference,cert,dom,bits,transition=transition,initial_data=initial_data,datapath=datapath,datapath_cache=datapath_cache,legacy_memory_tree=legacy_memory_tree)
        c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function=function,strategy=strategy)
        out.append((bits,rtl,ref,c))
    return out


def verify_reset(model,cert,rtl,reference):
    if type(cert) is dict and cert.get('mode')=='glyph_dense_reset_v1':
        from .verified_rtl_encoding import verify_dense
        return verify_dense(model,cert,rtl,reference)
    if (type(cert) is not dict or cert.get('mode')!='glyph_reset_controller_v1'
        or type(cert.get('function')) is not str or type(cert.get('strategy')) is not str
        or type(cert.get('projection_bits')) not in (list,tuple)
        or cert.get('transition_strategy') not in TRANSITIONS or cert.get('initial_data') not in MODES):
        raise Unsupported('reset certificate format')
    g,dom,base,source_ref,b= _components(model,cert['function'],cert.get('observation_contract'),cert['strategy'])
    bits=tuple(cert['projection_bits'])
    from .verified_rtl_datapath import legacy_tree_mode
    actual,ref,c=render_reset(base,source_ref,b,dom,bits,transition=cert['transition_strategy'],
                              initial_data=cert['initial_data'],datapath=cert.get('datapath_strategy','source'),
                              legacy_memory_tree=legacy_tree_mode(cert))
    c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function=cert['function'],strategy=cert['strategy'])
    canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if actual!=rtl or ref!=reference or canonical(c)!=canonical(cert):
        raise Unsupported('reset certificate/source/bytes mismatch')
    return c


def sat_reset(yosys,rtl,reference,initial_data='equal-data'):
    if initial_data not in MODES:raise ValueError('reset initial-data contract')
    exe=str(Path(yosys).resolve()) if '/' in str(yosys) else str(yosys)
    with tempfile.TemporaryDirectory(prefix='glyph-reset-proof-') as d:
        q=Path(d);(q/'impl.sv').write_text(rtl);(q/'ref.sv').write_text(reference)
        prefix='read_verilog -sv impl.sv ref.sv; hierarchy -check -top glyph_reset_miter; proc; memory_map -keepdc; flatten; opt -keepdc; '
        base='-set-at 1 sync 1'+(' -set-at 1 equal_data 1' if initial_data=='equal-data' else '')
        def run(name,opts,expected):
            t=time.perf_counter()
            r=subprocess.run([exe,'-Q','-T','-p',prefix+'sat '+opts+' -show-inputs -show-outputs'],
                             cwd=d,capture_output=True,text=True,timeout=120)
            if r.returncode or expected not in r.stdout:
                raise Unsupported(f'reset {name} proof failed: '+(r.stderr+'\n'+r.stdout)[-1800:])
            return {'case':name,'proved':True,'elapsed_ms':(time.perf_counter()-t)*1000}
        # Prove the base assumptions are satisfiable rather than silently
        # accepting an impossible synchronization or data contract.
        results=[run('reset_base_witness','-seq 1 '+base,'SAT solving finished - model found:'),
                 run('reset_base','-verify -seq 2 '+base+' -prove-skip 1 -prove mismatch 0 -prove valid_code 1 -prove expected_valid 1',
                     'SAT proof finished - no model found: SUCCESS!'),
                 run('reset_induction','-verify -seq 2 -set-at 1 mismatch 0 -set-at 1 valid_code 1 -set-at 1 expected_valid 1 -prove-skip 1 -prove mismatch 0 -prove valid_code 1 -prove expected_valid 1',
                     'SAT proof finished - no model found: SUCCESS!')]
        return {'proved':True,'cases':results,'initial_data':initial_data,'rtl_sha256':digest(rtl),
                'reference_sha256':digest(reference),'scope':'qualified synchronous reset and induction; not arbitrary pre-reset behavior'}


def synth_reset(yosys,abc,rtl,reference,initial_data='equal-data',*,verify=True):
    net,result=synth_compact(yosys,abc,rtl,reference,verify=False)
    stats=result['stats'];by=stats['num_cells_by_type']
    if sum(by.values())!=stats['num_cells']:raise Unsupported('inconsistent mapped cell statistics')
    # Scope metadata is not a logic cell; keep the raw stat for audit.
    # No uncompiled cell type may be counted as mapped gates.
    if any(not (name.startswith('$_') or name=='$scopeinfo') for name in by):
        raise Unsupported('unmapped cell remains in reset netlist')
    result['raw_cells']=stats['num_cells']
    result['metadata_cells']=by.get('$scopeinfo',0)
    result['logic_cells']=result['raw_cells']-result['metadata_cells']
    result['mapped_register_cells']=sum(v for name,v in by.items() if 'DFF' in name)
    if verify:result['netlist_proof']=sat_reset(yosys,net,reference,initial_data)
    return net,result


def prepare_reset_baseline(model,function,specs,strategy='shared-support',initial_data='equal-data'):
    """Same ports and source-visible semantics as compact target, no recoding."""
    if initial_data not in MODES:raise ValueError('reset initial-data contract')
    _,dom,base,reference,cert=_components(model,function,specs,strategy,allow_nonprojective=True)
    sw,iw=cert['state_width'],cert['input_width']
    pos=tuple(cert['state_leaves'].index((dom.root,f)) for f in dom.fields)
    others=tuple(j for j in range(sw) if j not in pos)
    ip=tuple(cert['input_leaves'].index((dom.input_field,f)) for f in dom.input_fields)
    valid=[pack(s) for s in dom.reachable];sync=[pack(u) for u,_ in dom.sync_inputs]
    rtl=base+f'''
module glyph_clocked_compact(input logic clk,
                              input logic [{iw-1}:0] inputs,
                              output logic [{sw-1}:0] state,
                              output logic valid_code);
wire [{sw-1}:0] next_state;
wire [{len(pos)-1}:0] control={concat_slice('state',pos)};
glyph_next transition(.current_state(state),.inputs(inputs),.next_state(next_state));
always_ff @(posedge clk) state<=next_state;
assign valid_code={_membership('control',valid,len(pos))};
endmodule
'''
    ref=render_reset_reference(reference,sw,iw,pos,others,ip,sync,valid)
    return rtl,ref
