"""Independent reconstruction of native standalone multi proof semantics.

The native compiler deduplicates matrices differently and uses a distinct
source-bound fingerprint. Reconstruct the existing Python source proof
then compare the complete finite table, observation coverage and every
affine action as an exact GF(2) column tuple and constant. Not sampling or
machine-code equivalence. Packet/output fingerprints may differ only
because the native proof identity has a different protocol.
"""
import argparse,hashlib,json,struct,sys,time
from pathlib import Path
from .verified_aot_wire import MULTI_HEADER,MULTI_MAGIC,MULTI_MAX_BYTES,bounded
from .verified_cli_json import strict_json

class Cursor:
    def __init__(self,words):self.w=words;self.i=0
    def take(self,n=1):
        if type(n) is not int or n<0 or n>len(self.w)-self.i:raise ValueError('truncated plan words')
        x=self.w[self.i:self.i+n];self.i+=n;return x
    def one(self):return self.take()[0]
    def finish(self):
        if self.i!=len(self.w):raise ValueError('plan trailing words')

def canonical_words(words):
    c=Cursor(words);header=c.take(8);nr,nd,ns,ni,ne,no,eb,ow=header
    if not (0<=nr<=8 and 1<=nd<=16 and 1<=ns<=256 and 1<=ni<=65536 and 1<=ne<=256 and 0<=no<=2048 and ns*ni<=65536 and ns*ne<=65536 and ni*ne<=65536):raise ValueError('plan dimensions')
    if (nr and not no) or (not nr and (ns!=1 or ni!=1 or no!=0)):raise ValueError('canonical rootless dimensions')
    rs=c.take(nr);is_=c.take(nr);states=c.take(ns*nr);next_=c.take(ns*ni);valid=c.take(ni*ne)
    observations=tuple(c.take(c.one()) for _ in range(ns));children=[]
    for _ in range(nd):
        n,nq,nm=c.take(3)
        if not 1<=n<=63 or nq>64 or not 1<=nm<=65536:raise ValueError('affine dimensions')
        mask=(1<<n)-1;queries=c.take(2*nq)
        if any(x&~mask or y not in (0,1) for x,y in zip(queries[::2],queries[1::2])):raise ValueError('query word')
        matrices=[]
        for _ in range(nm):
            compact,count=c.take(2);v=c.take(count)
            if compact==0:
                if count!=n or any(x&~mask for x in v):raise ValueError('dense matrix')
                col=v
            elif compact==1:
                if count>24 or count%2:raise ValueError('compact matrix')
                cols=[0]*n
                for d,m in zip(v[::2],v[1::2]):
                    if not 0<=d<=126 or m&~mask:raise ValueError('compact shift/mask')
                    for j in range(n):
                        if (m>>j)&1:
                            k=j+d-63
                            if not 0<=k<n:raise ValueError('compact shift out of domain')
                            cols[j]^=1<<k
                col=tuple(cols)
            else:raise ValueError('matrix tag')
            matrices.append(col)
        actions=[]
        for _ in range(ns*ne):
            mode,off=c.take(2)
            if mode>=len(matrices) or off&~mask:raise ValueError('affine action')
            actions.append((matrices[mode],off))
        children.append((n,queries,tuple(actions)))
    c.finish()
    return header,rs,is_,states,next_,valid,observations,tuple(children)

def split_artifact(blob):
    if type(blob) is not bytes or len(blob)<MULTI_HEADER.size or len(blob)>MULTI_MAX_BYTES:raise ValueError('native plan bytes')
    magic,fp,source,original,n,d=MULTI_HEADER.unpack_from(blob)
    if magic!=MULTI_MAGIC or not 8<=n<=2_000_000 or not 0<=d<=2048 or len(blob)!=MULTI_HEADER.size+8*(n+d):raise ValueError('native plan header')
    vals=struct.unpack_from('<'+'Q'*(n+d),blob,MULTI_HEADER.size)
    if bool(vals[0])!=bool(d):raise ValueError('plan root descriptor coverage')
    return fp,source,original,vals[:n],vals[n:]

def verify(raw,function,components,native):
    from .verified_multi_plan_cli import compile_plan
    # Re-run the full original software frontend and exact source proof,
    # not the restricted/native parser and not any cached certificate.
    l,python,meta=compile_plan(raw,function,components,frontend='full')
    fp,source,original,w,d=split_artifact(native)
    src=hashlib.sha256(raw.encode()).digest()
    if source!=src or original!=src:raise ValueError('native source digest differs')
    fn=function.encode('ascii')
    config=json.dumps(components,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode('ascii')
    u=lambda v:struct.pack('<Q',v)
    payload=b'glyph.native-standalone-multi.v1'+src+u(len(fn))+fn+u(len(config))+config+u(len(w))+u(len(d))+struct.pack('<'+'Q'*(len(w)+len(d)),*w,*d)
    if hashlib.sha256(payload).digest()!=fp:raise ValueError('native proof fingerprint differs')
    _,_,_,pw,pd=split_artifact(python)
    if d!=pd or canonical_words(w)!=canonical_words(pw):
        raise ValueError('native proof does not reconstruct source semantics')
    return {'format':'glyph.native-standalone-independent-verification.v1','verified':True,'native_plan_sha256':hashlib.sha256(native).hexdigest(),'python_plan_sha256':meta['plan_sha256'],'source_sha256':src.hex(),'complete_finite_joint_rows':w[2]*w[3],'all_affine_actions':w[1]*w[2]*w[4],'proof_scope':'complete finite transition table, input consistency, observation coverage, exact GF(2) action maps and offsets, all parity query masks; not machine-code equivalence'}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--spec',type=Path,required=True);p.add_argument('--function',required=True);p.add_argument('--plan',type=Path,required=True);a=p.parse_args(argv)
    try:
        from .compiler import GlyphError
        raw=bounded(a.source,4*1024**2).decode();spec=strict_json(bounded(a.spec,64*1024**2).decode());start=time.perf_counter()
        try:result=verify(raw,a.function,spec['components'],bounded(a.plan,MULTI_MAX_BYTES))
        except GlyphError as e:raise ValueError(str(e)) from e
        result['independent_verification_ms']=(time.perf_counter()-start)*1000
        print(json.dumps(result));return 0
    except (OSError,ValueError,KeyError,TypeError,RecursionError) as e:
        print(f'glyph-native-multi-verify: {e}',file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
