"""Narrow, exact x86-64 machine-byte certificate for linear shift-mask maps.

System V AMD64: input RDI, result RAX; scratch RCX/R8; no data memory,
calls or branching; RET is the only return. Independently decode the
actual instruction bytes and symbolically apply them to all 64 basis
vectors. The accepted ISA subset is deliberately small, not a proof of
the whole executable, ABI runtime, assembler, CPU or C++ compiler.
"""
from dataclasses import dataclass
import hashlib,re,struct,subprocess
from pathlib import Path
from .verified_affine_native import shift_terms

MASK=(1<<64)-1
BASIS=tuple(1<<i for i in range(64))
ZERO=(0,)*64
MAX_CODE_BYTES=4096
def sign_extended(v,bits):
    return (v if not v>>(bits-1) else v-(1<<bits))&MASK

def emit_baseline(columns,out_width):
    if not 1<=len(columns)<=64 or not 1<=out_width<=64:raise ValueError('linear kernel width')
    terms=shift_terms(tuple(columns),out_width,max_groups=24)
    if terms is None:raise ValueError('machine kernel group budget')
    out=bytearray()
    if not terms:out.extend(b'\x31\xc0') # xor eax,eax
    for i,(d,mask) in enumerate(terms):
        out.extend(b'\x48\x89\xf9') # mov rcx,rdi
        if mask!=MASK:
            if sign_extended(mask&0xff,8)==mask:out.extend(b'\x48\x83\xe1'+bytes([mask&0xff]))
            elif sign_extended(mask&0xffffffff,32)==mask:out.extend(b'\x48\x81\xe1'+struct.pack('<I',mask&0xffffffff))
            else:out.extend(b'\x49\xb8'+struct.pack('<Q',mask)+b'\x4c\x21\xc1')
        if d:
            opcode=0xe1 if d>0 else 0xe9
            if abs(d)==1:out.extend(bytes([0x48,0xd1,opcode]))
            else:out.extend(bytes([0x48,0xc1,opcode,abs(d)]))
        out.extend(b'\x48\x89\xc8' if i==0 else b'\x48\x31\xc8') # mov/xor rax,rcx
    out.append(0xc3)
    return bytes(out)

def emit_compact(columns,out_width):
    terms=shift_terms(tuple(columns),out_width,max_groups=24)
    if terms is None:raise ValueError('machine kernel group budget')
    if not terms:return b"\x31\xc0\xc3"
    def mask_code(mask,reg):
        if mask==MASK:return b''
        mod=0xe0 if reg=='rax' else 0xe1
        if sign_extended(mask&0xff,8)==mask:return bytes([0x48,0x83,mod,mask&0xff])
        if sign_extended(mask&0xffffffff,32)==mask:return bytes([0x48,0x81,mod])+struct.pack('<I',mask&0xffffffff)
        return b'\x49\xb8'+struct.pack('<Q',mask)+bytes([0x4c,0x21,0xc0 if reg=='rax' else 0xc1])
    def shift_code(d,reg):
        if not d:return b''
        mod=(0xe0 if reg=='rax' else 0xe1) if d>0 else (0xe8 if reg=='rax' else 0xe9)
        return bytes([0x48,0xd1,mod]) if abs(d)==1 else bytes([0x48,0xc1,mod,abs(d)])
    def group(d,mask,reg):
        start=b'\x48\x89\xf8' if reg=='rax' else b'\x48\x89\xf9'
        sh=shift_code(d,reg)
        surviving=MASK>>d if d>0 else (MASK<<(-d))&MASK if d<0 else MASK
        shifted=(mask<<d)&MASK if d>0 else mask>>(-d) if d<0 else mask
        output=(surviving<<d)&MASK if d>0 else surviving>>(-d) if d<0 else surviving
        before=(b'' if mask==surviving else mask_code(mask,reg))+sh
        after=sh+(b'' if shifted==output else mask_code(shifted,reg))
        return start+min((before,after),key=lambda x:(len(x),x))
    candidates=[]
    # First term can go straight to RAX; remaining terms use RCX and XOR.
    # Try every first term, independently choosing the shortest of mask
    # before/after shift. All candidate bytes are decoded and checked.
    for first in range(len(terms)):
        order=(terms[first],*terms[:first],*terms[first+1:])
        code=bytearray(group(*order[0],'rax'))
        for term in order[1:]:code.extend(group(*term,'rcx')+b'\x48\x31\xc8')
        code.append(0xc3);candidates.append(bytes(code))
    return min(candidates,key=lambda x:(len(x),x))

def emit(columns,out_width):
    if not 1<=len(columns)<=64 or not 1<=out_width<=64:raise ValueError('linear kernel width')
    candidates=(emit_baseline(columns,out_width),emit_compact(columns,out_width))
    expected=tuple(columns)+(0,)*(64-len(columns))
    valid=[code for code in candidates if decode_matrix(code)==expected]
    if not valid:raise ValueError('no equivalent machine candidate')
    return min(valid,key=lambda x:(len(x),x))

def decode_matrix(code):
    """Independent decoder and exact bit-linear semantics of accepted bytes."""
    if type(code) is not bytes or not 1<=len(code)<=MAX_CODE_BYTES:raise ValueError('machine code size')
    p=0;rax=None;rcx=None;r8=None
    def need(value):
        if value is None:raise ValueError('read of undefined scratch register')
        return value
    def take(prefix):
        nonlocal p
        if code.startswith(prefix,p):p+=len(prefix);return True
        return False
    def immediate(n):
        nonlocal p
        if p+n>len(code):raise ValueError('truncated machine immediate')
        v=int.from_bytes(code[p:p+n],'little');p+=n;return v
    while p<len(code):
        if take(b'\x31\xc0'):rax=ZERO # writing eax zero extends
        elif take(b'\x48\x89\xf9'):rcx=BASIS
        elif take(b'\x48\x89\xf8'):rax=BASIS
        elif take(b'\x49\xb8'):r8=immediate(8)
        elif take(b'\x4c\x21\xc1'):rcx=tuple(x&need(r8) for x in need(rcx))
        elif take(b'\x4c\x21\xc0'):rax=tuple(x&need(r8) for x in need(rax))
        elif take(b'\x48\x83\xe1'):
            mask=sign_extended(immediate(1),8);rcx=tuple(x&mask for x in need(rcx))
        elif take(b'\x48\x81\xe1'):
            mask=sign_extended(immediate(4),32);rcx=tuple(x&mask for x in need(rcx))
        elif take(b'\x48\x83\xe0'):
            mask=sign_extended(immediate(1),8);rax=tuple(x&mask for x in need(rax))
        elif take(b'\x48\x81\xe0'):
            mask=sign_extended(immediate(4),32);rax=tuple(x&mask for x in need(rax))
        elif take(b'\x48\xd1\xe0'):rax=tuple((x<<1)&MASK for x in need(rax))
        elif take(b'\x48\xd1\xe8'):rax=tuple(x>>1 for x in need(rax))
        elif take(b'\x48\xc1\xe0'):
            sh=immediate(1)
            if not 1<=sh<64:raise ValueError('invalid shift count')
            rax=tuple((x<<sh)&MASK for x in need(rax))
        elif take(b'\x48\xc1\xe8'):
            sh=immediate(1)
            if not 1<=sh<64:raise ValueError('invalid shift count')
            rax=tuple(x>>sh for x in need(rax))
        elif take(b'\x48\xd1\xe1'):rcx=tuple((x<<1)&MASK for x in need(rcx))
        elif take(b'\x48\xd1\xe9'):rcx=tuple(x>>1 for x in need(rcx))
        elif take(b'\x48\xc1\xe1'):
            sh=immediate(1)
            if not 1<=sh<64:raise ValueError('invalid shift count')
            rcx=tuple((x<<sh)&MASK for x in need(rcx))
        elif take(b'\x48\xc1\xe9'):
            sh=immediate(1)
            if not 1<=sh<64:raise ValueError('invalid shift count')
            rcx=tuple(x>>sh for x in need(rcx))
        elif take(b'\x48\x89\xc8'):rax=need(rcx)
        elif take(b'\x48\x31\xc8'):rax=tuple(a^b for a,b in zip(need(rax),need(rcx)))
        elif take(b'\xc3'):
            if p!=len(code):raise ValueError('bytes after return')
            return need(rax)
        else:raise ValueError(f'unsupported machine instruction at offset {p}')
    raise ValueError('missing return')

def verify(columns,out_width,code):
    if not 1<=len(columns)<=64 or not 1<=out_width<=64 or any(type(c) is not int or not 0<=c<1<<out_width for c in columns):raise ValueError('matrix width')
    expected=tuple(columns)+(0,)*(64-len(columns))
    got=decode_matrix(code)
    if got!=expected:raise ValueError('machine code linear equivalence mismatch')
    return {'isa':'x86-64 restricted straight-line System V','input_width':len(columns),'output_width':out_width,
            'machine_sha256':hashlib.sha256(code).hexdigest(),'machine_bytes':len(code),'code_hex':code.hex(),
            'all64_input_columns':expected,'data_memory_access':False,'calls_or_jumps':False,'callee_saved_writes':False}

def prove(columns,out_width):
    code=emit(columns,out_width);return code,verify(columns,out_width,code)

def assembly(name,code):
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',name):raise ValueError('assembly symbol')
    lines=[f'.section .text.{name},"ax",@progbits',f'.globl {name}',f'.type {name},@function',name+':']
    for i in range(0,len(code),16):lines.append('.byte '+','.join(f'0x{x:02x}' for x in code[i:i+16]))
    lines.extend([f'.size {name},.-{name}', '.section .note.GNU-stack,"",@progbits'])
    return '\n'.join(lines)+'\n'

def linked_symbol_bytes(executable,name):
    """Read exact linked ELF64 executable bytes through a PT_LOAD mapping."""
    exe=Path(executable);data=exe.read_bytes()
    if len(data)<64:raise ValueError('short ELF')
    h=struct.unpack_from('<16sHHIQQQIHHHHHH',data)
    if h[0][:6]!=b'\x7fELF\x02\x01' or h[2]!=62:raise ValueError('expected little-endian ELF64 x86-64')
    rows=subprocess.check_output(['nm','-S','--defined-only',str(exe)],text=True).splitlines()
    matches=[r.split() for r in rows if len(r.split())==4 and r.split()[-1]==name]
    if len(matches)!=1 or matches[0][2] not in ('T','t'):raise ValueError('missing or non-code symbol')
    addr,size=int(matches[0][0],16),int(matches[0][1],16)
    if not 1<=size<=MAX_CODE_BYTES:raise ValueError('symbol size')
    phoff,entsize,num=h[5],h[9],h[10]
    if entsize<56 or phoff+entsize*num>len(data):raise ValueError('program header bounds')
    found=[]
    for j in range(num):
        typ,flags,off,vaddr,_,filesz,memsz,_=struct.unpack_from('<IIQQQQQQ',data,phoff+entsize*j)
        if typ==1 and flags&1 and vaddr<=addr and addr+size<=vaddr+filesz:
            p=off+addr-vaddr
            if p+size>len(data):raise ValueError('symbol file bounds')
            found.append(data[p:p+size])
    if len(found)!=1:raise ValueError('unique executable load mapping required')
    return found[0]

def kernel_columns(plan,mode,kernel):
    if type(mode) is not int or not 0<=mode<len(plan.columns):raise ValueError('control mode')
    n=len(plan.state.fields);mask=plan.state_limit-1;cols=plan.columns[mode]
    if kernel=='state':return tuple(c&mask for c in cols[:n]),n,0
    if kernel=='input-offset':
        values=[0]*len(plan.input.fields)
        for i,j in enumerate(plan.data):values[j]=cols[n+i]&mask
        return tuple(values),n,cols[-1]&mask
    raise ValueError('machine kernel kind')

def machine_artifact(plan,mode,kernel,symbol,code=None):
    import json
    from .verified_affine_native import fp
    if type(symbol) is not str or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',symbol):raise ValueError('machine symbol')
    columns,width,bias=kernel_columns(plan,mode,kernel)
    if code is None:code=emit(columns,width)
    cert=verify(columns,width,code)
    return {'format':'glyph.verified-x86.gf2-kernel.v1','source_sha256':plan.sha,'affine_certificate_sha256':fp(plan).hex(),
            'control_mode':mode,'kernel':kernel,'symbol':symbol,'constant_offset_not_in_kernel':bias,'proof':cert}

def verify_artifact(plan,payload,linked=None):
    import json
    if type(payload) is not dict or payload.get('format')!='glyph.verified-x86.gf2-kernel.v1' or type(payload.get('proof')) is not dict:raise ValueError('machine certificate format')
    hx=payload['proof'].get('code_hex')
    if type(hx) is not str or len(hx)>2*MAX_CODE_BYTES or not re.fullmatch(r'[0-9a-f]+',hx):raise ValueError('machine bytes')
    code=bytes.fromhex(hx)
    expected=machine_artifact(plan,payload.get('control_mode'),payload.get('kernel'),payload.get('symbol'),code)
    canon=lambda x:json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
    if canon(expected)!=canon(payload):raise ValueError('machine artifact mismatch')
    if linked is not None:
        actual=linked_symbol_bytes(linked,payload['symbol'])
        if actual!=code:raise ValueError('linked machine bytes differ')
        verify(kernel_columns(plan,payload['control_mode'],payload['kernel'])[0],payload['proof']['output_width'],actual)
    return expected
