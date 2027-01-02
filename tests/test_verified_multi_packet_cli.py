import json,shutil,subprocess,sys,tempfile,unittest,hashlib,struct
from pathlib import Path
from glyph.verified_multi_resident import build,MultiResidentSession
from glyph.verified_multi_packet_cli import horizons
from glyph.verified_multi_native import layout
from glyph.verified_multi_control import prepare_multi
from glyph.assembly_frontend import parse_compilation_model
class PacketCLITests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('g++'),'g++ required')
    def test_schema_encode_external_packet_and_exact_checks(self):
        root=Path(__file__).resolve().parents[1];src=root/'examples/verified_multi_control.glyph';cfg=root/'examples/verified_multi_control_scenarios.json'
        with tempfile.TemporaryDirectory() as d:
            q=Path(d);p=q/'spec.json';p.write_text(json.dumps({'components':json.loads(cfg.read_text())['components']}))
            so=build(q/'runtime.so');pin=hashlib.sha256(so.read_bytes()).hexdigest();schema=q/'schema.json';packet=q/'input.bin';out=q/'out.json';full=q/'full.json'
            def cmd(mode,spec,dest,*args):
                return subprocess.run([sys.executable,'-m','glyph.verified_multi_packet_cli',mode,str(src),str(spec),'--function','step','--output',str(dest),*map(str,args)],capture_output=True,text=True)
            self.assertEqual(cmd('describe',p,schema).returncode,0)
            self.assertEqual(cmd('encode',cfg,packet).returncode,0)
            desc=json.loads(schema.read_text());data=packet.read_bytes();self.assertEqual(bytes.fromhex(desc['fingerprint_hex']),data[:32])
            self.assertTrue(desc['roots'] and desc['affine_children'])
            self.assertEqual(cmd('run',p,out,'--packet',packet,'--runtime',so,'--runtime-sha256',pin).returncode,0)
            self.assertEqual(cmd('run',cfg,full,'--packet',packet,'--runtime',so,'--runtime-sha256',pin).returncode,0)
            a,b=(json.loads(x.read_text()) for x in (out,full))
            self.assertFalse(a['assertions_supplied']);self.assertTrue(b['all_pass'])
            self.assertEqual([(x['ticks'],x['last_state'],x['observations']) for x in a['scenarios']],[(x['ticks'],x['last_state'],x['observations']) for x in b['scenarios']])
            m=parse_compilation_model(src.read_text(),str(src));proof=prepare_multi(m,'step',json.loads(p.read_text())['components'],diagnostics='lanes');l=layout(proof)
            one=MultiResidentSession(proof,so,runtime_sha256=pin)
            two=MultiResidentSession(proof,so,runtime_sha256=pin);self.assertIs(one.runtime,two.runtime)
            changed=q/'changed.so';changed.write_bytes(so.read_bytes()+b'X')
            with self.assertRaisesRegex(ValueError,'SHA256 mismatch'):MultiResidentSession(proof,changed,runtime_sha256=pin)
            for bad in (data[:-1],b'X'+data[1:],data+b'X'):
                with self.assertRaises(ValueError):horizons(l,bad)
            bad=q/'bad.bin';bad.write_bytes(data[:66]+bytes([data[66]^1])+data[67:])
            self.assertNotEqual(cmd('run',p,q/'bad.json','--packet',bad,'--runtime',so,'--runtime-sha256',pin).returncode,0);self.assertFalse((q/'bad.json').exists())
            self.assertNotEqual(cmd('run',p,q/'bad-pin.json','--packet',packet,'--runtime',so,'--runtime-sha256','0'*64).returncode,0)
            self.assertFalse((q/'bad-pin.json').exists())
            def frame(payload):return struct.pack('<I',len(payload))+payload
            cmdline=[sys.executable,'-m','glyph.verified_multi_packet_cli','stream',str(src),str(p),'--function','step','--runtime',str(so),'--runtime-sha256',pin]
            stream=subprocess.run(cmdline,input=frame(data)+frame(b'X'+data[1:])+frame(data),capture_output=True)
            self.assertEqual(stream.returncode,0);buf=stream.stdout;messages=[];i=0
            while i<len(buf):
                n=struct.unpack_from('<I',buf,i)[0];i+=4;messages.append(json.loads(buf[i:i+n]));i+=n
            self.assertEqual([x['format'] for x in messages],['glyph.multi-packet-stream-ready.v1','glyph.multi-packet-stream-result.v1','glyph.multi-packet-stream-error.v1','glyph.multi-packet-stream-result.v1'])
            self.assertEqual(messages[1]['scenarios'],messages[3]['scenarios'])
            self.assertEqual(messages[0]['runtime_sha256'],pin)
