#!/usr/bin/env python3
"""Concrete data-integrity workload: reflected CRC-32 virtual registers.
Verify known message with Python zlib and large held-bit spans with zlib
and independent optimized C++ bit-by-bit reference (full observations).
"""
import json,statistics,subprocess,sys,tempfile,zlib
from pathlib import Path
from benchmark_verified_joint_feedback import ROOT,timed
from glyph.compilation import CompilationPipeline
from glyph.verified_affine import prepare_affine,observe_affine
from glyph.verified_sim_cli import prepare_affine_batch
SOURCE=ROOT/'examples/verified_crc32.glyph'
CONFIG=ROOT/'examples/verified_crc32_scenarios.json'
POLY=0xEDB88320
def make_source():
 fields=','.join(f'b{i}:B' for i in range(32));out=[]
 for i in range(32):
  x=f's.b{i+1}' if i<31 else 'false'
  if POLY>>i&1:x=f'({x}!=(s.b0!=x.bit))'
  out.append(x)
 return f'*Crc({fields})\n*Input(bit:B)\n>step(s:Crc,x:Input):Crc\n  _ >> Crc('+','.join(out)+')\n'
def make_config():
 c={'format':'glyph.verified-affine.scenarios.v1','queries':[{'name':'lsb','fields':['b0'],'value':True},{'name':'msb','fields':['b31'],'value':False}],'scenarios':[]}
 def scenario(name,ticks,init,events):
  return {'name':name,'ticks':ticks,'initial_state':{f'b{i}':True for i in range(32)},'initial_input':{'bit':init},'events':[{'tick':t,'set':{'bit':b}} for t,b in events],'assertions':[]}
 bits=[bool(v>>j&1) for v in b'123456789' for j in range(8)]
 c['scenarios'].append(scenario('known-message',len(bits),bits[0],[(t,v) for t,v in enumerate(bits) if t and v!=bits[t-1]]))
 c['scenarios'].append(scenario('zero-fill',100000000,False,[]))
 c['scenarios'].append(scenario('zero-ff-zero-segments',100000000,False,[(32000000,True),(72000000,False)]))
 return c
CPP=r'''
#include <array>
#include <cstdint>
#include <iostream>
using U=uint64_t;
void run(U n,bool bit,std::istream& in) {
 unsigned count;in>>count;std::array<U,100> ts{};std::array<bool,100> vs{};for(unsigned i=0;i<count;++i){unsigned v;in>>ts[i]>>v;vs[i]=v;}
 uint32_t z=~uint32_t(0);std::array<std::array<int64_t,2>,2> q{{{{-1,-1}},{{-1,-1}}}};
 auto obs=[&](U t){bool v[2]={bool(z&1),!(z>>31)};for(unsigned j=0;j<2;++j)if(q[j][v[j]?0:1]<0)q[j][v[j]?0:1]=t;};
 obs(0);unsigned j=0;for(U t=0;t<n;++t){if(j<count&&ts[j]==t)bit=vs[j++];z=(z>>1)^((0U-((z^uint32_t(bit))&1U))&0xedb88320U);obs(t+1);}
 std::cout<<z<<" ";for(auto&v:q)std::cout<<v[0]<<" "<<v[1]<<" ";std::cout<<"\n";
}
int main(){unsigned m;std::cin>>m;for(unsigned j=0;j<m;++j){U n;unsigned b;std::cin>>n>>b;run(n,b,std::cin);}}
'''
def decode(line):
 t=iter(map(int,line.split()));z=next(t);state={f'b{i}':bool(z>>i&1) for i in range(32)}
 def v():x=next(t);return None if x<0 else x
 obs={k:{'first_hit':v(),'first_miss':v()} for k in ('lsb','msb')};assert next(t,None) is None
 return state,obs
def crc(state):return (~sum(1<<i for i in range(32) if state[f'b{i}']))&0xffffffff
def zlib_cases():
 # Stream one reused block, not an artificially allocated 12.5MB blob.
 def rep(parts):
  r=0
  for b,n in parts:
   block=bytes([b])*min(n,1<<20)
   while n:
    k=min(n,len(block));r=zlib.crc32(block[:k],r);n-=k
  return r
 return [zlib.crc32(b'123456789'),rep([(0,12500000)]),rep([(0,4000000),(255,5000000),(0,3500000)])]
def main():
 if '--make-example' in sys.argv:
  SOURCE.write_text(make_source());CONFIG.write_text(json.dumps(make_config(),indent=2)+'\n');return
 c=json.loads(CONFIG.read_text());src=SOURCE.read_text()
 packet=str(len(c['scenarios']))+'\n'
 for s in c['scenarios']:packet+=f"{s['ticks']} {int(s['initial_input']['bit'])} {len(s['events'])} "+' '.join(f"{e['tick']} {int(e['set']['bit'])}" for e in s['events'])+'\n'
 with tempfile.TemporaryDirectory() as d:
  p=Path(d);f=p/'ref.cpp';f.write_text(CPP);exe=p/'ref'
  build,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(f),'-o',str(exe)],capture_output=True,check=True))
  prep,plan=timed(lambda:prepare_affine(CompilationPipeline().compile_text(src).model,'step',c['queries']))
  _,args=prepare_affine_batch(plan,c,reference=True);times={k:[] for k in ('cpp_tick','zlib_final_only','glyph_plan','glyph_warm','glyph_cli')};want=None;cache={}
  for j in range(4):
   ms,r=timed(lambda:subprocess.run([str(exe)],input=packet,text=True,capture_output=True,check=True));got=list(map(decode,r.stdout.splitlines()))
   if want is None:want=got
   else:assert want==got
   times['cpp_tick'].append(ms)
   ms,zs=timed(zlib_cases);assert zs==[crc(s) for s,_ in want] and zs[0]==0xcbf43926;times['zlib_final_only'].append(ms)
   for k,pc in [('glyph_plan',{}),('glyph_warm',cache)]:
    ms,r=timed(lambda:[observe_affine(plan,*a,power_cache=pc) for a in args]);assert [(x['last_state'],x['queries']) for x in r]==want;times[k].append(ms)
   out=p/f'out-{j}.json';ms,_=timed(lambda:subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(SOURCE),str(CONFIG),'--function','step','--output',str(out)],cwd=ROOT,capture_output=True,check=True))
   r=json.loads(out.read_text());assert r['all_pass'] and [(s['last_state'],s['queries']) for s in r['scenarios']]==want;times['glyph_cli'].append(ms)
 med={k:statistics.median(v) for k,v in times.items()}
 print(json.dumps({'exact':True,'crc_hex':[hex(crc(s)) for s,_ in want],'workload_bits':[s['ticks'] for s in c['scenarios']],'source_prepare_ms':prep,'cpp_compile_ms':build,'raw_ms':times,'medians':med,'speedup_vs_bit_tick':{k:med['cpp_tick']/med[k] for k in ('glyph_plan','glyph_warm','glyph_cli')},'note':'zlib checks CRC final state only; it does not fulfill parity observation contracts'},indent=2))
if __name__=='__main__':main()
