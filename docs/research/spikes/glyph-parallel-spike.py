import json,re,sys
from pathlib import Path
r=Path.cwd();sys.path.insert(0,str(r/'glyph-verified-optimizer'))
from glyph.verified_rtl_compact import decoder_expr
from glyph.verified_rtl_reset import sat_reset,synth_reset
from glyph.verified_rtl_ice40 import synth_ice40
y=r/'hdl-tools/extracted/usr/bin/yosys';a=y.with_name('yosys-abc');lib=r/'hdl-tools/extracted/usr/share/yosys/ice40/cells_sim.v'
def bits(n):
 while n:
  b=n&-n;yield b.bit_length()-1;n^=b
def variant(impl,cert,style):
 w=cert['datapath_witness'];sw=cert['base_certificate']['state_width'];width=w['control_bits'];universe=set(bits(int(w['qualified_control_rows'],16)));cache={}
 def sel(on,off):
  expr,c=decoder_expr(on,off,width)
  if expr not in cache:cache[expr]=f'factor_sel_{len(cache)}'
  return cache[expr]
 def poly(p):
  return '('+(' ^ '.join('('+(' & '.join(f'state[{j}]' if j<sw else f'inputs[{j-sw}]' for j in bits(m)) or "1'b1")+')' for m in p) or "1'b0")+')'
 def tree(groups,prefer=None):
  if len(groups)==1:return poly(next(iter(groups)))
  allrows=set().union(*groups.values())
  if prefer in groups:chosen=prefer
  else:chosen=min(groups,key=lambda k:(decoder_expr(groups[k],allrows-groups[k],width)[1],len(k),k))
  on=groups[chosen];v=sel(on,allrows-on)
  return f'({v} ? {poly(chosen)} : {tree({k:s for k,s in groups.items() if k!=chosen})})'
 exprs=[]
 for j,o in enumerate(w['outputs']):
  groups={tuple(p):set(bits(int(k,16))) for k,p in o['groups']}
  assert set().union(*groups.values())==universe
  if style=='parallel':
   if len(groups)==1:expr=poly(next(iter(groups)))
   else:
    expr='(' + (' | '.join(f'({sel(on,universe-on)} & {poly(p)})' for p,on in groups.items() if p) or "1'b0") + ')'
  else:expr=tree(groups,(1<<o['source_bit'],))
  exprs.append(f'assign specialized_data[{j}]={expr};')
 start=impl.index('wire [',impl.index('factor_arg=')-30) if False else re.search(r'(?m)^wire \[\d+:0\] factor_arg=.*;$',impl).start()
 end=impl.index('glyph_next transition(',start)
 head=impl[start:impl.index('\n',impl.index('specialized_data;',start))+1]
 new=head+''.join(f'wire {name}={expr.replace("v[","factor_arg[")};\n' for expr,name in cache.items())+'\n'.join(exprs)+'\n'
 return impl[:start]+new+impl[end:]
for name in ['glyph-fifo-ice40-auto','glyph-fifo-residual-auto']:
 d=r/name;c=json.loads((d/'certificate.json').read_text());rtl=(d/'impl.sv').read_text();ref=(d/'ref.sv').read_text()
 for style in ['parallel','hold']:
  t=variant(rtl,c,style)
  try:
   rp=sat_reset(y,t,ref);net,g=synth_reset(y,a,t,ref);fn,f=synth_ice40(y,lib,t,ref,'equal-data')
   print(name,style,'generic',g['logic_cells'],g['logic_depth_proxy'],'fabric',f['lut4'],f['flip_flops'],f['carry'],flush=True)
   out=r/f'{name}-{style}-spike';out.mkdir(exist_ok=True)
   for k,v in [('impl.sv',t),('ref.sv',ref),('netlist.v',fn)]: (out/k).write_text(v)
   (out/'result.json').write_text(json.dumps({'rtl':rp,'generic':g,'fabric':f,'source_candidate':name,'style':style},indent=2))
  except Exception as e:print(name,style,'FAIL',type(e).__name__,str(e),flush=True)
