#!/usr/bin/env python3
"""Full warm/cold comparison for unchanged multi-control source.
C++ and Rust generate the same held input in-process (favorable to baselines).
Glyph reads source/scenario, proves, loads preinstalled runtime, validates
all typed inputs, checks assertions and serializes full contract output.
"""
import json,statistics,subprocess,tempfile,time,os,shutil
from pathlib import Path
from benchmark_verified_multi_control import CPP,decode,SOURCE,CONFIG
from benchmark_verified_joint_feedback import timed
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_multi_control import prepare_multi,MultiAutoSession
from glyph.verified_multi_resident import build
RUST=r'''
const MASK:u64=(1u64<<63)-1;
#[derive(Clone,Copy)]struct Count{n:u64,first:i64}
impl Count{fn new()->Self{Self{n:0,first:-1}} fn add(&mut self,t:u64){self.n+=1;if self.first<0{self.first=t as i64}}}
struct Obs{a:[Count;2],ag:[Count;2],b:[Count;3],bg:[Count;2],q:[[i64;2];2]}
impl Obs{
fn new()->Self{Self{a:[Count::new();2],ag:[Count::new();2],b:[Count::new();3],bg:[Count::new();2],q:[[-1;2];2]}}
fn sample(&mut self,a:usize,b:usize,z:u64,t:u64){self.a[a].add(t);self.ag[(a==1) as usize].add(t);self.b[b].add(t);self.bg[(b==1) as usize].add(t);for (i,h) in [z&1!=0,z>>62&1==0].iter().enumerate(){let j=(!*h) as usize;if self.q[i][j]<0{self.q[i][j]=t as i64;}}}
fn print(&self,a:usize,b:usize,z:u64){print!("{} {} {} ",a,b,z);for x in self.a.iter().chain(self.ag.iter()).chain(self.b.iter()).chain(self.bg.iter()){print!("{} {} ",x.n,x.first)}for q in self.q{print!("{} {} ",q[0],q[1])}println!()}
}
fn run(sc:bool){let(mut a,mut b,mut z)=(0usize,0usize,1u64);let mut o=Obs::new();o.sample(a,b,z,0);for t in 0..100_000_000u64{let inj=sc&&t>=1003;let hold=sc&&t>=50_000_003;if a==1{z=(z>>1)|(((z^(z>>31)^((inj^(b==1)) as u64))&1)<<62)&MASK;}if !hold{a=(a+1)%2;b=(b+1)%3;}o.sample(a,b,z,t+1);}o.print(a,b,z)}
fn main(){run(false);run(true)}
'''
def main():
    rc=shutil.which('rustc');assert rc,'rustc required'
    with tempfile.TemporaryDirectory() as d:
        q=Path(d);cpp=q/'ref.cpp';cpp.write_text(CPP);rs=q/'ref.rs';rs.write_text(RUST);ce=q/'cpp';re=q/'rust';lib=q/'resident.so'
        cb,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cpp),'-o',str(ce)],check=True,capture_output=True))
        rb,_=timed(lambda:subprocess.run([rc,'-O',str(rs),'-o',str(re)],check=True,capture_output=True))
        build_ms,_=timed(lambda:build(lib))
        raw={k:[] for k in ('cpp','rust','hand_cpp','glyph_full','glyph_source_proof','glyph_load','glyph_execute','glyph_warm')};expected=None
        for rep in range(5):
            for k,cmd in [('cpp',[str(ce)]),('rust',[str(re)]),('hand_cpp',[str(ce),'hand'])]:
                ms,v=timed(lambda:subprocess.run(cmd,check=True,capture_output=True,text=True))
                x=list(map(decode,v.stdout.splitlines()))
                if expected is None:expected=x
                else:assert x==expected
                raw[k].append(ms)
            begin=time.perf_counter();source=SOURCE.read_text();cfg=json.loads(CONFIG.read_text())
            p=prepare_multi(parse_compilation_model(source),'step',cfg['components'],diagnostics='lanes')
            raw['glyph_source_proof'].append((time.perf_counter()-begin)*1000)
            with MultiAutoSession(p,executor='auto',resident_binary=lib) as session:
                r=session.run(cfg);assert r['all_pass'] and [(x['last_state'],x['observations']) for x in r['scenarios']]==expected
                assert r['selected_executor']=='resident-cycle'
                out=json.dumps(r,separators=(',',':')).encode();raw['glyph_full'].append((time.perf_counter()-begin)*1000)
                raw['glyph_load'].append(r['resident_plan_load_ms']);raw['glyph_execute'].append(r['native_execution_ms'])
                ms,w=timed(lambda:session.run(cfg));assert [(x['last_state'],x['observations']) for x in w['scenarios']]==expected;raw['glyph_warm'].append(ms)
        med={k:statistics.median(v) for k,v in raw.items()}
        print(json.dumps(dict(exact=True,workload='unchanged 2 finite roots, 63-bit affine data, 200M ticks, 2 input events, all finite counts/first and affine first query witnesses',cpp_compile_ms=cb,rust_compile_ms=rb,shared_runtime_initial_build_ms=build_ms,scenario_json_bytes=CONFIG.stat().st_size,packed_bytes=r['packet_bytes'],output_json_bytes=len(out),median_ms=med,raw_ms=raw,speedup_full_cpp=med['cpp']/med['glyph_full'],speedup_full_rust=med['rust']/med['glyph_full']),indent=2))
if __name__=='__main__':main()
