"""Neutral debounce replay fixture. No live GPIO or missed samples implied."""
def source(d):
    if not 1<=d<=256:raise ValueError('D')
    w=max(1,(d-1).bit_length());fields=','.join(f'k{i}:B' for i in range(w))
    eq='&'.join(('' if (d-1)>>i&1 else '!')+f's.k{i}' for i in range(w))
    plus=[f'!s.k0']+[f'(s.k{i}!=('+'&'.join(f's.k{j}' for j in range(i))+'))' for i in range(1,w)]
    return f'''*State(stable:B,{fields},pulse:B)
*Input(sample:B,reset:B)
>threshold(s:State,x:Input):B
  _ >> (s.stable!=x.sample)&({eq})&(!x.reset)
>pending(s:State,x:Input):B
  _ >> (s.stable!=x.sample)&(!threshold(s,x))&(!x.reset)
>step(s:State,x:Input):State
  x.reset >> State(false,{','.join('false' for _ in range(w))},false)
  _ >> State((s.stable!=threshold(s,x)),{','.join('pending(s,x)&('+v+')' for v in plus)},threshold(s,x))
'''

def tick_ref(d,stream,s=0,k=0):
    out=[]
    for t,u in enumerate(stream):
        if u&2:s=k=0
        elif u==s:k=0
        else:
            k+=1
            if k==d:s=u;k=0;out.append((t,s))
    return s,k,out

def runs_ref(d,runs,s=0,k=0):
    out=[];t=0
    for n,u in runs:
        if u&2:s=k=0
        elif u==s:k=0
        elif n>=d-k:out.append((t+d-k-1,u));s=u;k=0
        else:k+=n
        t+=n
    return s,k,out

def pack_runs(stream):
    runs=[]
    for u in stream:
        if runs and runs[-1][1]==u:runs[-1]=(runs[-1][0]+1,u)
        else:runs.append((1,u))
    return runs
