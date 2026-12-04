#!/usr/bin/env python3
"""Drama 3 VRAM line C (2026-12-04): hit rates of a GPU expert cache for the CPU expert layers, simulated on the routing
that AUDIOCPP_D3_ROUTE_LOG recorded (meas/d3-route-log build, 31 CPU layers, public-domain fragments).

The log holds, after every single-token decode step, the 8 routed experts of each of the 40 MoE layers; "# reset"
starts a request. For the CPU layers (0..cpu_layers-1) it replays every step through a per-layer cache of K slots
(each slot one expert: its gate, up and down projections, 1.32 MiB at Q3_K_S) under LRU and LFU (the engine's
cache_frequency_aware: counts halved every 128 accesses) eviction, plus two references: a static set (each layer's K
most used experts over the other fragments, never evicted) and Belady's optimum. The cache persists across requests
(the engine invalidates it per generation today; see the report). It prints per policy and K: the hit rate per routed
expert, the share of layer-steps with all 8 experts hit (no CPU work for that layer), and the mean misses per
layer-step; and per budget (VRAM of 1-4 whole expert layers spread over the CPU layers) the same.

Usage: route_sim.py routes.log [--cpu-layers 31] [--skip-requests 1] [--json out.json]
"""
import argparse
import json
from collections import Counter, OrderedDict

EXPERTS = 256
SELECTED = 8
EXPERT_MIB = 1.32  # gate + up + down of one Q3_K_S expert (3 x 450 KiB), the h2d_bench chunk sizes
LAYER_MIB = 330  # one whole CPU expert layer, the server's own buffer log


def parse(path, skip):
    """[[(layer -> ids tuple) per step] per request], the first `skip` requests (the warm-up) dropped."""
    reqs, cur = [], None
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            if line.startswith("#"):
                if cur:
                    reqs.append(cur)
                cur = []
                continue
            parts = line.split()
            step = {}
            for p in parts[1:]:
                layer, _, ids = p.partition(":")
                step[int(layer)] = tuple(int(x) for x in ids.split(","))
            if cur is None:
                cur = []
            cur.append(step)
    if cur:
        reqs.append(cur)
    # A step logged with fewer layers than the rest (one in 1,861 on 2026-12-04, the request's last) is dropped
    full = Counter(len(s) for r in reqs for s in r).most_common(1)[0][0] if reqs else 0
    reqs = [[s for s in r if len(s) == full] for r in reqs]
    reqs = [r for r in reqs if len(r) > 1]
    return reqs[skip:]


def simulate(stream, k, policy, static_set=None):
    """stream: list of id tuples for one layer. Returns (hits, accesses, all-hit steps, steps, miss histogram)."""
    hits = acc = full = 0
    hist = Counter()
    if policy == "static":
        resident = static_set
        for ids in stream:
            h = sum(1 for e in ids if e in resident)
            hits += h
            acc += len(ids)
            full += h == len(ids)
            hist[len(ids) - h] += 1
        return hits, acc, full, len(stream), hist
    if policy == "belady":
        # next use index per (position, expert)
        nxt = [None] * len(stream)
        last = {}
        for i in range(len(stream) - 1, -1, -1):
            nxt[i] = {e: last.get(e, 1 << 60) for e in stream[i]}
            for e in stream[i]:
                last[e] = i
        cache = {}  # expert -> next use
        for i, ids in enumerate(stream):
            need = set(ids)
            h = sum(1 for e in need if e in cache)
            hits += h
            acc += len(ids)
            full += h == len(need)
            hist[len(need) - h] += 1
            for e in need:
                cache[e] = nxt[i][e]
            while len(cache) > k:
                victim = max((e for e in cache if e not in need), key=lambda e: cache[e], default=None)
                if victim is None:
                    break
                del cache[victim]
        return hits, acc, full, len(stream), hist
    cache = OrderedDict()
    counts = Counter()
    accesses = 0
    for ids in stream:
        need = set(ids)
        h = sum(1 for e in need if e in cache)
        hits += h
        acc += len(ids)
        full += h == len(need)
        hist[len(need) - h] += 1
        for e in need:
            counts[e] += 1
            accesses += 1
            if policy == "lfu" and accesses % 128 == 0:
                for x in counts:
                    counts[x] //= 2
            if e in cache:
                cache.move_to_end(e)
            else:
                cache[e] = True
        while len(cache) > k:
            cands = [e for e in cache if e not in need]
            if not cands:
                break
            if policy == "lru":
                victim = cands[0]  # OrderedDict: least recently used first
            else:
                victim = min(cands, key=lambda e: (counts[e], list(cache).index(e)))
            del cache[victim]
    return hits, acc, full, len(stream), hist


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("--cpu-layers", type=int, default=31)
    ap.add_argument("--skip-requests", type=int, default=1, help="leading requests to drop (the warm-up)")
    ap.add_argument("--sizes", default="4,8,16,25,33,48,64,128")
    ap.add_argument("--json")
    a = ap.parse_args()
    reqs = parse(a.log, a.skip_requests)
    layers = range(a.cpu_layers)
    print(f"requests {len(reqs)}, steps {[len(r) for r in reqs]}")
    # routing skew: per layer, share of accesses taken by its top-k experts over all requests
    skew = {}
    for k in (8, 16, 32, 64):
        shares = []
        for layer in layers:
            c = Counter(e for r in reqs for s in r for e in s[layer])
            tot = sum(c.values())
            shares.append(sum(v for _, v in c.most_common(k)) / tot)
        skew[k] = round(sum(shares) / len(shares), 4)
    distinct = sum(len({e for r in reqs for s in r for e in s[layer]}) for layer in layers) / len(layers)
    print(f"mean distinct experts used per layer: {distinct:.1f} of {EXPERTS}; top-k share of accesses: {skew}")
    out = {"requests": [len(r) for r in reqs], "skew_topk_share": skew, "distinct_per_layer": distinct, "rows": []}
    sizes = [int(x) for x in a.sizes.split(",")]
    for k in sizes:
        for policy in ("lru", "lfu", "static", "belady"):
            H = A = F = S = 0
            hist = Counter()
            for layer in layers:
                if policy == "static":
                    # leave-one-request-out: the static set comes from the other requests' routing
                    for i, r in enumerate(reqs):
                        c = Counter(e for j, rr in enumerate(reqs) if j != i for s in rr for e in s[layer])
                        res = {e for e, _ in c.most_common(k)}
                        h, ac, f, st, hi = simulate([s[layer] for s in r], k, "static", res)
                        H, A, F, S = H + h, A + ac, F + f, S + st
                        hist.update(hi)
                else:
                    stream = [s[layer] for r in reqs for s in r]
                    h, ac, f, st, hi = simulate(stream, k, policy)
                    H, A, F, S = H + h, A + ac, F + f, S + st
                    hist.update(hi)
            row = {"k": k, "policy": policy, "hit_rate": round(H / A, 4), "all_hit_steps": round(F / S, 4),
                   "mean_misses": round(sum(m * n for m, n in hist.items()) / S, 3),
                   "vram_mib": round(k * EXPERT_MIB * a.cpu_layers), "layers_equiv": round(k * EXPERT_MIB * a.cpu_layers / LAYER_MIB, 2),
                   "miss_hist": {str(m): round(n / S, 4) for m, n in sorted(hist.items())}}
            out["rows"].append(row)
            print(json.dumps(row))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
