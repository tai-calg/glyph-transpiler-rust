"""Bounded minimal Boolean control expressions for one/two control leaves.

Enumerate all truth tables, minimize abstract expression tree operation cost
and deterministic textual tie-break. Don't-care completion is permitted only
on a caller-defined mask for unobserved results; the complete generated
circuit is always independently proved.
"""
from functools import lru_cache

@lru_cache(maxsize=8)
def expressions(width,selector):
    if width not in (1,2):raise ValueError('bounded control expression width')
    n=1<<width;mask=(1<<n)-1
    best={0:(0,"1'b0"),mask:(0,"1'b1")}
    for j in range(width):
        t=sum(1<<i for i in range(n) if i>>j&1);best[t]=(0,f'{selector}[{j}]')
    def add(table,cost,text):
        new=(cost,text)
        if table not in best or new<best[table]:best[table]=new;return True
        return False
    # At most sixteen distinct semantic functions. Fixed-point iterations
    # strictly improve lexicographic (cost, expression), bounded by truth table.
    while True:
        before=dict(best);changed=False
        for a,(ca,ea) in before.items():
            changed|=add(mask^a,ca+1,f'!({ea})')
            for b,(cb,eb) in before.items():
                if ea>eb:continue
                for op,t in (('&',a&b),('|',a|b),('^',a^b)):
                    changed|=add(t,ca+cb+1,f'({ea} {op} {eb})')
        if not changed:break
    if len(best)!=1<<n:raise AssertionError('incomplete control truth family')
    return best

def minimize(width,selector,ones,zeros):
    n=1<<width;mask=(1<<n)-1
    if ones&zeros or (ones|zeros)&~mask:raise ValueError('invalid control cares')
    b=expressions(width,selector)
    cost,text,table=min((v[0],v[1],t) for t,v in b.items() if t&ones==ones and not t&zeros)
    return text,table,cost
