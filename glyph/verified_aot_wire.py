"""Lightweight wire constants and trusted artifact IO, no compiler imports."""
import hashlib,struct,os
from pathlib import Path

REGION_MAX_WORDS=200_000
REGION_HEADER=struct.Struct('<8s32s32s32sQ')
REGION_MAGIC=b'GLYMPLN1'
MULTI_MAX_BYTES=16_200_000
MULTI_HEADER=struct.Struct('<8s32s32s32sQQ')
MULTI_MAGIC=b'GLYMMPL1'

def pinned_digest(raw,pin):
    if type(pin) is not str or len(pin)!=64 or any(c not in '0123456789abcdef' for c in pin) or hashlib.sha256(raw).hexdigest()!=pin:
        raise ValueError('prepared plan SHA256 mismatch')

def bounded(path,maximum):
    with Path(path).open('rb') as f:raw=f.read(maximum+1)
    if len(raw)>maximum:raise ValueError('prepared input size')
    return raw

def write(path,data):
    if path.exists():raise ValueError('output exists')
    temp=path.with_name(path.name+f'.partial.{os.getpid()}')
    created=False
    try:
        with temp.open('xb') as f:
            created=True;f.write(data)
        os.link(temp,path)
    finally:
        if created:temp.unlink(missing_ok=True)

