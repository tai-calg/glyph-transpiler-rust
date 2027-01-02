"""Independent procedural reference for 4x8 single write, dual old reads offsets 1/2."""
import argparse,json,subprocess,tempfile,time
from pathlib import Path
CPP=r'''
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <array>
#include "verilated.h"
#ifdef OBSERVED
#include "Vglyph_observed.h"
using DUT=Vglyph_observed;
#else
#include "Vglyph_clocked_compact.h"
using DUT=Vglyph_clocked_compact;
#endif
static uint64_t rng=0x39fbb6a113d9a803ULL,hash=0xcbf29ce484222325ULL;
static uint64_t writes=0,read0=0,read1=0,both=0,readwrite=0,same_address=0,resets=0;
static unsigned cursor=0,q0=0,q1=0;static std::array<unsigned,4> mem{};
static uint64_t rnd(){rng^=rng<<13;rng^=rng>>7;rng^=rng<<17;return rng;}
static void step(unsigned in){if(in&1){cursor=0;resets++;return;}bool we=in&4,r0=in&8,r1=in&16;unsigned p=in>>5;if(r0){
#ifdef SAME_ADDRESS
q0=mem[cursor];same_address+=we;
#else
q0=mem[(cursor+1)%4];
#endif
read0++;}if(r1){q1=mem[(cursor+2)%4];read1++;}if(we){mem[cursor]=p&255;writes++;}both+=r0&&r1;readwrite+=we&&(r0||r1);if(in&2)cursor=(cursor+1)%4;}
static uint64_t full(){uint64_t s=cursor|((cursor&1)<<2);for(unsigned i=0;i<4;i++)s|=uint64_t(mem[i])<<(3+8*i);return s|(uint64_t(q0)<<35)|(uint64_t(q1)<<43);}
static void tick(DUT &dut,unsigned in){dut.clk=0;dut.inputs=in;dut.eval();dut.clk=1;dut.eval();dut.clk=0;dut.eval();step(in);}
static bool check(DUT &dut,uint64_t t,unsigned in){
#ifdef OBSERVED
 uint64_t got=dut.observed,want=q0|(q1<<8);
#else
 uint64_t got=dut.state,want=full();
#endif
 if(got!=want||!dut.valid_code){fprintf(stderr,"mismatch t=%llu in=%u got=%llx want=%llx valid=%u\n",(unsigned long long)t,in,(unsigned long long)got,(unsigned long long)want,unsigned(dut.valid_code));return false;}hash=(hash^got)*0x100000001b3ULL;return true;}
int main(int argc,char**argv){Verilated::commandArgs(argc,argv);DUT dut;tick(dut,1);for(unsigned i=0;i<4;i++)tick(dut,2|4|8|((i*31+13)<<5));tick(dut,1);tick(dut,8|16);if(!check(dut,0,0))return 2;uint64_t n=argc>1?strtoull(argv[1],nullptr,10):1000000;for(uint64_t i=1;i<=n;i++){unsigned x=rnd()&8191;if(i%127)x&=~1U;else x|=1;tick(dut,x);if(!check(dut,i,x))return 2;}dut.final();printf("{\"ticks\":%llu,\"writes\":%llu,\"reads0\":%llu,\"both_reads\":%llu,\"reads1\":%llu,\"simultaneous_read_write\":%llu,\"same_address_old_reads\":%llu,\"resets\":%llu,\"hash\":\"%016llx\"}\n",(unsigned long long)n,(unsigned long long)writes,(unsigned long long)read0,(unsigned long long)both,(unsigned long long)read1,(unsigned long long)readwrite,(unsigned long long)same_address,(unsigned long long)resets,(unsigned long long)hash);}
'''
def main():
    p=argparse.ArgumentParser();p.add_argument('--verilator',required=True);p.add_argument('--full',type=Path,required=True);p.add_argument('--mapped',type=Path,required=True);p.add_argument('--cells',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--ticks',type=int,default=1000000);p.add_argument('--same-address',action='store_true');a=p.parse_args();res={}
    for label,path in [('full',a.full),('mapped',a.mapped)]:
        with tempfile.TemporaryDirectory(prefix='glyph-dualread-trace-') as d:
            root=Path(d);source=path.read_text()
            if label=='mapped':source='`define NO_ICE40_DEFAULT_ASSIGNMENTS\n'+a.cells.read_text()+'\n'+source
            (root/'impl.sv').write_text(source);(root/'driver.cpp').write_text(CPP);top='glyph_observed' if label=='mapped' else 'glyph_clocked_compact';flags=('-O3 -DOBSERVED' if label=='mapped' else '-O3')+(' -DSAME_ADDRESS' if a.same_address else '')
            t=time.perf_counter();r=subprocess.run([a.verilator,'--cc','--exe','--build','-j','2','--top-module',top,'-Wno-fatal','-CFLAGS',flags,'impl.sv','driver.cpp'],cwd=d,capture_output=True,text=True,timeout=180);build=(time.perf_counter()-t)*1000
            if r.returncode:raise RuntimeError(r.stdout[-2000:]+r.stderr[-2000:])
            t=time.perf_counter();r=subprocess.run([str(root/'obj_dir'/('V'+top)),str(a.ticks)],cwd=d,capture_output=True,text=True,timeout=60);run=(time.perf_counter()-t)*1000
            if r.returncode:raise RuntimeError(r.stderr)
            res[label]={'build_ms':build,'run_ms':run,'check':json.loads(r.stdout)};print(label,res[label],flush=True)
    assert {k:v for k,v in res['full']['check'].items() if k!='hash'}=={k:v for k,v in res['mapped']['check'].items() if k!='hash'}
    a.out.write_text(json.dumps(res,indent=2)+'\n')
if __name__=='__main__':main()
