import ctypes as C
import hashlib,json,random,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from glyph.assembly_frontend import parse_compilation_model
from glyph.verified_region import prepare,observe,Unsupported
from glyph.verified_region_native import encode,encode_batch,render,fingerprint
from glyph.verified_region_resident import RegionResidentSession,build,plan_words
from test_verified_region import design
from test_verified_region_queries import queries,reference,query,term,IV

@unittest.skipUnless(shutil.which('g++'),'g++ required')
class RegionResidentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.lib=Path(cls.tmp.name)/'region.so'
        build(cls.lib);cls.sha=hashlib.sha256(cls.lib.read_bytes()).hexdigest()
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def make(self,src,function='step',qs=()):
        m=parse_compilation_model(src);return m,prepare(m,function,qs)
    def test_source_reference_batch_all_engines(self):
        m,p=self.make(design(223,5,3,'u8'),qs=queries(223));rng=random.Random(148)
        def iv():return {k:bool(rng.getrandbits(1)) for k in IV}
        items=[];expected=[]
        for i in range(72):
            mode=rng.choice(p.modes);x={'total':rng.randrange(256),'phase':rng.randrange(256)};v=iv();n=rng.randrange(500)
            if i%4==0:mode='Idle';x={'total':0,'phase':0};v=IV;n=500;ev=[]
            else:ev=[(t,iv()) for t in sorted(rng.sample(range(n),rng.randrange(min(12,n)+1)))]
            want=observe(p,mode,x,v,n,ev,engine='tick')
            self.assertEqual(want['queries'],reference(m,p,mode,x,v,n,ev))
            items.append(encode(p,mode,x,v,n,ev));expected.append(want)
        with RegionResidentSession(p,self.lib,runtime_sha256=self.sha) as s:
            for eng in ('tick','region','cycle','drift','auto'):
                self.assertEqual(s.run_batch(items,engine=eng),expected)
            self.assertEqual(s.last_stats['logical'],sum(int.from_bytes(i[40:48],'little') for i in items))
            self.assertEqual(s.run_encoded(items[0]),expected[0])
            packet=encode_batch(p,items)
            for bad in [packet[:-1],packet+b'X',b'X'+packet[1:],packet[:8]+bytes(32)+packet[40:]]:
                with self.assertRaises(ValueError):s.run_encoded(bad)
                self.assertIsNone(s.last_stats)
            with self.assertRaises(ValueError):s.run_encoded(items[0][:56]+b'\xff\xff'+items[0][58:])
            self.assertIsNone(s.last_stats)
        with self.assertRaises(ValueError):s.run_encoded(items[0])
    def test_large_drift_and_generated_native_exact_bytes(self):
        src=design(50_000_000);qs=[query('eq',None,term('total','==',25_000_000)),
            query('post','Pause',term('total','>=',25_000_000),term('phase','==',0)),query('done','Done')]
        m,p=self.make(src,qs=qs)
        args=('Idle',{'total':0,'phase':0},IV,100_000_000,[])
        ev=[(1000,dict(IV,enable=False)),(100000,IV)]
        items=[encode(p,*args),encode(p,*args[:-1],ev)]
        expect=[observe(p,*args),observe(p,*args[:-1],ev)]
        with RegionResidentSession(p,self.lib) as s:
            raw,got=s.run_bytes(encode_batch(p,items))
            self.assertEqual(got,expect);self.assertGreater(s.last_stats['drift_skipped'],100_000_000)
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);f=d/'native.cpp';f.write_text(render(p));exe=d/'compiled'
            subprocess.run(['g++','-std=c++20','-O3','-DGLYPH_RUNTIME_CHECKS',str(f),'-o',str(exe)],check=True,capture_output=True)
            inp=d/'in';inp.write_bytes(encode_batch(p,items));out=d/'out'
            subprocess.run([str(exe),str(inp),str(out),'batch-auto'],check=True,capture_output=True)
            self.assertEqual(raw,out.read_bytes())
    def test_exact_periodic_input_full_comparison(self):
        _,p=self.make(design(223,5,3,'u8'),qs=queries(223))
        # Identical independent cycles; each contains explicit reset.
        pattern=[(3,dict(IV,reset=True)),(7,IV),(5,dict(IV,enable=False))]
        events=[];t=0
        for j in range(400):
            for duration,v in pattern:
                if t:events.append((t,v))
                t+=duration
        args=('Idle',{'total':0,'phase':0},pattern[0][1],t,events)
        want=observe(p,*args,engine='tick')
        with RegionResidentSession(p,self.lib) as s:
            self.assertEqual(s.run(*args),want)
            self.assertGreater(s.last_stats['exact_skipped'],t*9//10)
            for i in [0, len(events)//2, len(events)-1]:
                changed=events.copy();at,v=changed[i];changed[i]=(at,dict(v,enable=not v['enable']))
                a=(*args[:-1],changed)
                self.assertEqual(s.run(*a),observe(p,*a,engine='tick'))
            # A zero-timestamp event is legal and must still work.
            a=(*args[:-1],[(0,IV),*events])
            self.assertEqual(s.run(*a),observe(p,*a,engine='tick'))

    def test_explicit_periodic_packet_coverage_and_tamper(self):
        _,p=self.make(design(223,5,3,'u8'),qs=queries(223))
        pattern=[(3,dict(IV,reset=True)),(7,IV),(5,dict(IV,enable=False))]
        repeats=400
        events=[];t=0
        for j in range(repeats):
            for duration,v in pattern:
                if t:events.append((t,v))
                t+=duration
        args=('Idle',{'total':0,'phase':0},pattern[0][1],t,events)
        want=observe(p,*args,engine='tick')
        with RegionResidentSession(p,self.lib) as s:
            compact=s.encoder.encode_periodic(args[0],args[1],pattern,repeats)
            self.assertEqual(len(compact),114)
            for engine in ('tick','region','cycle','drift','auto'):
                self.assertEqual(s.run_encoded(compact,engine=engine),want)
            self.assertGreater(s.last_stats['exact_skipped'],t*9//10)
            self.assertEqual(s.run_batch([compact,s.encoder.encode_full(*args)]),[want,want])
            for offset,new in [(76,0),(76,401),(84,0),(92,65535),(40,1)]:
                bad=bytearray(compact)
                width=2 if offset==92 else 8;bad[offset:offset+width]=new.to_bytes(width,'little')
                with self.assertRaises(ValueError):s.run_encoded(bytes(bad))
            with self.assertRaises(ValueError):s.encoder.encode_periodic(args[0],args[1],pattern,0)
            with self.assertRaises(ValueError):s.encoder.encode_periodic(args[0],args[1],pattern,10**9)
            with self.assertRaises(ValueError):s.encoder.encode_periodic(args[0],args[1],[(0,IV)],1)
            # 90M logical clocks exceed the expanded packet event-count limit.
            huge=s.encoder.encode_periodic(args[0],args[1],pattern,6_000_000)
            y=s.run_encoded(huge)
            self.assertEqual(sum(y['counts'].values()),90_000_001)
            self.assertGreater(s.last_stats['exact_skipped'],89_999_000)

    def test_periodic_affine_full_trace_positive_negative_and_queries(self):
        src="""+Mode=Run|Done
*State(mode:Mode,total:u32,down:u32)
*Input(enable:B,reset:B)
>step(s:State,x:Input):State
  x.reset >> State(Run,0,100000000)
  s.mode==Run&s.total>=50000000 >> State(Done,s.total,s.down)
  s.mode==Run&x.enable&s.total<50000000&s.down>0 >> State(Run,s.total+1,s.down-1)
  _ >> s
"""
        qs=[query('cross',None,term('total','>=',25_000_000)),
            query('equal',None,term('total','==',25_000_000)),
            query('down',None,term('down','==',75_000_000)),
            query('both','Run',term('total','!=',25_000_000),term('down','>=',75_000_000))]
        m,p=self.make(src,qs=qs)
        en={'enable':True,'reset':False};hold=dict(en,enable=False);reset=dict(en,reset=True)
        pattern=[(5,en),(4,hold)]
        def expand(spans,n):
            t=0;ev=[]
            for _ in range(n):
                for d,iv in spans:
                    if t:ev.append((t,iv))
                    t+=d
            return t,ev
        with RegionResidentSession(p,self.lib) as s:
            big=s.encoder.encode_periodic('Run',{'total':0,'down':100_000_000},pattern,10_000_000)
            want={'counts':{'Run':89_999_997,'Done':4},
                  'first_tick':{'Run':0,'Done':89_999_997},
                  'last_state':{'mode':'Done','total':50_000_000,'down':50_000_000},
                  'queries':{'cross':{'count':45_000_005,'first_tick':44_999_996},
                             'equal':{'count':5,'first_tick':44_999_996},
                             'down':{'count':5,'first_tick':44_999_996},
                             'both':{'count':44_999_996,'first_tick':0}}}
            self.assertEqual(s.run_encoded(big),want)
            self.assertGreater(s.last_stats['drift_skipped'],89_999_000)
            self.assertLess(s.last_stats['charged'],1000)
            # Full raw pattern recognition also admits verified affine drift.
            t,events=expand(pattern,800)
            args=('Run',{'total':24_999_950,'down':75_000_050},en,t,events)
            self.assertEqual(s.run(*args),observe(p,*args,engine='tick'))
            self.assertGreater(s.last_stats['drift_skipped'],t*9//10)
            rng=random.Random(157)
            for j in range(35):
                spans=[(rng.randrange(1,8),rng.choice([en,hold,reset] if j%5==0 else [en,hold])) for _ in range(rng.randrange(1,5))]
                repeats=rng.randrange(2,30)
                t,ev=expand(spans,repeats)
                x={'total':rng.choice([0,24_999_980,49_999_990,50_000_000])+rng.randrange(10),
                   'down':rng.choice([0,1,74_999_980,75_000_000,100_000_000])+rng.randrange(10)}
                mode=rng.choice(['Run','Done'])
                args=(mode,x,spans[0][1],t,ev)
                expected=observe(p,*args,engine='tick')
                packet=s.encoder.encode_periodic(mode,x,spans,repeats)
                for engine in ('tick','region','cycle','drift','auto'):
                    self.assertEqual(s.run_encoded(packet,engine=engine),expected)
            # A long inner skip must invalidate its outer trace, not allow
            # an affine proof over a missing sub-trajectory.
            spans=[(1000,en),(13,hold)]
            t,ev=expand(spans,10)
            args=('Run',{'total':49_995_000,'down':20_000},en,t,ev)
            self.assertEqual(s.run_encoded(s.encoder.encode_periodic(args[0],args[1],spans,10)),observe(p,*args,engine='tick'))

    def test_hierarchical_affine_envelopes_across_long_inner_cycles(self):
        qs=[query('cross',None,term('total','>=',25_000_000)),
            query('eq',None,term('total','==',25_000_000)),
            query('post','Pause',term('total','>=',25_000_000),term('phase','==',0))]
        m,p=self.make(design(50_000_000),qs=qs)
        pattern=[(1000,IV),(13,dict(IV,enable=False))]
        with RegionResidentSession(p,self.lib) as s:
            b=s.encoder.encode_periodic('Work',{'total':0,'phase':0},pattern,95_000)
            expected={'counts':{'Idle':0,'Work':58_235_001,'Pause':38_000_000,'Done':0},
                'first_tick':{'Idle':None,'Work':0,'Pause':6,'Done':None},
                'last_state':{'mode':'Work','total':47_500_000,'phase':0},
                'queries':{'cross':{'count':45_585_019,'first_tick':50_649_982},
                           'eq':{'count':19,'first_tick':50_649_982},
                           'post':{'count':4_500_001,'first_tick':50_649_983}}}
            self.assertEqual(s.run_encoded(b),expected)
            self.assertGreater(s.last_stats['drift_skipped'],96_200_000)
            # Only a handful of complete period traces, not one per period.
            self.assertLess(s.last_stats['charged'],2000)
            for phase,total in [(0,24_995_001),(4,24_999_990),(9,49_990_000)]:
                t=0;ev=[]
                for _ in range(16):
                    for d,v in pattern:
                        if t:ev.append((t,v))
                        t+=d
                args=('Work',{'total':total,'phase':phase},IV,t,ev)
                raw=s.encoder.encode_full(*args)
                compact=s.encoder.encode_periodic(args[0],args[1],pattern,16)
                expected=observe(p,*args,engine='tick')
                self.assertEqual(s.run_encoded(compact),expected)
                self.assertEqual(s.run_encoded(raw),expected)
                self.assertEqual(s.run_encoded(compact,engine='cycle'),expected)
        # Negative inner drift; query equality and its adjacent cell must
        # survive both inner and outer compressed cycles.
        src="""+Mode=Work|Pause|Done
*State(mode:Mode,remaining:u64,phase:u8)
*Input(enable:B)
>step(s:State,x:Input):State
  s.mode==Work&s.remaining==0 >> State(Done,s.remaining,s.phase)
  s.mode==Work&s.phase>=5 >> State(Pause,s.remaining,0)
  s.mode==Work&x.enable&s.remaining>0&s.phase<5 >> State(Work,s.remaining-1,s.phase+1)
  s.mode==Pause&s.phase>=3 >> State(Work,s.remaining,0)
  s.mode==Pause&x.enable&s.phase<3 >> State(Pause,s.remaining,s.phase+1)
  _ >> s
"""
        qs=[query('eq',None,term('remaining','==',75_000_000)),
            query('low',None,term('remaining','<=',75_000_000))]
        _,p=self.make(src,qs=qs)
        spans=[(1000,{'enable':True}),(13,{'enable':False})]
        with RegionResidentSession(p,self.lib) as s:
            b=s.encoder.encode_periodic('Work',{'remaining':100_000_000,'phase':0},spans,95_000)
            y=s.run_encoded(b)
            self.assertEqual(y['last_state'],dict(mode='Work',remaining=52_500_000,phase=0))
            self.assertEqual(y['queries']['eq'],dict(count=19,first_tick=50_649_982))
            self.assertEqual(y['queries']['low'],dict(count=45_585_019,first_tick=50_649_982))
            self.assertLess(s.last_stats['charged'],2000)

    def test_cached_result_codec_preserves_validation_and_bytes(self):
        from glyph.verified_region_native import decode,decode_batch
        from glyph.verified_region_resident import RegionResultCodec
        import struct
        _,p=self.make(design(223,5,3,'u8'),qs=queries(223))
        codec=RegionResultCodec(p);args=('Idle',{'total':0,'phase':0},IV,300,[])
        with RegionResidentSession(p,self.lib) as s:
            data,value=s.run_bytes(s.encoder.encode_full(*args))
            self.assertEqual(codec.single(data,300),decode(p,data,300))
            self.assertEqual(value,decode(p,data,300))
            b,vals=s.run_bytes(encode_batch(p,[s.encoder.encode_full(*args)]*16))
            self.assertEqual(codec.batch(b,[300]*16),decode_batch(p,b,[300]*16))
            self.assertEqual(vals,decode_batch(p,b,[300]*16))
        for offset,width,new in [(0,1,0),(8,1,0),(40,8,301),(48,8,100),
                                 (56,8,400),(64,8,301),(56+16*codec.obs,2,65535),
                                 (56+16*codec.obs+2,8,256)]:
            d=bytearray(data);d[offset:offset+width]=new.to_bytes(width,'little')
            with self.assertRaises(ValueError):codec.single(d,300)
        # A logically impossible positive count beginning at the last tick
        # is rejected, even when the sum of mode counts is unchanged.
        d=bytearray(data)
        counts=[struct.unpack_from('<Q',d,56+16*j)[0] for j in range(codec.nm)]
        j=next(j for j,c in enumerate(counts) if c>1)
        struct.pack_into('<Q',d,64+16*j,300)
        with self.assertRaises(ValueError):codec.single(d,300)
        for x in (b[:-1],b+b'X',b'X'+b[1:],b[:48]+bytes(8)+b[56:]):
            with self.assertRaises(ValueError):codec.batch(x,[300]*16)

    def test_exact_periodic_prefix_and_multiple_runs(self):
        _,p=self.make(design(223,5,3,'u8'),qs=queries(223))
        reset=dict(IV,reset=True);hold=dict(IV,enable=False)
        groups=[([(3,reset),(7,IV),(5,hold)],500), ([(4,reset),(8,IV),(6,hold)],600)]
        t=0;ev=[]
        for spans,repeats in groups:
            for _ in range(repeats):
                for d,v in spans:
                    if t:ev.append((t,v))
                    t+=d
        # A nonperiodic suffix and different final length must be preserved.
        ev.append((t,IV));t+=19
        args=('Idle',dict(total=0,phase=0),reset,t,ev)
        with RegionResidentSession(p,self.lib) as s:
            self.assertEqual(s.run(*args),observe(p,*args,engine='tick'))
            self.assertGreater(s.last_stats['exact_skipped'],t*9//10)
            for index in [len(ev)-1,len(ev)//2]:
                altered=ev.copy();at,v=altered[index];altered[index]=(at,dict(v,enable=not v['enable']))
                x=(*args[:-1],altered)
                self.assertEqual(s.run(*x),observe(p,*x,engine='tick'))
                self.assertGreater(s.last_stats['exact_skipped'],7000)
            # A single malformed late timestamp must never be silently
            # accepted as a periodic prefix or suffix.
            data=bytearray(s.encoder.encode_full(*args))
            import struct
            struct.pack_into('<Q',data,len(data)-10,t)
            with self.assertRaises(ValueError):s.run_encoded(bytes(data))
            self.assertIsNone(s.last_stats)

    def test_bounded_reprobe_after_irregular_input(self):
        _,p=self.make(design(223,5,3,'u8'),qs=queries(223));rng=random.Random(161)
        reset=dict(IV,reset=True);hold=dict(IV,enable=False)
        pattern=[(3,reset),(7,IV),(5,hold)]
        t=0;ev=[]
        # Neither the initial irregular regime nor a single disturbance
        # is itself permission to infer all later spans.
        for j in range(350):
            ev.append((t,{k:bool(rng.getrandbits(1)) for k in IV}))
            t+=rng.randrange(1,12)
        for j in range(4000):
            for k,(d,v) in enumerate(pattern):
                if j==2000 and k==1:v=dict(v,enable=False)
                ev.append((t,v));t+=d
        args=('Idle',dict(total=0,phase=0),IV,t,ev)
        with RegionResidentSession(p,self.lib) as s:
            self.assertEqual(s.run(*args),observe(p,*args,engine='tick'))
            self.assertGreater(s.last_stats['exact_skipped'],t*9//10)
            # A distributed irregular sequence must be handled exactly,
            # even if the probe consumes a valid t=0 event or redundant iv.
            t=0;ev=[]
            for j in range(3000):
                ev.append((t,{k:bool(rng.getrandbits(1)) for k in IV}))
                t+=rng.randrange(1,8)
            args=('Work',dict(total=10,phase=2),hold,t,ev)
            self.assertEqual(s.run(*args),observe(p,*args,engine='tick'))

    def test_detailed_native_batch_exact_rows_and_atomic_failure(self):
        from glyph.verified_region_resident import encode_resident_batch
        _,p=self.make(design(223,5,3,'u8'),qs=queries(223))
        with RegionResidentSession(p,self.lib) as s:
            args=('Idle',dict(total=0,phase=0),IV,200,[])
            spans=[(5,IV),(4,dict(IV,enable=False))]
            items=[s.encoder.encode_full(*args),
                   s.encoder.encode_periodic(args[0],args[1],spans,500),
                   s.encoder.encode_full('Done',dict(total=223,phase=0),IV,0,[])]
            expected=[];details=[]
            for item in items:
                expected.append(s.run_encoded(item));details.append(s.last_stats.copy())
            packet=encode_resident_batch(p,items)
            raw,got=s.run_bytes(packet,detailed=True)
            self.assertEqual(got,expected);self.assertEqual(s.last_details,details)
            self.assertEqual(s.last_stats,{k:sum(r[k] for r in details) for k in details[0]})
            self.assertEqual(s.run_bytes(packet)[0],raw);self.assertIsNone(s.last_details)
            s.work_budget=3
            with self.assertRaises(Unsupported):s.run_bytes(packet,engine='tick',detailed=True)
            self.assertIsNone(s.last_details);self.assertIsNone(s.last_stats)
            # Wrong number of diagnostic rows or malformed final item:
            # no partial data count or nonzero accounting on native error.
            for pkt,detail_count in [(packet,7),(packet[:-1],21)]:
                out=C.create_string_buffer(len(raw));used=C.c_size_t(10)
                st=(C.c_uint64*7)(*[999]*7);rows=(C.c_uint64*detail_count)(*[999]*detail_count)
                error=C.create_string_buffer(256)
                rc=s._detail_fn(s.handle,pkt,len(pkt),4,200_000_000,out,len(raw),C.byref(used),st,rows,len(rows),error,len(error))
                self.assertNotEqual(rc,0);self.assertEqual(used.value,0);self.assertFalse(any(st));self.assertFalse(any(rows))

    def test_original_scalar_session_protocol_and_forwarding(self):
        from glyph.verified_pure_island import prepare_region_island,verify_region_island
        from glyph.pure_runtime import PureGlyphProgram,ProductValue,VariantValue
        from glyph.verified_region import verify
        source=(Path(__file__).resolve().parents[1]/'examples/state_diagrams/session_protocol.glyph').read_text()
        qs=[query('ready','SessionReady')]
        island,p,cert=prepare_region_island(source,'session_step',qs)
        self.assertEqual(p.function,'session_step')
        self.assertEqual(p.input_name,'SessionEvent')
        self.assertEqual([f.name for f in p.fields],['event'])
        self.assertEqual(p.reference_cases,20)
        self.assertEqual(verify_region_island(source,'session_step',qs,cert)[1],p)
        self.assertIn('session_transition',island.certificate['selected_declarations'])
        spans=[(1,{'event':'SessionStart'}),(2,{'event':'SessionAccept'}),
               (3,{'event':'SessionReset'}),(1,{'event':'SessionNone'})]
        with RegionResidentSession(p,self.lib) as s:
            b=s.encoder.encode_periodic('SessionIdle',{},spans,14_000_000)
            y=s.run_encoded(b)
            self.assertEqual(y['counts'],dict(SessionIdle=56_000_001,SessionConnecting=14_000_000,SessionReady=28_000_000,SessionFailed=0))
            self.assertEqual(y['first_tick'],dict(SessionIdle=0,SessionConnecting=1,SessionReady=2,SessionFailed=None))
            self.assertEqual(y['last_state'],dict(phase='SessionIdle'))
            self.assertEqual(y['queries']['ready'],dict(count=28_000_000,first_tick=2))
            self.assertGreater(s.last_stats['exact_skipped'],97_999_000)
            # Independent invocation of original forwarding source for
            # random scalar inputs including rejected sessions.
            rng=random.Random(163);ref=PureGlyphProgram(island.model)
            for _ in range(20):
                mode=rng.choice(p.modes);initial={'event':rng.choice(p.fields[0].values)}
                ev=[(t,{'event':rng.choice(p.fields[0].values)}) for t in range(0,50,3)]
                got=s.run(mode,{},initial,50,ev)
                counts={k:0 for k in p.modes};first={k:None for k in p.modes}
                state=ProductValue('SessionState',(('phase',VariantValue('SessionPhase',mode)),))
                cur=initial;timeline=dict(ev)
                for t in range(51):
                    if t:
                        cur=timeline.get(t-1,cur)
                        state=ref.invoke('session_step',dict(state=state,event=VariantValue('SessionEvent',cur['event'])))
                    k=state['phase'].variant;counts[k]+=1
                    if first[k] is None:first[k]=t
                self.assertEqual(got['counts'],counts);self.assertEqual(got['first_tick'],first)
                self.assertEqual(got['last_state'],dict(phase=state['phase'].variant))
        # Different parameter names in a checked scalar forwarding chain.
        src="""+Mode=A|B
*State(mode:Mode)
>entry(q:State,stim:B):State=transition(q,stim)
>transition(s:State,enabled:B):State
  enabled >> State(A)
  _ >> State(B)
"""
        _,p=self.make(src,'entry')
        self.assertEqual(p.fields[0].name,'stim')
        with RegionResidentSession(p,self.lib) as s:
            y=s.run('B',{},dict(stim=True),10,[])
            self.assertEqual(y['counts'],dict(A=10,B=1))
        bad=src.replace('transition(q,stim)','transition(q,true)')
        with self.assertRaises(Unsupported):self.make(bad,'entry')
        direct="""+Mode=A|B
*State(mode:Mode)
>step(s:State,x:B):State=s
"""
        _,p=self.make(direct)
        with RegionResidentSession(p,self.lib) as s:
            self.assertEqual(s.run('A',{},dict(x=False),100,[])['counts'],dict(A=101,B=0))

    def test_relational_cells_and_boundary_drift(self):
        from itertools import product
        from glyph.verified_region import order_bounds,relation_sign
        # Exhaustive independent feasibility oracle for triangular orders,
        # including cyclic contradictions and strict/equal boundaries.
        pairs=((0,1),(0,2),(1,2));rng=random.Random(164)
        for _ in range(30):
            lo=tuple(rng.randrange(4) for _ in range(3));hi=tuple(rng.randrange(x,5) for x in lo)
            states=list(product(*(range(a,b+1) for a,b in zip(lo,hi))))
            for signs in product(range(3),repeat=3):
                ref=[x for x in states if tuple(relation_sign(x,a,b) for a,b in pairs)==signs]
                bounds=order_bounds(lo,hi,pairs,signs)
                if not ref:self.assertIsNone(bounds)
                else:self.assertEqual(bounds,(tuple(min(x[j] for x in ref) for j in range(3)),tuple(max(x[j] for x in ref) for j in range(3))))
        source=(Path(__file__).resolve().parents[1]/'examples/verified_relational_backlog.glyph').read_text()
        qs=[query('produced',None,term('produced','==',25_000_000)),
            query('consumed',None,term('consumed','==',20_000_000))]
        m,p=self.make(source,qs=qs);self.assertEqual(p.relations,((0,1),))
        self.assertEqual(p.certificate()['relations'],[('produced','consumed')])
        from glyph.verified_region import verify
        self.assertEqual(verify(m,p.certificate()),p)
        with self.assertRaises(Unsupported):render(p)
        prod_iv=dict(produce=True,consume=False,reset=False);cons_iv=dict(produce=False,consume=True,reset=False)
        spans=[(5,prod_iv),(4,cons_iv)]
        with RegionResidentSession(p,self.lib) as s:
            b=s.encoder.encode_periodic('Equal',dict(produced=0,consumed=0),spans,10_000_000)
            y=s.run_encoded(b)
            self.assertEqual(y['counts'],dict(Behind=0,Equal=2,Ahead=89_999_999))
            self.assertEqual(y['last_state'],dict(mode='Ahead',produced=50_000_000,consumed=40_000_000))
            self.assertEqual(y['queries'],dict(produced=dict(count=5,first_tick=44_999_996),consumed=dict(count=6,first_tick=45_000_000)))
            self.assertLess(s.last_stats['charged'],1000);self.assertGreater(s.last_stats['drift_skipped'],89_999_000)
            for _ in range(40):
                mode=rng.choice(p.modes);x={k:rng.choice([rng.randrange(20),2**32-1-rng.randrange(20)]) for k in p.counter_names}
                pattern=[(rng.randrange(1,8),rng.choice([prod_iv,cons_iv,dict(prod_iv,reset=True),dict(prod_iv,produce=False)])) for _ in range(3)]
                ev=[];t=0
                for j in range(20):
                    for d,v in pattern:
                        if t:ev.append((t,v))
                        t+=d
                args=(mode,x,pattern[0][1],t,ev);want=observe(p,*args,engine='tick')
                for eng in ('tick','region','cycle','drift','auto'):
                    self.assertEqual(s.run_encoded(s.encoder.encode_periodic(mode,x,pattern,20),engine=eng),want)
                self.assertEqual(observe(p,*args),want)
            # Relational metadata is native-validated too.
            w=list(plan_words(p));self.assertEqual(w[0],258)
            bad=w.copy();bad[7]=0;self.reject_words(s,p,bad)
        # Ordinary source interpreter, not the region table, is a second
        # oracle for arbitrary initial states and crossing on raw inputs.
        from glyph.pure_runtime import PureGlyphProgram,ProductValue,VariantValue
        ref=PureGlyphProgram(m)
        x=dict(produced=3,consumed=11);state=ProductValue('State',(('mode',VariantValue('Mode','Behind')),*x.items()))
        ev=[(j*5,prod_iv if j%2==0 else cons_iv) for j in range(30)]
        args=('Behind',x,prod_iv,150,ev);expected=observe(p,*args,engine='tick')
        counts={k:0 for k in p.modes};first={k:None for k in p.modes};cur=prod_iv;timeline=dict(ev)
        for t in range(151):
            if t:
                cur=timeline.get(t-1,cur)
                state=ref.invoke('step',dict(s=state,x=ProductValue('Input',tuple(cur.items()))))
            k=state['mode'].variant;counts[k]+=1
            if first[k] is None:first[k]=t
        self.assertEqual(expected['counts'],counts);self.assertEqual(expected['first_tick'],first)
        self.assertEqual(expected['last_state'],dict(mode=state['mode'].variant,produced=state['produced'],consumed=state['consumed']))

    def test_relational_bounds_prove_arithmetic_at_u64_edges(self):
        source=(Path(__file__).resolve().parents[1]/'examples/verified_relational_deadline.glyph').read_text()
        _,p=self.make(source)
        self.assertEqual(p.relations,((0,1),))
        ticks=dict(tick=True,extend=False);extend=dict(tick=False,extend=True);mx=2**64-1
        with RegionResidentSession(p,self.lib) as s:
            # The input has no literal overflow guard and full unsigned
            # cells. Order constraints alone prove now+1 safe. The jump
            # limit must not overflow when MAX-now is u64::MAX.
            args=('Waiting',dict(now=0,deadline=mx),ticks,100_000_000,[])
            y=s.run(*args)
            self.assertEqual(y['last_state'],dict(mode='Waiting',now=100_000_000,deadline=mx))
            self.assertEqual(s.last_stats['charged'],1)
            self.assertEqual(y,observe(p,*args))
            for x,iv in [(dict(now=mx-5,deadline=mx),ticks),(dict(now=mx,deadline=mx-5),extend)]:
                args=('Waiting',x,iv,20,[])
                want=observe(p,*args,engine='tick')
                for eng in ('tick','region','cycle','drift','auto'):
                    self.assertEqual(s.run(*args,engine=eng),want)
                self.assertEqual(want['counts'],dict(Waiting=6,Expired=15))
            # Equality allows MAX/MAX. Tampering an action to increment
            # within this feasible diagonal cell must fail native load.
            w=list(plan_words(p));pos=5+1+2+2
            for _ in range(2):pos+=1+w[pos]
            eq=pos+5;bad=w.copy();bad[eq+1:eq+3]=[2,1]
            self.reject_words(s,p,bad)
        # No relational premise => possible wrap, rejected by source proof.
        with self.assertRaises(Unsupported):self.make(source.replace('s.now<s.deadline&x.tick','x.tick'))
        # Literal query splits must coexist with strict relation bounds.
        _,p=self.make(source,qs=[query('max',None,term('now','==',mx))])
        with RegionResidentSession(p,self.lib) as s:
            args=('Waiting',dict(now=mx-5,deadline=mx),ticks,20,[])
            y=s.run(*args);self.assertEqual(y['queries']['max'],dict(count=16,first_tick=5))
            self.assertEqual(y,observe(p,*args,engine='tick'))

    def test_pinned_portfolio_selects_only_source_proven_route(self):
        from glyph.verified_region_resident import open_region_session,select_region_runtime
        _,ordinary=self.make(design(223,5,3,'u8'))
        source=(Path(__file__).resolve().parents[1]/'examples/verified_relational_deadline.glyph').read_text()
        _,relational=self.make(source)
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp);manifest=d/'portfolio.json';o=d/'ordinary.so';r=d/'relation.so';shutil.copy2(self.lib,o);shutil.copy2(self.lib,r)
            def write(m):
                data=json.dumps(m,separators=(',',':')).encode();manifest.write_bytes(data);return hashlib.sha256(data).hexdigest()
            spec=dict(format='glyph.region-runtime-portfolio.v1',ordinary=dict(path=o.name,sha256=self.sha),relational=dict(path=r.name,sha256=self.sha))
            pin=write(spec)
            self.assertEqual(select_region_runtime(ordinary,portfolio=manifest,portfolio_sha256=pin).kind,'ordinary')
            self.assertEqual(select_region_runtime(relational,portfolio=manifest,portfolio_sha256=pin).kind,'relational')
            args=('Idle',dict(total=0,phase=0),IV,100,[])
            with open_region_session(ordinary,portfolio=manifest,portfolio_sha256=pin) as session:
                self.assertEqual(session.runtime_kind,'ordinary');self.assertEqual(session.portfolio_pin,pin)
                self.assertEqual(session.run(*args),observe(ordinary,*args))
            with open_region_session(relational,portfolio=manifest,portfolio_sha256=pin) as session:
                y=session.run('Waiting',dict(now=0,deadline=100),dict(tick=True,extend=False),20,[])
                self.assertEqual(y['last_state']['now'],20);self.assertEqual(session.runtime_kind,'relational')
            with self.assertRaises(ValueError):open_region_session(ordinary,portfolio=manifest,portfolio_sha256='0'*64)
            with self.assertRaises(ValueError):open_region_session(ordinary,binary=o,runtime_sha256=self.sha,portfolio=manifest,portfolio_sha256=pin)
            # Well-formed pin and missing file on non-selected route are
            # allowed; selected bytes must be independently checked.
            r.unlink()
            with open_region_session(ordinary,portfolio=manifest,portfolio_sha256=pin) as session:self.assertEqual(session.run(*args),observe(ordinary,*args))
            with self.assertRaises(OSError):open_region_session(relational,portfolio=manifest,portfolio_sha256=pin)
            bad=dict(spec,ordinary=dict(path='../ordinary.so',sha256=self.sha))
            with self.assertRaises(ValueError):open_region_session(ordinary,portfolio=manifest,portfolio_sha256=write(bad))
            bad=dict(spec,ordinary=dict(path=o.name,sha256='0'*64))
            with self.assertRaises(ValueError):open_region_session(ordinary,portfolio=manifest,portfolio_sha256=write(bad))
            o.unlink();o.symlink_to(self.lib.resolve())
            with self.assertRaises(ValueError):open_region_session(ordinary,portfolio=manifest,portfolio_sha256=write(spec))

    def test_all_dimensions_u64_and_tamper(self):
        # Actual original traffic source has no counters.
        root=Path(__file__).resolve().parents[1];_,p=self.make((root/'examples/state_diagrams/traffic_light.glyph').read_text(),'traffic_step')
        args=('Red',{}, {'tick':True,'fault':False},100_000_000,[])
        with RegionResidentSession(p,self.lib) as s:
            self.assertEqual(s.run(*args),observe(p,*args));self.assertGreater(s.last_stats['exact_skipped'],99_000_000)
        for n in (1,2,3,4):
            fields=', '.join(f'x{j}:u64' for j in range(n))
            reset=', '.join('0' for j in range(n))
            sub=', '.join(f's.x{j}-1' if j==0 else f's.x{j}' for j in range(n))
            src=f'''+Mode=A|B
*State(mode:Mode,{fields})
*Input(reset:B)
>step(s:State,x:Input):State
  x.reset >> State(A,{reset})
  s.mode==A&s.x0>0 >> State(A,{sub})
  s.mode==A&s.x0==0 >> State(B,{', '.join(f's.x{j}' for j in range(n))})
  _ >> s
'''
            qs=[query('max',None,term('x0','==',2**64-1)),query('low',None,term('x0','!=',2**64-3)),query('end','B')]
            _,p=self.make(src,qs=qs)
            args=('A',{f'x{j}':2**64-1 for j in range(n)},{'reset':False},1000,[])
            with RegionResidentSession(p,self.lib) as s:
                self.assertEqual(s.run(*args),observe(p,*args,engine='tick'))
                # Independently corrupt the plan words, not just packet metadata.
                w=list(plan_words(p));pos=5+n
                for _ in range(n):pos+=1+w[pos]
                action=pos+1
                bad=w.copy();bad[action:action+2]=[3,1]
                self.reject_words(s,p,bad)
                bad=w.copy();bad[0]=5;self.reject_words(s,p,bad)
                bad=w.copy();bad[5+n+1]=2**64-1;self.reject_words(s,p,bad)
                qpos=pos+len(p.modes)*len(p.inputs)*len(p.table[0][0])*(1+2*n)
                bad=w.copy();bad[qpos+4]=100 # inside a broad cell, not split for equality
                self.reject_words(s,p,bad)
            with RegionResidentSession(p,self.lib,work_budget=3) as s:
                with self.assertRaises(Unsupported):s.run(*args,engine='tick')
                self.assertIsNone(s.last_stats)
        with self.assertRaises(ValueError):RegionResidentSession(p,self.lib,runtime_sha256='0'*64)
    def reject_words(self,s,p,bad):
        create=s.runtime.glyph_region_create;destroy=s.runtime.glyph_region_destroy
        e=C.create_string_buffer(256);words=(C.c_uint64*len(bad))(*bad)
        h=create(words,len(bad),fingerprint(p),e,len(e))
        if h:destroy(h)
        self.assertFalse(h,e.value)

    def test_cli_pinned_original_source_and_assertions(self):
        from test_verified_numeric_island import whole
        from glyph.verified_sim_cli import batch
        src=whole();qs=[query('cross',None,term('total','>=',25_000_000))]
        _,p,cert=__import__('glyph.verified_pure_island',fromlist=['prepare_region_island']).prepare_region_island(src,'step',qs)
        root=Path(__file__).resolve().parents[1];config=json.loads((root/'examples/verified_drift_scenarios.json').read_text())
        config['queries']=qs;config['scenarios'][0]['assertions'].append(dict(name='cross',kind='query_eventually',query='cross'))
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);gf=d/'whole.glyph';gf.write_text(src);cf=d/'cases.json';cf.write_text(json.dumps(config));out=d/'out.json'
            cmd=[sys.executable,'-m','glyph.verified_sim_cli',str(gf),str(cf),'--function','step','--region-resident-runtime',str(self.lib),'--region-resident-runtime-sha256',self.sha,'--output',str(out)]
            bad=subprocess.run(cmd,capture_output=True);self.assertNotEqual(bad.returncode,0);self.assertFalse(out.exists())
            subprocess.run(cmd+['--region-pure-island'],check=True,capture_output=True)
            got=json.loads(out.read_text());self.assertTrue(got['all_pass'])
            self.assertEqual(got['selected_executor'],'resident-region');self.assertEqual(got['native_process_count'],0)
            self.assertEqual(got['original_source_sha256'],hashlib.sha256(src.encode()).hexdigest())
            self.assertEqual(got['pure_island_certificate'],cert['island'])
            self.assertEqual(got['scenarios'][0]['queries']['cross'],dict(count=50_000_005,first_tick=49_999_996))
            self.assertEqual(got['resident_work']['logical'],200_000_000)
            self.assertEqual(got['resident_native_calls'],1)
            periodic=dict(format='glyph.verified-region.periodic.v1',queries=qs,scenarios=[
                dict(name='periodic',initial_state=dict(mode='Work',total=0,phase=0),
                     spans=[dict(duration=1000,input=IV),dict(duration=13,input=dict(IV,enable=False))],
                     repeats=95000,assertions=[dict(name='cross',kind='query_eventually',query='cross')]),
                dict(name='short',initial_state=dict(mode='Idle',total=0,phase=0),
                     spans=[dict(duration=10,input=dict(IV,reset=True)),dict(duration=10,input=IV)],
                     repeats=1000,assertions=[])])
            cf.write_text(json.dumps(periodic));out2=d/'periodic-out.json'
            cmd2=cmd.copy();cmd2[cmd2.index(str(out))]=str(out2)
            subprocess.run(cmd2+['--region-pure-island'],check=True,capture_output=True)
            y=json.loads(out2.read_text());self.assertTrue(y['all_pass']);self.assertEqual(y['resident_native_calls'],1)
            self.assertEqual(y['scenarios'][0]['ticks'],96_235_000)
            self.assertEqual(y['scenarios'][0]['queries']['cross'],dict(count=45_585_019,first_tick=50_649_982))
            self.assertEqual(y['resident_work']['logical'],96_255_000)
            self.assertEqual(sum(r['diagnostic']['charged'] for r in y['scenarios']),y['resident_work']['charged'])
            # A compact scenario cannot silently fall through to the old generated backend.
            badcmd=[sys.executable,'-m','glyph.verified_sim_cli',str(gf),str(cf),'--function','step','--output',str(d/'bad-periodic.json')]
            self.assertNotEqual(subprocess.run(badcmd,capture_output=True).returncode,0)
        with RegionResidentSession(p,self.lib,work_budget=1) as s:
            with self.assertRaises(Unsupported):batch(p,config,None,None,'auto',resident=s)
            self.assertEqual(s.work_budget,1)
