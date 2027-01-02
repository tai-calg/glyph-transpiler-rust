import json,random,subprocess,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_bit_portfolio import prepare,pack
from glyph.verified_bit_blocks import FORMAT,run_blocks,parse_blocks
from glyph.verified_bit_block_compile_cli import main
from glyph.verified_region import Unsupported

def stream(items,bits):
    lines=[]
    for name,s,n,blocks,checks in items:
        words=[]
        for kind,length,arg,es in blocks:
            if kind=='events':words.extend((0,length,arg,len(es),*(x for e in es for x in e)))
            else:words.extend((1,length,0,len(arg),*arg))
        lines.append(' '.join(map(str,(s,sum(1<<j for j in bits),len(words),*words))))
    return '\n'.join(lines)+'\n'

class StandaloneBlocks(unittest.TestCase):
    def test_source_bundles_and_independent_verification(self):
        root=Path(__file__).resolve().parents[1]/'examples'
        for example in ('verified_mixed_alu_queue','verified_constant_timer32','verified_saturating_timer32','verified_feedback_register24','verified_nested_alu32'):
            with self.subTest(example=example),tempfile.TemporaryDirectory() as d:
                src=root/(example+'.glyph');p=prepare(parse_compilation_model(src.read_text()),'step')
                sw=p.cert['state_width'];iw=p.cert['input_width'];names=['.'.join(x) for x in p.cert['state_leaves']];rng=random.Random(6801);rows=[]
                for i in range(12):
                    blocks=[]
                    for j in range(i%5):
                        n=rng.randrange(1,51);u=rng.getrandbits(iw);v=rng.getrandbits(iw)
                        if j%2:blocks.append(dict(kind='events',ticks=n,initial_input_bits=u,events=[[1,v]] if n>1 else []))
                        else:blocks.append(dict(kind='periodic',ticks=n,period=[dict(ticks=2,input_bits=u),dict(ticks=1,input_bits=v)]))
                    rows.append(dict(name=str(i),initial_state_bits=rng.getrandbits(sw),blocks=blocks,assertions=[]))
                c=dict(format=FORMAT,observe=names,scenarios=rows)
                st,_,bits,_,items=parse_blocks(p,c);ref=run_blocks(p,c)
                # Every packed observation included in independent reference.
                expected=[]
                for row in ref['scenarios']:
                    line=[pack(st,row['last_state'])]
                    for name in names:
                        o=row['observations'][name];line.extend((o['count_true'],-1 if o['first_true'] is None else o['first_true'],-1 if o['first_false'] is None else o['first_false']))
                    expected.append(' '.join(map(str,line)))
                out=Path(d)/'out';args=[str(src),'--function','step','--output',str(out),'--optimization','size']
                self.assertEqual(main(args),0);self.assertEqual(main(args+['--verify']),0)
                r=subprocess.run([str(out/'engine')],input=stream(items,bits),text=True,capture_output=True,check=True)
                self.assertEqual(r.stdout,'\n'.join(expected)+'\n')
                cert=out/'certificate.json';got=json.loads(cert.read_text());got['native_plan']['max_finite_work_per_scenario']=1;cert.write_text(json.dumps(got))
                self.assertEqual(main(args+['--verify']),2)
    def test_bad_stream_and_work_budget(self):
        src=Path(__file__).resolve().parents[1]/'examples/verified_feedback_register24.glyph'
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'out';self.assertEqual(main([str(src),'--function','step','--output',str(out)]),0)
            for inp in ('0 1 4 0 1 0 1\n','0 1 4 1 1 0 0\n','0 1 6 0 2 0 1 2 0\n','0 1 4 0 0 0 0\n','0 1 5 1 1 0 1 17\n','0 1 0junk\n','0 1 481921\n'):
                r=subprocess.run([str(out/'engine')],input=inp,text=True,capture_output=True);self.assertNotEqual(r.returncode,0);self.assertEqual(r.stdout,'')
            # Conservative aggregate bound: 4096 phases with wide 24-bit
            # coupled orbit and 100M horizon exceeds the 2M work ceiling.
            words=[1,100000000,0,4096]+[1]*4096
            r=subprocess.run([str(out/'engine')],input=' '.join(map(str,(0,1,len(words),*words)))+'\n',text=True,capture_output=True)
            self.assertNotEqual(r.returncode,0);self.assertEqual(r.stdout,'')
    def test_checked_c_api_no_main_link(self):
        src=Path(__file__).resolve().parents[1]/'examples/verified_saturating_timer32.glyph'
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'out';self.assertEqual(main([str(src),'--function','step','--output',str(out)]),0)
            c=out/'caller.c'
            c.write_text(r'''
#include "glyph_blocks.h"
int main(void){
 uint64_t words[]={0,100000000,1,0},out[GLYPH_BLOCK_OUTPUT_WORDS],final=77;
 if(!glyph_compiled_blocks_checked(0,1,words,4,&final,out,1))return 1;
 if(final!=77)return 2;
 if(glyph_compiled_blocks_checked(0,1,words,4,&final,out,GLYPH_BLOCK_OUTPUT_WORDS))return 3;
 if(final!=100000000||out[0]!=50000000||out[1]!=1||out[2]!=0)return 4;
 words[1]=0;final=77;
 if(!glyph_compiled_blocks_checked(0,1,words,4,&final,out,GLYPH_BLOCK_OUTPUT_WORDS)||final!=77)return 5;
 return 0;
}
''')
            subprocess.run(['cc','-O3','-DEVENT','-DPERIOD',*(str(out/x) for x in ('events.c','periodic.c','dispatch.c','caller.c')),'-o',str(out/'caller')],check=True,capture_output=True)
            subprocess.run([str(out/'caller')],check=True)
