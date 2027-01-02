#!/usr/bin/env python3
"""Independent cycle reference for full-state and explicit observed memory RTL."""
import argparse,json,subprocess,sys,time,statistics,tempfile
from pathlib import Path

CPP=r'''
#include <cstdint>
#include <cstdio>
#include <array>
#include <cstdlib>
#ifdef OBSERVED
#include "Vglyph_observed.h"
using Dut=Vglyph_observed;
#else
#include "Vglyph_clocked_compact.h"
using Dut=Vglyph_clocked_compact;
#endif
#include "verilated.h"
static uint64_t rng=0x123456789abcdef0ULL;
static uint64_t rnd(){rng^=rng<<13; rng^=rng>>7; rng^=rng<<17; return rng;}
static uint64_t hash=0xcbf29ce484222325ULL;
static uint64_t resets=0,reads=0,writes=0,collision=0;
#ifdef CIRCULAR
static std::array<unsigned,3> mem{};
static unsigned addr=0,result=0;
static void step(unsigned in){
  bool reset=in&16,advance=in&32,write=in&64,read=in&128;
  if(reset){addr=0;resets++;return;}
  if(read){result=mem[addr];reads++;}
  if(write){mem[addr]=in&15;writes++;}
  if(read&&write)collision++;
  if(advance)addr=(addr+1)%3;
}
static uint64_t full(){
  uint64_t s=(uint64_t(1)<<addr)<<16;
  for(unsigned i=0;i<3;i++)for(unsigned j=0;j<4;j++)s|=uint64_t((mem[i]>>j)&1)<<(3*j+i);
  return s|(uint64_t(result)<<12);
}
static uint64_t observed(){return result;}
static unsigned reset_input=16;
#else
static std::array<unsigned,4> mem{};
static unsigned wp=0,rp=0,count=0,result=0;
static void step(unsigned in){
  bool reset=in&1,push=in&2,pop=in&4;
  if(reset){wp=rp=count=0;resets++;return;}
  bool read=pop&&count!=0,write=push&&(count!=4||read);
  if(read){result=mem[rp];reads++;}
  if(write){mem[wp]=(in>>3)&255;writes++;}
  if(read&&write&&rp==wp)collision++;
  if(read)rp=(rp+1)%4;
  if(write)wp=(wp+1)%4;
  count=count+unsigned(write)-unsigned(read);
}
static uint64_t full(){
  uint64_t s=wp|(rp<<2)|((count==0)<<4)|((count==4)<<5)|((count%4)<<6);
  for(unsigned i=0;i<4;i++)s|=uint64_t(mem[i])<<(8+8*i);
  return s|(uint64_t(result)<<40);
}
static uint64_t observed(){return (count==0)|((count==4)<<1)|(uint64_t(result)<<2);}
static unsigned reset_input=1;
#endif
static void tick(Dut &dut,unsigned in){dut.clk=0;dut.inputs=in;dut.eval();dut.clk=1;dut.eval();dut.clk=0;dut.eval();}
static bool check(Dut &dut,uint64_t t,unsigned in){
#ifdef OBSERVED
  uint64_t value=dut.observed,expect=observed();
#else
  uint64_t value=dut.state,expect=full();
#endif
  if(value!=expect||!dut.valid_code){
    std::fprintf(stderr,"mismatch t=%llu input=%u got=%llx expected=%llx valid=%u\n",
            (unsigned long long)t,in,(unsigned long long)value,(unsigned long long)expect,unsigned(dut.valid_code));return false;
  }
  hash=(hash^value)*0x100000001b3ULL;return true;
}
int main(int argc,char **argv){
  Verilated::commandArgs(argc,argv);Dut dut;
  tick(dut,reset_input);step(reset_input);
  // Establish known data contents/read register before comparison; this
  // works even for the projected interface and arbitrary prior memory.
#ifdef CIRCULAR
  for(unsigned i=0;i<3;i++){unsigned in=32|64|(i+3);tick(dut,in);step(in);}
  tick(dut,reset_input);step(reset_input);
  tick(dut,128);step(128);
#else
  for(unsigned i=0;i<4;i++){unsigned in=2|((17+i)<<3);tick(dut,in);step(in);}
  for(unsigned i=0;i<4;i++){tick(dut,4);step(4);}
#endif
  if(!check(dut,0,0))return 2;
  uint64_t ticks=argc>1?std::strtoull(argv[1],nullptr,10):1000000;
  for(uint64_t t=1;t<=ticks;t++){
#ifdef CIRCULAR
    unsigned in=unsigned(rnd())&255;if(t%127!=0)in&=~16U;else in|=16;
#else
    unsigned in=unsigned(rnd())&2047;if(t%127!=0)in&=~1U;else in|=1;
#endif
    tick(dut,in);step(in);
    if(!check(dut,t,in))return 2;
  }
  dut.final();
  std::printf("{\"ticks\":%llu,\"resets\":%llu,\"reads\":%llu,\"writes\":%llu,\"read_write_same_address\":%llu,\"hash\":\"%016llx\"}\n",
   (unsigned long long)ticks,(unsigned long long)resets,(unsigned long long)reads,(unsigned long long)writes,(unsigned long long)collision,(unsigned long long)hash);
}
'''
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--verilator',required=True);p.add_argument('--ticks',type=int,default=1000000);p.add_argument('--repeat',type=int,default=3)
    p.add_argument('--source',choices=('fifo','circular'),required=True);p.add_argument('--full',type=Path,required=True)
    p.add_argument('--observed',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();results={}
    for name,path in [('full',a.full),('observed',a.observed)]:
        top='glyph_clocked_compact' if name=='full' else 'glyph_observed'
        flags=('-DCIRCULAR ' if a.source=='circular' else '')+('-DOBSERVED' if name=='observed' else '')
        with tempfile.TemporaryDirectory(prefix='glyph-memory-trace-') as d:
            q=Path(d);(q/'impl.sv').write_text(path.read_text());(q/'driver.cpp').write_text(CPP)
            cmd=[a.verilator,'--cc','--exe','--build','-j','2','--top-module',top,'-Wno-fatal','-CFLAGS','-O3 '+flags,'impl.sv','driver.cpp']
            t=time.perf_counter();r=subprocess.run(cmd,cwd=d,capture_output=True,text=True,timeout=180)
            if r.returncode:raise RuntimeError(r.stdout[-3000:]+r.stderr[-3000:])
            build=(time.perf_counter()-t)*1000
            vals=[];checks=[]
            for _ in range(a.repeat):
                t=time.perf_counter();r=subprocess.run([str(q/'obj_dir'/('V'+top)),str(a.ticks)],cwd=d,capture_output=True,text=True,timeout=60)
                vals.append((time.perf_counter()-t)*1000)
                if r.returncode:raise RuntimeError(r.stderr)
                checks.append(json.loads(r.stdout.strip().splitlines()[-1]))
            assert all(x==checks[0] for x in checks)
            results[name]={'build_ms':build,'run_ms':vals,'median_ms':statistics.median(vals),'check':checks[0]}
            print(name,results[name],file=sys.stderr,flush=True)
    for k in ('ticks','resets','reads','writes','read_write_same_address'):
        assert results['full']['check'][k]==results['observed']['check'][k]
    out={'source':a.source,'proof_scope':'independent deterministic reference per cycle after known memory fill; formal arbitrary equal-data reset separate','results':results}
    a.out.write_text(json.dumps(out,indent=2)+'\n');print(json.dumps(out,indent=2))
if __name__=='__main__':main()
