#!/usr/bin/env python3
"""Generate Boolean ripple specification, with arbitrary field names."""
import argparse
from pathlib import Path

def source(width,enable=False,active_low=False,broken=False):
    assert 3<=width<=10
    fields=','.join(f'p{i}:B' for i in range(width))
    out=[f'*Chunk({fields})','*State(data:Chunk,flag:B)',
         '*Request(word:Chunk,gate:B,marker:B)',
         '>carry(a:B,b:B,c:B):B','  _ >> (a&b)|((a!=b)&c)']
    # Helpers express intended *Boolean* recurrence, not an arithmetic
    # operator or magic annotations. Output positions are declared leaves.
    for j in range(width):
        v=f'((s.p{j}!=x.p{j})!=c{j}(s,x))' if j else '(s.p0!=x.p0)'
        if j and broken and j==width-1:v=f'!{v}'
        if j:
            prev='false' if j==1 else f'c{j-1}(s,x)'
            out.extend([f'>c{j}(s:Chunk,x:Chunk):B',f'  _ >> carry(s.p{j-1},x.p{j-1},{prev})'])
        out.extend([f'>r{j}(s:Chunk,x:Chunk):B',f'  _ >> {v}'])
    chunk='Chunk('+','.join(f'r{j}(s.data,x.word)' for j in range(width))+')'
    out.append('>step(s:State,x:Request):State')
    if enable:
        g='!x.gate' if active_low else 'x.gate'
        out.extend([f'  {g} >> State({chunk},x.marker)', '  _ >> State(s.data,x.marker)'])
    else:out.append(f'  _ >> State({chunk},x.marker)')
    return '\n'.join(out)+'\n'

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);p.add_argument('--width',type=int,default=8);p.add_argument('--enable',action='store_true');p.add_argument('--active-low',action='store_true');a=p.parse_args()
    with a.output.open('x') as f:f.write(source(a.width,a.enable,a.active_low))
