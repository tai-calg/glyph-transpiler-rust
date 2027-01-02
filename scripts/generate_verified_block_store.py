"""Generate a virtual addressed memory fixture with constant read offset."""
import argparse,json
from pathlib import Path

def generate(depth,width,offset):
    if depth not in (4,8,16) or width!=8 or not 0<=offset<depth:raise ValueError('fixture dimensions')
    K=(depth-1).bit_length();addr=[f'a{i}' for i in range(K)]
    inc=['!s.a0']+[f'(s.a{i}!=('+'&'.join('s.a'+str(j) for j in range(i))+'))' for i in range(1,K)]
    fields=[f'm{i}b{j}' for i in range(depth) for j in range(width)]+[f'q{j}' for j in range(width)]
    wr=[f'w{i}' for i in range(K)];rd=[f'r{i}' for i in range(K)]
    lines=['*Cursor('+','.join(f'{x}:B' for x in addr+['tag'])+')','*Request(reset:B,advance:B,write:B,read:B)',
    '>cursor(s:Cursor,x:Request):Cursor','  x.reset >> Cursor('+','.join('false' for _ in range(K+1))+')',
    '  x.advance >> Cursor('+','.join(inc+[inc[0]])+')','  _ >> Cursor('+','.join(['s.'+x for x in addr]+['s.a0'])+')',
    '*Bank('+','.join(f'{x}:B' for x in fields)+')','*Payload('+','.join(f'p{i}:B' for i in range(width))+')',
    '*Drive('+','.join(f'{x}:B' for x in wr+rd+['we','re']+[f'p{j}' for j in range(width)])+')',
    '>bank(s:Bank,x:Drive):Bank']
    def eq(v,i):return '('+'&'.join(('' if i>>j&1 else '!')+'x.'+x for j,x in enumerate(v))+')'
    out=[]
    for i in range(depth):
        sel='(x.we&'+eq(wr,i)+')'
        for j in range(width):out.append(f'(({sel}&x.p{j})|(!{sel}&s.m{i}b{j}))')
    for j in range(width):
        vals='|'.join(f'({eq(rd,i)}&s.m{i}b{j})' for i in range(depth))
        out.append(f'((!x.re&s.q{j})|(x.re&({vals})))')
    lines+=['  _ >> Bank('+','.join(out)+')','*Top(control:Cursor,data:Bank)','*Input(req:Request,payload:Payload)',
            '>step(s:Top,x:Input):Top']
    # Explicit source Boolean read pointer offset by arithmetic carry,
    # special cases for 1 or 2 keep small waveform fixtures simple.
    if offset==0:r=['s.control.'+x for x in addr]
    elif offset==1:r=[x.replace('s.','s.control.') for x in inc]
    elif offset==2:
        r=['s.control.a0','!s.control.a1']+[f'(s.control.a{i}!=('+'&'.join('s.control.a'+str(j) for j in range(1,i))+'))' for i in range(2,K)]
    else:
        r=[]
        for j in range(K):
            terms=[]
            for i in range(depth):
                if (i+offset)%depth>>j&1:
                    terms.append('('+'&'.join(('' if i>>k&1 else '!')+'s.control.a'+str(k) for k in range(K))+')')
            r.append('('+'|'.join(terms)+')')
    lines+=['  _ >> Top(cursor(s.control,x.req),bank(s.data,Drive('+','.join(['s.control.'+x for x in addr]+r+['(!x.req.reset&x.req.write)','(!x.req.reset&x.req.read)']+[f'x.payload.p{j}' for j in range(width)])+')))']
    return '\n'.join(lines)+'\n'
def main():
    p=argparse.ArgumentParser();p.add_argument('--depth',type=int,required=True);p.add_argument('--width',type=int,default=8);p.add_argument('--offset',type=int,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    a.out.with_suffix('.glyph').write_text(generate(a.depth,a.width,a.offset))
    a.out.with_name(a.out.name+'_scenarios.json').write_text(json.dumps({'components':{'control':{'backend':'finite','queries':[]},'data':{'backend':'rtl','queries':[]}}},indent=2)+'\n')
    a.out.with_name(a.out.name+'_observation.json').write_text(json.dumps({'fields':[['data',f'q{j}'] for j in range(a.width)]},indent=2)+'\n')
if __name__=='__main__':main()
