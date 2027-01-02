"""Arbitrary finite-state encodings, beyond original-bit projections.

Candidate codes are derived deterministically from the exact source
reachable-state graph. Code width is the information-theoretic lower
bound (at least one HDL bit). The decoder and direct next-code truth
tables are checked on every admitted assignment; synchronization rows
include all invalid code combinations. Actual HDL and mapped-netlist
equivalence still require independent reset SAT qualification.
"""
from collections import deque,Counter
import json

from .verified_rtl_reset import _components,_vector_expr,_function,render_reset_reference,MODES
from .verified_rtl_compact import pack,concat_slice,decoder_expr
from .verified_rtl import digest
from .verified_region import Unsupported

ENCODINGS=('lex-binary','lex-gray','bfs-binary','bfs-gray','affinity-binary','affinity-gray')


def assignments(dom,encoding):
    if encoding not in ENCODINGS:raise ValueError('dense encoding strategy')
    rows=tuple(dom.reachable);k=max(1,(len(rows)-1).bit_length())
    if k>=len(dom.fields):raise Unsupported('dense encoding cannot reduce register width')
    method,style=encoding.split('-')
    edges={v:[] for v in rows};weights=Counter()
    for s,u,t in dom.transitions:
        edges[s].append((u,t));weights[s,t]+=1
    if method=='lex':ordered=list(rows)
    elif method=='bfs':
        q=deque(sorted({v for _,v in dom.sync_inputs}));seen=set(q);ordered=[]
        while q:
            s=q.popleft();ordered.append(s)
            for _,t in sorted(edges[s]):
                if t not in seen:seen.add(t);q.append(t)
        if seen!=set(rows):raise AssertionError('dense reachability traversal')
    else:
        # Greedy deterministic undirected affinity walk. A graph with
        # many common edges places involved states close in code order.
        # This is a candidate-generation heuristic, never a proof.
        remaining=set(rows);start=min(v for _,v in dom.sync_inputs);ordered=[start];remaining.remove(start)
        while remaining:
            s=ordered[-1]
            t=min(remaining,key=lambda v:(-(weights[s,v]+weights[v,s]),v))
            ordered.append(t);remaining.remove(t)
    code=lambda i:i^(i>>1) if style=='gray' else i
    result={s:code(i) for i,s in enumerate(ordered)}
    if set(result)!=set(rows) or len(set(result.values()))!=len(rows) or any(not 0<=x<1<<k for x in result.values()):
        raise AssertionError('dense encoding injectivity')
    return k,result


def render_dense(base,reference,cert,dom,encoding,initial_data,datapath='source',transition='minimized',datapath_cache=None,legacy_memory_tree=False):
    if initial_data not in MODES:raise ValueError('reset initial-data contract')
    k,encode=assignments(dom,encoding)
    n=len(dom.fields);sw,iw=cert['state_width'],cert['input_width']
    pos=tuple(cert['state_leaves'].index((dom.root,f)) for f in dom.fields)
    others=tuple(j for j in range(sw) if j not in pos)
    if not others:raise Unsupported('dense compression requires data path')
    ip=tuple(cert['input_leaves'].index((dom.input_field,f)) for f in dom.input_fields)
    uw=len(ip)
    if uw>10 or k+uw>12:raise Unsupported('dense transition minimization budget')
    codes={v:pack(s) for s,v in encode.items()}
    sync={pack(u):encode[s] for u,s in dom.sync_inputs}
    if not sync or any(c not in codes for c in sync.values()):raise AssertionError('dense sync witness')
    valid,valid_cost=decoder_expr(set(codes),set(range(1<<k))-set(codes),k)
    exprs,dcost=_vector_expr(codes,k,n)
    decoder_fn=_function('decode_root',n,k,exprs)
    control_witness=None;tcost=None
    request=concat_slice('inputs',ip)
    if transition=='request-mux':
        from .verified_rtl_control import request_mux
        next_fn,control_witness=request_mux(dom,encode,k)
        next_expr=f'next_request(compact_root,{request})'
    elif transition=='minimized':
        tab={encode[s]|(pack(u)<<k):encode[t] for s,u,t in dom.transitions}
        if len(tab)!=len(dom.transitions):raise AssertionError('dense transition collision')
        for u,seed in sync.items():
            for c in range(1<<k):
                key=c|(u<<k)
                if key in tab and tab[key]!=seed:raise AssertionError('dense reset seed witness')
                tab[key]=seed
        exprs,tcost=_vector_expr(tab,k+uw,k)
        next_fn=_function('next_compact',k,k+uw,exprs)
        next_expr=f'next_compact({{{request},compact_root}})'
    else:raise ValueError('dense transition strategy')
    other_decl=f'logic [{len(others)-1}:0] other_state;'
    data_assign=''.join(f'assign state[{p}]=other_state[{j}];\n' for j,p in enumerate(others))
    data_witness=None;memory_witness=None;data_decl=''
    data_expr=concat_slice('next_state',others)
    data_seq=f'  other_state<={data_expr};'
    if datapath in ('residual-mux','memory-array','memory-banks','memory-masked'):
        from .verified_rtl_datapath import cached_specialize_data
        data_decl,data_witness=cached_specialize_data(cert,dom,encode,k,datapath_cache,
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
// Dense finite-state encoding; source equivalence qualified after reset.
module glyph_clocked_compact(input logic clk,
                              input logic [{iw-1}:0] inputs,
                              output logic [{sw-1}:0] state,
                              output logic valid_code);
logic [{k-1}:0] compact_root;
{other_decl}
wire [{sw-1}:0] next_state;
{decoder_fn}{next_fn}function automatic logic valid_root(input logic [{k-1}:0] v);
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
    out={'mode':'glyph_dense_reset_v1','base_certificate':cert,'root':dom.root,'root_fields':dom.fields,
         'root_input_field':dom.input_field,'root_input_fields':dom.input_fields,
         'reachable_states':dom.reachable,'synchronizing_inputs':dom.sync_inputs,'encoding':encoding,
         'projection_bits':None,'root_original_width':n,'root_compact_width':k,
         'total_register_bits':sw-n+k,'decoder':sorted(codes.items()),'decoder_cost_proxy':dcost+valid_cost,
         'transition_strategy':transition,'transition_cost_proxy':tcost,'initial_data':initial_data,
         'rtl_sha256':digest(rtl),'reference_sha256':digest(ref),
         'domain':('after a source-derived synchronizing input edge, '
                   +('assuming equal pre-edge noncontroller bits' if initial_data=='equal-data'
                     else 'with independently arbitrary pre-edge states')
                   +'; equal full source-visible state and valid compact code preserved under all subsequent Boolean inputs')}
    if control_witness is not None:out['control_witness']=control_witness
    if data_witness is not None:out.update(datapath_strategy=datapath,datapath_witness=data_witness)
    if memory_witness is not None:out['memory_witness']=memory_witness
    return rtl,ref,out


def prepare_dense(model,function,specs,strategy='shared-support',encoding='auto',initial_data='equal-data',datapath='source',transition='minimized',datapath_cache=None,legacy_memory_tree=False):
    if encoding!='auto' and encoding not in ENCODINGS:raise ValueError('dense encoding selector')
    g,dom,base,reference,cert=_components(model,function,specs,strategy,allow_nonprojective=True)
    out=[];seen=set()
    for mode in ENCODINGS if encoding=='auto' else (encoding,):
        # Equivalent assignments can occur for tiny domains. Avoid
        # re-synthesizing exactly the same mapping.
        k,m=assignments(dom,mode);key=tuple(sorted(m.items()))
        if key in seen:continue
        seen.add(key)
        rtl,ref,c=render_dense(base,reference,cert,dom,mode,initial_data,datapath,transition,datapath_cache,legacy_memory_tree)
        c.update(graph_certificate=g.certificate(),observation_contract=json.loads(g.specs_json),function=function,strategy=strategy)
        out.append((mode,rtl,ref,c))
    return out


def verify_dense(model,cert,rtl,reference):
    if (type(cert) is not dict or cert.get('mode')!='glyph_dense_reset_v1'
        or type(cert.get('function')) is not str or type(cert.get('strategy')) is not str
        or cert.get('encoding') not in ENCODINGS or cert.get('initial_data') not in MODES):
        raise Unsupported('dense reset certificate format')
    from .verified_rtl_datapath import legacy_tree_mode
    _,actual,ref,c=prepare_dense(model,cert['function'],cert.get('observation_contract'),
                                  cert['strategy'],cert['encoding'],cert['initial_data'],cert.get('datapath_strategy','source'),cert.get('transition_strategy','minimized'),
                                  legacy_memory_tree=legacy_tree_mode(cert))[0]
    canonical=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if actual!=rtl or ref!=reference or canonical(c)!=canonical(cert):
        raise Unsupported('dense reset certificate/source/bytes mismatch')
    return c
