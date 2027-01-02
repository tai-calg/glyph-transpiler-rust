"""Explicit qualified finite-controller state compression, with SAT proof."""
import argparse,json,sys,subprocess
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.compiler import GlyphError
from glyph.verified_region import Unsupported
from glyph.verified_sim_cli import strict_json
from glyph.verified_rtl_compact import prepare_compact,verify_compact,sat_compact,synth_compact

def main(argv=None):
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('source',type=Path);p.add_argument('--function');p.add_argument('--contracts',type=Path)
 group=p.add_mutually_exclusive_group(required=True);group.add_argument('--out-dir',type=Path);group.add_argument('--verify',type=Path)
 p.add_argument('--yosys',required=True);p.add_argument('--abc');p.add_argument('--strategy',default='shared-support')
 p.add_argument('--transition',choices=('project','minimized','auto'),default='auto');p.add_argument('--objective',choices=('area','depth'),default='area')
 p.add_argument('--limit',type=int,default=32,help='max projection candidates per transition strategy')
 a=p.parse_args(argv)
 try:
  if not 1<=a.limit<=70:raise ValueError('projection candidate budget')
  if a.source.stat().st_size>4*1024**2:raise ValueError('source size')
  m=parse_compilation_model(a.source.read_text(),str(a.source))
  if a.verify:
   if a.function or a.contracts:raise ValueError('verification reads source function and contracts from certificate')
   d=a.verify
   files=[d/'impl.sv',d/'ref.sv',d/'certificate.json',d/'netlist.v']
   if any(x.stat().st_size>64*1024**2 for x in files):raise ValueError('compact artifact size')
   rtl,ref,cert,net=files[0].read_text(),files[1].read_text(),strict_json(files[2].read_text()),files[3].read_text()
   verify_compact(m,cert,rtl,ref)
   sat_compact(a.yosys,rtl,ref);sat_compact(a.yosys,net,ref)
   print('Qualified compact RTL and netlist certificate PASS');return 0
  if not all((a.function,a.contracts,a.abc)) or a.out_dir.exists():raise ValueError('new output dir, function, contracts, ABC required')
  cfg=strict_json(a.contracts.read_text());
  if type(cfg) is not dict:raise ValueError('contracts must be an object')
  spec=cfg.get('components',cfg)
  opts=[];total=0
  for mode in ('project','minimized') if a.transition=='auto' else (a.transition,):
   x=prepare_compact(m,a.function,spec,a.strategy,mode);total+=len(x)
   x.sort(key=lambda z:(z[3].get('decoder_cost_proxy') or 0,z[3].get('transition_cost_proxy') or 0,z[0]))
   opts.extend(x[:a.limit])
  rows=[];artifacts=[];reject=[]
  for bits,rtl,ref,cert in opts:
   try:n,r=synth_compact(a.yosys,a.abc,rtl,ref,verify=False)
   except (GlyphError,OSError,subprocess.SubprocessError) as e:reject.append({'bits':bits,'strategy':cert['transition_strategy'],'error':str(e)});continue
   stats=r['stats'];row={'bits':bits,'transition':cert['transition_strategy'],'cells':stats['num_cells'],'depth_proxy':r['logic_depth_proxy'],'stats':stats,'netlist_proved':False}
   if a.objective=='depth' and row['depth_proxy'] is None:continue
   rows.append(row);artifacts.append((rtl,ref,cert,n))
  rank=lambda i:(rows[i]['cells'],rows[i]['depth_proxy'] or 10**9,i) if a.objective=='area' else (rows[i]['depth_proxy'],rows[i]['cells'],i)
  for i in sorted(range(len(rows)),key=rank):
   rtl,ref,cert,net=artifacts[i]
   try:
    verify_compact(m,cert,rtl,ref)
    p=sat_compact(a.yosys,rtl,ref);n=sat_compact(a.yosys,net,ref)
   except (GlyphError,OSError,subprocess.SubprocessError) as e:reject.append({'bits':rows[i]['bits'],'strategy':rows[i]['transition'],'error':str(e)});continue
   rows[i]['netlist_proved']=True
   break
  else:raise Unsupported('no qualified equivalent compact candidate')
  report={'domain':cert['domain'],'objective':a.objective,'candidates_total':total,'synthesized':len(rows),'winner':rows[i],'candidates':rows,'reject':reject,'rtl_proof':p,'netlist_proof':n}
  d=a.out_dir;d.mkdir(parents=True,exist_ok=False)
  for f,v in [('impl.sv',rtl),('ref.sv',ref),('netlist.v',net)]: (d/f).write_text(v)
  for f,v in [('certificate.json',cert),('result.json',report)]: (d/f).write_text(json.dumps(v,indent=2)+'\n')
  print(f"Qualified compact RTL and netlist PASS; root {cert['root_original_width']}→{cert['root_compact_width']} bits, {rows[i]['cells']} generic cells")
  return 0
 except (ValueError,GlyphError,OSError,subprocess.SubprocessError) as e:
  print(f'error: {e}',file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
