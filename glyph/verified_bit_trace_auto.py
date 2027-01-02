"""Proof-gated source portfolio for chronological traces and full final state.

A single public wide event ABI for every strategy; choose in versioned,
reproducible order. Only an explicit Unsupported proof domain permits a
fallback; malformed source, implementation errors and assertion failures
are not hidden. This is eligibility priority, not machine-specific timing
selection. Historical explicit profiles remain in the verifier.
"""
from .verified_region import Unsupported
from .verified_bit_trace_projection import derive
from .verified_bit_trace_stream import render as finite_render
from .verified_bit_trace_wide import render as wide_render
from .verified_bit_trace_wide_variable import render as variable_render
from .verified_bit_trace_direct import render as direct_render

MODE='pulse-cone-auto-stream-v1'
MODE2='pulse-cone-auto-stream-v2'
MODE3='pulse-cone-auto-stream-v3'
MODE4='pulse-cone-auto-stream-v4'
MODE5='pulse-cone-auto-stream-v5'
MODE6='pulse-cone-auto-stream-v6'
MODE7='pulse-cone-auto-stream-v7'
MODE8='pulse-cone-auto-stream-v8'
MODE9='pulse-cone-auto-stream-v9'
MODE10='pulse-cone-auto-stream-v10'
MODE11='pulse-cone-auto-stream-v11'

def render(p,pulse,fields,version=11):
    if fields is None:raise ValueError('explicit projected payload required')
    # Preflight source projection once so illegal leaf requests never become
    # a reason to fall through to a different semantics.
    _,pr=derive(p,pulse,fields)
    candidates=(('finite-cone',lambda:finite_render(p,pulse,fields,optimized=True,allow_finite=True,wide_abi=True)),
                ('wide-constant-congruence',lambda:wide_render(p,pulse,fields,optimized=True)),
                ('wide-variable-congruence',lambda:variable_render(p,pulse,fields)))
    if version in (2,3,4,5,6,7,8,9,10,11):
        if version==2:from .verified_bit_trace_affine import render as affine_render
        else:from .verified_bit_trace_affine_fast import render as affine_render
        candidates+= (('affine-zero-pulse',lambda:affine_render(p,pulse,fields,optimized_direct=2 if version in (6,7,8,9,10,11) else True,short_adaptive=version in (7,8,9,10,11)) if version in (5,6,7,8,9,10,11) else affine_render(p,pulse,fields)),)
    elif version!=1:raise ValueError('auto stream version')
    if version in (4,5,6,7,8,9,10,11):
        from .verified_bit_trace_joint_affine import render as joint_render
        candidates+= (('joint-affine-zero-pulse',lambda:joint_render(p,pulse,fields,optimized_direct=2 if version in (6,7,8,9,10,11) else version==5,short_adaptive=version in (7,8,9,10,11))),)
    candidates+= (('direct-canonical-bdd',lambda:direct_render(p,pulse,fields,optimized=2 if version in (6,7,8,9,10,11) else version==5)),)
    attempts=[]
    for name,make in candidates:
        try:sources,plan=make()
        except Unsupported as e:
            attempts.append(dict(engine=name,eligible=False,reason=str(e)))
            continue
        if plan['trace']['projection']!=pr:raise AssertionError('auto engine altered projection semantics')
        if 'glyph_wide_trace_stream.h' not in sources:raise AssertionError('auto engine ABI mismatch')
        attempts.append(dict(engine=name,eligible=True))
        result=dict(mode=MODE11 if version==11 else MODE10 if version==10 else MODE9 if version==9 else MODE8 if version==8 else MODE7 if version==7 else MODE6 if version==6 else MODE5 if version==5 else MODE4 if version==4 else MODE3 if version==3 else MODE2 if version==2 else MODE,trace=plan['trace'],blocks=None,selected=name,attempts=attempts,
             engine_plan=plan,source_width=plan['source_width'],source_input_width=plan['source_input_width'],
             source_sample_bits=plan['source_sample_bits'],max_ticks=plan['max_ticks'],max_source_runs=plan['max_source_runs'],
             event_abi='uint32-tick/uint64-payload-v1',scope='versioned proof eligibility priority; immutable disjoint buffers; exact projected chronological events and full final state')
        if version in (8,9,10,11):
            from .verified_bit_trace_periodic_stream import render as periodic_render
            extra,result['periodic']=periodic_render(p,name,plan,fast=version in (9,10,11),cycle=version==11);sources.update(extra)
            if version in (10,11):
                from .verified_bit_trace_periodic_stream import bind_raw_detector
                result['raw_detector']=bind_raw_detector(sources,result['periodic'])
        return sources,result
    raise Unsupported('no exact stream strategy: '+str(attempts))
