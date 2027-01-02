"""Run a linked freestanding 32-bit x86 ELF without libc or native Python.
The support helpers are validation-only, not a user runtime dependency.
No cross-board or MCU performance claim.
"""
import argparse,errno,json,random,shutil,subprocess,tempfile,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,pack
from glyph.verified_bit_blocks import FORMAT,run_blocks,parse_blocks
from glyph.verified_bit_block_compile_cli import render_bundle

RUNTIME=r'''
#include <stdint.h>
/* Standalone validation helpers for GCC's i386 64-bit integer ABI. */
uint64_t __udivmoddi4(uint64_t n,uint64_t d,uint64_t*rem){
 uint64_t q=0,r=0;
 if(!d)__builtin_trap();
 for(int i=63;i>=0;i--){
  unsigned carry=(unsigned)(r>>63);r=(r<<1)|((n>>i)&1);
  if(carry||r>=d){r-=d;q|=UINT64_C(1)<<i;}
 }
 if(rem)*rem=r;return q;
}
uint64_t __udivdi3(uint64_t n,uint64_t d){return __udivmoddi4(n,d,0);}
uint64_t __umoddi3(uint64_t n,uint64_t d){uint64_t r;__udivmoddi4(n,d,&r);return r;}
int __ctzdi2(uint64_t x){if(!x)return 64;int i=0;while(!(x&1)){i++;x>>=1;}return i;}
'''
def cases(p,name):
    sw,iw=p.cert['state_width'],p.cert['input_width'];rng=random.Random(7112)
    rows=[]
    for i in range(9):
        u=2 if 'feedback' in name else rng.getrandbits(iw)
        v=u if 'feedback' in name else rng.getrandbits(iw)
        n=100000000-i if i<4 else rng.randrange(1,1111)
        # Feedback load phase causes short exact orbit; other families may
        # have arbitrary arithmetic phases, including max-width state.
        blocks=[dict(kind='periodic',ticks=n//2,period=[dict(ticks=2,input_bits=u),dict(ticks=1,input_bits=v)]),dict(kind='events',ticks=n-n//2,initial_input_bits=v,events=[[3,u]] if n-n//2>3 else [])]
        if n//2==0:blocks=blocks[1:]
        rows.append(dict(name=str(i),initial_state_bits=(1<<sw)-1 if i==0 else rng.getrandbits(sw),blocks=blocks,assertions=[]))
    return dict(format=FORMAT,observe=['.'.join(x) for x in p.cert['state_leaves']],scenarios=rows)

def validate(src,folder):
    p=prepare(parse_compilation_model(src.read_text()),'step');cfg=cases(p,src.stem);st,names,bits,_,items=parse_blocks(p,cfg);ref=run_blocks(p,cfg)['scenarios'];mask=sum(1<<j for j in bits)
    sources,plan=render_bundle(p,bounded_period=16,portable_arithmetic=True)
    for k,v in sources.items():(folder/k).write_text(v)
    (folder/'runtime.c').write_text(RUNTIME)
    caller=['#include "glyph_blocks.h"','#include <stdint.h>','static int check(void){uint64_t out[GLYPH_BLOCK_OUTPUT_WORDS],final;']
    for i,((_,s,_,blocks,_),row) in enumerate(zip(items,ref)):
        words=[]
        for kind,n,arg,es in blocks:
            if kind=='events':words.extend((0,n,arg,len(es),*(v for e in es for v in e)))
            else:words.extend((1,n,0,len(arg),*arg))
        expected=[]
        for name in names:
            q=row['observations'][name];expected.extend((q['count_true'],2**64-1 if q['first_true'] is None else q['first_true'],2**64-1 if q['first_false'] is None else q['first_false']))
        values=lambda a:','.join('UINT64_C(%d)'%x for x in a)
        caller.extend([f' static const uint64_t w{i}[]={{'+values(words)+'};',f' static const uint64_t e{i}[]={{'+values(expected)+'};',
                       f' if(glyph_compiled_blocks_checked(UINT64_C({s}),UINT64_C({mask}),w{i},{len(words)},&final,out,GLYPH_BLOCK_OUTPUT_WORDS))return {i+1};',
                       f' if(final!=UINT64_C({pack(st,row["last_state"])}))return {30+i};for(unsigned j=0;j<GLYPH_BLOCK_OUTPUT_WORDS;j++)if(out[j]!=e{i}[j])return {60+i};'])
    caller.extend(['return 0;}','void _start(void){int rc=check();__asm__ volatile("int $0x80"::"a"(1),"b"(rc):"memory");for(;;){}}'])
    (folder/'caller.c').write_text('\n'.join(caller))
    objects=[]
    for name in ('events','periodic','dispatch','runtime','caller'):
        obj=folder/(name+'.o');subprocess.run(['cc','-m32','-std=c11','-ffreestanding','-fno-pie','-fno-pic','-fno-stack-protector','-fno-asynchronous-unwind-tables','-Os','-DEVENT','-DPERIOD','-c',str(folder/(name+'.c')),'-o',str(obj)],check=True,capture_output=True);objects.append(str(obj))
    exe=folder/'engine32';subprocess.run(['ld','-m','elf_i386','-static','-e','_start',*objects,'-o',str(exe)],check=True,capture_output=True)
    desc=subprocess.run(['file',str(exe)],check=True,capture_output=True,text=True).stdout.strip()
    undef=subprocess.run(['nm','-u',str(exe)],check=True,capture_output=True,text=True).stdout.strip();assert not undef
    cmd=[str(exe)];runner='native';ms=None;exact=None
    try:
        t=time.perf_counter();r=subprocess.run(cmd,capture_output=True,timeout=20);ms=(time.perf_counter()-t)*1000
    except OSError as e:
        if e.errno!=errno.ENOEXEC:raise
        q=shutil.which('qemu-i386')
        if q:
            runner='qemu-i386';t=time.perf_counter();r=subprocess.run([q,*cmd],capture_output=True,timeout=20);ms=(time.perf_counter()-t)*1000
        else:r=None;runner='unavailable: host rejects ELF32 and no qemu-i386 installed'
    if r is not None:
        if r.returncode:raise RuntimeError(f'freestanding 32-bit exact observation mismatch: {src.stem} rc={r.returncode}')
        exact=True
    return dict(linked=True,exact=exact,runner=runner,cases=len(items),all_state_bits=p.cert['state_width'],total_ticks=sum(x[2] for x in items),elf=desc,bytes=exe.stat().st_size,run_ms=ms,undefined_symbols=undef)
def main():
    a=argparse.ArgumentParser();a.add_argument('--output',type=Path,required=True);args=a.parse_args();result={}
    for name in ('verified_constant_timer32','verified_saturating_timer32','verified_mixed_alu_queue','verified_feedback_register24','verified_nested_alu32','verified_transaction_queue'):
        with tempfile.TemporaryDirectory() as d:result[name]=validate(Path('examples')/(name+'.glyph'),Path(d))
        print(name,result[name],flush=True)
    args.output.write_text(json.dumps(result,indent=2)+'\n')
if __name__=='__main__':main()
