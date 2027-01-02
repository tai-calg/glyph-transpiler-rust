"""Native bounded integer floor-sum kernel for certified ALU observers.

Only the mathematical count/first-hit operation is native; source admission,
segments, control routing and all other bit operations stay in the proved
Python plan. For n<=1e8 and 64-bit a,b,m, unsigned 128-bit intermediates
bound the largest n^2 * 2^64 term below 2^118. A checked reference path and
independent exact differential tests are retained. This is not machine-code
formal verification.
"""
import ctypes,subprocess,tempfile
from pathlib import Path
from .verified_region import MAX_TICKS,Unsupported

_CODE=r'''
#include <stdint.h>
typedef uint64_t U;
typedef unsigned __int128 X;
static X floor_sum(X n,X m,X a,X b){
 X t=0;if(!n)return 0;
 while(1){
  if(a>=m){t+=(n-1)*n*(a/m)/2;a%=m;}
  if(b>=m){t+=n*(b/m);b%=m;}
  X y=a*n+b;if(y<m)return t;
  n=y/m;b=y%m;X tmp=m;m=a;a=tmp;
 }
}
static U count(U n,U s,U d,unsigned j){
 X m=(X)1<<(j+1);s=(U)((X)s%m);d=(U)((X)d%m);
 if(!d)return n*((s>>j)&1);
 X a=(X)s+d;
 return (U)(floor_sum(n,m>>1,d,a)-2*floor_sum(n,m,d,a));
}
static U first(U n,U s,U d,unsigned j,U c,int want){
 if(want?c==0:c==n)return UINT64_MAX;
 if((((X)s+d)>>j&1)==(unsigned)want)return 1;
 U lo=2,hi=n<2?n:2;
 while(hi<n){U k=count(hi,s,d,j);if(want?k>0:k<hi)break;lo=hi+1;hi=hi*2<n?hi*2:n;}
 while(lo<hi){U mid=(lo+hi)/2,k=count(mid,s,d,j);
  if(want?k>0:k<mid)hi=mid;else lo=mid+1;}
 return lo;
}
int glyph_alu_stats(U n,U s,U d,unsigned j,U *out){
 if(!out||!n||n>100000000||j>=64)return 1;
 U c=count(n,s,d,j);
 if(c>n)return 2;
 out[0]=c;out[1]=first(n,s,d,j,c,1);out[2]=first(n,s,d,j,c,0);
 return 0;
}
int glyph_alu_stats_batch(U n,U s,U d,const unsigned *bits,unsigned k,U *out){
 if(!bits||!out||k>64)return 1;
 for(unsigned i=0;i<k;i++){int rc=glyph_alu_stats(n,s,d,bits[i],out+3*i);if(rc)return rc;}
 return 0;
}
'''
class NativeStats:
    def __init__(self,cc='cc'):
        self.cc=cc;self.tmp=None;self.lib=None;self.fn=None
    def __enter__(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='glyph-alu-native-')
        p=Path(self.tmp.name);(p/'stats.c').write_text(_CODE)
        try:
            r=subprocess.run([self.cc,'-std=c11','-O3','-shared','-fPIC',str(p/'stats.c'),'-o',str(p/'stats.so')],capture_output=True,text=True,timeout=60)
            if r.returncode:raise Unsupported('native ALU kernel compilation: '+r.stderr[-1000:])
            self.lib=ctypes.CDLL(str(p/'stats.so'));self.fn=self.lib.glyph_alu_stats
            U=ctypes.c_uint64
            self.fn.argtypes=[U,U,U,ctypes.c_uint,ctypes.POINTER(U)];self.fn.restype=ctypes.c_int
            self.buf=(U*3)()
            self.batch_fn=self.lib.glyph_alu_stats_batch
            self.batch_fn.argtypes=[U,U,U,ctypes.POINTER(ctypes.c_uint),ctypes.c_uint,ctypes.POINTER(U)];self.batch_fn.restype=ctypes.c_int
            self.batch_indices=(ctypes.c_uint*64)();self.batch_out=(U*192)()
            # Known boundary vectors checked against exact mathematical path.
            from .verified_alu_sim import modular_stats
            for n,s,d,j in [(100000000,0,1,0),(100000000,2**64-1,2**64-1,63),(1,0,0,63),(99999999,2**63,2**64-3,31)]:
                if self.stats(n,s,d,j)!=modular_stats(n,s,d,j):raise Unsupported('native ALU startup differential check')
            return self
        except BaseException:
            self.__exit__(None,None,None);raise
    def __exit__(self,*exc):
        self.fn=None;self.batch_fn=None;self.lib=None
        if self.tmp:self.tmp.cleanup();self.tmp=None
    def stats(self,n,s,d,j):
        if self.fn is None:raise Unsupported('native ALU session not open')
        if any(type(x)!=int for x in (n,s,d,j)) or not 1<=n<=MAX_TICKS or not 0<=s<1<<64 or not 0<=d<1<<64 or not 0<=j<64:raise ValueError('native floor sum domain')
        if self.fn(n,s,d,j,self.buf):raise Unsupported('native ALU kernel rejected input')
        c,on,off=map(int,self.buf)
        return c,None if on==2**64-1 else on,None if off==2**64-1 else off

    def batch(self,n,s,d,bits):
        bits=tuple(bits)
        if self.fn is None:raise Unsupported('native ALU session not open')
        if any(type(x)!=int for x in (n,s,d)) or not 1<=n<=MAX_TICKS or not 0<=s<1<<64 or not 0<=d<1<<64 or len(set(bits))!=len(bits) or len(bits)>64 or any(type(j)!=int or not 0<=j<64 for j in bits):raise ValueError('native batch floor sum domain')
        for i,j in enumerate(bits):self.batch_indices[i]=j
        if self.batch_fn(n,s,d,self.batch_indices,len(bits),self.batch_out):raise Unsupported('native ALU batch kernel rejected input')
        out={}
        for i,j in enumerate(bits):
            c,on,off=map(int,self.batch_out[3*i:3*i+3])
            out[j]=(c,None if on==2**64-1 else on,None if off==2**64-1 else off)
        return out
