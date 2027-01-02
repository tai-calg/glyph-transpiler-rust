import contextlib,io,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from glyph.verified_trace_session import Runtime,Program,Batch,EventBuffer,digest
from glyph.verified_resident_trace_cli import runtime_main
from glyph.verified_trace_session_cli import main
from test_verified_bit_trace_joint_affine import crc,jump,TARGET
ROOT=Path(__file__).resolve().parents[1]/'examples'

class SessionCLI(unittest.TestCase):
    def test_pinned_runtime_and_manifest_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);rt=d/'rt';self.assertEqual(runtime_main(['--output',str(rt)]),0)
            self.assertEqual(runtime_main(['--output',str(rt),'--verify']),0)
            pin=digest((rt/'resident.so').read_bytes())
            with Runtime.from_pinned(rt,pin) as r:
                self.assertEqual(r.build_ms,0);self.assertEqual(r.artifact_pin,pin)
                with Program(r,ROOT/'verified_gated_crc32_byte.glyph','step','p',['b0']) as p:
                    b=Batch.runs(p.sample_bits,[(100_000_000,0)]);self.assertEqual(p.execute_into(123,b,EventBuffer(0)).final_state,jump(123,0,100_000_000))
            with patch('glyph.verified_trace_session.C.CDLL',side_effect=AssertionError('must not load unpinned bytes')):
                with self.assertRaisesRegex(ValueError,'pin mismatch'):Runtime.from_pinned(rt,'0'*64)
                meta=rt/'runtime.json';old=meta.read_bytes();m=json.loads(old);m['source_hashes']['glyph_resident_trace.c']='0'*64;meta.write_text(json.dumps(m))
                with self.assertRaisesRegex(ValueError,'manifest'):Runtime.from_pinned(rt,pin)
                meta.write_bytes(old)
                old=(rt/'resident.so').read_bytes();(rt/'resident.so').write_bytes(old[:-1]+bytes([old[-1]^1]))
                with self.assertRaisesRegex(ValueError,'pin mismatch'):Runtime.from_pinned(rt,pin)
                (rt/'resident.so').write_bytes(old)
            # Multi-input cases, one runtime and one fresh source proof plus
            # compiled, group calibration only for comparable workload signatures.
            raw=Batch.samples(16,[1,2,3,4]*32).data;(d/'samples.bin').write_bytes(raw)
            cases=[
                dict(mode='runs',state=123,event_capacity=0,values=[[100_000_000,0]]),
                dict(mode='runs',state=456,event_capacity=0,values=[[100_000_000,0]]),
                dict(mode='raw-file',state=1,event_capacity=0,file='samples.bin'),
                dict(mode='periodic',state=2,event_capacity=0,values=[1,2,3,4],repeats=32,tail=0),
                dict(mode='samples',state=TARGET,event_capacity=1,values=[256])]
            mf=d/'batch.json';mf.write_text(json.dumps(dict(cases=cases)));out=d/'result.json'
            a=[str(ROOT/'verified_gated_crc32_byte.glyph'),'--function','step','--pulse','p','--project-field','b0','--batch',str(mf),'--runtime',str(rt),'--runtime-sha256',pin,'--engine','dual','--calibrate']
            self.assertEqual(main(a+['--output',str(out)]),0);r=json.loads(out.read_text())
            self.assertEqual(r['runtime_build_ms'],0);self.assertEqual(r['runtime_binary_pin'],pin)
            self.assertEqual(r['cases'][0]['final_state'],jump(123,0,100_000_000));self.assertEqual(r['cases'][1]['final_state'],jump(456,0,100_000_000))
            self.assertEqual(r['cases'][-1]['events'],[[0,crc(TARGET,0)|(1<<32)]])
            self.assertTrue(any(c['group_cases']==2 for c in r['calibrations']))
            for j in (2,3):
                x=cases[j]['state']
                for u in [1,2,3,4]*32:x=crc(x,u)
                self.assertEqual(r['cases'][j]['final_state'],x)
            old=out.read_bytes();self.assertEqual(main(a+['--output',str(out)]),2);self.assertEqual(out.read_bytes(),old)
            mf.write_text(json.dumps(dict(cases=[dict(mode='raw-file',state=0,event_capacity=0,file='../outside.bin')])))
            nofile=d/'no-result.json';self.assertEqual(main(a+['--output',str(nofile)]),2);self.assertFalse(nofile.exists())
            mf.write_text('{"cases":[],"cases":[]}')
            self.assertEqual(main(a),2)
            mf.write_text(json.dumps(dict(cases=[dict(mode='samples',state=123,event_capacity=0,values=[0,0])])))
            plain=[x for x in a if x not in ('--engine','dual','--calibrate')]
            stdout=io.StringIO()
            with contextlib.redirect_stdout(stdout):self.assertEqual(main(plain),0)
            self.assertEqual(json.loads(stdout.getvalue())['cases'][0]['final_state'],crc(crc(123,0),0))

    def test_pinned_source_plan_binding_and_lazy_execution(self):
        from glyph.verified_trace_session import Program,Runtime,EventBuffer,Batch,digest
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);src=d/'source.glyph';src.write_bytes((ROOT/'verified_gated_crc32_byte.glyph').read_bytes())
            rt=d/'runtime';self.assertEqual(runtime_main(['--output',str(rt)]),0);rpin=digest((rt/'resident.so').read_bytes())
            with Runtime.from_pinned(rt,rpin) as r:
                with Program(r,src,'step','p',['b0']) as p:
                    # Editing the returned metadata copy may not corrupt the
                    # already admitted immutable proof/plan.
                    p.resident_proof['plan']['source_sample_bits']=8
                    pin=p.export_pinned_plan(d/'plan')
                plan=d/'plan';mf=plan/'manifest.json';old=mf.read_bytes();pf=plan/'plan.bin';oldp=pf.read_bytes()
                with patch('glyph.verified_trace_session.parse_compilation_model',side_effect=AssertionError('pinned execution should not parse source')):
                    with Program.from_pinned_plan(r,src,'step','p',['b0'],plan,pin) as p:
                        b=Batch.runs(p.sample_bits,[(100_000_000,0)]);self.assertEqual(p.execute_into(123,b,EventBuffer(0)).final_state,jump(123,0,100_000_000))
                        self.assertEqual(p.proof_ms,0);self.assertIsNone(p._model);self.assertEqual(p.plan_pin,pin)
                    with self.assertRaises(ValueError):Program.from_pinned_plan(r,src,'step','p',['b0'],plan,'0'*64)
                    with self.assertRaisesRegex(ValueError,'source/projection'):Program.from_pinned_plan(r,src,'step','p',['p'],plan,pin)
                    src.write_bytes(src.read_bytes()+b'\n')
                    with self.assertRaisesRegex(ValueError,'source/projection'):Program.from_pinned_plan(r,src,'step','p',['b0'],plan,pin)
                    src.write_bytes((ROOT/'verified_gated_crc32_byte.glyph').read_bytes())
                    pf.write_bytes(oldp[:-1]+bytes([oldp[-1]^1]))
                    with self.assertRaisesRegex(ValueError,'plan bytes'):Program.from_pinned_plan(r,src,'step','p',['b0'],plan,pin)
                    pf.write_bytes(oldp)
                    # Even a newly pinned but malformed metadata shape cannot
                    # size the caller's native buffer differently from the blob.
                    m=json.loads(old);m['proof']['plan']['source_sample_bits']=8;bad=json.dumps(m).encode();mf.write_bytes(bad)
                    with self.assertRaisesRegex(ValueError,'metadata/binary'):Program.from_pinned_plan(r,src,'step','p',['b0'],plan,digest(bad))
                    m=json.loads(old);m['compiler_snapshot']='0'*64;bad=json.dumps(m).encode();mf.write_bytes(bad)
                    with self.assertRaisesRegex(ValueError,'snapshot'):Program.from_pinned_plan(r,src,'step','p',['b0'],plan,digest(bad))
                    mf.write_bytes(old)
            cases=d/'cases.json';cases.write_text(json.dumps(dict(cases=[dict(mode='runs',state=123,event_capacity=0,values=[[100_000_000,0]])])))
            args=[str(src),'--function','step','--pulse','p','--project-field','b0','--batch',str(cases),'--runtime',str(rt),'--runtime-sha256',rpin]
            buff=io.StringIO()
            with contextlib.redirect_stdout(buff):self.assertEqual(main(args+['--plan',str(plan),'--plan-sha256',pin]),0)
            result=json.loads(buff.getvalue());self.assertEqual(result['source_proof_ms'],0);self.assertEqual(result['cases'][0]['final_state'],jump(123,0,100_000_000))
            self.assertEqual(result['source_plan_pin'],pin)
            buff=io.StringIO()
            with contextlib.redirect_stdout(buff):self.assertEqual(main(args+['--export-plan',str(d/'export')]),0)
            result=json.loads(buff.getvalue());self.assertEqual(result['exported_plan_pin'],digest((d/'export'/'manifest.json').read_bytes()))

    def test_local_stream_reuses_proof_and_recovers_request_errors(self):
        import subprocess,sys,os
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);rt=d/'rt';self.assertEqual(runtime_main(['--output',str(rt)]),0)
            pin=digest((rt/'resident.so').read_bytes());src=ROOT/'verified_gated_crc32_byte.glyph'
            args=[sys.executable,'-m','glyph.verified_trace_session_cli',str(src),'--function','step','--pulse','p','--project-field','b0','--stream-dir',str(d),'--runtime',str(rt),'--runtime-sha256',pin]
            with subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,env=dict(os.environ,PYTHONPATH=str(ROOT.parent))) as proc:
                try:
                    ready=json.loads(proc.stdout.readline());self.assertEqual(ready['format'],'glyph.trace-stream-ready.v1')
                    def ask(text):
                        proc.stdin.write(text+'\n');proc.stdin.flush();return json.loads(proc.stdout.readline())
                    x=dict(cases=[dict(mode='runs',state=123,event_capacity=0,values=[[100_000_000,0]])])
                    a=ask(json.dumps(x));self.assertEqual(a['cases'][0]['final_state'],jump(123,0,100_000_000))
                    self.assertEqual(ask('{"cases":[],"cases":[]}')['format'],'glyph.trace-stream-error.v1')
                    self.assertEqual(ask(json.dumps(dict(cases=[dict(mode='raw-file',state=0,event_capacity=0,file='../no')])) )['format'],'glyph.trace-stream-error.v1')
                    self.assertEqual(ask(json.dumps(dict(cases=[dict(mode='samples',state=TARGET,event_capacity=0,values=[256])])) )['format'],'glyph.trace-stream-error.v1')
                    y=ask(json.dumps(x));self.assertEqual(y['request'],5);self.assertEqual(y['cases'][0]['final_state'],a['cases'][0]['final_state'])
                    proc.stdin.close();self.assertEqual(proc.wait(timeout=30),0)
                finally:
                    if proc.poll() is None:proc.kill()
