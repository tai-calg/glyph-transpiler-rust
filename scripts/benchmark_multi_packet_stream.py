#!/usr/bin/env python3
"""Pre-encoded distinct packets over a private length-framed local pipe.
Separates source/runtime readiness, producer/typed encoding and per request.
"""
import hashlib,json,statistics,struct,subprocess,sys,tempfile,time
from pathlib import Path
from benchmark_verified_multi_dense import CPP,config,decode,SOURCE,CONFIG
from benchmark_verified_joint_feedback import timed
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_multi_control import prepare_multi
from glyph.verified_multi_resident import MultiResidentSession,build
def main():
    cfg=json.loads(CONFIG.read_text());m=parse_compilation_model(SOURCE.read_text());p=prepare_multi(m,'step',cfg['components'],diagnostics='lanes')
    with tempfile.TemporaryDirectory() as d:
        q=Path(d);lib=q/'runtime.so';b,_=timed(lambda:build(lib));pin=hashlib.sha256(lib.read_bytes()).hexdigest()
        spec=q/'spec.json';spec.write_text(json.dumps({'components':cfg['components']}))
        c=q/'ref.cpp';c.write_text(CPP);exe=q/'ref';subprocess.run(['g++','-std=c++20','-O3',str(c),'-o',str(exe)],check=True,capture_output=True)
        s=MultiResidentSession(p,lib,runtime_sha256=pin)
        command=[sys.executable,'-m','glyph.verified_multi_packet_cli','stream',str(SOURCE),str(spec),'--function','step','--runtime',str(lib),'--runtime-sha256',pin]
        start=time.perf_counter();proc=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        def recv():
            head=proc.stdout.read(4);assert len(head)==4,head
            n=struct.unpack('<I',head)[0];return json.loads(proc.stdout.read(n))
        ready=recv();readiness=(time.perf_counter()-start)*1000;assert ready['format']=='glyph.multi-packet-stream-ready.v1'
        rows=[]
        try:
            cases=[(10000000+i*10000,100000+i*1000) for i in range(8)]+[(120000+i*1000,8+i%5) for i in range(8)]
            for i,(n,period) in enumerate(cases):
                sc=config(n,period)['scenarios']
                ordinary,x=timed(lambda:subprocess.run([str(exe),str(n),str(period)],check=True,capture_output=True,text=True));want=decode(x.stdout)
                encode,packet=timed(lambda:s.encoder.encode(sc))
                t=time.perf_counter();proc.stdin.write(struct.pack('<I',len(packet)));proc.stdin.write(packet);proc.stdin.flush();r=recv();stream=(time.perf_counter()-t)*1000
                assert r['format']=='glyph.multi-packet-stream-result.v1' and r['request']==i+1
                assert (r['scenarios'][0]['last_state'],r['scenarios'][0]['observations'])==want
                file=q/'packet.bin';file.write_bytes(packet);out=q/f'out-{i}.json'
                fresh,_=timed(lambda:subprocess.run([sys.executable,'-m','glyph.verified_multi_packet_cli','run',str(SOURCE),str(spec),'--function','step','--runtime',str(lib),'--runtime-sha256',pin,'--packet',str(file),'--output',str(out)],check=True,capture_output=True))
                a=json.loads(out.read_text());assert (a['scenarios'][0]['last_state'],a['scenarios'][0]['observations'])==want
                rows.append(dict(ticks=n,events=len(sc[0]['events']),packet_bytes=len(packet),ordinary_cpp_ms=ordinary,producer_encode_ms=encode,roundtrip_stream_ms=stream,fresh_cli_ms=fresh,native_ms=r['native_execution_ms'],work=r['resident_work']))
        finally:proc.stdin.close();proc.wait(timeout=20);assert proc.returncode==0,proc.stderr.read()
        med={}
        for key,group in [('sparse',rows[:8]),('dense',rows[8:])]:
            med[key]={k:statistics.median(x[k] for x in group) for k in ('ordinary_cpp_ms','producer_encode_ms','roundtrip_stream_ms','fresh_cli_ms','native_ms')}
        print(json.dumps(dict(exact=True,initial_runtime_build_ms=b,ready_wall_ms=readiness,ready=ready,median_ms=med,rows=rows),indent=2))
if __name__=='__main__':main()
