"""Source-certified plan for a reusable finite trace runtime.

The native interpreter is built independently of the source. A plan
contains only complete local BDD transition tables and exact local orbit
and pulse-distance data. Source verification reconstructs the bytes;
the native runtime separately validates table structure and recurrences.
No machine-code equivalence claim and no trusted cache from untrusted disk.
"""
import hashlib,struct
from .verified_region import Unsupported
from .verified_bit_hybrid_compiled import Shard,table,_support
from .verified_bit_trace_projection import derive
MAGIC=b'GLYRES01'
MAX_WORDS=524288
MAX_TICKS=100000000

def digest(b):return hashlib.sha256(b).hexdigest()

def local_orbits(nexts,sb,ib,pulse):
    """Compute exact orbit descriptors in O(number of local assignments).
    Per input, discover each functional graph cycle once; each predecessor
    inherits the completed suffix. Distance is earliest POST-step pulse.
    """
    ns=1<<sb;total=ns<<ib;mask=ns-1
    mu=[0]*total;lam=[0]*total;entry=[0]*total;dist=[0]*total
    for u in range(1<<ib):
        base=u<<sb;done=[False]*ns
        def inherits(x):
            z=base|x;y=nexts[z];v=base|y
            mu[z]=mu[v]+1;lam[z]=lam[v];entry[z]=entry[v]
            if pulse is not None:dist[z]=1 if y>>pulse&1 else dist[v]+1 if dist[v] else 0
            done[x]=True
        for start in range(ns):
            if done[start]:continue
            path=[];seen={};x=start
            while x not in seen and not done[x]:
                seen[x]=len(path);path.append(x);x=nexts[base|x]
            if not done[x]:
                k=seen[x];cycle=path[k:];period=len(cycle)
                for y in cycle:
                    z=base|y;lam[z]=period;entry[z]=y;done[y]=True
                if pulse is not None and any(y>>pulse&1 for y in cycle):
                    # Reverse double traversal gives distance to next pulse,
                    # including wraparound and a post-step pulse on self-cycle.
                    d=0
                    for y in reversed(cycle+cycle):
                        d=1 if nexts[base|y]>>pulse&1 else d+1
                        dist[base|y]=d
                path=path[:k]
            for y in reversed(path):inherits(y)
    return mu,lam,entry,dist

def plan(p,pulse,fields,*,mixed=False,variable=False,affine=False,automatic_mixed=False):
    _,pr=derive(p,pulse,fields);sw,iw=p.cert['state_width'],p.cert['input_width'];names=['.'.join(x) for x in p.cert['state_leaves']];pb=names.index(pulse)
    groups=[tuple(g) for g in p.orbits]
    if p.alu:groups.extend(tuple(range(v['state_offset'],v['state_offset']+v['width'])) for v in p.alu.vectors)
    groups.sort();assert sorted(j for g in groups for j in g)==list(range(sw))
    words=[];records=[];details=[];has_modular=False;has_variable=False;has_affine=False
    for g in groups:
        ip=_support(p,g);sb,ib=len(g),len(ip)
        if mixed and variable and pb not in g and p.alu:
            candidates=[v for v in p.alu.vectors if tuple(range(v['state_offset'],v['state_offset']+v['width']))==g]
            if len(candidates)==1:
                v=candidates[0];operand=tuple(range(v['input_offset'],v['input_offset']+sb));keys=tuple(v['controls'])
                codes={'hold':0,'add':1,'sub':2,'input':3,'zero':4}
                if (1<=sb<=63 and 0<=len(keys)<=8 and not set(operand)&set(keys) and keys==tuple(sorted(set(keys))) and
                    set(ip)==set(operand)|set(keys) and set(v['operations'])<=set(codes) and len(v['operations'])==1<<len(keys)):
                    mask=sum(1<<j for j in operand);ws=[*(mask>>k&65535 for k in (0,16,32,48)),*(codes[op] for op in v['operations'])]
                    offset=len(words);count=1<<len(keys)
                    if offset+len(ws)>MAX_WORDS:raise Unsupported('resident variable modular table budget')
                    words+=ws;sm=sum(1<<j for j in g);im=sum(1<<j for j in keys)
                    records.append(struct.pack('<QQIIII',sm,im,offset,count,0,3))
                    details.append(dict(state_bits=list(g),input_bits=list(keys),operand_bits=list(operand),rows=count,levels=0,word_offset=offset,contains_pulse=False,variable_modular_proof=v,table_sha256=digest(struct.pack('<'+'H'*len(ws),*ws))))
                    has_modular=True;has_variable=True;continue
        if not (1<=sb<=10 and 0<=ib<=8 and sb+ib<=12):
            if not mixed or pb in g or not (1<=sb<=63):raise Unsupported('resident finite local support budget')
            from .verified_bit_constant_word import prove
            arithmetic=prove(p,Shard(g,ip,'bdd-orbit')) if ib<=8 else None
            if arithmetic is None:
                if not affine:raise Unsupported('resident mixed shard not exact constant modular word')
                from .verified_resident_affine_shard import prove as affine_prove,encode
                proof=affine_prove(p,g,ip);ws=encode(proof);offset=len(words)
                if offset+len(ws)>MAX_WORDS:raise Unsupported('resident affine shard table budget')
                words+=ws;sm=sum(1<<j for j in g);im=sum(1<<j for j in ip)
                records.append(struct.pack('<QQIIII',sm,im,offset,sb,27,4))
                details.append(dict(state_bits=list(g),input_bits=list(ip),rows=sb,levels=27,word_offset=offset,contains_pulse=False,affine_proof=proof,table_sha256=digest(struct.pack('<'+'H'*len(ws),*ws))))
                has_modular=True;has_affine=True;continue
            count=1<<ib;offset=len(words);ws=[]
            for op,arg in zip(arithmetic['operations'],arithmetic['arguments']):
                if op not in ('add','set'):raise Unsupported('resident mixed word operation')
                ws.extend([int(op=='set'),*(arg>>k&65535 for k in (0,16,32,48))])
            if len(ws)!=5*count or offset+len(ws)>MAX_WORDS:raise Unsupported('resident mixed word budget')
            words+=ws;sm=sum(1<<j for j in g);im=sum(1<<j for j in ip)
            records.append(struct.pack('<QQIIII',sm,im,offset,count,0,2))
            details.append(dict(state_bits=list(g),input_bits=list(ip),rows=count,levels=0,word_offset=offset,contains_pulse=False,modular_proof=arithmetic,table_sha256=digest(struct.pack('<'+'H'*len(ws),*ws))))
            has_modular=True;continue
        count=1<<(sb+ib);levels=sb+1;offset=len(words);flags=int(pb in g)
        if offset+(levels+4)*count>MAX_WORDS:raise Unsupported('resident finite plan table budget')
        nxt=table(p,Shard(g,ip,'finite-table'));mask=(1<<sb)-1;jumps=[nxt]
        for _ in range(sb):
            old=jumps[-1];jumps.append(tuple(old[(z&~mask)|s] for z,s in enumerate(old)))
        mu,lam,entry,dist=local_orbits(nxt,sb,ib,g.index(pb) if flags else None)
        ws=[v for j in jumps for v in j]+mu+lam+entry+dist
        words+=ws;sm=sum(1<<j for j in g);im=sum(1<<j for j in ip)
        records.append(struct.pack('<QQIIII',sm,im,offset,count,levels,flags))
        details.append(dict(state_bits=list(g),input_bits=list(ip),rows=count,levels=levels,word_offset=offset,contains_pulse=bool(flags),table_sha256=digest(struct.pack('<'+'H'*len(ws),*ws))))
    pm=sum(1<<j for j in pr['source_state_positions'])
    if affine and not has_affine and not automatic_mixed:raise Unsupported('resident affine mixed requires an affine shard')
    if variable and not affine and not has_variable and not automatic_mixed:raise Unsupported('resident variable mixed requires a variable modular shard')
    if mixed and not has_modular and not automatic_mixed:raise Unsupported('resident mixed requires a modular shard')
    mixed=mixed and (has_modular if automatic_mixed else True)
    data=struct.pack('<8sBBBBQI',b'GLYRES04' if has_affine else b'GLYRES03' if has_variable else b'GLYRES02' if mixed else MAGIC,sw,iw,pb,len(groups),pm,len(words))+b''.join(records)+struct.pack('<'+'H'*len(words),*words)
    return data,dict(mode='resident-affine-mixed-trace-v1' if has_affine else 'resident-variable-mixed-trace-v1' if has_variable else 'resident-mixed-trace-v1' if mixed else 'resident-finite-trace-v1',projection=pr,pulse=pulse,source_width=sw,source_input_width=iw,source_sample_bits=next(w for w in (8,16,32,64) if iw<=w),groups=details,table_words=len(words),data_bytes=len(data),data_sha256=digest(data),max_ticks=MAX_TICKS,scope=('canonical source BDD closed finite, modular and affine complements; exact affine root equality and GF(2) powers; full chronological events, source plan independently reconstructed' if has_affine else 'canonical source BDD closed finite and variable/constant modular shards; exact cofactor identities and all chronological events; no machine-code proof' if has_variable else 'canonical source BDD closed finite and constant modular shards; exact finite functional graphs and word-cofactor identities; complete chronological trace, source verifier reconstructs bytes; runtime structure checked, no machine-code proof' if mixed else 'canonical source BDD locally closed shards; complete local tables and exact local functional graphs; independent runtime checks recurrences, source verifier reconstructs bytes; runtime binary not source-specific and not machine-code verified'))
