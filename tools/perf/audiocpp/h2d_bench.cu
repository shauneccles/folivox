// Host-to-device copy microbench for the weights-loading findings (perf hunt, 2026-12-02): pageable vs pinned vs
// cudaHostRegister'd memory, bulk (what BackendWeightStore::upload does per tensor) and expert-sized chunks (what staged
// MoE experts do per cache miss).
#include <cuda_runtime.h>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { printf("%s failed: %s\n", #x, cudaGetErrorString(e)); return 1; } } while (0)
static double now() { return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
static double bulk(void * dst, const void * src, size_t bytes, int reps) {
    double best = 1e30;
    for (int r = 0; r < reps; ++r) { double t = now(); cudaMemcpy(dst, src, bytes, cudaMemcpyHostToDevice); cudaDeviceSynchronize(); best = std::min(best, now() - t); }
    return bytes / best / 1e6;  // GB/s
}
static double chunks(void * dst, const char * src, size_t chunk, int n, int reps) {
    double best = 1e30;
    for (int r = 0; r < reps; ++r) {
        double t = now();
        for (int i = 0; i < n; ++i) cudaMemcpyAsync((char *) dst + i * chunk, src + i * chunk, chunk, cudaMemcpyHostToDevice, 0);
        cudaDeviceSynchronize();
        best = std::min(best, now() - t);
    }
    return best;  // ms for n chunks
}
int main() {
    const size_t G = 1ull << 30;
    void * dev = nullptr;
    CK(cudaMalloc(&dev, G));
    char * pageable = (char *) aligned_alloc(4096, G);
    memset(pageable, 1, G);
    char * pinned = nullptr;
    CK(cudaHostAlloc((void **) &pinned, G, cudaHostAllocDefault));
    memset(pinned, 1, G);
    char * reg = (char *) aligned_alloc(4096, G);
    memset(reg, 1, G);
    double t0 = now();
    CK(cudaHostRegister(reg, G, cudaHostRegisterDefault));
    double reg_ms = now() - t0;
    bulk(dev, pinned, 1 << 20, 2);  // warm up
    printf("bulk 1 GiB H2D: pageable %.1f GB/s, pinned %.1f GB/s, host-registered %.1f GB/s (register took %.1f ms per GiB)\n",
           bulk(dev, pageable, G, 5), bulk(dev, pinned, G, 5), bulk(dev, reg, G, 5), reg_ms);
    for (size_t kib : {450, 1350, 10800}) {
        const size_t chunk = kib * 1024;
        const int n = (int) std::min<size_t>(G / chunk, 24);
        printf("%6zu KiB x %2d: pageable %.3f ms, pinned %.3f ms, registered %.3f ms\n", kib, n, chunks(dev, pageable, chunk, n, 20),
               chunks(dev, pinned, chunk, n, 20), chunks(dev, reg, chunk, n, 20));
    }
    return 0;
}
