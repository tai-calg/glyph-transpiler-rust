"""Source-certified modular ALU long-horizon simulator (packed leaves)."""
import argparse,json,sys
from pathlib import Path
from .assembly_frontend import parse_compilation_model
from .compiler import GlyphError
from .verified_alu_sim import prepare,run,modular_stats
from .verified_alu_native import NativeStats
from contextlib import nullcontext
from .verified_cli_json import strict_json

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('config',type=Path);p.add_argument('--function',required=True);p.add_argument('--output',type=Path);p.add_argument('--native',action='store_true');a=p.parse_args(argv)
    try:
        if a.source.stat().st_size>4*1024**2 or a.config.stat().st_size>16*1024**2:raise ValueError('input size budget')
        if a.output and (a.output.exists() or a.output.resolve() in (a.source.resolve(),a.config.resolve())):raise ValueError('new output required')
        model=parse_compilation_model(a.source.read_text(),str(a.source));plan=prepare(model,a.function)
        z=strict_json(a.config.read_text())
        if type(z)!=dict or set(z)!={'scenarios'} or type(z['scenarios'])!=list or not 1<=len(z['scenarios'])<=1024:raise ValueError('scenario config')
        outputs=[]
        with NativeStats() if a.native else nullcontext() as native:
          for s in z['scenarios']:
            required={'state_bits','input_bits','ticks'}
            if type(s)!=dict or not required<=set(s) or set(s)-required-{'events','observe_bits','name'}:raise ValueError('unsupported scenario fields; bit-only observations')
            outputs.append({'name':s.get('name'),**run(plan,s['state_bits'],s['input_bits'],s['ticks'],s.get('events',()),s.get('observe_bits'),stats_engine=native.stats if native else modular_stats,batch_stats_engine=native.batch if native else None)})
        result={'all_pass':True,'source_certificate':plan.cert,'alu_plans':plan.vectors,'other_state_bits':plan.other,'scenarios':outputs}
        data=json.dumps(result,indent=2)+'\n'
        if a.output:
            with a.output.open('x') as f:f.write(data)
            print('Exact modular ALU simulation PASS')
        else:print(data,end='')
        return 0
    except (ValueError,GlyphError,OSError,TypeError,KeyError) as e:print('error: '+str(e),file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
