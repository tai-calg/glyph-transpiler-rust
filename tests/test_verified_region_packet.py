import random,unittest
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_region import prepare
from glyph.verified_region_native import encode
from glyph.verified_region_packet import RegionInputEncoder
from test_verified_region import design

class RegionPacketTests(unittest.TestCase):
    def test_all_bool_and_mixed_enum_exact_wire(self):
        sources=[(design(20,5,3,'u8'),'step'),
                 ('''+Mode=A|B
+Command=Hold|Clear|Go
*State(mode:Mode,x:u32)
*Input(reset:B,command:Command,enable:B)
>step(s:State,i:Input):State
  i.reset|i.command==Clear >> State(A,0)
  i.command==Go&i.enable&s.x<99 >> State(B,s.x+1)
  _ >> s
''','step')]
        rng=random.Random(150)
        for src,fn in sources:
            p=prepare(parse_compilation_model(src),fn);e=RegionInputEncoder(p);names=[f.name for f in p.fields]
            self.assertEqual([e.full_index(dict(zip(names,values))) for values in p.inputs],list(range(len(p.inputs))))
            for j in range(160):
                mode=rng.choice(p.modes);counters={k:rng.randrange(min(v+1,100)) for k,v in zip(p.counter_names,p.maxima)}
                initial=dict(zip(names,rng.choice(p.inputs)));current=initial.copy()
                patches=[];full=[];ticks=rng.randrange(200)
                for t in sorted(rng.sample(range(ticks),min(ticks,20))):
                    keys=rng.sample(names,rng.randrange(1,len(names)+1))
                    change={k:rng.choice(p.fields[names.index(k)].values) for k in keys}
                    patches.append({'tick':t,'set':change});current={**current,**change};full.append((t,current))
                original=encode(p,mode,counters,initial,ticks,full)
                self.assertEqual(e.encode_full(mode,counters,initial,ticks,full),original)
                self.assertEqual(e.encode_patches(mode,counters,initial,ticks,patches),original)
    def test_strict_types_patch_and_horizon(self):
        p=prepare(parse_compilation_model(design(20,5,3,'u8')),'step');e=RegionInputEncoder(p)
        s={'total':0,'phase':0};init={'reset':False,'start':True,'enable':True}
        for v in [dict(init,reset=0),dict(init,enable=1),dict(init,extra=False),{'reset':False,'start':True}]:
            with self.assertRaises(ValueError):e.encode_full('Idle',s,v,2,[])
        for ev in [[{'tick':0,'set':{'reset':1}}],[{'tick':0,'set':{}}],[{'tick':0,'set':{'a':True}}],
                   [{'tick':0,'set':{'reset':False}},{'tick':0,'set':{'reset':True}}],[{'tick':True,'set':{'reset':False}}],
                   [{'tick':2,'set':{'reset':False}}]]:
            with self.assertRaises(ValueError):e.encode_patches('Idle',s,init,2,ev)
        with self.assertRaises(ValueError):e.encode_full('Idle',s,init,True,[])
        with self.assertRaises(ValueError):e.encode_full('Idle',dict(s,total=True),init,2,[])
