"""Independent 24-bit nonlinear feedback register. Exact periodic observation
including nontrivial resets, held state, initial state and partial final period.
"""
import argparse,json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,_tree,pack
from glyph.verified_bit_periodic import PACKED_PERIODIC_FORMAT

BITS=(0,3,4,7,12,17,20,23)
CPP=r'''
#include <cstdint>
#include <iostream>
#include <array>
#include <vector>
#include <unordered_map>
#include <string>
using U=uint64_t;using W=uint32_t;
constexpr std::array<unsigned,8> obs{0,3,4,7,12,17,20,23};
struct Obs{U count=0;int64_t on=-1,off=-1;void add(U t,U b){count+=b;if(b&&on<0)on=t;if(!b&&off<0)off=t;}};
struct Result{W state;std::array<Obs,8> o;};
W step(W s,W u){if(u&2)return (u&4)?((u&8)?0xffffff:0x555555):0;if(!(u&1))return s;
 W b=((s>>23)^(s>>7))&1;b&=((s>>4)&1)|((u>>3)&1);return ((s<<1)&0xffffff)|b;}
Result start(W s){Result r{s,{}};for(unsigned j=0;j<obs.size();j++)r.o[j].add(0,(s>>obs[j])&1);return r;}
void tick(Result&r,U t,W u){r.state=step(r.state,u);for(unsigned j=0;j<obs.size();j++)r.o[j].add(t,(r.state>>obs[j])&1);}
Result seq(W s,U n,const std::vector<W>&p){auto r=start(s);U q=n/p.size(),tail=n%p.size(),t=0;
 for(U k=0;k<q;k++)for(auto u:p)tick(r,++t,u);
 for(U i=0;i<tail;i++)tick(r,++t,p[i]);return r;}
Result hand(W s,U n,const std::vector<W>&p){auto r=start(s);U L=p.size(),q=n/L,tail=n%L,t=0;
 std::unordered_map<W,U> seen;std::vector<Result> history;seen[s]=0;history.push_back(r);U stored=0;
 for(U k=0;k<q;k++){for(auto u:p)tick(r,++t,u);stored++;history.push_back(r);
 auto a=seen.find(r.state);if(a!=seen.end()){U mu=a->second,cyc=stored-mu,rem=(q-stored)%cyc,reps=(q-stored)/cyc;
 for(unsigned j=0;j<obs.size();j++)r.o[j].count+=reps*(history[stored].o[j].count-history[mu].o[j].count)+history[mu+rem].o[j].count-history[mu].o[j].count;
 r.state=history[mu+rem].state;break;}seen[r.state]=stored;}
 t=q*L;for(U i=0;i<tail;i++)tick(r,++t,p[i]);return r;}
int main(int argc,char**argv){if(argc!=2)return 2;std::string mode=argv[1];std::ios::sync_with_stdio(false);std::cin.tie(nullptr);
 U s,n,L,mask,u;
 while(std::cin>>s>>n>>L>>mask){std::vector<W>p;for(U i=0;i<L;i++){std::cin>>u;p.push_back(u);}
 auto r=mode=="seq"?seq(s,n,p):hand(s,n,p);
 std::cout<<r.state;for(auto a:r.o)std::cout<<" "<<a.count<<" "<<a.on<<" "<<a.off;std::cout<<"\n";}
}
'''
def main():
    a=argparse.ArgumentParser();a.add_argument('--cases',type=int,default=32);a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    root=Path(__file__).resolve().parents[1];src=root/'examples/verified_feedback_register24.glyph';p=prepare(parse_compilation_model(src.read_text()),'step');st=_tree(p.cert['state_leaves']);names=['.'.join(p.cert['state_leaves'][j]) for j in BITS]
    rng=random.Random(64021);rows=[];lines=[];mask=sum(1<<j for j in BITS)
    for i in range(args.cases):
        state=rng.getrandbits(24);n=100000000-i;L=11+i%17
        pat=[rng.choice((0,1,8,9)) for _ in range(L)];pat[rng.randrange(L)]=rng.choice((2,6,14))
        rows.append(dict(name=str(i),ticks=n,initial_state_bits=state,period=[dict(ticks=1,input_bits=u) for u in pat],assertions=[]));lines.append(' '.join(map(str,(state,n,L,mask,*pat))))
    cfg=dict(format=PACKED_PERIODIC_FORMAT,observe=names,scenarios=rows);payload='\n'.join(lines)+'\n'
    with tempfile.TemporaryDirectory() as d:
        f=Path(d);(f/'x.cpp').write_text(CPP);(f/'cfg.json').write_text(json.dumps(cfg,separators=(',',':')))
        t=time.perf_counter();subprocess.run(['g++','-O3','-std=c++20',str(f/'x.cpp'),'-o',str(f/'x')],check=True,capture_output=True);cb=(time.perf_counter()-t)*1000
        builds=[];cold={k:[] for k in ('auto','compiled')};ref=None
        for i in range(3):
            dest=f/f'build{i}';t=time.perf_counter()
            subprocess.run([sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--periodic','--output',str(dest),'--optimization','size'],check=True,capture_output=True,cwd=root);builds.append((time.perf_counter()-t)*1000)
            for mode in ('auto','compiled'):
                out=f/f'{mode}-{i}.json';t=time.perf_counter();subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(f/'cfg.json'),'--function','step','--output',str(out),'--bit-executor',mode],check=True,capture_output=True,cwd=root)
                wall=(time.perf_counter()-t)*1000;z=json.loads(out.read_text());actual=[]
                for q in z['scenarios']:
                    line=[pack(st,q['last_state'])]
                    for k in names:
                        o=q['observations'][k];line.extend((o['count_true'],-1 if o['first_true'] is None else o['first_true'],-1 if o['first_false'] is None else o['first_false']))
                    actual.append(' '.join(map(str,line)))
                actual='\n'.join(actual)+'\n'
                if ref is None:ref=actual
                assert ref==actual
                cold[mode].append(dict(wall_ms=wall,build_ms=z['build_ms'],execution_ms=z['execution_ms'],prepare_ms=z['prepare_ms']))
            print('cold',cold,flush=True)
        subprocess.run([sys.executable,'-m','glyph.verified_bit_compile_cli',str(src),'--function','step','--periodic','--output',str(dest),'--verify'],check=True,capture_output=True,cwd=root)
        times={k:[] for k in ('glyph','hand','seq')}
        for i in range(9):
            for mode in (('glyph','hand') if i%2==0 else ('hand','glyph')):
                cmd=[str(dest/'engine')] if mode=='glyph' else [str(f/'x'),mode];t=time.perf_counter()
                r=subprocess.run(cmd,input=payload,text=True,capture_output=True,check=True);times[mode].append((time.perf_counter()-t)*1000);assert r.stdout==ref
        t=time.perf_counter();r=subprocess.run([str(f/'x'),'seq'],input=payload,text=True,capture_output=True,check=True);times['seq'].append((time.perf_counter()-t)*1000);assert r.stdout==ref
        cert=json.loads((dest/'certificate.json').read_text())['native_plan']
    med={k:statistics.median(v) for k,v in times.items()};cmed={k:statistics.median(x['wall_ms'] for x in v) for k,v in cold.items()};build=statistics.median(builds)
    result=dict(exact=True,cases=len(rows),state_bits=24,input_bits=4,bdd_nodes=cert['shards'][0]['bdd_nodes'],cartesian_rows=1<<28,observed_bits=BITS,ticks_per_case=100000000,artifact_build_ms=builds,cpp_build_ms=cb,cold=cold,cold_medians_ms=cmed,run_ms=times,run_medians_ms=med,prebuilt_vs_seq=med['seq']/med['glyph'],build_vs_seq=med['seq']/(build+med['glyph']),cold_vs_seq={k:med['seq']/v for k,v in cmed.items()},hand_vs_native=med['hand']/med['glyph'])
    args.output.write_text(json.dumps(result,indent=2)+'\n');print(result,flush=True)
if __name__=='__main__':main()
