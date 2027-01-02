"""Exact reachable-control specialization of datapath Boolean polynomials.

Fix controller state and request in each qualified row, leaving all
noncontroller state and external input bits symbolic. Group equal residual
polynomials, then choose a proof-checked selector tree. That exposes
retention and mux structure rather than expanding them into generic
Boolean gates. No enumeration of payload/data assignments, no guessing
based on circuit names. Independent whole-RTL SAT remains required.
"""
from .verified_rtl_compact import pack,concat_slice,decoder_expr
from .verified_region import Unsupported


def residual_partitions(polynomials, rows, root_mask):
    """Exact GF(2) residual partitions using integer masks of qualified rows.

    A set bit at row k means the corresponding symbolic monomial is
    present after specializing the controller. XOR cancels duplicate
    residual terms across all rows at once. Partitioning by membership
    preserves the entire symbolic polynomial, not sampled data values.
    """
    universe = sum(1 << k for k in rows)
    factor_truth = {0: universe}
    ordinal = {k: i for i, k in enumerate(rows)}
    for source in polynomials:
        coefficients = {}
        for term in source:
            factor, residual = term & root_mask, term & ~root_mask
            if factor not in factor_truth:
                factor_truth[factor] = sum(1 << k for k, ctrl in rows.items()
                                           if ctrl & factor == factor)
            coefficients[residual] = coefficients.get(residual, 0) ^ factor_truth[factor]
        partitions = {(): universe}
        for residual, mask in sorted(coefficients.items()):
            if not mask:
                continue
            split = {}
            for terms, members in partitions.items():
                present = members & mask
                absent = members ^ present
                if absent:
                    split[terms] = absent
                if present:
                    split[terms + (residual,)] = present
            if len(split) > 32:
                raise Unsupported('datapath residual group budget')
            partitions = split
        def members(mask):
            while mask:
                bit = mask & -mask
                yield bit.bit_length() - 1
                mask ^= bit
        # Match original row insertion order; keeps witness/RTL byte stable.
        groups = {terms: frozenset(members(mask)) for terms, mask in partitions.items()}
        yield dict(sorted(groups.items(), key=lambda item:min(ordinal[k] for k in item[1])))


def specialize_data(cert,dom,encode,width,*,partition_only=False):
    sw=cert['state_width'];iw=cert['input_width']
    pos=tuple(cert['state_leaves'].index((dom.root,f)) for f in dom.fields)
    ip=tuple(cert['input_leaves'].index((dom.input_field,f)) for f in dom.input_fields)
    others=tuple(j for j in range(sw) if j not in pos)
    uw=len(ip);total=width+uw
    if total>10 or len(encode)!=len(dom.reachable):raise Unsupported('datapath specialization budget')
    root_mask=sum(1<<p for p in pos)+sum(1<<(sw+p) for p in ip)
    def raw(s,u):
        return sum(int(x)<<p for x,p in zip(s,pos))+sum(int(x)<<(sw+p) for x,p in zip(u,ip))
    rows={encode[s]|(pack(u)<<width):raw(s,u) for s,u,_ in dom.transitions}
    if len(rows)!=len(dom.transitions):raise AssertionError('datapath qualified row collision')
    # On synchronization, the baseline reset contract must establish
    # data equality even with arbitrary, independent original roots.
    # For each invalid implementation code, choose a *consistent*
    # concrete root for all residuals. SAT checks this on actual HDL.
    missing=set(range(1<<width))-set(encode.values())
    representative=dom.reachable[0]
    for u,_ in dom.sync_inputs:
        for c in missing:
            rows[c|(pack(u)<<width)]=raw(representative,u)
    if not rows or sum(len(cert['source_anf'][j]) for j in others)*len(rows)>4_000_000:
        raise Unsupported('datapath polynomial specialization budget')
    universe=frozenset(rows)
    if partition_only:
        # Array lowering consumes only the exact symbolic partitions.
        # Constructing a minimized mux per output here is wasted work.
        outputs=[]
        for j,groups in zip(others,residual_partitions((cert['source_anf'][j] for j in others),rows,root_mask)):
            if frozenset().union(*groups.values())!=universe or sum(map(len,groups.values()))!=len(universe):
                raise AssertionError('datapath residual partition')
            outputs.append({'source_bit':j,'groups':[(hex(sum(1<<k for k in v)),list(r)) for r,v in sorted(groups.items())]})
        return '',{'mode':'reachable_residual_partition_v1','control_bits':total,
                   'qualified_control_rows':hex(sum(1<<x for x in universe)),
                   'invalid_sync_representative':list(representative),'outputs':outputs}
    selectors={};selector_details=[];output_details=[];assign=[]
    arg=concat_slice('inputs',ip)

    def selector(on,off):
        on=frozenset(on);off=frozenset(off);key=(on,off)
        if key not in selectors:
            if len(selectors)>=192:raise Unsupported('datapath selector budget')
            expr,cost=decoder_expr(on,off,total)
            selectors[key]=(expr,cost)
        return selectors[key]
    emitted={}
    def select_wire(on,off):
        expr,cost=selector(on,off)
        # Equal minimized Boolean expressions may be shared across
        # independent residual rows; identical actual expression is exact.
        if expr not in emitted:
            name=f'data_select_{len(emitted)}';emitted[expr]=name
            selector_details.append({'wire':name,'expression':expr,'on':hex(sum(1<<x for x in on)),
                                     'off':hex(sum(1<<x for x in off)),'literal_cost_proxy':cost})
        return emitted[expr]

    def monomial(m):
        if not m:return "1'b1"
        terms=[]
        while m:
            bit=m&-m;j=bit.bit_length()-1;m^=bit
            if j<sw:
                if j in pos:raise AssertionError('datapath residual root bit')
                terms.append(f'state[{j}]')
            elif j<sw+iw:terms.append(f'inputs[{j-sw}]')
            else:raise AssertionError('datapath source variable')
        return '('+' & '.join(terms)+')'
    def polynomial(p):
        return '('+(' ^ '.join(monomial(m) for m in p) or "1'b0")+')'

    def tree(groups):
        if len(groups)==1:
            return polynomial(next(iter(groups))),{'residual':list(next(iter(groups)))}
        remaining=frozenset().union(*groups.values())
        if len(groups)>32:raise Unsupported('datapath residual group budget')
        # Choose the least expensive proven single-group predicate; after
        # it is handled, don't-care rows expand for the remaining tree.
        # If that group is all resets (zero polynomial), a shallow
        # reset/retain/mux structure normally emerges automatically.
        choices=[]
        for residual,on in groups.items():
            off=remaining-on;_,cost=selector(on,off);choices.append((cost,len(residual),residual))
        _,_,chosen=min(choices);on=groups[chosen];off=remaining-on
        w=select_wire(on,off)
        no,no_cert=tree({r:v for r,v in groups.items() if r!=chosen})
        return f'({w} ? {polynomial(chosen)} : {no})',{'select':w,'on':hex(sum(1<<x for x in on)),
                                                    'yes':{'residual':list(chosen)},'no':no_cert}

    for out_index,(j,groups) in enumerate(zip(others,residual_partitions(
            (cert['source_anf'][j] for j in others),rows,root_mask))):
        if frozenset().union(*groups.values())!=universe or sum(map(len,groups.values()))!=len(universe):
            raise AssertionError('datapath residual partition')
        expr,witness=tree(groups)
        assign.append(f'assign specialized_data[{out_index}]={expr};')
        output_details.append({'source_bit':j,
            'groups':[(hex(sum(1<<k for k in v)),list(r)) for r,v in sorted(groups.items())],
            'tree':witness})
    text=f'wire [{total-1}:0] factor_arg={{{arg},compact_root}};\nwire [{len(others)-1}:0] specialized_data;\n'
    text+=''.join(f'wire {name}={expr.replace("v[","factor_arg[")};\n' for expr,name in emitted.items())
    text+='\n'.join(assign)+'\n'
    witness={'mode':'reachable_residual_mux_v1','control_bits':total,
             'qualified_control_rows':hex(sum(1<<x for x in universe)),
             'invalid_sync_representative':list(representative),
             'selectors':selector_details,'outputs':output_details}
    return text,witness


def cached_specialize_data(cert,dom,encode,width,cache=None,*,partition_only=False):
    if cache is None:return specialize_data(cert,dom,encode,width,partition_only=partition_only)
    # Cache lives only within one portfolio invocation. Pin exact source,
    # function, domain and assignment before reusing generated witnesses.
    key=(cert['source_sha256'],cert['function'],dom.root,dom.input_field,
         width,tuple(sorted(encode.items())),dom.sync_inputs,partition_only)
    if key not in cache:cache[key]=specialize_data(cert,dom,encode,width,partition_only=partition_only)
    return cache[key]


def legacy_tree_mode(cert):
    witness=cert.get('datapath_witness')
    if witness is None:return False
    if type(witness) is not dict:raise Unsupported('datapath witness format')
    return witness.get('mode')=='reachable_residual_mux_v1'
