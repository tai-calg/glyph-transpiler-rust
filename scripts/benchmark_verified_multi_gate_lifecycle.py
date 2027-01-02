#!/usr/bin/env python3
"""Same-lifecycle persistent hand vs Glyph, distinct scenarios each batch.
C++ fixed algorithm precomputes CRT coefficients and affine powers once.
The Python harness includes C++ pipe encode/decode latency in wall timings.
"""
import copy,json,math,random,statistics,subprocess,tempfile,time
from pathlib import Path
from benchmark_verified_multi_gate import CPP,decode,SOURCE,CONFIG,PERIODS
from benchmark_verified_joint_feedback import ROOT,timed
from glyph.compilation import CompilationPipeline
from glyph.verified_multi_control import prepare_multi,MultiControlSession
CPP_SESSION=CPP[:CPP.index('void run(')].replace('#include <string>','#include <string>\n#include <chrono>')+r'''
std::array<U,4> coef;
std::array<std::array<Mat,27>,2> powers;
void prepare() {
 for(unsigned k=0;k<4;++k){U m=L/P[k],inv=0;for(U i=1;i<P[k];++i)if((m*i)%P[k]==1){inv=i;break;}if(!inv)throw 1;coef[k]=m*inv;}
 for(unsigned u=0;u<2;++u){powers[u][0]=matrix(u);for(unsigned i=1;i<27;++i)powers[u][i]=compose(powers[u][i-1],powers[u][i-1]);}
}
struct Case {U ticks,z;std::array<unsigned,4> start;bool inject;U event;bool next_inject;};
void run(const Case& c,Obs& o,std::array<unsigned,4>& last,U& z) {
 const auto start=c.start;U residue=0;for(unsigned k=0;k<4;++k)residue+=(P[k]-start[k])%P[k]*coef[k];residue%=L;
 z=C|c.z;o.data(z,0);
 for(unsigned k=0;k<4;++k)for(unsigned p=0;p<P[k];++p){U first=(p+P[k]-start[k])%P[k];U count=first<=c.ticks?1+(c.ticks-first)/P[k]:0;o.phase[k][p].add(first,count);o.gate[k][p==0].add(first,count);}
 auto span=[&](U from,U end,bool inj){
  U first=from+(residue+L-from%L)%L,n=first<end?1+(end-1-first)/L:0,k=std::min<U>(n,64);
  for(U j=0;j<k;++j){z=step(z,inj);o.data(z,first+j*L+1);}
  U rem=n-k;for(unsigned b=0;rem;++b,rem>>=1)if(rem&1)z=apply_gf(powers[inj][b],z);
 };
 span(0,c.event,c.inject);span(c.event,c.ticks,c.next_inject);
 for(unsigned k=0;k<4;++k)last[k]=(start[k]+c.ticks)%P[k];
}
int main(){
 using Clock=std::chrono::steady_clock;
 auto a=Clock::now();prepare();auto b=Clock::now();
 std::cout<<"READY "<<std::chrono::duration<double,std::milli>(b-a).count()<<std::endl;
 unsigned count;
 while(std::cin>>count){
  double total=0;
  for(unsigned j=0;j<count;++j){
   Case c;unsigned inj,newinj;std::cin>>c.ticks>>c.z;for(auto&v:c.start)std::cin>>v;std::cin>>inj>>c.event>>newinj;c.inject=inj;c.next_inject=newinj;
   Obs o;std::array<unsigned,4> last;U z;auto t=Clock::now();run(c,o,last,z);total+=std::chrono::duration<double,std::milli>(Clock::now()-t).count();o.print(last,z);
  }
  std::cout<<"TIME "<<total<<std::endl;
 }
}
'''
def main():
 cfg=json.loads(CONFIG.read_text());src=SOURCE.read_text();rng=random.Random(551)
 batches=[]
 for i in range(12):
  c=copy.deepcopy(cfg);lines=[]
  for j,s in enumerate(c['scenarios']):
   ticks=rng.randrange(50_000_000,100_000_001);z=rng.getrandbits(63);ph=[rng.randrange(p) for p in PERIODS]
   iv=bool(rng.getrandbits(1));event=rng.randrange(1,ticks);nv=not iv
   s.update(name=f'random-{i}-{j}',ticks=ticks)
   for k,v in enumerate(ph):s['initial_state'][f'c{k}']={'phase':f'P{k}X{v}','gate':v==0}
   s['initial_state']['data']={f'a{k}':bool(z>>k&1) for k in range(63)}
   s['initial_input']['ext']['inject']=iv;s['events']=[{'tick':event,'set':{'ext':{'inject':nv}}}]
   lines.append(' '.join(map(str,[ticks,z,*ph,int(iv),event,int(nv)])))
  batches.append((c,'2\n'+'\n'.join(lines)+'\n'))
 with tempfile.TemporaryDirectory() as d:
  p=Path(d);f=p/'ref.cpp';f.write_text(CPP_SESSION);exe=p/'ref'
  build,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(f),'-o',str(exe)],capture_output=True,check=True))
  prep,plan=timed(lambda:prepare_multi(CompilationPipeline().compile_text(src).model,'step',cfg['components']))
  start=time.perf_counter();process=subprocess.Popen([str(exe)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,bufsize=1)
  ready=process.stdout.readline().split();assert ready[0]=='READY';cpp_startup=(time.perf_counter()-start)*1000
  rows=[]
  try:
   with MultiControlSession(plan) as session:
    for c,packet in batches:
     a=time.perf_counter();process.stdin.write(packet);process.stdin.flush()
     want=[decode(process.stdout.readline()) for _ in c['scenarios']]
     stamp=process.stdout.readline().split();assert stamp[0]=='TIME'
     cpp_wall=(time.perf_counter()-a)*1000
     gm,r=timed(lambda:session.run(c));assert r['all_pass'] and [(x['last_state'],x['observations']) for x in r['scenarios']]==want
     rows.append({'cpp_wall_ms':cpp_wall,'cpp_kernel_ms':float(stamp[1]),'glyph_wall_ms':gm,'glyph_reference_ms':r['reference_execution_ms'],'ticks':[s['ticks'] for s in c['scenarios']]})
  finally:
   process.stdin.close();process.wait(timeout=5);assert process.returncode==0
 med={k:statistics.median(r[k] for r in rows) for k in ('cpp_wall_ms','cpp_kernel_ms','glyph_wall_ms','glyph_reference_ms')}
 print(json.dumps({'exact':True,'unique_cases':24,'cpp_compile_ms':build,'cpp_process_startup_ms':cpp_startup,'cpp_math_prepare_ms':float(ready[1]),'glyph_source_proof_prepare_ms':prep,'raw':rows,'medians':med,'glyph_vs_hand_wall':med['cpp_wall_ms']/med['glyph_wall_ms']},indent=2))
if __name__=='__main__':main()
