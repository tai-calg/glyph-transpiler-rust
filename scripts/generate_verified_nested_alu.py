#!/usr/bin/env python3
"""Boolean nested word ALU using reusable carry/borrow chunk functions.
The word size changes with product composition, not with function limit or
any native arithmetic hint. Cross-chunk carries remain source semantics.
"""
from pathlib import Path
import argparse

def source(w=32,chunk=16,broken=False):
    assert 3<=chunk<=16 and 2*chunk<=w<=64 and w%chunk==0
    n=w//chunk;fs=','.join(f'q{i}:B' for i in range(chunk))
    z=[f'*Part({fs})','*Word('+','.join(f'p{i}:Part' for i in range(n))+')','*Block(word:Part,carry:B)',
       '*State(word:Word,flag:B)','*Input(arg:Word,sel:B,keep:B,marker:B)',
       '>carry(a:B,b:B,c:B):B','  _ >> (a&b)|((a!=b)&c)',
       '>borrow(a:B,b:B,c:B):B','  _ >> ((!a)&b)|((a==b)&c)']
    for kind,fn in [('a','carry'),('s','borrow')]:
        for j in range(1,chunk+1):
            prev='c' if j==1 else f'{kind}c{j-1}(s,x,c)'
            z.extend([f'>{kind}c{j}(s:Part,x:Part,c:B):B',f'  _ >> {fn}(s.q{j-1},x.q{j-1},{prev})'])
        vals=[]
        for j in range(chunk):
            prev='c' if j==0 else f'{kind}c{j}(s,x,c)'
            vals.append(f'((s.q{j}!=x.q{j})!={prev})')
        z.extend([f'>{kind}block(s:Part,x:Part,c:B):Block',f'  _ >> Block(Part('+','.join(vals)+f'),{kind}c{chunk}(s,x,c))'])
        for i in range(n):
            prior='false' if i==0 else f'{kind}part{i-1}(s,x).carry'
            if broken and kind=='s' and i==n-1:prior='false'
            z.extend([f'>{kind}part{i}(s:Word,x:Word):Block',f'  _ >> {kind}block(s.p{i},x.p{i},{prior})'])
        z.extend([f'>{kind}word(s:Word,x:Word):Word','  _ >> Word('+','.join(f'{kind}part{i}(s,x).word' for i in range(n))+')'])
    z.extend(['>step(s:State,x:Input):State','  x.keep >> State(s.word,x.marker)',
              '  x.sel >> State(sword(s.word,x.arg),x.marker)','  _ >> State(aword(s.word,x.arg),x.marker)'])
    return '\n'.join(z)+'\n'
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);p.add_argument('--width',type=int,default=32);p.add_argument('--chunk',type=int,default=16);a=p.parse_args()
    with a.output.open('x') as f:f.write(source(a.width,a.chunk))
