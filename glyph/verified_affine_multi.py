"""One native process for multiple independently certified affine blocks.
Each block retains its existing authenticated binary batch format and
exact generated observer; an ordered outer fingerprint binds the block
sequence. No cross-state dependency is inferred here.
"""
import hashlib,json,struct,tempfile,time,subprocess,shutil
from pathlib import Path
from .verified_affine_native import render,NATIVE_INCLUDES,encode_batch,decode_batch
from .verified_compile_cache import compile_native
MAX_BLOCKS=16
MAX_TOTAL=128*1024*1024
U=struct.Struct('<Q')
def identity(plans):
    if not 1<=len(plans)<=MAX_BLOCKS:raise ValueError('multi affine block budget')
    return hashlib.sha256(json.dumps({'protocol':'affine-multi-v1','blocks':[p.certificate() for p in plans]},sort_keys=True,separators=(',',':')).encode()).digest()

def render_multi(plans):
    fp=identity(plans)
    body=''.join(render(p,namespace=f'B{i}') for i,p in enumerate(plans))
    dispatch=''.join(f'case {i}:return B{i}::simulate_batch<FAST>(in);' for i in range(len(plans)))
    main=r'''
namespace Multi {
using U=uint64_t;
constexpr U COUNT=@COUNT@,MAX_TOTAL=@MAX@;
constexpr std::array<uint8_t,32> FP={{@FP@}};
U get(std::istream& in){U v=0;for(unsigned j=0;j<8;++j){int x=in.get();if(x==EOF)throw std::runtime_error("multi read");v|=U(x)<<(8*j);}return v;}
void put(std::ostream& out,U x){for(unsigned j=0;j<8;++j)out.put(char((x>>(8*j))&255));}
void header(std::istream& in){char magic[8];std::array<uint8_t,32> fp{};in.read(magic,8);in.read((char*)fp.data(),32);if(!in||memcmp(magic,"GLYAFMI1",8)||fp!=FP||get(in)!=COUNT)throw std::runtime_error("multi identity");}
template<bool FAST>std::string dispatch(U i,std::istream& in){switch(i){@DISPATCH@}throw std::runtime_error("multi block");}
template<bool FAST>int run(const char* input,const char* output){
 std::ifstream in(input,std::ios::binary);if(!in)throw std::runtime_error("multi input");header(in);
 std::ostringstream out(std::ios::binary|std::ios::out);out.write("GLYAFMO1",8);out.write((const char*)FP.data(),32);put(out,COUNT);
 U total=0,total_out=0;
 for(U i=0;i<COUNT;++i){U n=get(in);if(n<56||n>MAX_TOTAL-total)throw std::runtime_error("multi byte budget");total+=n;
  std::string a(size_t(n),'\0');in.read(a.data(),std::streamsize(n));if(!in)throw std::runtime_error("multi truncated");
  std::istringstream local(a,std::ios::binary|std::ios::in);auto result=dispatch<FAST>(i,local);
  if(result.size()>MAX_TOTAL-total_out)throw std::runtime_error("multi result budget");total_out+=result.size();put(out,result.size());out.write(result.data(),std::streamsize(result.size()));
 }
 if(in.peek()!=EOF)throw std::runtime_error("multi trailing");
 if(std::filesystem::exists(output))throw std::runtime_error("output exists");std::string tmp=std::string(output)+".partial."+std::to_string(getpid());
 if(std::filesystem::exists(tmp))throw std::runtime_error("partial exists");
 try{auto value=out.str();std::ofstream f(tmp,std::ios::binary);f.write(value.data(),std::streamsize(value.size()));f.flush();if(!f)throw std::runtime_error("write");f.close();std::filesystem::create_hard_link(tmp,output);std::filesystem::remove(tmp);}
 catch(...){std::filesystem::remove(tmp);throw;}return 0;
}}
int main(int argc,char**argv){try{if(argc!=4)throw std::runtime_error("multi INPUT OUTPUT jump|tick");std::string mode=argv[3];if(mode=="jump")return Multi::run<true>(argv[1],argv[2]);if(mode=="tick")return Multi::run<false>(argv[1],argv[2]);throw std::runtime_error("multi mode");}catch(const std::exception&e){std::cerr<<e.what()<<'\n';return 2;}}
'''
    return NATIVE_INCLUDES+body+main.replace('@COUNT@',str(len(plans))).replace('@MAX@',str(MAX_TOTAL)).replace('@FP@',','.join(map(str,fp))).replace('@DISPATCH@',dispatch)

def encode_multi(plans,blocks):
    fp=identity(plans)
    if len(blocks)!=len(plans):raise ValueError('multi block count')
    out=bytearray(b'GLYAFMI1'+fp+U.pack(len(plans)));total=0
    for p,items in zip(plans,blocks):
        data=encode_batch(p,[x[2] for x in items]);total+=len(data)
        if total>MAX_TOTAL:raise ValueError('multi byte budget')
        out.extend(U.pack(len(data)));out.extend(data)
    return bytes(out)
def decode_multi(plans,data,blocks):
    fp=identity(plans)
    if len(data)<48 or data[:40]!=b'GLYAFMO1'+fp or U.unpack_from(data,40)[0]!=len(plans) or len(blocks)!=len(plans):raise ValueError('multi result identity')
    pos=48;out=[];total=0
    for p,items in zip(plans,blocks):
        if pos+8>len(data):raise ValueError('multi result truncated')
        n=U.unpack_from(data,pos)[0];pos+=8;total+=n
        if n>len(data)-pos or total>MAX_TOTAL:raise ValueError('multi result budget')
        out.append(decode_batch(p,data[pos:pos+n],[s['ticks'] for _,s,_ in items]));pos+=n
    if pos!=len(data):raise ValueError('multi result trailing bytes')
    return out

class MultiAffineSession:
    def __init__(self,plans,cache_dir=None):
        self.plans=tuple(plans);self.fp=identity(self.plans);self._temp=tempfile.TemporaryDirectory(prefix='glyph-affine-multi-')
        self.root=Path(self._temp.name);self.exe=self.root/'sim'
        try:
            t=time.perf_counter();src=self.root/'sim.cpp';src.write_text(render_multi(self.plans))
            binary,self.cache_hit=compile_native(src,self.exe,cache_dir)
            if binary!=self.exe:shutil.copy2(binary,self.exe)
            self.build_ms=(time.perf_counter()-t)*1000
        except BaseException:self.close();raise
    def run_items(self,blocks,engine):
        if self._temp is None:raise ValueError('multi session closed')
        if engine not in ('auto','jump','tick'):raise ValueError('multi engine')
        started=time.perf_counter()
        with tempfile.TemporaryDirectory(dir=self.root) as d:
            r=Path(d);inp=r/'in';out=r/'out';payload=encode_multi(self.plans,blocks);inp.write_bytes(payload)
            subprocess.run([str(self.exe),str(inp),str(out),'tick' if engine=='tick' else 'jump'],capture_output=True,check=True,timeout=120)
            results=decode_multi(self.plans,out.read_bytes(),blocks)
        return results,time.perf_counter()-started,len(payload)
    def close(self):
        if self._temp is not None:self._temp.cleanup();self._temp=None
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()
