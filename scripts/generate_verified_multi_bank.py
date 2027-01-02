"""Independent 4x4 dual-read and 3x3 single-read memory design."""
from pathlib import Path
import json

def generate():
    req=['reset','advance','wa','ra','rb','wb','rc']
    # Source root 3 bits, compact2+7 request=9; all finite rows checked.
    fields=[];payload=[];drive=[];out=[];observed=[]
    def eq(a,i):return '('+'&'.join(('' if i>>j&1 else '!')+'x.'+k for j,k in enumerate(a))+')'
    for name,d,w,ports in [('a',4,4,('ra','rb')),('b',3,3,('rc',))]:
        wr=[name+'w0',name+'w1'];p=[name+'p'+str(j) for j in range(w)];we=name+'we'
        drive+=wr+[we]+p;payload+=p
        for i in range(d):
            sel='(x.'+we+'&'+eq(wr,i)+')'
            for j in range(w):
                f=f'{name}m{i}b{j}';fields.append(f);out.append(f'(({sel}&x.{p[j]})|(!{sel}&s.{f}))')
        for k,port in enumerate(ports):
            rd=[port+'0',port+'1'];en=port+'e';drive+=rd+[en]
            for j in range(w):
                f=f'{name}q{k}b{j}';fields.append(f);observed.append(['data',f])
                terms='|'.join(f'({eq(rd,i)}&s.{name}m{i}b{j})' for i in range(d))
                # address3 on 3-word bank deliberately retains old output.
                active=f'(x.{en}&!('+('x.'+rd[0]+'&x.'+rd[1])+'))' if d==3 else 'x.'+en
                out.append(f'((!{active}&s.{f})|({active}&({terms})))')
    values={'aw0':'s.control.a0','aw1':'s.control.a1','bw0':'s.control.a0','bw1':'s.control.a1',
            'awe':'(!x.req.reset&x.req.wa)','bwe':'(!x.req.reset&x.req.wb)',
            'ra0':'s.control.a0','ra1':'s.control.a1','rae':'(!x.req.reset&x.req.ra)',
            'rb0':'!s.control.a0','rb1':'(s.control.a1!=s.control.a0)','rbe':'(!x.req.reset&x.req.rb)',
            'rc0':'s.control.a0','rc1':'s.control.a1','rce':'(!x.req.reset&x.req.rc)'}
    values.update({p:'x.payload.'+p for p in payload})
    product=lambda name,f:'*'+name+'('+','.join(x+':B' for x in f)+')'
    return '\n'.join([product('Cursor',['a0','a1','tag']),product('Request',req),'>cursor(s:Cursor,x:Request):Cursor',
        '  x.reset >> Cursor(false,false,false)','  x.advance >> Cursor(!s.a0,(s.a1!=s.a0),!s.a0)','  _ >> Cursor(s.a0,s.a1,s.a0)',
         product('Data',fields),product('Payload',payload),product('Drive',drive),'>data(s:Data,x:Drive):Data',
         '  _ >> Data('+','.join(out)+')','*Top(control:Cursor,data:Data)','*Input(req:Request,payload:Payload)',
         '>step(s:Top,x:Input):Top','  _ >> Top(cursor(s.control,x.req),data(s.data,Drive('+','.join(values[k] for k in drive)+')))'])+'\n',observed
if __name__=='__main__':
 p=Path('examples/verified_multi_bank');s,obs=generate();p.with_suffix('.glyph').write_text(s)
 p.with_name(p.name+'_observation.json').write_text(json.dumps({'fields':obs},indent=2)+'\n')
 p.with_name(p.name+'_scenarios.json').write_text(json.dumps({'components':{'control':{'backend':'finite','queries':[]},'data':{'backend':'rtl','queries':[]}}},indent=2)+'\n')
