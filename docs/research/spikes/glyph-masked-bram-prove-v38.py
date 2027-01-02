from pathlib import Path
import json
from glyph.verified_rtl_bram import prove_bram,synth_bram
from glyph.verified_rtl_observed_cli import manifest
p=Path('../glyph-masked-bram-probe');c=json.loads((p/'source-certificate.json').read_text());r=(p/'full.sv').read_text();f=(p/'full-ref.sv').read_text();o=json.loads((p/'observation.json').read_text());y=str(Path('../hdl-tools/extracted/usr/bin/yosys').resolve());cells=Path('../hdl-tools/extracted/usr/share/yosys/ice40/cells_sim.v').resolve();q=Path('../glyph-masked-bram-v38');q.mkdir(exist_ok=True)
proof=prove_bram(y,cells,(p/'netlist.v').read_text(),c,f,o,layout='masked-packed');(q/'packed-proof.json').write_text(json.dumps(proof,indent=2)+'\n');print('packed actual',proof['proved'],proof['physical_bit_collision_free'],proof['physical_row_collision_free'],flush=True)
for mode in ['masked-row']:
 ir,nn,rf,rp=synth_bram(y,cells,c,r,f,o,layout=mode);print(mode,rp['lut4'],rp['flip_flops'],rp['bram'],rp['netlist_proof']['physical_row_collision_free'],flush=True);d=q/mode;d.mkdir(exist_ok=True);stamp=manifest(c,r,f,o,ir,rf,nn,'ice40-bram-'+mode,cells)
 for n,z in [('full.sv',r),('full-ref.sv',f),('impl.sv',ir),('ref.sv',rf),('netlist.v',nn)]: (d/n).write_text(z)
 for n,z in [('source-certificate.json',c),('certificate.json',stamp),('observation.json',o),('result.json',rp)]: (d/n).write_text(json.dumps(z,indent=2)+'\n')
