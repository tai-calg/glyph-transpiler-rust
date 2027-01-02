"""Independent cycle-by-cycle C++ reference for the two-bank RTL workload."""
import json,subprocess,tempfile,time,argparse,os
from pathlib import Path
CPP=r'''
#include <cstdint>
#include <cstdlib>
#include <cstdio>
#include <array>
#include "verilated.h"
#ifdef OBSERVED
#include "Vglyph_observed.h"
using DUT=Vglyph_observed;
#else
#include "Vglyph_clocked_compact.h"
using DUT=Vglyph_clocked_compact;
#endif
static uint64_t rng=0x8dea714e17db8290ULL,hash=0xcbf29ce484222325ULL;
static uint64_t both=0,collision=0,two_read=0,skip3=0,resets=0;
static unsigned cursor=0,qa=0,qb=0,qc=0;
static std::array<unsigned,4>A{};
static std::array<unsigned,3>B{};
static uint64_t rnd(){rng^=rng<<13;rng^=rng>>7;rng^=rng<<17;return rng;}
static void step(unsigned in){
 if(in&1){cursor=0;resets++;return;}
 bool wa=in&4,ra=in&8,rb=in&16,wb=in&32,rc=in&64;
 if(ra)qa=A[cursor];if(rb)qb=A[(cursor+1)%4];if(rc&&cursor<3)qc=B[cursor];
 if(wa)A[cursor]=(in>>7)&15;if(wb&&cursor<3)B[cursor]=(in>>11)&7;
 both+=wa&&wb&&cursor<3;collision+=(wa&&ra)+(wb&&rc&&cursor<3);two_read+=ra&&rb;skip3+=(cursor==3)&&(wb||rc);
 if(in&2)cursor=(cursor+1)%4;
}
static uint64_t full(){
 uint64_t s=cursor|((cursor&1)<<2);
 for(unsigned i=0;i<4;i++)s|=uint64_t(A[i])<<(3+4*i);
 s|=uint64_t(qa)<<19;s|=uint64_t(qb)<<23;
 for(unsigned i=0;i<3;i++)s|=uint64_t(B[i])<<(27+3*i);
 return s|(uint64_t(qc)<<36);
}
static uint64_t observed(){return qa|(qb<<4)|(qc<<8);}
static void tick(DUT &dut,unsigned in){dut.clk=0;dut.inputs=in;dut.eval();dut.clk=1;dut.eval();dut.clk=0;dut.eval();step(in);}
static bool check(DUT &dut,uint64_t t,unsigned in){
#ifdef OBSERVED
 uint64_t got=dut.observed,want=observed();
#else
 uint64_t got=dut.state,want=full();
#endif
 if(got!=want||!dut.valid_code){std::fprintf(stderr,"mismatch %llu %u got=%llx want=%llx valid=%u\n",(unsigned long long)t,in,(unsigned long long)got,(unsigned long long)want,unsigned(dut.valid_code));return false;}
 hash=(hash^got)*0x100000001b3ULL;return true;
}
int main(int argc,char**argv){Verilated::commandArgs(argc,argv);DUT dut;
 tick(dut,1);for(unsigned i=0;i<4;i++)tick(dut,2|4|32|((i+2)<<7)|((i+3)<<11));
 tick(dut,1);tick(dut,8|16|64);if(!check(dut,0,0))return 2;
 uint64_t n=argc>1?strtoull(argv[1],nullptr,10):1000000;
 for(uint64_t i=1;i<=n;i++){unsigned x=rnd()&16383;if(i%127)x&=~1U;else x|=1;tick(dut,x);if(!check(dut,i,x))return 2;}
 dut.final();printf("{\"ticks\":%llu,\"both_bank_writes\":%llu,\"same_address_old_reads\":%llu,\"simultaneous_dual_reads\":%llu,\"invalid_three_word_address_holds\":%llu,\"resets\":%llu,\"hash\":\"%016llx\"}\n",(unsigned long long)n,(unsigned long long)both,(unsigned long long)collision,(unsigned long long)two_read,(unsigned long long)skip3,(unsigned long long)resets,(unsigned long long)hash);}
'''
def main():
 p=argparse.ArgumentParser();p.add_argument('--verilator',required=True);p.add_argument('--full',type=Path,required=True);p.add_argument('--observed',type=Path,required=True);p.add_argument('--hand',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--ticks',type=int,default=1000000);a=p.parse_args();res={}
 for name,path in [('full',a.full),('observed',a.observed),('hand',a.hand)]:
  with tempfile.TemporaryDirectory(prefix='glyph-bank-trace-') as d:
   q=Path(d);(q/'impl.sv').write_text(path.read_text());(q/'driver.cpp').write_text(CPP);top='glyph_observed' if name=='observed' else 'glyph_clocked_compact';flags='-O3 -DOBSERVED' if name=='observed' else '-O3'
   t=time.perf_counter();r=subprocess.run([a.verilator,'--cc','--exe','--build','-j','2','--top-module',top,'-Wno-fatal','-CFLAGS',flags,'impl.sv','driver.cpp'],cwd=d,capture_output=True,text=True,timeout=180);build=(time.perf_counter()-t)*1000
   if r.returncode:raise RuntimeError(r.stdout[-3000:]+r.stderr[-3000:])
   t=time.perf_counter();r=subprocess.run([str(q/'obj_dir'/('V'+top)),str(a.ticks)],cwd=d,capture_output=True,text=True,timeout=60);elapsed=(time.perf_counter()-t)*1000
   if r.returncode:raise RuntimeError(r.stderr)
   res[name]={'build_ms':build,'run_ms':elapsed,'check':json.loads(r.stdout)};print(name,res[name],flush=True)
 assert res['full']['check']==res['hand']['check']
 assert {k:v for k,v in res['full']['check'].items() if k!='hash'}=={k:v for k,v in res['observed']['check'].items() if k!='hash'}
 a.out.write_text(json.dumps(res,indent=2)+'\n')
if __name__=='__main__':main()
