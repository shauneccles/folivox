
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

bench("idle stream sync (nothing queued)", lambda: sync(), n=3000)
bench("idle stream sync after 1 empty launch already finished (launch;sync;sync) second only", lambda:(launch(fe),sync(),None)[2], n=10)
def two():
    launch(fe); sync(); t=time.perf_counter_ns(); sync(); return time.perf_counter_ns()-t
ts=sorted(two() for _ in range(2000)); print("second sync after sync: median %.1f us p90 %.1f"%(ts[1000]/1000, ts[1800]/1000))
