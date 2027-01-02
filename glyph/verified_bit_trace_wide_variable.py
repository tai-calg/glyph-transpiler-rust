"""Wide pulse source proof with a runtime variable modular operand.
For each source control and pulse-input cofactor the vector operation
must be hold/add/sub/input/zero and pulse false/true/low-prefix equality.
The held-input difference is computed from the actual input word, then
the exact power-of-two congruence is solved by odd modular inverse.
"""
from .verified_bit_trace_projection import derive
from .verified_bit_trace_composed import complement
from .verified_bit_trace_stream import lower_affine_stream
from .verified_bit_trace_wide import optimized_code,bitperm,HEADER
from .verified_rtl_source_bdd import Manager,discover_semantic_vectors
from .verified_region import Unsupported

def prove_variable(p,pulse,fields,*,reuse_proved=False):
    if fields is None:raise ValueError('explicit projected payload required')
    _,pr=derive(p,pulse,fields);names=['.'.join(x) for x in p.cert['state_leaves']]
    pos=names.index(pulse);sp=tuple(pr['source_state_positions'])
    groups=list(p.orbits)
    if p.alu:groups.extend(tuple(range(v['state_offset'],v['state_offset']+v['width'])) for v in p.alu.vectors)
    calc=set(sp)
    for g in groups:
        if calc.intersection(g):calc.update(g)
    calc=tuple(sorted(calc));word=tuple(j for j in calc if j!=pos)
    if not 1<=len(word)<=63:raise Unsupported('variable wide word width')
    # The source-wide partition groups pulse with word, but the canonical
    # vector recognizer still proves the word roots independently.
    source=p.manager;m=Manager(source.order);memo={0:0,1:1}
    def copy(r):
        if r not in memo:
            v,l,h=source.nodes[r];memo[r]=m.mk(v,copy(l),copy(h))
        return memo[r]
    # Resident lowering may reuse the exact semantic-vector proof from
    # freshly reconstructed source portfolio even if the pulse links it
    # into an orbit group. Legacy compiled profiles retain their independent
    # reconstruction and unchanged certificates.
    if reuse_proved and p.semantic_vectors:
        vectors=p.semantic_vectors;root_pulse=copy(p.roots[pos])
    else:
        roots=tuple(copy(r) for r in p.roots);vectors=discover_semantic_vectors(p.cert,m,roots);root_pulse=roots[pos]
    candidates=[v for v in vectors if tuple(range(v['state_offset'],v['state_offset']+v['width']))==word]
    if len(candidates)!=1:raise Unsupported('no complete canonical variable modular word for wide pulse')
    v=candidates[0];allowed={'hold','add','sub','input','zero'}
    if not set(v['operations'])<=allowed:raise Unsupported('variable wide pulse needs affine vector operations')
    sw=p.cert['state_width'];pulse_support=m.support((root_pulse,))
    if any(j<sw and j not in word for j in pulse_support):raise Unsupported('variable pulse depends on nonword state')
    ip=tuple(sorted(set(v['controls'])|{j-sw for j in pulse_support if j>=sw}))
    if not ip:ip=(v['input_offset'],) # dummy key if pulse and vector have no controls
    if len(ip)>8:raise Unsupported('variable pulse input cofactor budget')
    a_pos=tuple(range(v['input_offset'],v['input_offset']+v['width']))
    cases=[]
    for key in range(1<<len(ip)):
        fixed={sw+j:bool(key>>i&1) for i,j in enumerate(ip)}
        op=v['operations'][sum(int(fixed[sw+j])<<i for i,j in enumerate(v['controls']))]
        root=m.cofactor(root_pulse,fixed,{})
        mode='never';bits=0;target=0
        if root==1:mode='always'
        elif root!=0:
            r=root;assignment={}
            while r>=2:
                j,l,h=m.nodes[r]
                if j not in word or j in assignment or (l!=0)==(h!=0):raise Unsupported('variable pulse not contiguous low-prefix equality')
                assignment[j]=int(l==0);r=h if l==0 else l
            bits=len(assignment)
            if r!=1 or set(assignment)!=set(word[:bits]):raise Unsupported('variable pulse equality must cover low prefix')
            target=sum(assignment[j]<<i for i,j in enumerate(word[:bits]));mode='equal'
            want=1
            for j,val in assignment.items():
                x=m.variable(j);want=m.mul(want,x if val else m.xor(x,1))
            if want!=root:raise AssertionError('variable pulse predicate proof')
        cases.append(dict(operation='set' if op in ('input','zero') else 'add',argument=0,
                          predicate=mode,equality_bits=bits,target=target,low_mask=(1<<bits)-1,
                          divisor_shift=0,period=1,inverse=0,vector_operation=op,
                          coefficient={'hold':0,'add':1,'sub':-1,'input':1,'zero':0}[op]))
    return pr,calc,word,pos,ip,a_pos,v,cases

def render(p,pulse,fields):
    pr,calc,word,pos,ip,a_pos,v,cases=prove_variable(p,pulse,fields)
    fast=complement(p,calc)
    if fast is None:raise Unsupported('variable wide pulse needs closed proved algebra complement')
    decl,initial,_,finish,proofs=fast;extra,update,dense,affine=lower_affine_stream(proofs);decl+=extra
    sw,iw=p.cert['state_width'],p.cert['input_width'];sp=pr['source_state_positions'];bits=next(w for w in (8,16,32,64) if iw<=w)
    coeff=','.join(str(c['coefficient']) for c in cases);eqbits=','.join(str(c['equality_bits']) for c in cases)
    decl+='\nstatic const int8_t V_COEF[]={'+coeff+'};\nstatic const uint8_t V_BITS[]={'+eqbits+'};'
    # Reuse V78 exact span and dense pulse logic; replace only the static
    # constant operand with the actual proved variable operand.
    vals={'@DECL@':decl,'@INIT@':initial,'@UPDATE@':update,'@FINISH@':finish,'@DENSE@':dense,
          '@SM@':str((1<<sw)-1)+'ULL','@IM@':str((1<<iw)-1)+'ULL','@WM@':str((1<<len(word))-1)+'ULL',
          '@CONE_MASK@':str(sum(1<<j for j in calc))+'ULL','@SAMPLE_BITS@':str(bits),
          '@PULSE_OLD@':f'((state>>{pos})&1)'}
    code,vals=optimized_code(vals,cases,word,ip,sp,pos)
    vals['@OPERAND@']=bitperm('u',[(j,i) for i,j in enumerate(a_pos)])
    vals['@DENSE_WORD@']='q=((q&-(uint64_t)(1-W_SET[key]))+(@OPERAND@)*(uint64_t)(int64_t)V_COEF[key])&W_MASK;'
    # Resolve nested marker before final replacements.
    vals['@DENSE_WORD@']=vals['@DENSE_WORD@'].replace('@OPERAND@',vals['@OPERAND@'])
    mark='static inline unsigned pulse_match'
    rounds=max((c['equality_bits']-1).bit_length() for c in cases)
    code=code.replace(mark,CASE.replace('@INV_ROUNDS@',str(rounds))+mark,1).replace('CASES[@KEY@],len','make_case((unsigned)@KEY@,@OPERAND@,len),len')
    # Small dense spans need no inverse. Source exact direct stepping.
    code=code.replace('if(len==1){\n  last=pulse_match(c,q);q=advance(c,q,1);\n  if(last){int rc=append(o,cap,got,tick,q);if(rc)return rc;}',
        'if(len<=8){\n  for(uint32_t j=0;j<len;j++){last=pulse_match(c,q);q=advance(c,q,1);if(last){int rc=append(o,cap,got,tick+j,q);if(rc)return rc;}}')
    for k,vv in vals.items():code=code.replace(k,vv)
    header=HEADER.replace('@SAMPLE_BITS@',str(bits))
    plan=dict(mode='pulse-cone-wide-variable-congruence-v1',trace=dict(mode='wide-variable-modular-pulse-congruence-v1',pulse=pulse,projection=pr,
                word_state_positions=list(word),calculation_state_positions=list(calc),case_input_positions=list(ip),operand_input_positions=list(a_pos),
                pulse_state_position=pos,source_vector_proof=v,input_cases=cases,
                scope='canonical source word operations and pulse predicates, runtime gcd of actual held operand, Newton odd inverse mod 2^64 reduced to power-of-two period'),
              blocks=None,complement_proofs=proofs,affine_lowering=affine,source_width=sw,source_input_width=iw,source_sample_bits=bits,
              max_ticks=100000000,max_source_runs=100000000,event_payload_bits=len(sp),scope='exact full final and chronological projected post-state trace, scratch discarded on error')
    return {'wide.c':code,'glyph_wide_trace_stream.h':header},plan

CASE=r'''
static inline word_case make_case(unsigned key,uint64_t operand,uint32_t len){
 word_case c=CASES[key];c.a=(operand*(uint64_t)(int64_t)V_COEF[key])&W_MASK;
 if(!c.set&&c.mode==2&&len>8){
  uint64_t d=c.a&c.mask;unsigned shift=0;
  if(!d)shift=V_BITS[key];
  else{
#if defined(__GNUC__) || defined(__clang__)
   shift=(unsigned)__builtin_ctzll(d);
#else
   uint64_t x=d;while(!(x&1)){++shift;x>>=1;}
#endif
  }
  c.shift=(uint8_t)shift;c.period=UINT64_C(1)<<(V_BITS[key]-shift);c.inverse=0;
  if(c.period>1){
   uint64_t odd=d>>shift,x=1;
   /* x=1 is inverse mod 2; each Newton update doubles correct bits.
    * The source maximum equality width fixes the number of updates; mask to the period. */
   for(unsigned i=0;i<@INV_ROUNDS@;i++)x*=2-odd*x;
   c.inverse=x&(c.period-1);
  }
 }
 return c;
}
'''
