"""Narrow arithmetic profile: exact 32-bit words, standard 64-bit C arithmetic.

For n<=1e8 and word width w<=32, normalized d,s<m=2^w.
The two floor sums have nonnegative partial totals and summands <2(n+2).
Therefore both totals and their predivision products fit uint64_t; after
normalization Euclidean y=a*n+b <2^59. For saturation, every phase delta is
bounded by 2^32-1 in magnitude; q*sum(abs(delta)) <= ticks*(2^32-1).
All signed clipping arguments, including prefix and progression endpoints,
are conservatively bounded by (ticks+3*phase_cap+4)*2^32 <2^60.
The bit-indexed first-hit test uses only low 32 bits, so unsigned wrap in
s+d preserves that bit. No signed overflow or lost carry relied upon.

Only arithmetic shards are restricted, not the global Boolean state width.
Existing 128-bit profile remains available for wider arithmetic.
"""
import re
from .verified_region import Unsupported

ARITHMETIC={'modular-segment','translation','constant-modular','saturating-word'}

def widths(plan):
    result=[v['width'] for v in plan.get('vectors',[])]
    result.extend(len(s['state_bits']) for s in plan.get('shards',[]) if s['kind'] in ARITHMETIC)
    if any(type(w) is not int or not 1<=w<=32 for w in result):
        raise Unsupported('portable arithmetic requires each proved arithmetic shard <=32 bits')
    return result

def transform(c,plan):
    widths(plan)
    # The bit-indexed modular floor-sum and signed clipping types alone need
    # changing. Every other state/input word remains 64-bit.
    c=c.replace('typedef unsigned __int128 X;','typedef uint64_t X;').replace('typedef __int128 Z;','typedef int64_t Z;')
    if '__int128' in c:raise Unsupported('unrecognized wide intermediate')
    # Direct API has no libc headers for inactive debug executable. Keep them
    # under the debug-main macro, including string.h only when actually needed.
    for header in ('stdlib.h','stdio.h','inttypes.h','ctype.h','string.h'):
        c=c.replace('#include <'+header+'>','#ifdef GLYPH_EXEC_MAIN\n#include <'+header+'>\n#endif')
    # The no-heap transform removes all active memcpy, memset, allocation.
    # Fail rather than compile an unclassified library operation freestanding.
    active=c.split('static int number(',1)[0]
    if re.search(r'\b(?:malloc|calloc|free|memcpy|memset)\s*\(',active):
        raise Unsupported('portable arithmetic contains unsupported active libc operation')
    # Generic bit scan for compilers without GCC builtins. The GCC/Clang path
    # is still optimized; the fallback's domain is nonzero values only.
    if '__builtin_ctzll' in c:
        c=c.replace('__builtin_ctzll(', 'glyph_ctz64(')
        marker='typedef uint64_t U;'
        if c.count(marker)!=1:raise Unsupported('portable bit scan insertion marker')
        scan=r'''
static unsigned glyph_ctz64(U x){
#if defined(__GNUC__) || defined(__clang__)
 return (unsigned)__builtin_ctzll(x);
#else
 unsigned j=0;while(!(x&1)){x>>=1;j++;}return j;
#endif
}
'''
        c=c.replace(marker,marker+'\n'+scan,1)
    return c
