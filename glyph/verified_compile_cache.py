"""Explicit private cache for source-generated native observer binaries.

The trusted local compiler and cache directory are within the user's
authority; this is not a sandbox or protection against a malicious user
who can rewrite the executable and manifest. Cache candidates are never
reused on partial, inconsistent or tampered metadata. No system installation.
"""
import hashlib,json,os,shutil,subprocess,tempfile
from pathlib import Path
from stat import S_ISREG
FLAGS=('-std=c++20','-O3')
MAX_NATIVE_BYTES=128*1024*1024
def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        while b:=f.read(1024*1024):h.update(b)
    return h.hexdigest()
def compiler_identity(compiler):
    # Bind the actual driver content, reported version/target, and flags.
    # Including the compiler driver hash catches common same-version updates;
    # a private cache should be cleared if subordinate toolchain components
    # are changed without a version change.
    c=Path(compiler).resolve()
    return {'driver':str(c),'driver_sha256':digest(c),
            'version':subprocess.check_output([str(c),'--version'],timeout=15).decode(errors='replace'),
            'target':subprocess.check_output([str(c),'-dumpmachine'],timeout=15).decode(errors='replace'),
            'flags':list(FLAGS)}
def compile_native(source,output,cache_dir=None):
    compiler=shutil.which('g++')
    if not compiler:raise ValueError('g++ is required for verified native simulation')
    if cache_dir is None:
        subprocess.run([compiler,*FLAGS,str(source),'-o',str(output)],capture_output=True,check=True,timeout=120)
        return output,False
    # A new user-selected private directory is created if absent. Existing
    # symlink or non-private directories are rejected rather than following
    # their contents or changing their permissions.
    cache_dir=Path(cache_dir)
    if cache_dir.is_symlink():raise ValueError('cache symlink not allowed')
    cache_dir.mkdir(mode=0o700,parents=True,exist_ok=True)
    st=cache_dir.stat()
    if st.st_uid!=os.getuid() or st.st_mode&0o077:raise ValueError('cache directory must be private (0700) and owned by current user')
    cache_dir=cache_dir.resolve()
    identity={'schema':'glyph.native-observer-cache.v1','source_sha256':digest(source),'compiler':compiler_identity(compiler)}
    key=hashlib.sha256(json.dumps(identity,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    dest=cache_dir/key
    def existing():
        if not dest.exists():return None
        if dest.is_symlink() or not dest.is_dir() or dest.stat().st_uid!=os.getuid() or dest.stat().st_mode&0o077:raise ValueError('invalid cache entry')
        exe,manifest=dest/'observer',dest/'manifest.json'
        if exe.is_symlink() or manifest.is_symlink() or not exe.is_file() or not manifest.is_file():raise ValueError('incomplete cache entry; use another cache or remove entry manually')
        if manifest.stat().st_size>1024*1024:raise ValueError('cache manifest too large')
        meta=json.loads(manifest.read_text())
        if type(meta) is not dict:raise ValueError('invalid cache manifest')
        s=exe.stat()
        if (meta.get('identity')!=identity or not S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_mode&0o022
            or not os.access(exe,os.X_OK) or not 0<s.st_size<=MAX_NATIVE_BYTES
            or meta.get('binary_sha256')!=digest(exe)):
            raise ValueError('cache integrity mismatch; use another cache or remove entry manually')
        return exe
    hit=existing()
    if hit:return hit,True
    # Work in a sibling directory; publish only a fully materialized pair.
    # Concurrent creators race only at directory rename; verify winner.
    tmp=Path(tempfile.mkdtemp(prefix='.glyph-build-',dir=cache_dir))
    try:
        exe=tmp/'observer'
        subprocess.run([compiler,*FLAGS,str(source),'-o',str(exe)],capture_output=True,check=True,timeout=120)
        if not 0<exe.stat().st_size<=MAX_NATIVE_BYTES:raise ValueError('compiled binary size outside cache budget')
        os.chmod(exe,0o700)
        (tmp/'manifest.json').write_text(json.dumps({'identity':identity,'binary_sha256':digest(exe)},sort_keys=True)+'\n')
        try:tmp.rename(dest);tmp=None
        except OSError:
            if not dest.exists():raise
            winner=existing()
            if winner is None:raise ValueError('cache publish race')
            return winner,True
        return dest/'observer',False
    finally:
        if tmp is not None:shutil.rmtree(tmp)
