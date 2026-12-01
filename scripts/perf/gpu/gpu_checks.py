"""Two GPU checks for perf-pipeline items 5 and 6, in the perf-overlap sandbox.

    gpu_checks.py whisper   Whisper on CUDA in this process: VRAM (NVML, this process) loaded, after one transcription,
                            and after FasterWhisper.close() (item 5 gives the GPU back that way); and the self-test key
                            (driver from /proc or NVML, GPU UUID from torch).
    gpu_checks.py selftest-miss|selftest-hit
                            One fresh process's whisper_device() with the kept self-test (item 6), the kept pass
                            deleted first (miss) or left as the last run wrote it (hit): seconds, the answer, and
                            whether the CUDA self-test process ran. Run it with XDG_DATA_HOME writable.
Prints one JSON line.
"""
import ctypes
import gc
import json
import sys
import time


def used_mib():
    lib = ctypes.CDLL("libnvidia-ml.so.1")

    class Mem(ctypes.Structure):
        _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]
    h, m = ctypes.c_void_p(), Mem()
    lib.nvmlInit_v2()
    lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(h))
    lib.nvmlDeviceGetMemoryInfo(h, ctypes.byref(m))
    lib.nvmlShutdown()
    return round(m.used / 2**20)


def whisper():
    import numpy as np
    import torch  # noqa: F401 — as in a render (gpu.vram_gb imports it first): it loads the CUDA libraries Whisper uses

    from folivox import gpu
    from folivox.qa.asr import FasterWhisper

    out = {"before_mib": used_mib()}
    t = time.time()
    asr = FasterWhisper("en", device="cuda")
    out["load_s"] = round(time.time() - t, 2)
    out["loaded_mib"] = used_mib()
    asr.transcribe((0.1 * np.sin(np.linspace(0, 4000, 32000))).astype(np.float32), 16000)
    out["after_transcribe_mib"] = used_mib()
    asr.close()
    gc.collect()
    time.sleep(1)
    out["after_close_mib"] = used_mib()
    key = gpu.selftest_key() or {}
    out["key_fields"] = sorted(key)
    out["driver_found"] = bool(gpu.driver_version())
    out["uuid_found"] = bool(gpu.gpu_uuid())
    print(json.dumps(out))


def selftest(miss=False):
    t = time.time()
    from folivox import gpu

    path = gpu.selftest_cache_path()
    if miss:
        path.unlink(missing_ok=True)
    had = path.exists()
    calls = []
    real = gpu.subprocess.run

    def run(cmd, *a, **kw):
        calls.append(cmd[:2])
        return real(cmd, *a, **kw)
    gpu.subprocess.run = run
    t1 = time.time()
    device = gpu.whisper_device()
    print(json.dumps({"cached_before": had, "device": device, "whisper_device_s": round(time.time() - t1, 2),
                      "with_import_s": round(time.time() - t, 2), "selftest_process": len(calls),
                      "kept_after": path.exists(), "path": str(path)}))


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("whisper", "selftest-hit", "selftest-miss"):
        print(__doc__.strip())
        sys.exit(0 if sys.argv[1:2] in (["-h"], ["--help"]) else 2)
    {"whisper": whisper, "selftest-hit": selftest, "selftest-miss": lambda: selftest(miss=True)}[sys.argv[1]]()
