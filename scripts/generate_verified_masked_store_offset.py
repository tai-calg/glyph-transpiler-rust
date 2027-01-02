"""4x8 memory with two independently enabled four-bit lanes and old read."""
from pathlib import Path
import json

def generate(offset=0):
 if offset not in (0,1):raise ValueError('read offset fixture')
 fields=[f'm{i}b{j}' for i in range(4) for j in range(8)]+[f'q{j}' for j in range(8)]
 product=lambda n,fs:'*'+n+'('+','.join(f'{f}:B' for f in fs)+')'
 eq=lambda i,port='a':'('+'&'.join(('' if i>>j&1 else '!')+'x.'+port+str(j) for j in range(2))+')'
 values=[]
 for i in range(4):
  for j in range(8):
   sel='(x.'+('lo' if j<4 else 'hi')+'&'+eq(i)+')';values.append(f'(({sel}&x.p{j})|(!{sel}&s.m{i}b{j}))')
 for j in range(8):
  v='|'.join(f'({eq(i,"r")}&s.m{i}b{j})' for i in range(4));values.append(f'((!x.re&s.q{j})|(x.re&({v})))')
 return '\n'.join([product('Cursor',['a0','a1','tag']),product('Request',['reset','advance','lo','hi','read']),'>cursor(s:Cursor,x:Request):Cursor','  x.reset >> Cursor(false,false,false)','  x.advance >> Cursor(!s.a0,(s.a1!=s.a0),!s.a0)','  _ >> Cursor(s.a0,s.a1,s.a0)',product('Data',fields),product('Payload',[f'p{j}' for j in range(8)]),product('Drive',['a0','a1','r0','r1','lo','hi','re']+[f'p{j}' for j in range(8)]),'>data(s:Data,x:Drive):Data','  _ >> Data('+','.join(values)+')','*Top(control:Cursor,data:Data)','*Input(req:Request,payload:Payload)','>step(s:Top,x:Input):Top','  _ >> Top(cursor(s.control,x.req),data(s.data,Drive(s.control.a0,s.control.a1,'+('!s.control.a0,(s.control.a1!=s.control.a0)' if offset else 's.control.a0,s.control.a1')+',(!x.req.reset&x.req.lo),(!x.req.reset&x.req.hi),(!x.req.reset&x.req.read),'+','.join(f'x.payload.p{j}' for j in range(8))+')))'])+'\n'
if __name__=='__main__':
 import argparse
 a=argparse.ArgumentParser();a.add_argument('--offset',type=int,choices=(0,1),default=1);a.add_argument('--out',type=Path,required=True);args=a.parse_args();p=args.out
 p.with_suffix('.glyph').write_text(generate(args.offset));p.with_name(p.name+'_scenarios.json').write_text(json.dumps({'components':{'control':{'backend':'finite','queries':[]},'data':{'backend':'rtl','queries':[]}}},indent=2)+'\n');p.with_name(p.name+'_observation.json').write_text(json.dumps({'fields':[['data',f'q{i}'] for i in range(8)]},indent=2)+'\n')
