import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from glyph.verified_native_direct_cli import compile_objects,build,_OBJECTS

class NativeBuildJobsTests(unittest.TestCase):
    def test_fixed_link_order_and_all_units(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for jobs in (1,2,4):
                seen=[]
                def run(args,**kwargs):
                    target=Path(args[-1]);target.write_text(target.stem);seen.append(target.stem)
                    return subprocess.CompletedProcess(args,0)
                with patch('glyph.verified_native_direct_cli.subprocess.run',side_effect=run):
                    objects=compile_objects('c++',root,root,[],jobs)
                self.assertEqual([x.stem for x in objects],list(_OBJECTS))
                self.assertCountEqual(seen,_OBJECTS)
                self.assertEqual([x.read_text() for x in objects],list(_OBJECTS))

    def test_failure_and_bad_jobs(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with patch('glyph.verified_native_direct_cli.shutil.which',return_value='c++'), patch('glyph.verified_native_direct_cli.crypto_link_flags',return_value=(['-lcrypto'],'shared')), patch('glyph.verified_native_direct_cli.subprocess.run') as run:
                def compile(args,**kwargs):
                    self.assertIn('-c',args)
                    if 'glyph_native_direct.cpp' in args[-3]:
                        raise subprocess.CalledProcessError(1,args)
                    Path(args[-1]).touch()
                    return subprocess.CompletedProcess(args,0)
                run.side_effect=compile
                with self.assertRaises(subprocess.CalledProcessError):build(root/'lib.so',shared=True,jobs=4)
                self.assertFalse((root/'lib.so').exists())
            for n in (0,5,True,'2'):
                with self.assertRaises(ValueError):build(root/'lib.so',shared=True,jobs=n)

if __name__=='__main__':unittest.main()
