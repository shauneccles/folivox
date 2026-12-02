
import ctypes, time, sys, statistics
cu = ctypes.CDLL("/usr/lib/wsl/lib/libcuda.so.1")
def chk(r, what=""):
    if r != 0: raise RuntimeError(f"{what} err {r}")
chk(cu.cuInit(0),"init")
dev = ctypes.c_int(); chk(cu.cuDeviceGet(ctypes.byref(dev),0))
ctx = ctypes.c_void_p(); chk(cu.cuDevicePrimaryCtxRetain(ctypes.byref(ctx), dev)); chk(cu.cuCtxSetCurrent(ctx))
stream = ctypes.c_void_p(); chk(cu.cuStreamCreate(ctypes.byref(stream), 1))
PTX = b"""
.version 7.0
.target sm_50
.address_size 64
.visible .entry empty() { ret; }
.visible .entry spin(.param .u64 n)
{
  .reg .u64 %rd<5>; .reg .pred %p;
  ld.param.u64 %rd0,[n];
  mov.u64 %rd1,%clock64;
LOOP:
  mov.u64 %rd2,%clock64;
  sub.u64 %rd3,%rd2,%rd1;
  setp.lt.u64 %p,%rd3,%rd0;
  @%p bra LOOP;
  ret;
}
"""
mod = ctypes.c_void_p(); chk(cu.cuModuleLoadData(ctypes.byref(mod), ctypes.c_char_p(PTX+b"\0")),"module")
fe = ctypes.c_void_p(); chk(cu.cuModuleGetFunction(ctypes.byref(fe), mod, b"empty"))
fs = ctypes.c_void_p(); chk(cu.cuModuleGetFunction(ctypes.byref(fs), mod, b"spin"))
dptr = ctypes.c_uint64(); chk(cu.cuMemAlloc_v2(ctypes.byref(dptr), 64<<20))
def launch(f, n=None):
    if n is None:
        chk(cu.cuLaunchKernel(f,1,1,1,1,1,1,0,stream,None,None))
    else:
        a = ctypes.c_uint64(n); args=(ctypes.c_void_p*1)(ctypes.cast(ctypes.byref(a),ctypes.c_void_p))
        chk(cu.cuLaunchKernel(f,1,1,1,1,1,1,0,stream,args,None))
sync = lambda: chk(cu.cuStreamSynchronize(stream))
def h2d_async(host, nbytes): chk(cu.cuMemcpyHtoDAsync_v2(dptr, host, nbytes, stream))
def d2h_async(host, nbytes): chk(cu.cuMemcpyDtoHAsync_v2(host, dptr, nbytes, stream))
def bench(label, fn, n=2000, per=1):
    for _ in range(50): fn()
    ts=[]
    for _ in range(n):
        t=time.perf_counter_ns(); fn(); ts.append(time.perf_counter_ns()-t)
    ts.sort()
    print(f"{label:58s} median {ts[len(ts)//2]/1000/per:8.1f} us  p10 {ts[len(ts)//10]/1000/per:8.1f}  p90 {ts[len(ts)*9//10]/1000/per:8.1f}", flush=True)
    return ts[len(ts)//2]/1000/per
buf = (ctypes.c_char*(1<<20))()
pin = ctypes.c_void_p(); chk(cu.cuMemHostAlloc(ctypes.byref(pin), 1<<20, 0))
SPIN100 = 170000  # ~100us at ~1.7GHz
print("--- round trips (what ggml_backend_tensor_set/get do: async copy + stream sync)")
bench("sync launch empty kernel + sync", lambda:(launch(fe),sync()))
bench("H2D 4 B pageable + sync", lambda:(h2d_async(buf,4),sync()))
bench("H2D 4 B pageable, no sync (host cost only)", lambda:h2d_async(buf,4), n=2000)
sync()
bench("D2H 4 B pageable + sync", lambda:(d2h_async(buf,4),sync()))
bench("D2H 10 KB (S2 hidden 2560 f32) pageable + sync", lambda:(d2h_async(buf,10240),sync()))
bench("D2H 16 KB (4096 semantic logits) pageable + sync", lambda:(d2h_async(buf,16384),sync()))
bench("D2H 623 KB (155776 f32 full logits) pageable + sync", lambda:(d2h_async(buf,155776*4),sync()))
bench("D2H 623 KB pinned + sync", lambda:(d2h_async(pin,155776*4),sync()))
bench("D2H 2 KB pinned + sync", lambda:(d2h_async(pin,2048),sync()))
print("--- launch cost")
def burst(k):
    for _ in range(k): launch(fe)
    sync()
for k in (1,10,225,1000):
    bench(f"{k} empty launches + 1 sync (per launch)", lambda k=k:burst(k), n=300 if k>=225 else 1000, per=k)
print("--- GPU idle gap per host round trip: 100us spin kernel + 2KB pinned D2H + sync, minus spin")
t_spin = bench("spin 100us + sync", lambda:(launch(fs,SPIN100),sync()))
t_rt = bench("spin 100us + D2H 2KB pinned + sync", lambda:(launch(fs,SPIN100),d2h_async(pin,2048),sync()))
def chain(k):
    for _ in range(k): launch(fs,SPIN100)
    sync()
t_chain=bench("10 x spin 100us back to back + 1 sync (per kernel)", lambda:chain(10), n=300, per=10)
def sep(k):
    for _ in range(k): launch(fs,SPIN100); d2h_async(pin,2048); sync()
t_sep=bench("10 x (spin 100us + D2H + sync) (per iteration)", lambda:sep(10), n=300, per=10)
print(f"  -> per-sync overhead vs back-to-back: {t_sep-t_chain:.1f} us")
print("--- CUDA graph of 225 empty kernels vs stream launches")
chk(cu.cuStreamBeginCapture_v2(stream,0),"capture")
for _ in range(225): launch(fe)
g=ctypes.c_void_p(); chk(cu.cuStreamEndCapture(stream,ctypes.byref(g)),"endcap")
ge=ctypes.c_void_p(); chk(cu.cuGraphInstantiateWithFlags(ctypes.byref(ge),g,ctypes.c_ulonglong(0)),"inst")
bench("graph(225 empty kernels) launch + sync", lambda:(cu.cuGraphLaunch(ge,stream),sync()), n=500)
bench("225 stream launches + sync", lambda:burst(225), n=300)
