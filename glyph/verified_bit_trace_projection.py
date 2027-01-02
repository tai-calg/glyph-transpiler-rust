"""Exact source-semantic dependency cone for a selected pulse and payload.

The projected trace is EXPLICITLY not the full source state. All transitive
state dependencies of pulse and requested payload leaves are included; every
material input dependency is included. Unselected state is never invented.
The complete block compiler can independently evaluate the full final state.
"""
from dataclasses import dataclass
from .verified_region import Unsupported

@dataclass(frozen=True)
class Projected:
    cert:dict
    roots:tuple
    manager:object

class Lift:
    def __init__(self,source,positions):self.source=source;self.positions=positions
    def evaluate(self,root,z):
        lifted=sum(((z>>j)&1)<<k for j,k in enumerate(self.positions))
        return self.source.evaluate(root,lifted)

def derive(p,pulse,fields):
    sw,iw=p.cert['state_width'],p.cert['input_width']
    names=['.'.join(x) for x in p.cert['state_leaves']]
    if not (1<=sw<=64 and 1<=iw<=64):raise Unsupported('original trace source width')
    if type(fields) not in (list,tuple) or any(type(x) is not str or x not in names for x in fields) or len(set(fields))!=len(fields) or pulse not in names:
        raise ValueError('projected pulse/payload leaves')
    states={names.index(x) for x in fields}|{names.index(pulse)}
    while True:
        closed=states|set(p.manager.support(tuple(p.roots[j] for j in states)))&set(range(sw))
        if closed==states:break
        states=closed
    sp=tuple(sorted(states));roots=tuple(p.roots[j] for j in sp)
    support=p.manager.support(roots)
    if not (support&set(range(sw)))<=states:raise AssertionError('unclosed pulse dependency cone')
    ip=tuple(sorted(j-sw for j in support if j>=sw))
    # The local trace protocol requires at least one input bit; an unused
    # original input may be carried as a dummy if the cone is input-free.
    if not ip:ip=(0,)
    if any(j<0 or j>=iw for j in ip):raise AssertionError('invalid input support')
    local=Projected(dict(state_width=len(sp),input_width=len(ip),state_leaves=tuple(p.cert['state_leaves'][j] for j in sp)),
                    roots,Lift(p.manager,sp+tuple(sw+j for j in ip)))
    cert=dict(mode='closed-source-observation-projection-v1',requested_fields=list(fields),source_state_width=sw,source_input_width=iw,
              source_state_positions=list(sp),source_input_positions=list(ip),state_leaves=[names[j] for j in sp],
              source_input_leaves=['.'.join(p.cert['input_leaves'][j]) for j in ip],
              complete_source_support=sorted(support),scope='pulse and projected post-state trace only; unselected source state is not returned')
    return local,cert

def header(cert):
    sp,ip=cert['source_state_positions'],cert['source_input_positions']
    def project(name,positions,ty):
        terms='|'.join(f'((x>>{j})&UINT64_C(1))<<{i}' for i,j in enumerate(positions))
        return f'static inline {ty} {name}(uint64_t x){{return ({ty})({terms});}}'
    mask=sum(1<<j for j in sp);scatter='|'.join(f'(((uint64_t)x>>{i})&UINT64_C(1))<<{j}' for i,j in enumerate(sp))
    return f'''
/* Explicit mapping to original packed leaf layout. No unselected state is
 * reconstructed; scatter overwrites only the proved dependency cone. */
#define GLYPH_TRACE_PROJECTED 1
#define GLYPH_TRACE_SOURCE_STATE_BITS {cert['source_state_width']}
#define GLYPH_TRACE_SOURCE_INPUT_BITS {cert['source_input_width']}
#define GLYPH_TRACE_SOURCE_STATE_MASK UINT64_C({mask})
{project('glyph_trace_project_source_state',sp,'uint32_t')}
{project('glyph_trace_project_source_input',ip,'uint8_t')}
static inline uint64_t glyph_trace_scatter_source_state(uint32_t x,uint64_t previous){{return (previous&~GLYPH_TRACE_SOURCE_STATE_MASK)|({scatter});}}
'''
