"""Mutate exactly a GPIO mux property, leave zImage code and all other DTs intact."""
import argparse
import struct
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('original',type=Path)
p.add_argument('target',type=Path)
p.add_argument('property')
p.add_argument('from_pin',type=int)
p.add_argument('to_pin',type=int)
a=p.parse_args()
data=bytearray(a.original.read_bytes())
u32=lambda off:struct.unpack_from('>I',data,off)[0]
mutations=[]
start=0
while (base:=data.find(b'\xd0\x0d\xfe\xed',start))>=0:
    start=base+4
    if base+40>len(data): continue
    _, size, st, strings, _, version, compat, _, sn, sl=struct.unpack_from('>10I',data,base)
    if not (version==17 and compat==16 and 40<size<200000 and base+size<=len(data)):continue
    if not(st+sl<=size and strings+sn<=size):continue
    at=base+st
    nodes=[]
    props={}
    while at<base+st+sl:
        code=u32(at); at+=4
        if code==1:
            e=data.index(0,at,base+st+sl)
            nodes.append(data[at:e].decode())
            at=(e+4)&~3
        elif code==2:
            nodes.pop()
        elif code==3:
            n, off=u32(at),u32(at+4);at+=8
            e=data.index(0,base+strings+off,base+size)
            name=data[base+strings+off:e].decode()
            props[('/'.join(nodes),name)]=(at,n)
            at=(at+n+3)&~3
        elif code==4:pass
        elif code==9: break
        else:raise ValueError(code)
    model=props.get(('', 'model'))
    if model is None or data[model[0]:model[0]+model[1]]!=b'Creality K2 Plus\0':continue
    at,n=props[('/panel',a.property)]
    assert n==16 and u32(at+8)==a.from_pin
    struct.pack_into('>I',data,at+8,a.to_pin)
    mutations.append(at+8)
assert mutations
a.target.write_bytes(data)
original=a.original.read_bytes()
assert len(original)==len(data)
assert all(any(m<=i<m+4 for m in mutations) for i,(x,y) in enumerate(zip(original,data)) if x!=y)
print('exact Plus DT property cell offsets:',mutations)
