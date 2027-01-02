#!/usr/bin/env python3
"""Virtual P&R timing for exact already-qualified iCE40 full-load netlists.
No bitstream, board, or physical operation. Fixed identical virtual pin maps
and multiple seeds; both structural- and optimized-derived pin plans.
"""
import argparse,hashlib,json,re,subprocess,statistics,collections
from pathlib import Path
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_text())
def write(p,x):p.write_text(json.dumps(x,indent=2)+'\n')
def run(cmd,cwd,log):
    r=subprocess.run(cmd,cwd=cwd,capture_output=True,text=True,timeout=120)
    log.write_text(r.stdout+r.stderr)
    if r.returncode:raise RuntimeError(f'virtual P&R failed {log}: '+(r.stderr+r.stdout)[-1000:])
def pin_table(chipdb):
    ans={};inside=False
    with chipdb.open() as f:
        for line in f:
            line=line.strip()
            if line.startswith('.'):
                if inside:break
                inside=line=='.pins ct256'
                continue
            if inside and line and not line.startswith('#'):
                pin,x,y,k=line.split();bel=f'X{x}/Y{y}/io{k}'
                if bel in ans or pin in ans.values():raise ValueError('non-bijective virtual package pins')
                ans[bel]=pin
    if not ans:raise ValueError('pin table absent')
    return ans
def pin_map(placed,pins,ports):
    m=read(placed)['modules']['top']
    inverse={bit:name if len(p['bits'])==1 else f'{name}[{i}]' for name,p in m['ports'].items() for i,bit in enumerate(p['bits'])}
    out={}
    for c in m['cells'].values():
        if c['type']!='SB_IO':continue
        name=inverse[c['connections']['PACKAGE_PIN'][0]]
        out[name]=pins[c['attributes']['NEXTPNR_BEL']]
    if set(out)!=ports or len(set(out.values()))!=len(out):raise ValueError('incomplete or nonunique virtual port map')
    return out

def runtime_db(a):
    # The package binary's exact data path is recorded. Only the standard
    # installed location or the explicitly documented local relocation.
    b=a.nextpnr.read_bytes()
    if b.count(b'./local-nextpnr-db/')==1:
        return a.nextpnr_cwd/'local-nextpnr-db/ice40/chipdb-8k.bin'
    if b.count(b'/usr/share/nextpnr/')==1:
        return Path('/usr/share/nextpnr/ice40/chipdb-8k.bin')
    raise ValueError('cannot identify actual nextpnr database path')
def benchmark(a):
    root=a.output.resolve();root.mkdir()
    for p in (a.yosys,a.cells,a.portfolio,root):
        if not re.fullmatch(r'[A-Za-z0-9_./+\-]+',str(p)):raise ValueError('unsupported Yosys literal path')
    db=runtime_db(a)
    if not db.is_file():raise ValueError('actual nextpnr runtime chipdb missing')
    if db.stat().st_size>256*1024**2:raise ValueError('runtime chipdb size budget')
    version=subprocess.run([str(a.nextpnr),'--version'],cwd=a.nextpnr_cwd,capture_output=True,text=True,timeout=15,check=True)
    tool={'nextpnr_sha256':sha(a.nextpnr),'nextpnr_version':(version.stdout+version.stderr).strip(),
          'runtime_chipdb_sha256':sha(db),'yosys_sha256':sha(a.yosys),'yosys_version':subprocess.check_output([str(a.yosys),'-V'],text=True).strip(),
          'primitive_cells_sha256':sha(a.cells),'pin_db_sha256':sha(a.chipdb)}
    manifest=read(a.portfolio/'portfolio.json');rows=manifest['accepted'];labels=[x['strategy'] for x in rows]
    pins=pin_table(a.chipdb);refports=None
    nets={}
    for row in rows:
        label=row['strategy'];d=root/label;d.mkdir();net=(a.portfolio/label/'netlist.v').resolve()
        if sha(net)!=row['actual_netlist_sha256']:raise ValueError('mapped netlist hash mismatch')
        out=d/'input.json'
        run([str(a.yosys),'-Q','-T','-p',f'read_verilog -sv -lib {a.cells}; read_verilog -sv {net}; hierarchy -check -top glyph_clocked; proc; write_json {out}'],root,d/'json.log')
        m=read(out)['modules']['glyph_clocked'];by=collections.Counter(c['type'] for c in m['cells'].values())
        if (by['SB_LUT4'],sum(v for k,v in by.items() if k.startswith('SB_DFF')),by['SB_CARRY'])!=(row['lut4'],row['flip_flops'],row['carry']):raise ValueError('P&R input differs from proved resource counts')
        ports={name if len(p['bits'])==1 else f'{name}[{i}]' for name,p in m['ports'].items() for i in range(len(p['bits']))}
        if refports is None:refports=ports
        elif ports!=refports:raise ValueError('different virtual interfaces')
        nets[label]=out
    def pnr(label,seed,d,pcf=None):
        d.mkdir();cmd=[str(a.nextpnr),'--hx8k','--package','ct256','--top','glyph_clocked','--json',str(nets[label]),'--freq','100','--seed',str(seed),'--threads','1','--timing-allow-fail','--report',str(d/'report.json'),'--write',str(d/'placed.json')]
        if pcf:cmd+=['--pcf',str(pcf)]
        else:cmd+=['--pcf-allow-unconstrained']
        run(cmd,a.nextpnr_cwd,d/'run.log')
        pm=pin_map(d/'placed.json',pins,refports)
        report=read(d/'report.json');fmax=report['fmax']
        if len(fmax)!=1 or not next(iter(fmax)).startswith('clk'):raise ValueError('unexpected virtual clock count')
        f=next(iter(fmax.values()))
        if f['constraint']!=100:raise ValueError('unexpected timing constraint')
        return pm,{'fmax_mhz':f['achieved'],'utilization':report['utilization']}
    start=labels[0];win=manifest['selected'];plans=[]
    for num,label in enumerate(dict.fromkeys((start,win))):
        d=root/f'pinplan-{num}';pm,_=pnr(label,1,d)
        pcf=d/'fixed.pcf';pcf.write_text(''.join(f'set_io {n} {p}\n' for n,p in sorted(pm.items())))
        plans.append((f'plan{num}',label,pcf,pm))
    results=[]
    for plan,origin,pcf,pm in plans:
        for label in labels:
            for seed in range(1,a.seeds+1):
                d=root/label/f'{plan}-seed{seed}';actual,z=pnr(label,seed,d,pcf)
                if actual!=pm:raise ValueError('P&R pin constraints changed')
                results.append({'plan':plan,'pin_origin':origin,'strategy':label,'seed':seed,**z})
    summary={}
    for label in labels:
        v=[r['fmax_mhz'] for r in results if r['strategy']==label];summary[label]={'median_mhz':statistics.median(v),'min_mhz':min(v),'max_mhz':max(v),'runs':len(v)}
    out={'mode':'virtual_ice40_HX8K_ct256_fixed_pin_multi_seed','timing_constraint_mhz':100,'source_portfolio_sha256':sha(a.portfolio/'portfolio.json'),'tools':tool,'pinplans':[{'origin':o,'pin_map':m} for _,o,_,m in plans],'results':results,'summary':summary,'scope':'virtual routed timing model only, no bitstream/silicon; no input/output external timing constraints'}
    write(root/'result.json',out);return out
def main():
    p=argparse.ArgumentParser();p.add_argument('portfolio',type=Path);p.add_argument('output',type=Path);p.add_argument('--yosys',type=Path,required=True);p.add_argument('--cells',type=Path,required=True);p.add_argument('--nextpnr',type=Path,required=True);p.add_argument('--nextpnr-cwd',type=Path,required=True);p.add_argument('--chipdb',type=Path,required=True);p.add_argument('--seeds',type=int,default=5);a=p.parse_args()
    if not 1<=a.seeds<=20:raise ValueError('seed budget')
    for k in ('portfolio','output','yosys','cells','nextpnr','nextpnr_cwd','chipdb'):setattr(a,k,getattr(a,k).resolve())
    print(json.dumps(benchmark(a)['summary'],indent=2))
if __name__=='__main__':main()
