#!/usr/bin/env python3
"""Dense-event stress comparison; all same observations, independent packed C++."""
import copy,json,statistics,subprocess,tempfile,time,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from benchmark_verified_coupled import CPP,decode,SOURCE,CONFIG,timed
from glyph.compilation import CompilationPipeline
from glyph.verified_coupled import prepare_coupled,run_coupled
from glyph.verified_coupled_native import CoupledNativeSession
DENSE_CPP=CPP[:CPP.index('int main(')]+r'''
int main(){
 unsigned ph=0;bool g=false;U z=C|1|(1ULL<<31);Obs o;
 constexpr U H=100000;
 for(U t=0;t<=H;++t){o.ctrl(ph,g,t);o.data(z,t);if(t==H)break;
   U block=t/10;bool inj=block%2,hold=block%5==2,reset=block%13==0,data_reset=block%17==0;
   if(data_reset)z=C;else if(g)z=advance(z,inj);
   if(reset){ph=0;g=false;}else if(!hold){ph=(ph==0||ph==2)?1:2;g=ph==1;}
 }o.print(ph,g,z);
}
'''
def input_(block):return {'control':{'reset':block%13==0,'hold':block%5==2},'data':{'reset':block%17==0,'inject':bool(block%2)}}
def main():
    cfg=json.loads(CONFIG.read_text());s=copy.deepcopy(cfg['scenarios'][0]);s['ticks']=100_000;s['initial_input']=input_(0);s['events']=[{'tick':i*10,'set':input_(i)} for i in range(1,10000)];s['assertions']={'control':[],'data':[]};cfg['scenarios']=[s]
    plan=prepare_coupled(CompilationPipeline().compile_text(SOURCE.read_text()).model,'step',cfg['components'])
    with tempfile.TemporaryDirectory() as d:
        p=Path(d);cpp=p/'dense.cpp';exe=p/'dense';cpp.write_text(DENSE_CPP)
        b,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cpp),'-o',str(exe)],capture_output=True,check=True))
        tick=[];glyph=[];diagnostics=[]
        for _ in range(3):
            ms,r=timed(lambda:subprocess.run([str(exe)],capture_output=True,text=True,check=True));want=decode(r.stdout);tick.append(ms)
            ms,r=timed(lambda:run_coupled(plan,cfg));got=r['scenarios'][0];assert (got['last_state'],got['observations'])==want;glyph.append(ms);diagnostics.append(got['diagnostic'])
        build_native,session=timed(lambda:CoupledNativeSession(plan));native=[];prepared=[]
        with session:
            items=[(s['initial_state'],s['initial_input'],s['ticks'],[(e['tick'],e['set']) for e in s['events']])]
            prep_ms,packet=timed(lambda:session.prepare_scenarios(cfg['scenarios']));packet_bytes=len(packet.payload)
            for _ in range(3):
                ms,r=timed(lambda:run_coupled(plan,cfg,native=session));got=r['scenarios'][0];assert (got['last_state'],got['observations'])==want;native.append(ms)
                ms,rows=timed(lambda:session.run_prepared(packet));assert (rows[0]['last_state'],rows[0]['observations'])==want;prepared.append(ms)
        print(json.dumps({'native_build_ms':build_native,'prepared_packet_ms':prep_ms,'prepared_packet_bytes':packet_bytes,'prepared_native_ms':prepared,'prepared_median_speedup':statistics.median(tick)/statistics.median(prepared),'native_session_ms':native,'native_median_speedup':statistics.median(tick)/statistics.median(native),'exact':True,'ticks':100000,'events':9999,'cpp_compile_ms':b,'cpp_tick_process_ms':tick,'glyph_session_ms':glyph,'median_speedup':statistics.median(tick)/statistics.median(glyph),'diagnostics':diagnostics},indent=2))
if __name__=='__main__':main()
