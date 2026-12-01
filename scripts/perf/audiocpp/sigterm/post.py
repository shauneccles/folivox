import sys, time, urllib.request
body = open(sys.argv[1], 'rb').read()
t0 = time.time()
req = urllib.request.Request('http://127.0.0.1:18080/v1/audio/speech', body, {'Content-Type': 'application/json'})
try:
    with urllib.request.urlopen(req, timeout=600) as r:
        data = r.read()
        print(f'client: HTTP {r.status} {len(data)} bytes after {time.time()-t0:.1f} s', flush=True)
except Exception as e:
    print(f'client: {type(e).__name__}: {e} after {time.time()-t0:.1f} s', flush=True)
