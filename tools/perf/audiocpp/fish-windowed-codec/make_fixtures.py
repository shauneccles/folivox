
import json,sys,struct
out=sys.argv[1]
j=json.load(open(sys.argv[2])); p=json.loads(bytes.fromhex(j['payload_hex']).decode())
json.dump({'vq_codes':[b[:300] for b in p['vq_codes']]}, open(out+'/d3-fixture-300.json','w'))
meta=json.load(open(sys.argv[3]+'/metadata.json')); raw=open(sys.argv[3]+'/codes.i32','rb').read()
c0=meta['calls'][0]; books=int(c0['codebooks']); frames=int(c0['frames'])
vals=struct.unpack('<%di'%(books*frames), raw[:4*books*frames])
json.dump({'vq_codes':[list(vals[b*frames:b*frames+300]) for b in range(books)]}, open(out+'/s2-fixture-300.json','w'))
print('ok', books, frames)
