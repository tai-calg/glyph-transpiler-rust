import hashlib,json,shutil,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
from glyph.verified_region_resident import build
from glyph.verified_pure_island import prepare_region_island
from glyph.verified_region_native import encode,encode_batch
from test_verified_numeric_island import whole

@unittest.skipUnless(shutil.which('g++'),'g++ required')
class RegionPacketCLITests(unittest.TestCase):
    def test_schema_encode_run_stream_original_island(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);lib=d/'runtime.so';build(lib);pin=hashlib.sha256(lib.read_bytes()).hexdigest()
            src=d/'system.glyph';src.write_text(whole());cfg=json.loads((root/'examples/verified_drift_scenarios.json').read_text())
            cfg['queries']=[dict(name='cross',mode=None,terms=[dict(field='total',op='>=',value=25_000_000)])]
            cfg['scenarios'][0]['assertions'].append(dict(name='cross',kind='query_eventually',query='cross'))
            cf=d/'cases.json';cf.write_text(json.dumps(cfg));qf=d/'queries.json';qf.write_text(json.dumps(cfg['queries']))
            _,p,cert=prepare_region_island(src.read_text(),'step',cfg['queries']);pf=d/'island-proof.json';pf.write_text(json.dumps(cert))
            base=[sys.executable,'-m','glyph.verified_region_packet_cli']
            common=[str(src),'--function','step','--pure-island','--island-certificate',str(pf)]
            exe=['--runtime',str(lib),'--runtime-sha256',pin]
            def cli(action,more,success=True):
                r=subprocess.run(base+[action]+common+more,capture_output=True)
                self.assertEqual(r.returncode==0,success,r.stderr.decode());return r
            schema=d/'schema.json';packet=d/'input.bin'
            cli('describe',['--queries',str(qf),'--output',str(schema)])
            cli('encode',['--scenarios',str(cf),'--output',str(packet)])
            sch=json.loads(schema.read_text());self.assertEqual(sch['fingerprint_hex'],packet.read_bytes()[8:40].hex())
            self.assertEqual(sch['mode_order'],list(p.modes));self.assertFalse(sch['assertions_in_packet'])
            self.assertEqual(sch['pure_island_certificate'],cert['island'])
            expected=[]
            for s in cfg['scenarios']:
                u=s['initial_input'];ev=[]
                for e in s['events']:u={**u,**e['set']};ev.append((e['tick'],u))
                initial=s['initial_state'];expected.append(encode(p,initial['mode'],{k:initial[k] for k in p.counter_names},s['initial_input'],s['ticks'],ev))
            self.assertEqual(packet.read_bytes(),encode_batch(p,expected))
            raw=d/'raw.json';checked=d/'checked.json'
            cli('run',['--queries',str(qf),'--packet',str(packet),'--output',str(raw)]+exe)
            cli('run',['--scenarios',str(cf),'--packet',str(packet),'--output',str(checked)]+exe)
            a,b=json.loads(raw.read_text()),json.loads(checked.read_text())
            self.assertFalse(a['assertions_supplied']);self.assertIsNone(a['all_pass']);self.assertTrue(b['all_pass'])
            self.assertEqual(a['scenarios'][0]['queries']['cross'],dict(count=50_000_005,first_tick=49_999_996))
            self.assertEqual(a['scenarios'][0]['last_state'],b['scenarios'][0]['last_state'])
            bad_cfg=json.loads(cf.read_text());bad_cfg['scenarios'][0]['ticks']-=1;badf=d/'bad.json';badf.write_text(json.dumps(bad_cfg))
            cli('run',['--scenarios',str(badf),'--packet',str(packet),'--output',str(d/'fail.json')]+exe,False)
            cli('run',['--queries',str(qf),'--packet',str(packet),'--output',str(d/'wrongpin.json'),'--runtime',str(lib),'--runtime-sha256','0'*64],False)
            data=packet.read_bytes()
            def frame(x):return struct.pack('<I',len(x))+x
            r=subprocess.run(base+['stream']+common+['--queries',str(qf)]+exe,input=frame(data)+frame(data[:-1])+frame(data),capture_output=True,check=True)
            replies=[];buf=r.stdout;i=0
            while i<len(buf):
                n=struct.unpack_from('<I',buf,i)[0];i+=4;replies.append(json.loads(buf[i:i+n]));i+=n
            self.assertEqual([v['format'] for v in replies],['glyph.region-stream.ready.v1','glyph.region-stream.result.v1','glyph.region-stream.error.v1','glyph.region-stream.result.v1'])
            self.assertEqual(replies[1]['scenarios'],replies[3]['scenarios'])
            self.assertEqual(replies[1]['scenarios'],a['scenarios'])
            self.assertEqual(replies[0]['runtime_sha256'],pin)

            # Explicit compact periodic scenarios support the same exact
            # assertion binding; raw/stream calls do not invent assertions.
            self.assertEqual(sch['periodic_packet']['magic_ascii'],'GLYMRPT1')
            spans=[dict(duration=10,input=dict(reset=True,start=False,enable=False)),dict(duration=100,input=dict(reset=False,start=True,enable=True))]
            cfg2=dict(format='glyph.verified-region.periodic.v1',queries=cfg['queries'],scenarios=[dict(name='periodic',initial_state=dict(mode='Idle',total=0,phase=0),spans=spans,repeats=1000,assertions=[])])
            cf2=d/'periodic.json';cf2.write_text(json.dumps(cfg2));pkt2=d/'periodic.bin'
            cli('encode',['--scenarios',str(cf2),'--output',str(pkt2)])
            out2=d/'periodic.result.json'
            cli('run',['--scenarios',str(cf2),'--packet',str(pkt2),'--output',str(out2)]+exe)
            val=json.loads(out2.read_text());self.assertTrue(val['all_pass']);self.assertEqual(val['scenarios'][0]['ticks'],110000)
            self.assertGreater(val['resident_work']['exact_skipped'],109000)
            cfg2['scenarios'][0]['repeats']=1001;cf2.write_text(json.dumps(cfg2))
            cli('run',['--scenarios',str(cf2),'--packet',str(pkt2),'--output',str(d/'periodic-fail.json')]+exe,False)
            # Typed JSON stream needs no separate producer or fresh source
            # proof. Invalid independent requests and false assertions do
            # not poison the next valid request.
            cfg2['scenarios'][0]['repeats']=1000
            wrong=json.loads(json.dumps(cfg2));wrong['queries']=[]
            false=json.loads(json.dumps(cfg2));false['scenarios'][0]['assertions']=[dict(name='impossible',kind='eventually',mode='Done')]
            frames=[json.dumps(cfg).encode(),b'{"format":1,"format":2}',json.dumps(wrong).encode(),
                    json.dumps(cfg2).encode(),json.dumps(false).encode(),json.dumps(cfg2).encode()]
            r=subprocess.run(base+['stream-json']+common+['--queries',str(qf)]+exe,input=b''.join(frame(z) for z in frames),capture_output=True,check=True)
            replies=[];buf=r.stdout;i=0
            while i<len(buf):
                n=struct.unpack_from('<I',buf,i)[0];i+=4;replies.append(json.loads(buf[i:i+n]));i+=n
            self.assertEqual([v['format'] for v in replies],['glyph.region-json-stream.ready.v1','glyph.region-json-stream.result.v1','glyph.region-json-stream.error.v1','glyph.region-json-stream.error.v1','glyph.region-json-stream.result.v1','glyph.region-json-stream.result.v1','glyph.region-json-stream.result.v1'])
            self.assertTrue(replies[1]['all_pass']);self.assertTrue(replies[4]['all_pass'])
            self.assertFalse(replies[5]['all_pass']);self.assertTrue(replies[6]['all_pass'])
            self.assertEqual(replies[4]['scenarios'],replies[6]['scenarios'])
            self.assertEqual(replies[4]['resident_native_calls'],1)
            # Explicit manifest pin and routing are reported; no fallback
            # load on the unselected entry.
            manifest=d/'portfolio.json';manifest.write_text(json.dumps(dict(format='glyph.region-runtime-portfolio.v1',
                ordinary=dict(path=lib.name,sha256=pin),relational=dict(path='not-present.so',sha256=pin))))
            mpin=hashlib.sha256(manifest.read_bytes()).hexdigest()
            portfolio=['--runtime-portfolio',str(manifest),'--runtime-portfolio-sha256',mpin]
            r=subprocess.run(base+['stream-json']+common+['--queries',str(qf)]+portfolio,
                             input=frame(json.dumps(cfg2).encode()),capture_output=True,check=True)
            n=struct.unpack_from('<I',r.stdout)[0];ready=json.loads(r.stdout[4:4+n])
            self.assertEqual(ready['runtime_kind'],'ordinary');self.assertEqual(ready['portfolio_sha256'],mpin)
            self.assertEqual(ready['runtime_sha256'],pin)
            raw=d/'portfolio-raw.json'
            cli('run',['--scenarios',str(cf),'--packet',str(packet),'--output',str(raw)]+portfolio)
            self.assertEqual(json.loads(raw.read_text())['runtime_kind'],'ordinary')
            cli('run',['--scenarios',str(cf),'--packet',str(packet),'--output',str(d/'conflict.json')]+portfolio+exe,False)
