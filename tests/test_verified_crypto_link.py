import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from glyph.verified_crypto_link import crypto_link_flags

class CryptoLinkTests(unittest.TestCase):
    def test_shared_does_not_probe(self):
        with patch('glyph.verified_crypto_link.subprocess.run') as run:
            self.assertEqual(crypto_link_flags('cc','.',shared=True),(['-lcrypto'],'shared'))
            run.assert_not_called()

    def test_absent_archive(self):
        with patch('glyph.verified_crypto_link.subprocess.run',
                   return_value=subprocess.CompletedProcess([],0,stdout='libcrypto.a')):
            self.assertEqual(crypto_link_flags('cc','.'),(['-lcrypto'],'shared'))

    def test_dependency_metadata_and_failed_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/'libcrypto.a';a.touch()
            def response(args,**kwargs):
                if args[0]=='cc' and '-print-file-name=libcrypto.a' in args:
                    return subprocess.CompletedProcess(args,0,stdout=str(a))
                if args[0]=='pkg-config':
                    return subprocess.CompletedProcess(args,0,stdout='-lcrypto -lz -lzstd -pthread')
                self.assertEqual(args[-4:],[str(a),'-lz','-lzstd','-pthread'])
                self.assertIn('SHA256_Final',kwargs['input'])
                return subprocess.CompletedProcess(args,0 if self.ok else 1)
            with patch('glyph.verified_crypto_link.shutil.which',return_value='pkg-config'), patch('glyph.verified_crypto_link.subprocess.run',side_effect=response):
                self.ok=True
                self.assertEqual(crypto_link_flags('cc',tmp),([str(a),'-lz','-lzstd','-pthread'],'static-sha'))
                self.ok=False
                self.assertEqual(crypto_link_flags('cc',tmp),(['-lcrypto'],'shared'))

    def test_no_metadata_archive_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/'libcrypto.a';a.touch()
            with patch('glyph.verified_crypto_link.shutil.which',return_value=None), patch('glyph.verified_crypto_link.subprocess.run',side_effect=[
                subprocess.CompletedProcess([],0,stdout=str(a)),subprocess.CompletedProcess([],0)
            ]):
                self.assertEqual(crypto_link_flags('cc',tmp),([str(a)],'static-sha'))

    @unittest.skipUnless(shutil.which('g++') and Path('/usr/include/openssl/sha.h').exists(),'C++ OpenSSL')
    def test_real_link(self):
        cc=shutil.which('g++')
        with tempfile.TemporaryDirectory() as tmp:
            flags,mode=crypto_link_flags(cc,tmp)
            self.assertIn(mode,('static-sha','shared'))
            if mode=='static-sha':
                p=Path(tmp)/'crypto-link-probe';self.assertTrue(p.is_file())
                if shutil.which('ldd'):
                    self.assertNotIn('libcrypto.so',subprocess.check_output(['ldd',str(p)],text=True))
            else:self.assertEqual(flags,['-lcrypto'])

if __name__=='__main__':unittest.main()
