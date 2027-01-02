#!/usr/bin/env python3
"""Generate two Boolean arithmetic paths and logical operation controls."""
from pathlib import Path
import argparse

def source(w,broken=False):
    assert 3<=w<=10
    fs=','.join(f'q{i}:B' for i in range(w))
    z=[f'*Vector({fs})','*State(word:Vector,flag:B)','*Input(arg:Vector,sel:B,keep:B,marker:B)',
       '>carry(a:B,b:B,c:B):B','  _ >> (a&b)|((a!=b)&c)',
       '>borrow(a:B,b:B,c:B):B','  _ >> ((!a)&b)|((a==b)&c)']
    for kind,fn in [('a','carry'),('s','borrow')]:
        for j in range(w):
            if j:
                prev='false' if j==1 else f'{kind}c{j-1}(s,x)'
                z.extend([f'>{kind}c{j}(s:Vector,x:Vector):B',f'  _ >> {fn}(s.q{j-1},x.q{j-1},{prev})'])
            value=f'(s.q{j}!=x.q{j})' if j==0 else f'((s.q{j}!=x.q{j})!={kind}c{j}(s,x))'
            if broken and kind=='s' and j==w-1:value='!'+value
            z.extend([f'>{kind}r{j}(s:Vector,x:Vector):B',f'  _ >> {value}'])
    add='Vector('+','.join(f'ar{j}(s.word,x.arg)' for j in range(w))+')'
    sub='Vector('+','.join(f'sr{j}(s.word,x.arg)' for j in range(w))+')'
    z.extend(['>step(s:State,x:Input):State','  x.keep >> State(s.word,x.marker)',
              f'  x.sel >> State({sub},x.marker)',f'  _ >> State({add},x.marker)'])
    return '\n'.join(z)+'\n'
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);p.add_argument('--width',type=int,default=6);a=p.parse_args()
    with a.output.open('x') as f:f.write(source(a.width))
