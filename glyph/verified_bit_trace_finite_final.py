"""Exact finite final-state complement: local canonical tables + orbit lifting.
No observer requested on these independent bits. Each held-input transition
is defined by complete local source assignments, never sampled.
"""
from .verified_bit_hybrid_compiled import Shard,table
from .verified_region import Unsupported
import hashlib,struct
MAX_FINITE_BYTES=512*1024

def emit(p,g,ip,i):
    sb=len(g);ib=len(ip)
    if not (1<=sb<=10 and 0<=ib<=8 and sb+ib<=12):raise Unsupported('finite final complement table budget')
    sh=Shard(g,ip,'finite-table');n=1<<(sb+ib);ns=1<<sb;mask=ns-1
    nexts=list(table(p,sh));jumps=[nexts]
    for _ in range(sb):
        previous=jumps[-1];jumps.append([previous[(z&~mask)|s] for z,s in enumerate(previous)])
    mu=[];lam=[];entry=[]
    for z in range(n):
        base=z&~mask;s=z&mask;seen={s:0}
        for j in range(1,ns+1):
            s=nexts[base|s]
            if s in seen:mu.append(seen[s]);lam.append(j-seen[s]);entry.append(s);break
            seen[s]=j
        else:raise AssertionError('finite final orbit must repeat')
    jflat=[x for row in jumps for x in row]
    digest=hashlib.sha256(struct.pack('<'+'H'*(len(jflat)+3*n),*(jflat+mu+lam+entry))).hexdigest()
    proof=dict(kind='finite-final',complete_assignments=n,state_width=sb,input_width=ib,levels=sb+1,
               table_bytes=2*(len(jflat)+3*n),table_sha256=digest,
               proof='complete source canonical transition assignments and exact first-repeat orbit plus binary function lifting; final state only')
    arr=lambda name,a:f'static const uint16_t F{i}_{name}[]={{'+','.join(map(str,a))+'};'
    decl='\n'.join((arr('J',jflat),arr('MU',mu),arr('L',lam),arr('E',entry)))
    decl+=f'''
static inline uint64_t F{i}_skip(unsigned s,unsigned u,uint32_t len){{
 unsigned base=u<<{sb},z=base+s,k=0;
 if(len==1)return F{i}_J[z];
 if(len>=F{i}_MU[z]){{len-=F{i}_MU[z];unsigned period=F{i}_L[z];len=period==1?0:len%period;s=F{i}_E[z];}}
 while(len){{if(len&1)s=F{i}_J[k*{n}+base+s];len>>=1;++k;}}
 return s;
}}
'''
    return proof,decl
