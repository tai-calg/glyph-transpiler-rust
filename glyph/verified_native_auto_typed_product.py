"""Automatic source-bound typed product port, without caller backend labels.

The preparation resolves only structure and input types. It is not a native
transition proof. The actual typed numeric/mixed engine checks the original
source and exact packet, and the independent verifier reconstructs the full
original typed request and all native proof artifacts.
"""
from .verified_native_auto_product import PreparedAutoProduct,as_bytes,demand,exact,pin
from .verified_native_region_product import canon,RECONSTRUCTIBLE_FORMAT,verify as verify_region
from .verified_native_mixed_product import MIXED_RECONSTRUCTIBLE_FORMAT,verify as verify_mixed
from .verified_native_region_product_typed import FORMAT as REGION_TYPED,TypedProductInputEncoder,MAX_PACKET,HEADER,SCENARIO,sha
from .verified_native_mixed_product_typed import FORMAT as MIXED_TYPED,MixedTypedProductInputEncoder
from .verified_cli_json import strict_json
AUTO_TYPED_FORMAT='glyph.verified-auto-product.typed.scenarios.v1'
RECEIPT='glyph.auto-product.typed.selection.v1'
ARTIFACTS={'plan','packet','result','certificate','report'}

def _parse(raw):
    cfg=strict_json(raw.decode('ascii'));exact(cfg,('format','observations','scenarios'))
    demand(cfg['format']==AUTO_TYPED_FORMAT,'auto typed metadata format')
    demand(type(cfg['scenarios'])is list and 1<=len(cfg['scenarios'])<=256,'auto typed scenario count')
    for sc in cfg['scenarios']:exact(sc,('name','ticks','initial_state','initial_input','assertions'))
    return cfg

def _selection(source,requested,function,resolved,packet,pin_,artifacts,contract):
    demand(type(pin_) is str and len(pin_)==64 and pin(packet)==pin_,'auto typed trusted packet pin')
    demand(set(artifacts)==ARTIFACTS,'auto typed resolved artifacts')
    return (canon(dict(format=RECEIPT,source_sha256=pin(source),requested_metadata_sha256=pin(requested),
        function=function,resolved_metadata_sha256=pin(resolved),resolved_format=contract['format'],
        components=contract['components'],original_input_packet_sha256=pin_,
        artifact_sha256={k:pin(v)for k,v in artifacts.items()},
        scope='structural automatic typed input selection; independent original source proof and trusted exact input packet required'))+'\n').encode('ascii')

class PreparedAutoTypedProduct:
    """Reusable structural selector and typed direct-row producer.

    The producer supplies source-domain snapshot indices and exact scenario
    metadata. Each native invocation still proves its resolved source and
    validates all inputs; no prepared proof or computed results are reused.
    """
    def __init__(self,source,function,observations):
        self.selector=PreparedAutoProduct(source,function,observations,'reconstructible')
        self.source=self.selector.source;self.function=function
        self.observations=self.selector.observations
        self.components=strict_json(self.selector.components.decode('ascii'))
        if self.selector.format==RECONSTRUCTIBLE_FORMAT:
            self.format=REGION_TYPED;Encoder=TypedProductInputEncoder
        elif self.selector.format==MIXED_RECONSTRUCTIBLE_FORMAT:
            self.format=MIXED_TYPED;Encoder=MixedTypedProductInputEncoder
        else:raise ValueError('auto typed product unsupported resolved form')
        self.encoder=Encoder(self.source,function,self.components)
    @property
    def routes(self):
        return tuple(self.encoder.names)
    def route_index(self,route,snapshot):
        return self.encoder.route_index(route,snapshot)
    def metadata(self,scenarios):
        demand(type(scenarios)is list and 1<=len(scenarios)<=256,'auto typed scenario count')
        for sc in scenarios:exact(sc,('name','ticks','initial_state','initial_input','assertions'))
        obs=strict_json(self.observations.decode('ascii'))
        requested=canon(dict(format=AUTO_TYPED_FORMAT,observations=obs,scenarios=scenarios)).encode('ascii')
        resolved=canon(dict(format=self.format,components=self.components,scenarios=scenarios)).encode('ascii')
        demand(len(requested)<=64*1024*1024 and len(resolved)<=64*1024*1024,'auto typed metadata budget')
        return requested,resolved
    def resolve_requested(self,requested):
        raw=as_bytes(requested,64*1024*1024);cfg=_parse(raw)
        demand(canon(cfg['observations']).encode('ascii')==self.observations,'auto typed prepared observation contract changed')
        return self.metadata(cfg['scenarios'])[1]
    def _encode_rows(self,scenarios,rows):
        requested,resolved=self.metadata(scenarios)
        meta,packet,h=self.encoder.encode_rows(resolved,rows)
        demand(meta==resolved,'auto typed producer metadata identity')
        return requested,resolved,packet,h
    def encode_rows(self,scenarios,rows):
        requested,_,packet,h=self._encode_rows(scenarios,rows)
        return requested,packet,h
    def _run_resolved(self,library,requested,resolved,packet,packet_sha256):
        ok,art=library.run(self.source,resolved,self.function,packet=packet,packet_sha256=packet_sha256)
        contract=dict(format=self.format,components=self.components)
        return ok,dict(art,selection=_selection(self.source,requested,self.function,resolved,packet,packet_sha256,art,contract))
    def run_packet(self,library,requested,packet,packet_sha256):
        requested=as_bytes(requested,64*1024*1024);packet=as_bytes(packet,MAX_PACKET)
        resolved=self.resolve_requested(requested)
        return self._run_resolved(library,requested,resolved,packet,packet_sha256)
    def run_wire_sections(self,library,scenarios,sections):
        """Local typed application producer with prepacked immutable event sections.

        Each section starts with the existing <QQ horizon,event_count> header,
        followed by <QH tick,route_mask> and one snapshot byte per set bit.
        These are bytes the caller actually produced (not unpinned third-party
        data). Source/contract binding and exact metadata validation precede
        the native run; native validates every event, domain, order, horizon,
        count, expanded budget, assertion and digest. If rejected, no packet
        or result is returned. For received packets with independently trusted
        SHA use run_packet instead. No alternate proof or wire format.
        """
        requested,resolved=self.metadata(scenarios)
        demand(type(sections) in (list,tuple) and len(sections)==len(scenarios),
               'typed producer section count')
        # Copy references before inspecting lengths. Each section is immutable.
        sections=tuple(sections);size=HEADER.size
        for section in sections:
            demand(type(section)is bytes and len(section)>=SCENARIO.size,
                   'typed producer section bytes')
            size+=len(section);demand(size<=MAX_PACKET,'typed producer packet size')
        packet=b''.join((HEADER.pack(self.encoder.magic,self.encoder.source_pin,
                      sha(resolved),self.encoder.function_pin,len(sections)),*sections))
        h=sha(packet).hex()
        ok,art=self._run_resolved(library,requested,resolved,packet,h)
        return requested,packet,h,ok,art
    def run_rows(self,library,scenarios,rows):
        requested,resolved,packet,h=self._encode_rows(scenarios,rows)
        ok,art=self._run_resolved(library,requested,resolved,packet,h)
        return requested,packet,h,ok,art

def resolve_auto_typed_product(source,requested,function):
    source=as_bytes(source,512*1024);requested=as_bytes(requested,64*1024*1024)
    cfg=_parse(requested)
    # This path resolves the structural contract only. The independent native
    # verifier subsequently derives event domain order from full source proof.
    selector=PreparedAutoProduct(source,function,cfg['observations'],'reconstructible')
    fmt=REGION_TYPED if selector.format==RECONSTRUCTIBLE_FORMAT else MIXED_TYPED
    return canon(dict(format=fmt,components=strict_json(selector.components.decode('ascii')),scenarios=cfg['scenarios'])).encode('ascii')

def run_auto_typed_product(library,source,requested,function,packet,packet_sha256):
    source=as_bytes(source,512*1024);requested=as_bytes(requested,64*1024*1024);packet=as_bytes(packet,MAX_PACKET)
    resolved=resolve_auto_typed_product(source,requested,function);contract=strict_json(resolved.decode('ascii'))
    ok,art=library.run(source,resolved,function,packet=packet,packet_sha256=packet_sha256)
    return ok,dict(art,selection=_selection(source,requested,function,resolved,packet,packet_sha256,art,contract))

def verify_auto_typed_product(source,requested,function,artifacts,*,input_packet,input_packet_sha256):
    source=as_bytes(source,512*1024);requested=as_bytes(requested,64*1024*1024);packet=as_bytes(input_packet,MAX_PACKET)
    demand(set(artifacts)==ARTIFACTS|{'selection'},'auto typed artifacts')
    resolved=resolve_auto_typed_product(source,requested,function);contract=strict_json(resolved.decode('ascii'))
    ordinary={k:v for k,v in artifacts.items()if k!='selection'}
    demand(artifacts['selection']==_selection(source,requested,function,resolved,packet,input_packet_sha256,ordinary,contract),'auto typed receipt differs')
    verifier=verify_region if contract['format']==REGION_TYPED else verify_mixed
    v=verifier(source,resolved,function,ordinary,input_packet=packet,input_packet_sha256=input_packet_sha256)
    demand(v['verified'],'auto typed resolved product proof')
    return dict(v,auto_product_verified=True,resolved_format=contract['format'],requested_metadata_sha256=pin(requested))
