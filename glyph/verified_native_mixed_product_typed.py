"""Direct typed root input for independent mixed products.

Producer structure classification is exact-source-bound but not itself a
transition proof. The decoder independently derives each route's Cartesian
snapshot order from the full original hybrid proof, then reconstructs every
subgroup and observation using the mixed verifier.
"""
from itertools import product
import math
from .verified_cli_json import strict_json
from .verified_native_region_product_typed import (
    TypedProductInputEncoder, HEADER, SCENARIO, EVENT, MAX_PACKET, MAX_EVENTS,
    sha, demand, exact_fields, _metadata,
)
from .verified_region_packet import RegionInputEncoder

FORMAT='glyph.verified-native-mixed-product.typed.scenarios.v1'
MAGIC=b'GLYPMTI1'
class MixedTypedProductInputEncoder(TypedProductInputEncoder):
    metadata_format=FORMAT
    magic=MAGIC
    allow_mixed=True
    def input_formats(self):
        from .verified_native_mixed_product import MIXED_FORMAT,MIXED_RECONSTRUCTIBLE_FORMAT
        return (MIXED_FORMAT,MIXED_RECONSTRUCTIBLE_FORMAT)
    def __init__(self,source,function,components):
        super().__init__(source,function,components)
        kinds={c.backend for c in self.shape.components}
        demand('region' in kinds and 'affine' in kinds,'typed mixed requires numeric and affine')

def encode_mixed_typed_input(source,spec,function):
    if type(spec)is str:spec=spec.encode('ascii')
    demand(type(spec)is bytes and len(spec)<=64*1024*1024,'typed mixed spec budget')
    cfg=strict_json(spec.decode('ascii'));exact_fields(cfg,('format','components','scenarios'))
    return MixedTypedProductInputEncoder(source,function,cfg['components'])._encode_parsed(cfg)

class IndependentRoute:
    def __init__(self,fields,width=8):
        self.names=tuple(n for n,_ in fields)
        self.values=tuple(tuple(v)for _,v in fields)
        demand(1<=len(self.names)<=width and all(v for v in self.values) and math.prod(map(len,self.values))<=256,'independent typed route domain')
        self.snapshots=tuple(dict(zip(self.names,v))for v in product(*self.values))
    def full_index(self,v):
        exact_fields(v,self.names);ix=0
        for k,values in zip(self.names,self.values):
            z=v[k];matches=[i for i,x in enumerate(values)if type(x)is type(z) and x==z]
            demand(len(matches)==1,'independent typed snapshot value')
            ix=ix*len(values)+matches[0]
        return ix
def proof_routes(plan):
    routes={};counts={}
    for c in plan.components:
        if c.backend=='region':
            e=RegionInputEncoder(c.plan)
            fields=list(zip(e.names,e.domains))
        else:
            demand(c.backend in ('affine','finite'),'mixed typed backend')
            fields=[(n,t.domain())for n,t in c.plan.input.fields]
        route=IndependentRoute(fields,128 if c.backend=='finite' else 8);k=c.input_field
        if k in routes:demand((routes[k].names,routes[k].values)==(route.names,route.values),'independent shared input domain differs')
        else:routes[k]=route
        counts[k]=counts.get(k,0)+1
    names=sorted(routes)
    demand(1<=len(names)<=16 and set(names)==set(plan.input_fields),'independent typed mixed routes')
    return names,routes,counts
def decode_mixed_typed_input(source,spec,function,plan,cfg,packet,packet_sha256):
    from .verified_native_mixed_product import MIXED_RECONSTRUCTIBLE_FORMAT
    demand(type(packet)is bytes and HEADER.size<=len(packet)<=MAX_PACKET,'typed mixed packet size')
    demand(type(packet_sha256)is str and len(packet_sha256)==64 and sha(packet).hex()==packet_sha256,'typed mixed trusted pin')
    magic,sp,mp,fp,n=HEADER.unpack_from(packet)
    demand(magic==MAGIC and sp==sha(source) and mp==sha(spec) and fp==sha(function.encode('ascii')),'typed mixed original binding')
    names,enc,counts=proof_routes(plan)
    sc=_metadata(plan,cfg,names,enc,FORMAT);demand(n==len(sc),'typed mixed scenario count')
    pos=HEADER.size;allowed=(1<<len(names))-1;total=expanded=0;rows=[]
    for row in sc:
        demand(pos+SCENARIO.size<=len(packet),'typed mixed packet truncation')
        h,m=SCENARIO.unpack_from(packet,pos);pos+=SCENARIO.size
        demand(h==row['ticks'] and m<=MAX_EVENTS,'typed mixed horizon/events')
        total+=m;demand(total<=200000,'typed mixed global event budget')
        prev=-1;events=[]
        for _ in range(m):
            demand(pos+EVENT.size<=len(packet),'typed mixed packet truncation')
            tick,mask=EVENT.unpack_from(packet,pos);pos+=EVENT.size
            demand(prev<tick<h and mask and not mask&~allowed,'typed mixed event order/mask');prev=tick
            patch={}
            for j,k in enumerate(names):
                if not mask&(1<<j):continue
                demand(pos<len(packet),'typed mixed packet truncated snapshot')
                ix=packet[pos];pos+=1;route=enc[k]
                demand(ix<len(route.snapshots),'typed mixed snapshot out of original domain')
                patch[k]=route.snapshots[ix]
                expanded+=counts[k];demand(expanded<=200000,'typed mixed expanded event budget')
            events.append(dict(tick=tick,set=patch))
        rows.append(dict(row,events=events))
    demand(pos==len(packet),'typed mixed trailing bytes')
    return dict(cfg,format=MIXED_RECONSTRUCTIBLE_FORMAT,scenarios=rows)
