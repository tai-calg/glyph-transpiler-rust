"""Deterministic semantic model identity evidence, run separately in old/new checkout."""
import hashlib,json,dataclasses
from pathlib import Path
from enum import Enum
from glyph.assembly_frontend import parse_compilation_model
from glyph.compiler import GlyphError
def clean(x):
    if dataclasses.is_dataclass(x):
        return {'type':type(x).__name__,'fields':{f.name:clean(getattr(x,f.name)) for f in dataclasses.fields(x)}}
    if isinstance(x,dict):return {str(k):clean(v) for k,v in x.items()}
    if isinstance(x,(list,tuple)):return [clean(y) for y in x]
    if isinstance(x,(set,frozenset)):return sorted((clean(y) for y in x),key=lambda z:json.dumps(z,sort_keys=True))
    if isinstance(x,Path):return str(x)
    if isinstance(x,Enum):return clean(x.value)
    return x
rows={}
for p in sorted(Path('examples').rglob('*.glyph')):
    try:
        m=parse_compilation_model(p.read_text(),str(p))
        b=json.dumps(clean(m),sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
        rows[str(p)]={'sha256':hashlib.sha256(b).hexdigest()}
    except GlyphError as e:rows[str(p)]={'rejected':str(e)}
print(json.dumps(rows,ensure_ascii=False,sort_keys=True,indent=2))
