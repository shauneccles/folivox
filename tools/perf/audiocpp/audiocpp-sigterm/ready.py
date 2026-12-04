import sys, json, time, urllib.request
deadline = time.time() + 300
while time.time() < deadline:
    try:
        with urllib.request.urlopen('http://127.0.0.1:18080/v1/models', timeout=3) as r:
            d = json.loads(r.read()).get('data') or []
            if d and all(m.get('loaded', True) for m in d):
                sys.exit(0)
    except Exception:
        pass
    time.sleep(0.5)
sys.exit(1)
