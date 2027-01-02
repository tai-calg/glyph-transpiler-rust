#!/usr/bin/env python3
"""Generate Boolean carry/borrow functions and inline output sums.

No arithmetic op or optimization hint in the source. Two helper chains
share one typed vector family; the function count stays in the language's
existing RTL function budget up to 30 bits.
"""
from pathlib import Path
import argparse
def source(w,broken=False):
    assert 3<=w<=30
    fs=','.join(f'q{i}:B' for i in range(w))
    z=[f'*Vector({fs})','*State(word:Vector,flag:B)','*Input(arg:Vector,sel:B,keep:B,marker:B)',
       '>carry(a:B,b:B,c:B):B','  _ >> (a&b)|((a!=b)&c)',
       '>borrow(a:B,b:B,c:B):B','  _ >> ((!a)&b)|((a==b)&c)']
    for kind,fn in [('a','carry'),('s','borrow')]:
        for j in range(1,w):
            prev='false' if j==1 else f'{kind}c{j-1}(s,x)'
            z.extend([f'>{kind}c{j}(s:Vector,x:Vector):B',f'  _ >> {fn}(s.q{j-1},x.q{j-1},{prev})'])
    def word(kind):
        vals=[]
        for j in range(w):
            v=f'(s.word.q{j}!=x.arg.q{j})' if j==0 else f'((s.word.q{j}!=x.arg.q{j})!={kind}c{j}(s.word,x.arg))'
            if broken and kind=='s' and j==w-1:v='!'+v
            vals.append(v)
        return 'Vector('+','.join(vals)+')'
    z.extend(['>step(s:State,x:Input):State','  x.keep >> State(s.word,x.marker)',f'  x.sel >> State({word("s")},x.marker)',f'  _ >> State({word("a")},x.marker)'])
    return '\n'.join(z)+'\n'
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);p.add_argument('--width',type=int,default=16);a=p.parse_args()
    with a.output.open('x') as f:f.write(source(a.width))
