#!/usr/bin/env python3
"""Non-arithmetic software-like queue/handshake model, exact periodic observations."""
import argparse,json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,_tree,unpack,pack
from glyph.verified_bit_periodic import PERIODIC_FORMAT
CPP=r'''
#include <array>
#include <vector>
#include <cstdint>
#include <iostream>
#include <string>
using U=uint64_t;
struct Obs {U count=0;int64_t on=-1,off=-1;void add(U t,int b){count+=b;if(b&&on<0)on=t;if(!b&&off<0)off=t;}};
struct Out {unsigned state;std::array<Obs,7> o;};
unsigned step(unsigned state,unsigned input){
 bool req=input&1,service=input&2,reset=input&4;if(reset)return 0;
 unsigned size=state&3;bool busy=state&4,phase=state&64;
 bool deq=!busy&&service&&size>0,inc=req&&(size<3||deq),complete=busy&&service;
 size+=inc;size-=deq;
 return size|((busy&&!service||deq)?4:0)|(complete?8:0)|(req&&!inc?16:0)|(inc?32:0)|((phase!=complete)?64:0);
}
Out seq(unsigned s,U n,const std::vector<unsigned>&p){
 Out r{s,{}};for(int j=0;j<7;j++)r.o[j].add(0,s>>j&1);
 U L=p.size(),q=n/L,tail=n%L,t=0;
 for(U k=0;k<q;k++)for(auto u:p){s=step(s,u);++t;for(int j=0;j<7;j++)r.o[j].add(t,s>>j&1);}
 for(U i=0;i<tail;i++){s=step(s,p[i]);++t;for(int j=0;j<7;j++)r.o[j].add(t,s>>j&1);}r.state=s;return r;
}
Out hand(unsigned s,U n,const std::vector<unsigned>&p){
 Out r{s,{}};for(int j=0;j<7;j++)r.o[j].add(0,s>>j&1);
 U L=p.size(),q=n/L,tail=n%L;std::array<int,128> seen;seen.fill(-1);seen[s]=0;
 std::vector<unsigned> boundary{s};std::vector<std::vector<unsigned>> waves;U mu=0,period=0;
 for(U k=0;k<q;k++){std::vector<unsigned> wave;for(auto u:p){s=step(s,u);wave.push_back(s);}waves.push_back(wave);boundary.push_back(s);
 if(seen[s]>=0){mu=seen[s];period=waves.size()-mu;break;}seen[s]=waves.size();}
 U head=period?mu:q,rep=period?(q-mu)/period:0,rem=period?(q-mu)%period:0;
 for(int j=0;j<7;j++){auto&o=r.o[j];U cyclic=0,partial=0;
 for(U k=0;k<waves.size();k++){U cnt=0;for(U i=0;i<L;i++){bool b=waves[k][i]>>j&1;cnt+=b;U t=k*L+i+1;
 if(b&&o.on<0)o.on=t;if(!b&&o.off<0)o.off=t;}
 if(k<head)o.count+=cnt;else{cyclic+=cnt;if(k<head+rem)partial+=cnt;}}
 o.count+=rep*cyclic+partial;}
 s=q<boundary.size()?boundary[q]:boundary[mu+(q-mu)%period];
 for(U i=0;i<tail;i++){s=step(s,p[i]);for(int j=0;j<7;j++)r.o[j].add(q*L+i+1,s>>j&1);}r.state=s;return r;
}
int main(int argc,char**argv){std::ios::sync_with_stdio(false);std::cin.tie(nullptr);if(argc!=2)return 2;bool sequential=std::string(argv[1])=="seq";unsigned s,u;U n,k;
 while(std::cin>>s>>n>>k){if(!k||k>4096)return 2;std::vector<unsigned> p;for(U i=0;i<k;i++){std::cin>>u;p.push_back(u);}
 auto r=sequential?seq(s,n,p):hand(s,n,p);std::cout<<r.state;for(auto o:r.o)std::cout<<" "<<o.count<<" "<<o.on<<" "<<o.off;std::cout<<std::endl;}}
'''
def main():
    a=argparse.ArgumentParser();a.add_argument('--cases',type=int,default=64);a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    if not 1<=args.cases<=128:raise ValueError('cases')
    root=Path(__file__).resolve().parents[1];src=root/'examples/verified_transaction_queue.glyph';p=prepare(parse_compilation_model(src.read_text()),'step')
    assert p.alu is None
    st=_tree(p.cert['state_leaves']);it=_tree(p.cert['input_leaves']);paths=['.'.join(x) for x in p.cert['state_leaves']]
    rng=random.Random(1944);rows=[];ss=[]
    for i in range(args.cases):
        s=rng.randrange(128);n=100000000-i;L=7+i%13;pattern=[rng.randrange(4) for _ in range(L)]
        if i%5==0:pattern[rng.randrange(L)]|=4
        rows.append((s,n,L,*pattern));ss.append({'name':str(i),'ticks':n,'initial_state':unpack(st,s),'period':[{'ticks':1,'input':unpack(it,u)} for u in pattern],'assertions':[]})
    cfg={'format':PERIODIC_FORMAT,'observe':paths,'scenarios':ss};payload=''.join(' '.join(map(str,r))+'\n' for r in rows)
    with tempfile.TemporaryDirectory() as d:
        f=Path(d);(f/'x.cpp').write_text(CPP);(f/'config.json').write_text(json.dumps(cfg));t=time.perf_counter()
        subprocess.run(['g++','-O3','-std=c++20',str(f/'x.cpp'),'-o',str(f/'x')],check=True,capture_output=True);cpp_build=(time.perf_counter()-t)*1000
        cli=[];reference=None
        for k in range(3):
            out=f/f'out-{k}.json';t=time.perf_counter();subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(f/'config.json'),'--function','step','--output',str(out)],check=True,capture_output=True,cwd=root)
            wall=(time.perf_counter()-t)*1000;z=json.loads(out.read_text())
            flat=[]
            for row in z['scenarios']:
                r=[pack(st,row['last_state'])]
                for j in paths:
                    o=row['observations'][j];r.extend([o['count_true'],-1 if o['first_true'] is None else o['first_true'],-1 if o['first_false'] is None else o['first_false']])
                flat.append(' '.join(map(str,r)))
            raw='\n'.join(flat)+'\n'
            if reference is None:reference=raw
            if raw!=reference:raise RuntimeError('queue CLI mismatch')
            cli.append({'wall_ms':wall,'prepare_ms':z['prepare_ms'],'execution_ms':z['execution_ms'],'orbit_steps':z['boundary_orbit_steps']})
        print('glyph',cli,flush=True);times={}
        for mode in ('hand','seq'):
            t=time.perf_counter();r=subprocess.run([str(f/'x'),mode],input=payload,text=True,capture_output=True,check=True);times[mode]=(time.perf_counter()-t)*1000
            if r.stdout!=reference:
                for i,(a,b) in enumerate(zip(r.stdout.splitlines(),reference.splitlines())):
                    if a!=b:print('MISMATCH',mode,i,a,b,flush=True);break
                raise RuntimeError('independent queue C++ mismatch')
            print(mode,times[mode],flush=True)
    median=statistics.median(x['wall_ms'] for x in cli)
    out={'exact':True,'cases':len(rows),'ticks_range':[min(r[1] for r in rows),max(r[1] for r in rows)],'period_range':[min(r[2] for r in rows),max(r[2] for r in rows)],'observations':paths,'glyph_cold_ms':cli,'glyph_cold_median_ms':median,'cpp_compile_ms':cpp_build,'cpp_prebuilt_ms':times,'cold_vs_prebuilt_sequential':times['seq']/median,'cold_vs_prebuilt_hand':times['hand']/median,'source_partition':p.partition_certificate(),'scope':'nonarithmetic queue/service handshake virtual state transition, all seven bits, exact independent C++ assertions; not real I/O or general application'}
    args.output.write_text(json.dumps(out,indent=2)+'\n');print(out,flush=True)
if __name__=='__main__':main()
