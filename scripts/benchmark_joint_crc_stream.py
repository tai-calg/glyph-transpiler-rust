"""CRC32 with arbitrary held data byte and nonlinear marker: fair table-CRC baseline."""
import argparse,json,statistics,subprocess,tempfile,time
from pathlib import Path
from scripts.benchmark_affine_zero_stream import CODE as BASE
from glyph.verified_bit_trace_composed_cli import main as compile_trace
old='''static inline uint32_t step(uint32_t x){return (x<<1)|((x>>31^x>>21^x>>1^x)&1);}
static uint32_t D[27][4][256];
static uint32_t apply(unsigned k,uint32_t x){return D[k][0][x&255]^D[k][1][x>>8&255]^D[k][2][x>>16&255]^D[k][3][x>>24];}
static void prepare(){for(unsigned j=0;j<4;j++)for(unsigned x=0;x<256;x++)D[0][j][x]=step(x<<(8*j));for(unsigned k=1;k<27;k++)for(unsigned j=0;j<4;j++)for(unsigned x=0;x<256;x++)D[k][j][x]=apply(k-1,D[k-1][j][x]);}'''
new='''static uint32_t CRC[256],D[27][5][256];
static inline uint32_t step(uint32_t x,uint8_t b){return (x>>8)^CRC[(x^b)&255];}
static uint32_t apply(unsigned k,uint32_t x,uint8_t b){return D[k][0][x&255]^D[k][1][x>>8&255]^D[k][2][x>>16&255]^D[k][3][x>>24]^D[k][4][b];}
static void prepare(){for(unsigned b=0;b<256;b++){uint32_t x=b;for(int i=0;i<8;i++)x=(x>>1)^(-(x&1)&0xedb88320u);CRC[b]=x;}
 for(unsigned j=0;j<5;j++)for(unsigned x=0;x<256;x++)D[0][j][x]=j<4?step(x<<(8*j),0):step(0,x);
 for(unsigned k=1;k<27;k++)for(unsigned j=0;j<5;j++)for(unsigned x=0;x<256;x++)D[k][j][x]=apply(k-1,D[k-1][j][x],j==4?x:0);}'''
assert old in BASE
CODE=BASE.replace(old,new).replace('p=u&&(x==TARGET);x=step(x);','p=(u&256)&&(x==TARGET);x=step(x,u&255);').replace('if(u||n<32)','if((u&256)||n<32)').replace('x=apply(k,x);','x=apply(k,x,u&255);').replace('UINT64_MAX/255*u','UINT64_MAX/65535*u').replace('a.size()-i>=8','a.size()-i>=4').replace('i+=8;}while','i+=4;}while').replace('s.runs.push_back({1,1})','s.runs.push_back({1,256})').replace('s.runs.push_back({n,u});left-=n;', 'u=(u<<8)|(g()&255);s.runs.push_back({n,u});left-=n;').replace('(decltype(run[j]))','(decltype(&glyph_wide_trace_runs))').replace('(decltype(raw[j]))','(decltype(&glyph_wide_trace_samples))')
def run(out):
    src=Path(__file__).resolve().parents[1]/'examples/verified_gated_crc32_byte.glyph'
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp);cold={}
        for name,flag in [('direct','--direct-stream'),('auto','--auto-stream')]:
            d=root/name;t=time.perf_counter();assert compile_trace([str(src),'--function','step','--pulse','p','--project-field','b0',flag,'--output',str(d)])==0;cold[name]=(time.perf_counter()-t)*1000
        (root/'bench.cpp').write_text(CODE);subprocess.run(['c++','-std=c++17','-O3','-I',str(root/'auto'),str(root/'bench.cpp'),'-o',str(root/'bench'),'-ldl'],check=True)
        raw=subprocess.run([str(root/'bench'),str(root/'direct/trace.so'),str(root/'auto/trace.so')],check=True,text=True,capture_output=True,timeout=300).stdout;print(raw,flush=True)
        modes=['tick_table_crc_cpp','hand_byte_table_gf2_cpp','direct_proved_step','auto_joint_affine'];names=['packed_long','packed_changing','raw_sparse','raw_dense','raw_mixed'];rows={};build=None
        for l in raw.splitlines():
            a=l.split()
            if a[0]=='table_build':build=float(a[1]);continue
            name=names[int(a[1])]
            if a[0]=='workload':rows[name]=dict(cases=int(a[3]),ticks=int(a[5]),runs=int(a[7]),events=int(a[9]),samples={m:[] for m in modes})
            else:rows[name]['samples'][modes[int(a[2])]].append(float(a[3]))
        for row in rows.values():row['median_ms']={m:statistics.median(v) for m,v in row['samples'].items()}
        out.write_text(json.dumps(dict(cold_build_ms=cold,hand_build_ms=build,exact=True,workloads=rows),indent=2)+'\n')
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--output',type=Path,required=True);run(a.parse_args().output)
