#!/usr/bin/env python3
"""List a GGUF file's metadata and tensors (name, shape, type) without loading it (perf hunt, 2026-12-01).

    python3 gguf_list.py MODEL.gguf

Prints "KV <key> <value>" for each metadata key (token arrays shortened), then "T <name> <dims> <type>" for each tensor.
Pure Python, no gguf package: used to check which tensors a quantised model keeps in which type, and the shapes the
nsys and MoE benches assume. Reads only the header.
"""
import struct, sys
if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
    print(__doc__.strip())
    sys.exit(0 if sys.argv[1:] and sys.argv[1] in ("-h", "--help") else 2)
p = sys.argv[1]
f = open(p, 'rb')
def rd(fmt):
    s = struct.calcsize(fmt); return struct.unpack('<'+fmt, f.read(s))
magic = f.read(4); ver, = rd('I'); nt, = rd('Q'); nkv, = rd('Q')
def rstr():
    n, = rd('Q'); return f.read(n).decode('utf-8','replace')
SZ = {0:'B',1:'b',2:'H',3:'h',4:'I',5:'i',6:'f',7:'?',10:'Q',11:'q',12:'d'}
def rval(t):
    if t in SZ: return rd(SZ[t])[0]
    if t == 8: return rstr()
    if t == 9:
        at, = rd('I'); n, = rd('Q')
        vals = [rval(at) for _ in range(n)]
        return vals if n < 8 else f'[array {n}]'
kv = {}
for _ in range(nkv):
    k = rstr(); t, = rd('I'); kv[k] = rval(t)
for k,v in kv.items():
    if 'token' in k and isinstance(v,str) and v.startswith('[array'): continue
    print('KV', k, v)
TN = {0:'F32',1:'F16',8:'Q8_0',30:'BF16',24:'I8',11:'Q3_K',12:'Q4_K',14:'Q6_K',2:'Q4_0'}
for _ in range(nt):
    name = rstr(); nd, = rd('I'); dims = rd('Q'*nd); t, = rd('I'); off, = rd('Q')
    print('T', name, dims, TN.get(t, t))
