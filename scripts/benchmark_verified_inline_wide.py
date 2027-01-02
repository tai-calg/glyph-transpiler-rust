"""Compare certified interpreter vs direct native Shannon step, same source.
No claimed universal superiority: both sparse actual orbit and dense short spans."""
import argparse,json,random,statistics,subprocess,tempfile,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare
from glyph.verified_bit_hybrid_compiled import compile_plan
from glyph.verified_bit_hybrid_events import render_events
from scripts.benchmark_verified_wide_orbit import CPP,BITS

EVENT_CPP=CPP.split('int main(int argc')[0]+r'''
int main(int argc,char**argv){if(argc!=2)return 2;std::string mode=argv[1];std::ios::sync_with_stdio(false);std::cin.tie(nullptr);U s,u,n,ne,mask;
 while(std::cin>>s>>u>>n>>ne>>mask){auto r=start(s);U origin=0;
 auto span=[&](U end){U len=end-origin;if(!len)return;
  auto z=mode=="seq"||len<16?seq(r.state,len,std::vector<W>{W(u)}):hand(r.state,len,std::vector<W>{W(u)});
  for(unsigned j=0;j<obs.size();j++){auto a=z.o[j];r.o[j].count+=a.count-((r.state>>obs[j])&1);
   if(r.o[j].on<0&&a.on>=0)r.o[j].on=origin+a.on;if(r.o[j].off<0&&a.off>=0)r.o[j].off=origin+a.off;}
  r.state=z.state;origin=end;};
 for(U i=0;i<ne;i++){U tick,v;std::cin>>tick>>v;span(tick);u=v;}span(n);
 std::cout<<r.state;for(auto a:r.o)std::cout<<" "<<a.count<<" "<<a.on<<" "<<a.off;std::cout<<"\n";}
}
'''

def payload(profile):
    r=random.Random(65041);lines=[];mask=sum(1<<j for j in BITS)
    for i in range(8):
        s=r.getrandbits(24);n=128000 if profile=='sparse' else 20000;span=1000 if profile=='sparse' else 4
        u=1;events=[]
        for j,t in enumerate(range(span,n,span)):
            # Force genuinely changing mode; active nonlinear feedback and
            # occasional held/reset states, not a constant output benchmark.
            v=(9 if u==1 else 1) if j%31 else r.choice((0,2,6,14))
            if v==u:v^=8
            events.extend((t,v));u=v
        lines.append(' '.join(map(str,(s,1,n,len(events)//2,mask,*events))))
    return '\n'.join(lines)+'\n'

def main():
    a=argparse.ArgumentParser();a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    p=prepare(parse_compilation_model(Path('examples/verified_feedback_register24.glyph').read_text()),'step')
    results={}
    with tempfile.TemporaryDirectory() as d:
        f=Path(d);(f/'x.cpp').write_text(EVENT_CPP);subprocess.run(['g++','-O3','-std=c++20',str(f/'x.cpp'),'-o',str(f/'x')],check=True,capture_output=True)
        builds={}
        for mode in ('interpreter','inline'):
            plan=compile_plan(p,mode='events',wide_orbits=True,short_spans=True,wide_inline=mode=='inline')
            c=render_events(p,plan);(f/(mode+'.c')).write_text(c);t=time.perf_counter()
            subprocess.run(['cc','-std=c11','-O3','-DGLYPH_EXEC_MAIN',str(f/(mode+'.c')),'-o',str(f/mode)],check=True,capture_output=True)
            builds[mode]=dict(build_ms=(time.perf_counter()-t)*1000,c_bytes=len(c),binary_bytes=(f/mode).stat().st_size)
        for profile in ('sparse','dense'):
            inp=payload(profile);times={k:[] for k in ('interpreter','inline','seq','hand')};expected=None;modes=tuple(times)
            for i in range(7):
                for mode in modes[i%len(modes):]+modes[:i%len(modes)]:
                    cmd=[str(f/mode)] if mode in ('interpreter','inline') else [str(f/'x'),mode]
                    t=time.perf_counter();out=subprocess.run(cmd,input=inp,text=True,capture_output=True,check=True).stdout
                    times[mode].append((time.perf_counter()-t)*1000)
                    if expected is None:expected=out
                    assert expected==out
            med={k:statistics.median(v) for k,v in times.items()}
            results[profile]=dict(cases=8,times_ms=times,medians_ms=med,inline_vs_interpreter=med['interpreter']/med['inline'],inline_vs_seq=med['seq']/med['inline'],inline_vs_hand=med['hand']/med['inline'])
            print(profile,results[profile],flush=True)
    args.output.write_text(json.dumps(dict(exact=True,builds=builds,profiles=results),indent=2)+'\n')
if __name__=='__main__':main()
