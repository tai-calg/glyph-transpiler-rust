"""Paired bounded profile: 128-bit arithmetic versus portable 64-bit arithmetic.

Both artifacts generated from identical source, capped profile has no heap in
linked library. C wrapper accounts requested live heap bytes, not allocator
metadata, and excludes its own static input buffer. Stack usage is per
translation unit maximum (GCC -fstack-usage), not measured worst call chain.
"""
import argparse,json,random,statistics,subprocess,tempfile,time
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,pack
from glyph.verified_bit_blocks import FORMAT,parse_blocks,run_blocks
from glyph.verified_bit_block_compile_cli import render_bundle
C=r'''
#define _POSIX_C_SOURCE 200809L
#include "glyph_blocks.h"
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <inttypes.h>
#include <time.h>
void *__real_malloc(size_t);
void *__real_calloc(size_t,size_t);
void __real_free(void*);
static struct {void *p;size_t n;} slots[32];
static size_t live=0,peak=0,calls=0;
static void track(void*p,size_t n){if(!p)return;for(int i=0;i<32;i++)if(!slots[i].p){slots[i].p=p;slots[i].n=n;live+=n;if(live>peak)peak=live;calls++;return;}abort();}
void *__wrap_malloc(size_t n){void*p=__real_malloc(n);track(p,n);return p;}
void *__wrap_calloc(size_t n,size_t m){void*p=__real_calloc(n,m);track(p,n*m);return p;}
void __wrap_free(void*p){if(p){int found=0;for(int i=0;i<32;i++)if(slots[i].p==p){live-=slots[i].n;slots[i].p=0;found=1;break;}if(!found)abort();}__real_free(p);}
static uint64_t words[8192],out[GLYPH_BLOCK_OUTPUT_WORDS];
static uint64_t now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;}
int main(void){
 uint64_t s,mask,n,final,total=0;
 while(scanf("%" SCNu64 " %" SCNu64 " %" SCNu64,&s,&mask,&n)==3){
  if(n>8192)return 5;for(uint64_t i=0;i<n;i++)if(scanf("%" SCNu64,&words[i])!=1)return 6;
  uint64_t start=now();int rc=glyph_compiled_blocks_checked(s,mask,words,(size_t)n,&final,out,GLYPH_BLOCK_OUTPUT_WORDS);total+=now()-start;
  if(rc)return rc;printf("%" PRIu64,final);
  for(unsigned j=0;j<GLYPH_BLOCK_STATE_BITS;j++)if(mask>>j&1){printf(" %" PRIu64,out[3*j]);for(int k=1;k<3;k++)if(out[3*j+k]==UINT64_MAX)printf(" -1");else printf(" %" PRIu64,out[3*j+k]);}
  putchar('\n');
 }
 if(live)return 7;fprintf(stderr,"%zu %zu %" PRIu64 "\n",peak,calls,total);return 0;
}
'''
def case(src,rows,bits):
    p=prepare(parse_compilation_model(src.read_text()),'step');names=['.'.join(p.cert['state_leaves'][j]) for j in bits]
    cfg=dict(format=FORMAT,observe=names,scenarios=rows);st,_,actual,items_paths,items=parse_blocks(p,cfg)
    ref=run_blocks(p,cfg);expected=[]
    for row in ref['scenarios']:
        line=[pack(st,row['last_state'])]
        for name in names:
            o=row['observations'][name];line.extend((o['count_true'],-1 if o['first_true'] is None else o['first_true'],-1 if o['first_false'] is None else o['first_false']))
        expected.append(' '.join(map(str,line)))
    lines=[]
    for _,s,_,blocks,_ in items:
        words=[]
        for kind,n,arg,es in blocks:
            if kind=='events':words.extend((0,n,arg,len(es),*(x for e in es for x in e)))
            else:words.extend((1,n,0,len(arg),*arg))
        lines.append(' '.join(map(str,(s,sum(1<<j for j in actual),len(words),*words))))
    return p,'\n'.join(lines)+'\n','\n'.join(expected)+'\n'

def run(src,rows,bits,parent):
    p,inp,expected=case(src,rows,bits);units={}
    for mode,cap in (('wide_types',32),('portable',32)):
        d=parent/mode;d.mkdir();sources,plan=render_bundle(p,bounded_period=cap,portable_arithmetic=(mode=='portable'))
        for k,v in sources.items():(d/k).write_text(v)
        (d/'caller.c').write_text(C);objects=[];stack={};sizes={};undef=[]
        for name in ('events','periodic','dispatch','caller'):
            obj=d/(name+'.o');subprocess.run(['cc','-O3','-fstack-usage','-DEVENT','-DPERIOD','-c',str(d/(name+'.c')),'-o',str(obj)],check=True,capture_output=True)
            objects.append(str(obj));entries=[]
            for line in (d/(name+'.su')).read_text().splitlines():
                f,n,q=line.split('\t');entries.append((f,int(n),q))
            stack[name]=max(entries,key=lambda x:x[1]);sizes[name]=obj.stat().st_size
            if name!='caller':undef.extend(subprocess.run(['nm','-u',str(obj)],check=True,capture_output=True,text=True).stdout.splitlines())
        if True:assert not any(x.split()[-1] in ('malloc','calloc','realloc','free') for x in undef if x.split())
        subprocess.run(['cc','-O3',*objects,'-Wl,--wrap=malloc,--wrap=calloc,--wrap=free','-o',str(d/'engine')],check=True,capture_output=True)
        units[mode]=dict(stack_max_per_TU=stack,object_bytes=sizes,library_undefined=undef,run_ms=[],kernel_ms=[],peak_heap_bytes=[],allocation_calls=[])
    for i in range(11):
        for mode in (('wide_types','portable') if i%2==0 else ('portable','wide_types')):
            t=time.perf_counter();r=subprocess.run([str(parent/mode/'engine')],input=inp,text=True,capture_output=True,check=True)
            wall=(time.perf_counter()-t)*1000;assert r.stdout==expected
            peak,calls,ns=map(int,r.stderr.split());z=units[mode];z['run_ms'].append(wall);z['kernel_ms'].append(ns/1e6);z['peak_heap_bytes'].append(peak);z['allocation_calls'].append(calls)
    for z in units.values():
        z['median_wall_ms']=statistics.median(z['run_ms']);z['median_kernel_ms']=statistics.median(z['kernel_ms'])
    return dict(exact=True,cases=len(rows),total_ticks=sum(sum(b['ticks'] for b in row['blocks']) for row in rows),observed_bits=bits,units=units)

def main():
    a=argparse.ArgumentParser();a.add_argument('--output',type=Path,required=True);args=a.parse_args();rng=random.Random(70062);root=Path('examples')
    mixed=[]
    for i in range(32):
        n=100000000-i;blocks=[]
        for j,m in enumerate((n//4,n//3,n//5,n-n//4-n//3-n//5)):
            if j%2==0:
                u=[rng.getrandbits(41) for _ in range(7+i%5+j)]
                blocks.append(dict(kind='periodic',ticks=m,period=[dict(ticks=1,input_bits=v) for v in u]))
            else:
                u=rng.getrandbits(41);es=[[t,rng.getrandbits(41)] for t in sorted(rng.sample(range(1,m),9+i%5))]
                blocks.append(dict(kind='events',ticks=m,initial_input_bits=u,events=es))
        mixed.append(dict(name=str(i),initial_state_bits=rng.getrandbits(47),blocks=blocks,assertions=[]))
    wide=[]
    for i in range(32):
        n=100000000-i;u=[6]+[rng.randrange(16)&~2 for _ in range(10+i%5)]
        blocks=[dict(kind='periodic',ticks=n//2,period=[dict(ticks=1,input_bits=v) for v in u]),dict(kind='events',ticks=n-n//2,initial_input_bits=6,events=[[9,6],[100,6]])]
        wide.append(dict(name=str(i),initial_state_bits=rng.getrandbits(24),blocks=blocks,assertions=[]))
    result={}
    for name,src,rows,bits in [('mixed',root/'verified_mixed_alu_queue.glyph',mixed,list(range(47))),('wide',root/'verified_feedback_register24.glyph',wide,list(range(24)))]:
        with tempfile.TemporaryDirectory() as d:result[name]=run(src,rows,bits,Path(d))
        print(name,{k:(v['median_kernel_ms'],max(v['peak_heap_bytes'])) for k,v in result[name]['units'].items()},flush=True)
    args.output.write_text(json.dumps(result,indent=2)+'\n')
if __name__=='__main__':main()
