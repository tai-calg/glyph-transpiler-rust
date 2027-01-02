"""Native numeric producer is independently cross-checked against typed source input."""
import copy,ctypes as C,hashlib,json,shutil,tempfile,unittest
from pathlib import Path
from glyph.verified_native_direct_cli import build
from glyph.verified_native_direct_library import NativeDirectLibrary,NumericScenarioV1
from glyph.verified_native_packet_encoder import NativePacketEncoder
from test_verified_native_region_frontend import generated
from test_verified_native_island import wrap
from test_verified_native_packet import sidecar
import test_verified_native_multi_frontend as fixture

def digit(domain,value):
    return next(i for i,v in enumerate(domain) if type(v) is type(value) and v==value)

def index(fields,obj):
    n=0
    for f in fields:n=n*len(f['domain'])+digit(f['domain'],obj[f['name']])
    return n

def numeric_items(schema,scenarios):
    """Test/sampling adapter. Numeric production input needs no such conversion.
    Creates native-layout input directly from typed application data, not packets."""
    if isinstance(schema,(str,bytes)):schema=json.loads(schema)
    items=(NumericScenarioV1*len(scenarios))();keep=[]
    def buf(typ,values):
        a=(typ*len(values))(*values);keep.append(a);return a
    multi=schema['contract']['format']=='glyph.verified-multi-control.scenarios.v1'
    periodic=schema['contract']['format']=='glyph.verified-region.periodic.v1'
    for i,s in enumerate(scenarios):
        x=items[i];initial=s['initial_state']
        if multi:
            roots=schema['roots'];children=schema['affine_children']
            x.ticks=s['ticks'];x.root_count=len(roots);x.word_count=len(children)
            x.root_states=buf(C.c_uint8,[index(r['state_fields'],initial[r['field']]) for r in roots])
            x.state_words=buf(C.c_uint64,[sum(int(initial[d['field']][f])<<j for j,f in enumerate(d['state_bits'])) for d in children])
            current={k:dict(v) for k,v in s['initial_input'].items()}
            def snap():
                k=tuple(index(r['input_fields'],current[r['input_field']]) for r in roots)
                ext=sum(int(current[a][b])<<j for j,(a,b) in enumerate(schema['external_bits']))
                return bytes(k)+ext.to_bytes(schema['external_bytes'],'little')
            snapshots=bytearray(snap());ts=[];memo={}
            for event in s['events']:
                for k,v in event['set'].items():current[k].update(v)
                key=tuple(v for k in schema['input_products'] for v in (current[k['field']][f['name']] for f in k['fields']))
                if key not in memo:memo[key]=snap()
                snapshots.extend(memo[key]);ts.append(event['tick'])
            x.snapshots=buf(C.c_uint8,snapshots);x.snapshot_bytes=len(snapshots)
        else:
            x.initial_mode=digit(schema['modes'],initial[schema['mode_field']])
            counters=[initial[c['name']] for c in schema['counters']]
            x.word_count=len(counters);x.state_words=buf(C.c_uint64,counters) if counters else None
            fields=schema['input_fields'];ins=[];ts=[]
            if periodic:
                x.repeats=s['repeats'];x.initial_input=index(fields,s['spans'][0]['input'])
                for span in s['spans']:ts.append(span['duration']);ins.append(index(fields,span['input']))
                x.ticks=sum(ts)*x.repeats
            else:
                x.ticks=s['ticks'];cur=dict(s['initial_input']);x.initial_input=index(fields,cur)
                for event in s['events']:
                    cur.update(event['set']);ts.append(event['tick']);ins.append(index(fields,cur))
            x.region_inputs=buf(C.c_uint16,ins) if ins else None;x.region_input_count=len(ins)
        x.times=buf(C.c_uint64,ts) if ts else None;x.event_count=len(ts)
    return items,keep

class NumericPacketTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('g++') or not Path('/usr/include/openssl/sha.h').exists():raise unittest.SkipTest('C++20 OpenSSL')
        cls.temp=tempfile.TemporaryDirectory();p=Path(cls.temp.name)/'direct.so';pin=build(p,shared=True)['sha256'];cls.lib=NativeDirectLibrary(p,pin)
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()
    def compare(self,raw,cfg,island=False):
        contract=sidecar(cfg)['contract']
        with self.lib.prepare(raw,json.dumps(contract),'step',pure_island=island) as p:
            schema=p.artifacts()['packet-schema']
            items,keep=numeric_items(schema,cfg['scenarios'])
            native=p.pack_numeric(items);pck=native['packet'];rep=json.loads(native['report'])
            self.assertEqual(rep['packet_sha256'],hashlib.sha256(pck).hexdigest())
            self.assertEqual(rep['packet_bytes'],len(pck))
            side,ref,pin=NativePacketEncoder(schema).encode(cfg['scenarios'])
            self.assertEqual(ref,pck)
            a,v=p.run(side,pck,pin)
            b,w=self.lib.run(raw,json.dumps(cfg),'step',pure_island=island)
            self.assertEqual(a,b)
            for f in ('plan','packet','result','report'):self.assertEqual(v[f],w[f],f)
            self.assertEqual(p.pack_numeric(items),native)
    def test_routes(self):
        for width in (8,64):
            for rel in (False,True):
                raw,cfg=generated(width,rel,reverse=rel);cfg['scenarios']=cfg['scenarios'][:4]
                self.compare(raw,cfg)
                if rel:self.compare(wrap(raw,'State',True),cfg,True)
        raw,cfg=generated(64,True);cfg['format']='glyph.verified-region.periodic.v1';cfg['scenarios']=cfg['scenarios'][:3]
        for i,s in enumerate(cfg['scenarios']):
            for k in ('ticks','initial_input','events'):s.pop(k)
            s['spans']=[dict(duration=3,input=dict(x='Run',enable=True)),dict(duration=2,input=dict(x='Hold',enable=False))];s['repeats']=1+i*100;s['assertions']=[]
        self.compare(raw,cfg)
        for n in (7,63):
            raw,cfg=fixture.NativeFrontendTests.generated(None,n,n//2);cfg['scenarios']=cfg['scenarios'][:4]
            self.compare(raw,cfg)
            self.compare(wrap(raw,'Top'),cfg,True)
        raw='+Mode=Idle|Done\n*State(mode:Mode)\n*Input(go:B)\n>step(s:State,x:Input):State\n  x.go >> State(Done)\n  _ >> s\n'
        cfg=dict(format='glyph.verified-region.scenarios.v1',scenarios=[dict(name='zero',ticks=10,initial_state=dict(mode='Idle'),initial_input=dict(go=False),events=[dict(tick=3,set=dict(go=True))],assertions=[])])
        self.compare(raw,cfg)
    def test_small_root_tuple_and_generic_fallback(self):
        # Root arity 1..5, with and without an external bit. Arity 5
        # deliberately uses the unchanged generic writer.
        for n in range(1,6):
            for ext in (False,True):
                roots=[f'r{k}' for k in range(n)];inputs=[f'c{k}' for k in range(n)]
                raw='\n'.join(['*RA(gate:B)','*CI(go:B)',
                   '>fa(s:RA,x:CI):RA=RA(x.go)',
                   '*D(x0:B,x1:B,x2:B)','*DI(enable:B,inject:B)','*Ext(inject:B)',
                   '>fd(s:D,x:DI):D','  x.enable >> D(s.x1,s.x2,s.x0!=x.inject)','  _ >> s',
                   '*Top('+','.join([f'{k}:RA' for k in roots]+['d:D'])+')',
                   '*In('+','.join([f'{k}:CI' for k in inputs]+(['ext:Ext'] if ext else []))+')',
                   '>step(s:Top,x:In):Top=Top('+','.join([f'fa(s.{r},x.{i})' for r,i in zip(roots,inputs)]+['fd(s.d,DI(s.r0.gate,'+('x.ext.inject' if ext else 'x.c0.go')+'))'])+')',''])
                components={k:{'backend':'finite','queries':[]} for k in roots};components['d']={'backend':'affine','queries':[]}
                initial_state={k:{'gate':False} for k in roots};initial_state['d']={'x0':True,'x1':False,'x2':False}
                initial_input={k:{'go':False} for k in inputs}
                if ext:initial_input['ext']={'inject':False}
                rows=[]
                for j in range(17):
                    snap={k:{'go':bool((j>>i)&1)} for i,k in enumerate(inputs)}
                    if ext:snap['ext']={'inject':bool(j%2)}
                    rows.append({'tick':j*2,'set':snap})
                cfg={'format':'glyph.verified-multi-control.scenarios.v1','components':components,'scenarios':[{'name':'empty','ticks':1,'initial_state':initial_state,'initial_input':initial_input,'events':[],'assertions':{k:[] for k in components}},{'name':'varied','ticks':35,'initial_state':initial_state,'initial_input':initial_input,'events':rows,'assertions':{k:[] for k in components}}]}
                with self.subTest(roots=n,external=ext):self.compare(raw,cfg)
    def test_rootless_numeric_and_empty_top_input(self):
        from test_verified_native_rootless_affine import rootless
        from test_verified_native_held_affine import auto
        from glyph.verified_native_auto_verify import verify
        for empty in (False,True):
            raw,cfg=rootless(13,constructor=empty)
            if empty:
                raw=raw.replace('*In(drive:DI)','*In()').replace('DI(x.drive.enable,x.drive.inject,x.drive.mix)','DI(true,false,true)')
                for row in cfg['scenarios']:
                    row['initial_input']={};row['events']=[];row['assertions']={'d':[],'e':[]}
            self.compare(raw,cfg)
            contract=sidecar(cfg)['contract']
            with self.lib.prepare(raw,json.dumps(contract),'step') as p:
                schema=p.artifacts()['packet-schema'];items,keep=numeric_items(schema,cfg['scenarios'])
                for x in items:
                    self.assertEqual(x.root_count,0);x.root_states=None
                    if empty:self.assertEqual(x.snapshot_bytes,0);x.snapshots=None
                expected=p.pack_numeric(items)['packet']
                out=(C.c_uint8*len(expected))()
                n,pin=p.pack_numeric_into(items,out)
                self.assertEqual((n,bytes(out),pin),(len(expected),expected,hashlib.sha256(expected).hexdigest()))
                meta,oracle,op=NativePacketEncoder(schema).encode(cfg['scenarios'])
                self.assertEqual(expected,oracle)
                a,v=p.run(meta,oracle,op)
                req=auto(cfg);b,w=self.lib.run(raw,json.dumps(req),'step')
                self.assertEqual((a,v['result']),(b,w['result']))
                self.assertTrue(verify(raw,'step',req,json.loads(w['resolved-contract']),w['plan'])['verified'])
                items[0].root_count=1
                with self.assertRaises(ValueError):p.pack_numeric(items)
            if empty:
                with self.assertRaises(ValueError):self.lib.run(raw.replace('*In()','*In()\n*Unused()'),json.dumps(auto(cfg)),'step')

    def test_preallocated_destination(self):
        raw,cfg=fixture.NativeFrontendTests.generated(None,63,31);cfg['scenarios']=cfg['scenarios'][:4]
        cases=[(raw,cfg)]
        raw,cfg=generated(8,False);cfg['scenarios']=cfg['scenarios'][:4];cases.append((raw,cfg))
        for raw,cfg in cases:
            with self.lib.prepare(raw,json.dumps(sidecar(cfg)['contract']),'step') as p:
                items,keep=numeric_items(p.artifacts()['packet-schema'],cfg['scenarios'])
                ref=p.pack_numeric(items);expected=ref['packet'];digest=json.loads(ref['report'])['packet_sha256']
                buf=(C.c_uint8*(len(expected)+17))();buf[-1]=177
                used,pin=p.pack_numeric_into(items,buf)
                self.assertEqual((used,pin,bytes(buf[:used]),buf[-1]),(len(expected),digest,expected,177))
                with self.assertRaises(ValueError):p.pack_numeric_into(items,(C.c_uint8*(len(expected)-1))())
                x=items[0];old=x.state_words;old_words=[old[i] for i in range(x.word_count)]
                ptr=C.cast(buf,C.POINTER(C.c_uint64))
                for i,w in enumerate(old_words):ptr[i]=w
                snapshot=bytes(buf);x.state_words=ptr
                with self.assertRaises(ValueError):p.pack_numeric_into(items,buf)
                self.assertEqual(bytes(buf),snapshot);x.state_words=old
                x.event_count=100001
                with self.assertRaises(ValueError):p.pack_numeric_into(items,buf)
    def reject_edits(self,raw,cfg,edits):
        with self.lib.prepare(raw,json.dumps(sidecar(cfg)['contract']),'step') as p:
            schema=p.artifacts()['packet-schema'];expected=p.pack_numeric(numeric_items(schema,cfg['scenarios'])[0])
            for name,edit in edits:
                items,keep=numeric_items(schema,cfg['scenarios']);edit(items[0])
                with self.subTest(name=name),self.assertRaises(ValueError):p.pack_numeric(items)
            self.assertEqual(p.pack_numeric(numeric_items(schema,cfg['scenarios'])[0]),expected)
    def test_invalid_numeric_values_and_dimensions(self):
        raw,cfg=fixture.NativeFrontendTests.generated(None,63,31);cfg['scenarios']=cfg['scenarios'][2:4]
        self.reject_edits(raw,cfg,[
            ('root_index',lambda x:x.root_states.__setitem__(0,255)),
            ('affine_high_bit',lambda x:x.state_words.__setitem__(0,1<<63)),
            ('snapshot_index',lambda x:x.snapshots.__setitem__(0,255)),
            ('shared_root_inconsistent',lambda x:x.snapshots.__setitem__(0,(x.snapshots[0]+1)%4)),
            ('external_padding',lambda x:x.snapshots.__setitem__(2,255)),
            ('snapshot_length',lambda x:setattr(x,'snapshot_bytes',x.snapshot_bytes-1)),
            ('root_length',lambda x:setattr(x,'root_count',0)),
            ('word_length',lambda x:setattr(x,'word_count',0)),
            ('null',lambda x:setattr(x,'snapshots',None)),
            ('event_order',lambda x:x.times.__setitem__(1,0)),
            ('event_horizon',lambda x:x.times.__setitem__(0,x.ticks)),
            ('large_count',lambda x:setattr(x,'event_count',100001)),
            ('unused_region',lambda x:setattr(x,'initial_input',1)),
        ])
        raw,cfg=generated(8,False);cfg['scenarios']=cfg['scenarios'][2:4]
        self.reject_edits(raw,cfg,[
            ('counter',lambda x:x.state_words.__setitem__(0,256)),
            ('bad_index',lambda x:x.region_inputs.__setitem__(0,65535)),
            ('mode',lambda x:setattr(x,'initial_mode',65535)),
            ('initial_input',lambda x:setattr(x,'initial_input',65535)),
            ('region_length',lambda x:setattr(x,'region_input_count',0)),
            ('wrong_repeat',lambda x:setattr(x,'repeats',1)),
            ('event_order',lambda x:x.times.__setitem__(1,0)),
            ('word_length',lambda x:setattr(x,'word_count',0)),
            ('null',lambda x:setattr(x,'state_words',None)),
        ])
        raw,cfg=generated(8,False);cfg['format']='glyph.verified-region.periodic.v1';cfg['scenarios']=cfg['scenarios'][:1]
        for s in cfg['scenarios']:
            for k in ('ticks','initial_input','events'):s.pop(k)
            s.update(spans=[dict(duration=3,input=dict(x='Run',enable=True)),dict(duration=2,input=dict(x='Hold',enable=False))],repeats=100,assertions=[])
        self.reject_edits(raw,cfg,[
            ('repeat',lambda x:setattr(x,'repeats',0)),
            ('repeat_mismatch',lambda x:setattr(x,'repeats',99)),
            ('span_zero',lambda x:x.times.__setitem__(0,0)),
            ('first_input_mismatch',lambda x:setattr(x,'initial_input',0)),
        ])
if __name__=='__main__':unittest.main()
