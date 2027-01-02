"""Explicit mixed periodic/irregular block workload, independent C++ baselines."""
import argparse,json,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,_tree,pack
from glyph.verified_bit_blocks import FORMAT
from scripts.benchmark_verified_hybrid_periodic import cpp_source,BITS
from scripts.benchmark_verified_hybrid_events import cpp as event_cpp

def cpp():
    period=cpp_source().split('int main(int argc')[0]
    events=event_cpp().split('struct Event{U t,u;};')[1].split('int main(int argc')[0]
    return period+'struct Event{U t,u;};'+events+r'''
int main(int argc,char**argv){
 std::ios::sync_with_stdio(false);std::cin.tie(nullptr);if(argc!=2)return 2;
 std::string mode=argv[1];U s,nb;while(std::cin>>s>>nb){
 auto r=start(s);U origin=0;
 for(U k=0;k<nb;k++){
 U kind,n,num,u;std::cin>>kind>>n>>num;Mixed z;
 if(kind==0){std::cin>>u;std::vector<Event> es;for(U i=0;i<num;i++){Event e;std::cin>>e.t>>e.u;es.push_back(e);}
 z=mode=="fused"?fused(r.state,u,n,es):split(r.state,u,n,es,mode=="hand");
 }else{std::vector<Phase> p;for(U i=0;i<num;i++){std::cin>>u;p.push_back({{delta(u),u>>34&1},unsigned(u>>35&7),unsigned(u>>38&7)});}
 z=mode=="fused"?fused(r.state,n,p):split(r.state,n,p,mode=="hand");}
 for(int j=0;j<20;j++){auto o=z.o[j];append(r.o[j],origin,r.state>>OBS[j]&1,o.count,o.on,o.off);}
 r.state=z.state;origin+=n;}
 std::cout<<r.state;for(auto o:r.o)std::cout<<" "<<o.count<<" "<<o.on<<" "<<o.off;std::cout<<"\n";}
}
'''
def main():
    a=argparse.ArgumentParser();a.add_argument('--cases',type=int,default=16);a.add_argument('--ticks',type=int,default=100000000);a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    root=Path(__file__).resolve().parents[1];src=root/'examples/verified_mixed_alu_queue.glyph';p=prepare(parse_compilation_model(src.read_text()),'step')
    st=_tree(p.cert['state_leaves']);names=['.'.join(p.cert['state_leaves'][j]) for j in BITS];rng=random.Random(6204);rows=[];payload=[]
    for i in range(args.cases):
        s=rng.getrandbits(47);b=[];line=[s,4];n=args.ticks-i
        for j,m in enumerate((n//4,n//3,n//5,n-n//4-n//3-n//5)):
            if j%2==0:
                u=[rng.getrandbits(41) for _ in range(7+i%5+j)]
                b.append(dict(kind='periodic',ticks=m,period=[dict(ticks=1,input_bits=v) for v in u]));line.extend((1,m,len(u),*u))
            else:
                u=rng.getrandbits(41);es=[[t,rng.getrandbits(41)] for t in sorted(rng.sample(range(1,m),9+i%5))]
                b.append(dict(kind='events',ticks=m,initial_input_bits=u,events=es));line.extend((0,m,len(es),u,*(v for e in es for v in e)))
        rows.append(dict(name=str(i),initial_state_bits=s,blocks=b,assertions=[]));payload.append(' '.join(map(str,line)))
    payload='\n'.join(payload)+'\n';cfg={'format':FORMAT,'observe':names,'scenarios':rows}
    with tempfile.TemporaryDirectory() as d:
        f=Path(d);(f/'x.cpp').write_text(cpp());(f/'cfg.json').write_text(json.dumps(cfg,separators=(',',':')))
        t=time.perf_counter();subprocess.run(['g++','-O3','-std=c++20',str(f/'x.cpp'),'-o',str(f/'x')],check=True,capture_output=True);cb=(time.perf_counter()-t)*1000
        cold={k:[] for k in ('auto','compiled')};ref=None
        for i in range(3):
            for mode in ('auto','compiled') if i%2==0 else ('compiled','auto'):
                out=f/f'{mode}-{i}.json';t=time.perf_counter()
                subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(src),str(f/'cfg.json'),'--function','step','--output',str(out),'--bit-executor',mode],check=True,capture_output=True,cwd=root)
                wall=(time.perf_counter()-t)*1000;z=json.loads(out.read_text());actual=[]
                for r in z['scenarios']:
                    v=[pack(st,r['last_state'])]
                    for k in names:
                        o=r['observations'][k];v.extend((o['count_true'],-1 if o['first_true'] is None else o['first_true'],-1 if o['first_false'] is None else o['first_false']))
                    actual.append(' '.join(map(str,v)))
                actual='\n'.join(actual)+'\n'
                if ref is None:ref=actual
                assert actual==ref
                cold[mode].append(dict(wall_ms=wall,prepare_ms=z['prepare_ms'],build_ms=z['build_ms'],execution_ms=z['execution_ms'],native_work_upper_bound=z['native_work_upper_bound']))
            print('cold',cold,flush=True)
        times={k:[] for k in ('hand','split','fused')}
        for mode in ('hand',)*9+('split','fused'):
            t=time.perf_counter();r=subprocess.run([str(f/'x'),mode],input=payload,text=True,capture_output=True,check=True);times[mode].append((time.perf_counter()-t)*1000)
            assert r.stdout==ref
            print(mode,times[mode][-1],flush=True)
        size=(f/'cfg.json').stat().st_size
    med={k:statistics.median(v) for k,v in times.items()};cmed={k:statistics.median(v['wall_ms'] for v in vals) for k,vals in cold.items()};seq=min(med['split'],med['fused'])
    result=dict(exact=True,cases=len(rows),blocks=4*len(rows),ticks_per_case=args.ticks,observations=len(BITS),json_bytes=size,cpp_build_ms=cb,cpp_ms=times,cpp_median_ms=med,cold=cold,cold_median_ms=cmed,cold_vs_fastest_seq={k:seq/v for k,v in cmed.items()})
    args.output.write_text(json.dumps(result,indent=2)+'\n');print(result,flush=True)
if __name__=='__main__':main()
