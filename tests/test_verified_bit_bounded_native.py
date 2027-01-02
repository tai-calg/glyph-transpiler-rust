"""Independent observation comparison and heap-free ABI tests."""
import json,random,subprocess,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,pack
from glyph.verified_bit_blocks import FORMAT,run_blocks,parse_blocks
from glyph.verified_bit_block_compile_cli import main
from test_verified_bit_block_compile import stream

class BoundedNative(unittest.TestCase):
    def test_exact_observations_and_heap_free_objects(self):
        root=Path(__file__).resolve().parents[1]/'examples'
        for ex in ('verified_transaction_queue','verified_mixed_alu_queue','verified_constant_timer32','verified_saturating_timer32','verified_feedback_register24','verified_nested_alu32'):
            with self.subTest(example=ex),tempfile.TemporaryDirectory() as d:
                src=root/(ex+'.glyph');p=prepare(parse_compilation_model(src.read_text()),'step');sw=p.cert['state_width'];iw=p.cert['input_width']
                names=['.'.join(x) for x in p.cert['state_leaves']];rng=random.Random(7001)
                rows=[]
                for i in range(18):
                    blocks=[]
                    for j in range(i%6):
                        n=rng.randrange(1,251);u=rng.getrandbits(iw);v=rng.getrandbits(iw)
                        if j%2:blocks.append(dict(kind='events',ticks=n,initial_input_bits=u,events=[[1,v]] if n>1 else []))
                        else:blocks.append(dict(kind='periodic',ticks=n,period=[dict(ticks=2,input_bits=u),dict(ticks=1,input_bits=v)]))
                    rows.append(dict(name=str(i),initial_state_bits=rng.getrandbits(sw),blocks=blocks,assertions=[]))
                # Very long orbit wrap, periodic and event repetition. A
                # conservative constant pattern works for all six families.
                u=2 if ex=='verified_feedback_register24' else 0
                rows.append(dict(name='long',initial_state_bits=rng.getrandbits(sw),blocks=[dict(kind='periodic',ticks=50000001,period=[dict(ticks=2,input_bits=u),dict(ticks=1,input_bits=u)]),dict(kind='events',ticks=49999999,initial_input_bits=u,events=[[17,u]])],assertions=[]))
                c=dict(format=FORMAT,observe=names,scenarios=rows);st,_,bits,_,items=parse_blocks(p,c);ref=run_blocks(p,c)
                expected=[]
                for row in ref['scenarios']:
                    line=[pack(st,row['last_state'])]
                    for name in names:
                        o=row['observations'][name];line.extend((o['count_true'],-1 if o['first_true'] is None else o['first_true'],-1 if o['first_false'] is None else o['first_false']))
                    expected.append(' '.join(map(str,line)))
                out=Path(d)/'out';args=[str(src),'--function','step','--output',str(out),'--bounded-period','16','--optimization','size']
                self.assertEqual(main(args),0);self.assertEqual(main(args+['--verify']),0)
                r=subprocess.run([str(out/'engine')],input=stream(items,bits),text=True,capture_output=True,check=True)
                self.assertEqual(r.stdout,'\n'.join(expected)+'\n')
                for name in ('events','periodic','dispatch'):
                    obj=out/(name+'.o');subprocess.run(['cc','-Os','-DEVENT','-DPERIOD','-c',str(out/(name+'.c')),'-o',str(obj)],check=True,capture_output=True)
                    symbols=subprocess.run(['nm','-u',str(obj)],capture_output=True,text=True,check=True).stdout
                    self.assertFalse(any(x.split()[-1] in ('malloc','calloc','realloc','free') for x in symbols.splitlines() if x.split()))
                cert=out/'certificate.json';got=json.loads(cert.read_text());got['native_plan']['max_period']=17;cert.write_text(json.dumps(got))
                self.assertEqual(main([str(src),'--function','step','--output',str(out),'--verify']),2)

    def test_transactional_length_and_runtime_rejection(self):
        src=Path(__file__).resolve().parents[1]/'examples/verified_feedback_register24.glyph'
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'out';self.assertEqual(main([str(src),'--function','step','--output',str(out),'--bounded-period','4']),0)
            # Period greater than precisely the certified bound.
            w=[1,4,0,5]+[0]*5;r=subprocess.run([str(out/'engine')],input=' '.join(map(str,(0,1,len(w),*w)))+'\n',text=True,capture_output=True)
            self.assertNotEqual(r.returncode,0);self.assertEqual(r.stdout,'')
            c=out/'caller.c';c.write_text(r'''
#include "glyph_blocks.h"
int main(void){
 uint64_t words[]={1,8,0,5,0,0,0,0,0},out[GLYPH_BLOCK_OUTPUT_WORDS],final=77;
 for(unsigned j=0;j<GLYPH_BLOCK_OUTPUT_WORDS;j++)out[j]=123;
 if(!glyph_compiled_blocks_checked(0,1,words,9,&final,out,GLYPH_BLOCK_OUTPUT_WORDS))return 1;
 if(final!=77)return 2;for(unsigned j=0;j<GLYPH_BLOCK_OUTPUT_WORDS;j++)if(out[j]!=123)return 3;
 return 0;
}
''')
            subprocess.run(['cc','-Os','-DEVENT','-DPERIOD',*(str(out/x) for x in ('events.c','periodic.c','dispatch.c','caller.c')),'-o',str(out/'caller')],check=True,capture_output=True)
            subprocess.run([str(out/'caller')],check=True)

    def test_runtime_orbit_limit_never_commits_partial_result(self):
        # Independent primitive LFSR recurrence repeats only after 131071
        # steps. The 32768-boundary cap must reject, not invent a cycle.
        n=17;x=1
        for k in range(1,131072):
            x=((x<<1)&131071)|(((x>>16)^(x>>13))&1)
            if x==1:break
        self.assertEqual(k,131071)
        src_text='*Reg('+','.join(f'b{i}:B' for i in range(n))+')\n*Input(dummy:B)\n>step(s:Reg,x:Input):Reg\n  _ >> Reg((s.b16!=s.b13),'+','.join(f's.b{i}' for i in range(16))+')\n'
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);src=d/'lfsr.glyph';src.write_text(src_text)
            out=d/'out';self.assertEqual(main([str(src),'--function','step','--output',str(out),'--bounded-period','8']),0)
            c=out/'caller.c';c.write_text(r'''
#include "glyph_blocks.h"
int main(void){
 uint64_t words[]={0,100000,0,0},out[GLYPH_BLOCK_OUTPUT_WORDS],final=77;
 for(unsigned j=0;j<GLYPH_BLOCK_OUTPUT_WORDS;j++)out[j]=123;
 int rc=glyph_compiled_blocks_checked(1,1,words,4,&final,out,GLYPH_BLOCK_OUTPUT_WORDS);
 if(rc!=15||final!=77)return 1;
 for(unsigned j=0;j<GLYPH_BLOCK_OUTPUT_WORDS;j++)if(out[j]!=123)return 2;
 return 0;
}
''')
            subprocess.run(['cc','-Os','-DEVENT','-DPERIOD',*(str(out/x) for x in ('events.c','periodic.c','dispatch.c','caller.c')),'-o',str(out/'caller')],check=True,capture_output=True)
            subprocess.run([str(out/'caller')],check=True)
