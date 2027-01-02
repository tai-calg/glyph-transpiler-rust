#!/usr/bin/env python3
"""Eight 63-bit affine data paths sharing a finite controller; whole result comparison."""
import json,statistics,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from benchmark_verified_coupled import CPP,decode,timed
from glyph.compilation import CompilationPipeline
from glyph.verified_coupled_bank import prepare_bank,run_bank
SOURCE=ROOT/'examples/verified_coupled_bank.glyph';CONFIG=ROOT/'examples/verified_coupled_bank_scenarios.json'
BANK_CPP=CPP[:CPP.index('int main(')]+r'''
void bank(int sc,bool fast){
 unsigned ph=0;bool g=false;std::array<U,8> z{};std::array<Obs,8> o;Obs ctrl;
 for(unsigned i=0;i<8;++i)z[i]=C|(1ULL<<i)|(1ULL<<(31+i));
 auto sample=[&](U t){ctrl.ctrl(ph,g,t);for(unsigned i=0;i<8;++i)o[i].data(z[i],t);};
 sample(0);
 if(!fast){
  for(U t=0;t<N;++t){
   bool flip=sc&&t>=1003,hold=sc&&t>=50000003;
   if(g)for(unsigned i=0;i<8;++i)z[i]=advance(z[i],bool(i%2)^flip);
   if(!hold){ph=(ph==0||ph==2)?1:2;g=ph==1;}sample(t+1);
  }
 }else{
  U cursor=0;
  auto span=[&](U end,bool flip,bool hold){
    U n=end-cursor;if(!n)return;U first=0,stride=1,count=0;
    if(hold){ctrl.ctrl(ph,g,cursor+1,n);count=g?n:0;}
    else{
      unsigned next=(ph==0||ph==2)?1:2;ctrl.ctrl(next,next==1,cursor+1,(n+1)/2);
      ctrl.ctrl(next==1?2:1,next!=1,cursor+2,n/2);first=g?0:1;stride=2;count=n>first?1+(n-1-first)/2:0;
      ph=n%2?next:(next==1?2:1);g=ph==1;
    }
    for(unsigned i=0;i<8;++i){
      bool inj=bool(i%2)^flip;U k=std::min<U>(count,64);
      for(U j=0;j<k;++j){z[i]=advance(z[i],inj);o[i].data(z[i],cursor+first+1+j*stride);}
      z[i]=power(z[i],count-k,inj);
    }
    cursor=end;
  };
  if(sc){span(1003,false,false);span(50000003,true,false);span(N,true,true);}else span(N,false,false);
 }
 for(unsigned i=0;i<8;++i){o[i].phase=ctrl.phase;o[i].gate=ctrl.gate;o[i].active=ctrl.active;o[i].print(ph,g,z[i]);}
}
int main(int argc,char** argv){bool fast=argc==2&&std::string(argv[1])=="hand";for(int s=0;s<2;++s)bank(s,fast);}
'''
def bank_decode(raw):
    lines=list(map(decode,raw.splitlines()));assert len(lines)==16;out=[]
    for i in range(0,16,8):
        state={'control':lines[i][0]['control']};obs={'control':lines[i][1]['control']}
        for j in range(8):
            a,b=lines[i+j];assert a['control']==state['control'] and b['control']==obs['control']
            state[f'd{j}']=a['data'];obs[f'd{j}']=b['data']
        out.append((state,obs))
    return out
def main():
    cfg=json.loads(CONFIG.read_text());src=SOURCE.read_text()
    with tempfile.TemporaryDirectory() as d:
        p=Path(d);cpp=p/'bank.cpp';exe=p/'bank';cpp.write_text(BANK_CPP)
        b,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cpp),'-o',str(exe)],capture_output=True,check=True))
        prep,plan=timed(lambda:prepare_bank(CompilationPipeline().compile_text(src).model,'step',cfg['components']))
        times={k:[] for k in ('cpp_tick','cpp_hand','glyph_session','glyph_cli')};want=None;diagnostic=[]
        for j in range(3):
            for k,args in [('cpp_tick',[]),('cpp_hand',['hand'])]:
                ms,r=timed(lambda:subprocess.run([str(exe),*args],capture_output=True,text=True,check=True,timeout=120));got=bank_decode(r.stdout)
                if want is None:want=got
                else:assert got==want
                times[k].append(ms)
            ms,r=timed(lambda:run_bank(plan,cfg));assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want
            times['glyph_session'].append(ms);diagnostic.append([s['diagnostic'] for s in r['scenarios']])
            out=p/f'out-{j}.json';ms,_=timed(lambda:subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(SOURCE),str(CONFIG),'--function','step','--output',str(out)],cwd=ROOT,capture_output=True,check=True))
            r=json.loads(out.read_text());assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want;times['glyph_cli'].append(ms)
        med={k:statistics.median(v) for k,v in times.items()}
        print(json.dumps({'exact':True,'workload':'two 100M-step scenarios, 8×63-bit affine lanes sharing one controller; 30 observation families','cpp_compile_ms':b,'glyph_prepare_ms':prep,'raw_ms':times,'median_ms':med,'speedup_vs_tick':{k:med['cpp_tick']/med[k] for k in ('glyph_session','glyph_cli')},'speedup_vs_hand':med['cpp_hand']/med['glyph_session'],'diagnostic':diagnostic},indent=2))
if __name__=='__main__':main()
