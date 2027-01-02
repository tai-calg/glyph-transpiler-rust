#!/usr/bin/env python3
"""Independent C++ producer from published region schema; direct stream."""
import hashlib,json,statistics,struct,subprocess,sys,tempfile,time
from pathlib import Path
from benchmark_verified_region import CPP
from benchmark_verified_joint_feedback import timed
from glyph.verified_pure_island import prepare_region_island
from glyph.verified_region_native import decode,fingerprint
from glyph.verified_region_resident import build,RegionResidentSession
from glyph.verified_region_packet_cli import schema
from glyph.verified_region_packet import RegionInputEncoder
def main():
    root=Path(__file__).resolve().parents[1]
    source='system CounterService\n  entry cycle\n  sink actuate\n\n'+(root/'examples/verified_drift_work_pause.glyph').read_text()+'''
*Receipt(state:State)
!actuate(s:State):Receipt
>cycle(s:State,x:Input):Receipt=actuate(step(s,x))
*Monitor(ready:B)
?ready(*Monitor)=@A ready
'''
    i,p,cert=prepare_region_island(source,'step');sch=schema(p,i.certificate)
    weights={f['name']:f['stride'] for f in sch['input_fields']}
    # This producer uses only the published input field strides, ordinal
    # mode, explicit zero counters, and documented packet layout.
    code=r'''
#include <iostream>
#include <cstdint>
#include <string>
using U=uint64_t;
constexpr uint8_t FP[32]={@FP@};
template<class T>void put(T v){for(size_t j=0;j<sizeof(T);j++)std::cout.put(char((v>>(8*j))&255));}
int main(int argc,char**argv){
 U ticks=std::stoull(argv[1]),events=std::stoull(argv[2]);
 std::cout.write("GLYMREG1",8);std::cout.write((const char*)FP,32);put(ticks);put(events);
 put(uint16_t(@IDLE@));put(uint16_t(@START@+@ENABLE@));@COUNTERS@
 for(U j=0;j<events;j++){put(j*ticks/events);put(uint16_t((j%17==0)*@RESET@+(j&1)*@START@+(j%3!=0)*@ENABLE@));}
 return !std::cout;
}
'''.replace('@FP@',','.join(map(str,bytes.fromhex(sch['fingerprint_hex'])))).replace('@IDLE@',str(sch['mode_order'].index('Idle'))).replace('@START@',str(weights['start'])).replace('@ENABLE@',str(weights['enable'])).replace('@RESET@',str(weights['reset'])).replace('@COUNTERS@','put(U(0));'*len(sch['counter_fields']))
    with tempfile.TemporaryDirectory() as d:
        d=Path(d);src=d/'whole.glyph';src.write_text(source);proof=d/'proof.json';proof.write_text(json.dumps(cert))
        lib=d/'runtime.so';build_ms,_=timed(lambda:build(lib));pin=hashlib.sha256(lib.read_bytes()).hexdigest()
        cf=d/'producer.cpp';cf.write_text(code);ce=d/'producer';rf=d/'ref.cpp';rf.write_text(CPP.replace('@FP@',','.join(map(str,fingerprint(p)))));re=d/'ref'
        for f,exe in [(cf,ce),(rf,re)]:subprocess.run(['g++','-std=c++20','-O3',str(f),'-o',str(exe)],check=True,capture_output=True)
        base=[sys.executable,'-m','glyph.verified_region_packet_cli'];common=[str(src),'--function','step','--pure-island','--island-certificate',str(proof),'--runtime',str(lib),'--runtime-sha256',pin]
        t=time.perf_counter();proc=subprocess.Popen(base+['stream']+common,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        def recv():
            h=proc.stdout.read(4);assert len(h)==4
            n=struct.unpack('<I',h)[0];return json.loads(proc.stdout.read(n))
        ready=recv();ready_ms=(time.perf_counter()-t)*1000;assert ready['format']=='glyph.region-stream.ready.v1'
        rows=[];enc=RegionInputEncoder(p)
        try:
            for ticks,count in ((100_000_000,12),(100_000_000,1000),(1_000_000,100_000)):
                initial={'reset':False,'start':True,'enable':True};patches=[{'tick':j*ticks//count,'set':dict(reset=j%17==0,start=bool(j&1),enable=j%3!=0)} for j in range(count)]
                config={'format':'glyph.verified-region.scenarios.v1','scenarios':[dict(name='test',ticks=ticks,initial_state={'mode':'Idle','total':0,'phase':0},initial_input=initial,events=patches,assertions=[])]}
                gold=enc.encode_patches('Idle',{'total':0,'phase':0},initial,ticks,patches)
                times={k:[] for k in ('producer','typed_encode','stream','fresh_cli','ordinary_cpp')}
                for j in range(5):
                    ms,r=timed(lambda:subprocess.run([str(ce),str(ticks),str(count)],check=True,capture_output=True));packet=r.stdout;assert packet==gold;times['producer'].append(ms)
                    ms,b=timed(lambda:enc.encode_patches('Idle',{'total':0,'phase':0},initial,ticks,patches));assert b==packet;times['typed_encode'].append(ms)
                    inp=d/'packet';inp.write_bytes(packet);out=d/'refout'
                    ms,_=timed(lambda:subprocess.run([str(re),str(inp),str(out),'tick'],check=True,capture_output=True));want=decode(p,out.read_bytes(),ticks);out.unlink();times['ordinary_cpp'].append(ms)
                    t=time.perf_counter();proc.stdin.write(struct.pack('<I',len(packet)));proc.stdin.write(packet);proc.stdin.flush();r=recv();times['stream'].append((time.perf_counter()-t)*1000)
                    assert r['format']=='glyph.region-stream.result.v1'
                    assert {k:r['scenarios'][0][k] for k in want}==want
                    out=d/'fresh.json';ms,_=timed(lambda:subprocess.run(base+['run']+common+['--packet',str(inp),'--output',str(out)],check=True,capture_output=True));times['fresh_cli'].append(ms)
                    observed=json.loads(out.read_text())['scenarios'][0];assert {k:observed[k] for k in want}==want;out.unlink()
                rows.append(dict(ticks=ticks,events=count,packet_bytes=len(gold),json_bytes=len(json.dumps(config,separators=(',',':')).encode()),median_ms={k:statistics.median(v) for k,v in times.items()},raw_ms=times))
        finally:proc.stdin.close();proc.wait(timeout=20);assert proc.returncode==0,proc.stderr.read()
        print(json.dumps(dict(exact=True,scope='pure region state only, independent producer and ordinary C++ aggregate results',initial_build_ms=build_ms,ready_ms=ready_ms,ready=ready,results=rows),indent=2))
if __name__=='__main__':main()
