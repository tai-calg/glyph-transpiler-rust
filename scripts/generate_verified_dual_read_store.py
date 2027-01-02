"""Independent two-read, single-write 4x8 store with offsets 1 and 2."""
from pathlib import Path
import argparse,json

def generate(read0_offset=1):
 if read0_offset not in (0,1):raise ValueError('fixture read offset')
 fields=[f'm{i}b{j}' for i in range(4) for j in range(8)]+[f'q{p}b{j}' for p in range(2) for j in range(8)]
 product=lambda n,fs:'*'+n+'('+','.join(f'{f}:B' for f in fs)+')'
 eq=lambda i,port:'('+'&'.join(('' if i>>j&1 else '!')+'x.'+port+str(j) for j in range(2))+')'
 values=[]
 for i in range(4):
  for j in range(8):
   sel='(x.we&'+eq(i,'a')+')';values.append(f'(({sel}&x.p{j})|(!{sel}&s.m{i}b{j}))')
 for p in range(2):
  for j in range(8):
   v='|'.join(f'({eq(i,"r"+str(p)+"_")}&s.m{i}b{j})' for i in range(4));values.append(f'((!x.re{p}&s.q{p}b{j})|(x.re{p}&({v})))')
 return '\n'.join([product('Cursor',['a0','a1','tag']),product('Request',['reset','advance','write','read0','read1']),'>cursor(s:Cursor,x:Request):Cursor','  x.reset >> Cursor(false,false,false)','  x.advance >> Cursor(!s.a0,(s.a1!=s.a0),!s.a0)','  _ >> Cursor(s.a0,s.a1,s.a0)',product('Data',fields),product('Payload',[f'p{j}' for j in range(8)]),product('Drive',['a0','a1','r0_0','r0_1','r1_0','r1_1','we','re0','re1']+[f'p{j}' for j in range(8)]),'>data(s:Data,x:Drive):Data','  _ >> Data('+','.join(values)+')','*Top(control:Cursor,data:Data)','*Input(req:Request,payload:Payload)','>step(s:Top,x:Input):Top','  _ >> Top(cursor(s.control,x.req),data(s.data,Drive(s.control.a0,s.control.a1,'+('!s.control.a0,(s.control.a1!=s.control.a0)' if read0_offset else 's.control.a0,s.control.a1')+',s.control.a0,!s.control.a1,(!x.req.reset&x.req.write),(!x.req.reset&x.req.read0),(!x.req.reset&x.req.read1),'+','.join(f'x.payload.p{j}' for j in range(8))+')))'])+'\n'

if __name__=='__main__':
 a=argparse.ArgumentParser();a.add_argument('--out',type=Path,required=True);a.add_argument('--read0-offset',type=int,choices=(0,1),default=1);args=a.parse_args();p=args.out
 p.with_suffix('.glyph').write_text(generate(args.read0_offset));p.with_name(p.name+'_scenarios.json').write_text(json.dumps({'components':{'control':{'backend':'finite','queries':[]},'data':{'backend':'rtl','queries':[]}}},indent=2)+'\n');p.with_name(p.name+'_observation.json').write_text(json.dumps({'fields':[['data',f'q{p}b{i}'] for p in range(2) for i in range(8)]},indent=2)+'\n')
