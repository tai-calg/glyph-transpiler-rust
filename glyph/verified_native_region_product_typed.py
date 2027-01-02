"""Typed source-bound shared-route snapshots for the opt-in region product.

The conversion helper takes the ordinary JSON event-patch input; independent
verification consumes the actual typed packet and the exact metadata. Event
snapshots use the Cartesian ordering of the *source-proved* input type, not
caller-described radices. No assumptions about observed data are fitted.
"""
import hashlib
import math
import struct
from .verified_region_packet import RegionInputEncoder
from .verified_region import MAX_TICKS,MAX_EVENTS
from .verified_cli_json import strict_json

FORMAT='glyph.verified-native-region-product.typed.scenarios.v1'
MAGIC=b'GLYPRTI1'
MAX_PACKET=64*1024*1024+4096
HEADER=struct.Struct('<8s32s32s32sQ')
SCENARIO=struct.Struct('<QQ')
EVENT=struct.Struct('<QH')
def sha(x):return hashlib.sha256(x).digest()
def demand(ok,msg):
    if not ok:raise ValueError(msg)
def exact_fields(x,names):
    demand(type(x) is dict and set(x)==set(names),'typed input metadata fields')
def _routes(plan):
    routes={};counts={}
    for c in plan.components:
        demand(c.backend=='region','typed product requires region')
        key=c.input_field;enc=RegionInputEncoder(c.plan)
        signature=(enc.names,tuple((f.type_name,tuple(f.values))for f in enc.fields))
        if key in routes:
            demand(routes[key][1]==signature,'typed shared route input type mismatch')
        else:routes[key]=(enc,signature)
        counts[key]=counts.get(key,0)+1
    names=sorted(routes)
    demand(bool(names) and len(names)<=16 and set(names)==set(plan.input_fields),'typed route identity')
    return names,{k:routes[k][0]for k in names},counts
def _metadata(plan,cfg,names,enc,format=FORMAT):
    exact_fields(cfg,('format','components','scenarios'))
    demand(cfg['format']==format,'typed product metadata format')
    expected={c.field:{'backend':c.backend,'queries':c.queries}for c in plan.components}
    # Canonical JSON handles tuple/list equality exactly as the existing verifier.
    from .verified_native_region_product import canon
    demand(canon(cfg['components'])==canon(expected),'typed contract changed')
    sc=cfg['scenarios'];demand(type(sc) is list and 1<=len(sc)<=256,'typed scenario count')
    seen=set()
    for s in sc:
        exact_fields(s,('name','ticks','initial_state','initial_input','assertions'))
        name,h=s['name'],s['ticks']
        demand(type(name)is str and name and name not in seen and type(h)is int and 0<=h<=MAX_TICKS,'typed scenario identity/horizon');seen.add(name)
        exact_fields(s['initial_state'],expected);exact_fields(s['assertions'],expected);exact_fields(s['initial_input'],names)
        for k in names:enc[k].full_index(s['initial_input'][k])
    return sc
class RouteDigits:
    """A source-derived finite input codec; this is not a transition proof."""
    def __init__(self,fields):
        self.names=tuple(n for n,t,values in fields)
        self.indices={n:i for i,n in enumerate(self.names)}
        self.bool_fields=tuple(t=='B' for n,t,values in fields)
        self.maps=tuple({x:i for i,x in enumerate(v)}for n,t,v in fields)
        self.radices=tuple(len(v)for n,t,v in fields)
        stride=1;weights=[]
        for n in reversed(self.radices):
            demand(n>0 and stride<=256//n,'typed finite input domain');weights.append(stride);stride*=n
        self.weights=tuple(reversed(weights))
    def digit(self,j,v):
        if self.bool_fields[j]:
            demand(type(v)is bool,'invalid finite input digit')
            return int(v)
        demand(type(v)is str and v in self.maps[j],'invalid finite input digit')
        return self.maps[j][v]
    def full_digits(self,v):
        exact_fields(v,self.names)
        return [self.digit(j,v[n]) for j,n in enumerate(self.names)]
    def index(self,d):
        return sum(a*b for a,b in zip(d,self.weights))
    def full_index(self,v):
        return self.index(self.full_digits(v))

def _conversion_routes(model,shape,allow_mixed=False):
    from .compiler import ProductDecl,SumDecl
    ds=model.program.declarations;products={d.name:d for d in ds if isinstance(d,ProductDecl)};sums={d.name:d for d in ds if isinstance(d,SumDecl)}
    it=products[shape.input_type];counts={};enc={};backends={}
    for c in shape.components:
        demand(c.backend=='region' or (allow_mixed and c.backend in ('finite','affine')),'typed product backend')
        counts[c.input_field]=counts.get(c.input_field,0)+1
        backends.setdefault(c.input_field,set()).add(c.backend)
    for f in it.fields:
        demand(not f.ty.args and f.ty.name in products,'typed route requires flat product')
        fields=products[f.ty.name].fields
        width=128 if allow_mixed and backends.get(f.name)=={'finite'} else 8
        demand(1<=len(fields)<=width and len(set(z.name for z in fields))==len(fields),'typed route field width')
        out=[]
        for z in fields:
            demand(not z.ty.args,'typed route field type')
            if z.ty.name in ('B','bool'):out.append((z.name,'B',(False,True)))
            else:
                demand(z.ty.name in sums,'typed route requires enum/Boolean')
                vs=sums[z.ty.name].variants
                demand(bool(vs) and not any(v.fields or v.tuple_types for v in vs) and len({v.name for v in vs})==len(vs),'typed route nullary enum')
                out.append((z.name,z.ty.name,tuple(v.name for v in vs)))
        enc[f.name]=RouteDigits(out)
    names=sorted(enc);demand(bool(names) and len(names)<=16 and set(names)==set(counts),'typed route identity')
    return names,enc,counts

class TypedProductInputEncoder:
    """Reusable structural codec, never a substitute for native source proof."""
    metadata_format=FORMAT
    magic=MAGIC
    allow_mixed=False
    def input_formats(self):
        from .verified_native_region_product import FORMAT as FULL,RECONSTRUCTIBLE_FORMAT
        return (FULL,RECONSTRUCTIBLE_FORMAT)
    def __init__(self,source,function,components):
        from .compilation import CompilationPipeline
        from .verified_hybrid import discover_hybrid_structure
        from .verified_native_region_product import canon
        if type(source)is str:source=source.encode('ascii')
        demand(type(source)is bytes and len(source)<=512*1024,'typed source budget')
        demand(type(function)is str and 0<len(function)<=512,'typed function identity')
        model=CompilationPipeline().compile_text(source.decode('ascii')).model
        self.shape=discover_hybrid_structure(model,function,components)
        self.source=source;self.function=function;self.contract=canon(components)
        self.names,self.enc,self.counts=_conversion_routes(model,self.shape,self.allow_mixed)
        self.positions={k:i for i,k in enumerate(self.names)}
        self.source_pin=sha(source);self.function_pin=sha(function.encode('ascii'))
    def encode(self,spec):
        if type(spec)is str:spec=spec.encode('ascii')
        demand(type(spec)is bytes and len(spec)<=64*1024*1024,'typed spec budget')
        return self._encode_parsed(strict_json(spec.decode('ascii')))
    def route_index(self, route, snapshot):
        """Get an exact full finite snapshot index for a source input route."""
        demand(type(route) is str and route in self.enc,'typed event route')
        return self.enc[route].full_index(snapshot)
    def encode_rows(self, metadata, rows):
        """Encode native producer rows without allocating JSON event trees.

        Each row is (tick, route_mask, bytes of snapshot indices in ascending
        route-bit order). Metadata is the same typed format accepted by the
        native verifier; exact source types and budget checks remain enforced.
        The producer may supply an iterable of events per scenario, but no
        unchecked event count or user-supplied domain/ordering is accepted.
        """
        from .verified_native_region_product import canon
        if type(metadata) is str:metadata=metadata.encode('ascii')
        if type(metadata) is bytes:
            demand(len(metadata)<=64*1024*1024,'typed metadata budget')
            cfg=strict_json(metadata.decode('ascii'))
        else:
            demand(type(metadata) is dict,'typed metadata shape')
            cfg=metadata
        sc=_metadata(self.shape,cfg,self.names,self.enc,self.metadata_format)
        meta_raw=canon(cfg).encode('ascii')
        demand(len(meta_raw)<=64*1024*1024,'typed metadata budget')
        demand(type(rows) in (list,tuple) and len(rows)==len(sc),'typed producer scenario count')
        out=bytearray(HEADER.pack(self.magic,self.source_pin,sha(meta_raw),self.function_pin,len(sc)))
        total=expanded=0;allowed=(1<<len(self.names))-1;mask_cache={}
        domains=tuple(math.prod(self.enc[k].radices) for k in self.names)
        counts=tuple(self.counts[k] for k in self.names)
        for s,events in zip(sc,rows):
            h=s['ticks'];offset=len(out);out.extend(SCENARIO.pack(h,0))
            prev=-1;n=0
            for row in events:
                if type(row) not in (tuple,list) or len(row)!=3:raise ValueError('typed producer row')
                t,mask,ix=row
                if type(t) is not int or not prev<t<h or type(mask) is not int or not 0<mask<=allowed:raise ValueError('typed event order/mask')
                prev=t;n+=1;total+=1
                if n>MAX_EVENTS or total>200000:raise ValueError('typed global event budget')
                selected=mask_cache.get(mask)
                if selected is None:
                    bits=tuple(j for j in range(len(domains)) if mask&(1<<j))
                    selected=tuple(domains[j] for j in bits),sum(counts[j] for j in bits)
                    mask_cache[mask]=selected
                limits,weight=selected;expanded+=weight
                if expanded>200000:raise ValueError('typed expanded event budget')
                if type(ix) is not bytes or len(ix)!=len(limits):raise ValueError('typed snapshot width')
                if len(limits)==1:
                    if ix[0]>=limits[0]:raise ValueError('typed snapshot out of source domain')
                else:
                    for j,limit in enumerate(limits):
                        if ix[j]>=limit:raise ValueError('typed snapshot out of source domain')
                out.extend(EVENT.pack(t,mask));out.extend(ix)
                if len(out)>MAX_PACKET:raise ValueError('typed packet size')
            SCENARIO.pack_into(out,offset,h,n)
        packet=bytes(out)
        return meta_raw,packet,sha(packet).hex()
    def _encode_parsed(self,cfg):
        from .verified_native_region_product import FORMAT as FULL,RECONSTRUCTIBLE_FORMAT,canon
        exact_fields(cfg,('format','components','scenarios'))
        demand(cfg['format']in self.input_formats() and canon(cfg['components'])==self.contract,'typed conversion contract')
        sc=cfg['scenarios'];demand(type(sc)is list and 1<=len(sc)<=256,'typed scenario count')
        for s in sc:exact_fields(s,('name','ticks','initial_state','initial_input','events','assertions'))
        meta=dict(format=self.metadata_format,components=cfg['components'],scenarios=[{k:v for k,v in s.items()if k!='events'}for s in sc])
        _metadata(self.shape,meta,self.names,self.enc,self.metadata_format)
        meta_raw=canon(meta).encode('ascii')
        out=bytearray(HEADER.pack(self.magic,self.source_pin,sha(meta_raw),self.function_pin,len(sc)))
        total=expanded=0
        for s in sc:
            h=s['ticks'];events=s['events'];demand(type(events)is list and len(events)<=MAX_EVENTS,'event budget')
            total+=len(events);demand(total<=200000,'typed global event budget')
            out.extend(SCENARIO.pack(h,len(events)))
            current={k:e.full_digits(s['initial_input'][k])for k,e in self.enc.items()}
            indices={k:self.enc[k].index(v)for k,v in current.items()}
            prev=-1
            for e in events:
                exact_fields(e,('tick','set'));t=e['tick'];patch=e['set']
                demand(type(t)is int and prev<t<h and type(patch)is dict and bool(patch),'typed event shape/order');prev=t
                mask=0
                for k in patch:
                    demand(k in self.positions,'typed event route');mask|=1<<self.positions[k]
                out.extend(EVENT.pack(t,mask))
                for k in sorted(patch,key=self.positions.__getitem__):
                    expanded+=self.counts[k];demand(expanded<=200000,'typed expanded event budget')
                    values=patch[k];demand(type(values)is dict and bool(values),'typed patch shape')
                    d=current[k];encoder=self.enc[k];ix=indices[k]
                    for field,value in values.items():
                        demand(field in encoder.indices,'typed patch field')
                        j=encoder.indices[field];v=encoder.digit(j,value);ix+=(v-d[j])*encoder.weights[j];d[j]=v
                    indices[k]=ix;demand(0<=ix<256,'typed route domain');out.append(ix)
        packet=bytes(out);demand(len(packet)<=MAX_PACKET,'typed packet size')
        return meta_raw,packet,sha(packet).hex()
def encode_typed_input(source,spec,function):
    """Build a typed packet, avoiding redundant full transition proof/expansion.

    The native runtime independently proves all child transitions. The encoder
    validates routing, types and packet constraints but does not certify
    initial state, observation or transition behavior.
    """
    if type(spec)is str:spec=spec.encode('ascii')
    demand(type(spec)is bytes and len(spec)<=64*1024*1024,'typed spec budget')
    cfg=strict_json(spec.decode('ascii'))
    exact_fields(cfg,('format','components','scenarios'))
    return TypedProductInputEncoder(source,function,cfg['components'])._encode_parsed(cfg)
def decode_typed_input(source,spec,function,plan,cfg,packet,packet_sha256):
    """Independent expansion into original semantic full-input patches.

    This intentionally reconstructs explicit full states in the verifier; the
    native implementation keeps only immutable shared source-domain snapshots.
    """
    demand(type(packet)is bytes and HEADER.size<=len(packet)<=MAX_PACKET,'typed packet size')
    demand(type(packet_sha256)is str and len(packet_sha256)==64 and sha(packet).hex()==packet_sha256,'typed packet trusted pin')
    magic,sp,mp,fp,n=HEADER.unpack_from(packet)
    demand(magic==MAGIC and sp==sha(source) and mp==sha(spec) and fp==sha(function.encode('ascii')),'typed packet original binding')
    names,enc,counts=_routes(plan);sc=_metadata(plan,cfg,names,enc);demand(n==len(sc),'typed packet scenario count')
    pos=HEADER.size;total=expanded=0;out=[];allowed=(1<<len(names))-1
    for s in sc:
        demand(pos+SCENARIO.size<=len(packet),'typed packet truncation')
        h,m=SCENARIO.unpack_from(packet,pos);pos+=SCENARIO.size
        demand(h==s['ticks'] and m<=MAX_EVENTS,'typed packet horizon/events')
        total+=m;demand(total<=200000,'typed global event budget')
        prev=-1;ev=[]
        for _ in range(m):
            demand(pos+EVENT.size<=len(packet),'typed packet truncation')
            tick,mask=EVENT.unpack_from(packet,pos);pos+=EVENT.size
            demand(prev<tick<h and mask and not mask&~allowed,'typed event order/mask');prev=tick
            patch={}
            for j,key in enumerate(names):
                if not mask&(1<<j):continue
                demand(pos<len(packet),'typed packet truncation')
                ix=packet[pos];pos+=1;encoder=enc[key]
                demand(ix<len(encoder.p.inputs),'typed snapshot out of source domain')
                patch[key]=dict(zip(encoder.names,encoder.p.inputs[ix]))
                expanded+=counts[key];demand(expanded<=200000,'typed expanded event budget')
            ev.append(dict(tick=tick,set=patch))
        out.append(dict(s,events=ev))
    demand(pos==len(packet),'typed packet trailing bytes')
    from .verified_native_region_product import RECONSTRUCTIBLE_FORMAT
    return dict(cfg,format=RECONSTRUCTIBLE_FORMAT,scenarios=out)
