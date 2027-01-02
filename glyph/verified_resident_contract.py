"""Lightweight current native contract; no compiler imports."""
import hashlib
from pathlib import Path
import sys

ABI=24
RUNTIME_FORMAT='glyph.resident-trace-runtime.v24'
COMPILE_FLAGS=['-std=c11','-O3','-shared','-fPIC']

def digest(data):return hashlib.sha256(data).hexdigest()

def proof_snapshot():
    """Conservatively bind every package Python source file and Python minor
    version. A code change invalidates trusted cached source proofs even
    if their wire format has not changed. No trust in disk timestamps."""
    root=Path(__file__).resolve().parent;h=hashlib.sha256()
    h.update(f'python-{sys.version_info.major}.{sys.version_info.minor}\0'.encode())
    for p in sorted(root.glob('*.py')):
        h.update(p.name.encode());h.update(b'\0');h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()
