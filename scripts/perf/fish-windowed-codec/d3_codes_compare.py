
import json,sys,hashlib
def codes(p):
    j=json.load(open(p))
    pl=j.get('payload') or j
    if isinstance(pl,str): pl=json.loads(pl)
    if 'payload_hex' in j: pl=json.loads(bytes.fromhex(j['payload_hex']).decode())
    return pl['vq_codes']
a=codes(sys.argv[1]); 
for p in sys.argv[2:]:
    b=codes(p)
    if a==b: print(p.split('/')[-2],'codes identical', len(a), 'books', len(a[0]), 'frames'); continue
    for bk in range(len(a)):
        for f in range(min(len(a[bk]),len(b[bk]))):
            if a[bk][f]!=b[bk][f]: print(p,'first diff book',bk,'frame',f,a[bk][f],b[bk][f]); break
