// Usage: nvcc -O2 -cudart static -o expf_port_check expf_port_check.cu && ./expf_port_check
// (2026-12-02, Fish S2 fast-AR chain) Checks a CUDA port of glibc's expf (sysdeps/ieee754/flt-32/e_expf.c, the
// x86-64 FMA build that glibc's ifunc picks on AVX2+FMA CPUs) against the host's own expf, bit for bit, for every
// float in [-104, 0] (the only inputs the Fish sampler passes: logit minus the maximum). Two variants: "poly" fuses
// only the three polynomial multiply-adds; "all" also fuses InvLn2N*x into the shift add and into r. Prints the
// mismatch count of each; the device sampler uses the variant with zero.
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>

__constant__ uint64_t kTab[32] = {
0x3ff0000000000000ULL, 0x3fefd9b0d3158574ULL, 0x3fefb5586cf9890fULL, 0x3fef9301d0125b51ULL,
0x3fef72b83c7d517bULL, 0x3fef54873168b9aaULL, 0x3fef387a6e756238ULL, 0x3fef1e9df51fdee1ULL,
0x3fef06fe0a31b715ULL, 0x3feef1a7373aa9cbULL, 0x3feedea64c123422ULL, 0x3feece086061892dULL,
0x3feebfdad5362a27ULL, 0x3feeb42b569d4f82ULL, 0x3feeab07dd485429ULL, 0x3feea47eb03a5585ULL,
0x3feea09e667f3bcdULL, 0x3fee9f75e8ec5f74ULL, 0x3feea11473eb0187ULL, 0x3feea589994cce13ULL,
0x3feeace5422aa0dbULL, 0x3feeb737b0cdc5e5ULL, 0x3feec49182a3f090ULL, 0x3feed503b23e255dULL,
0x3feee89f995ad3adULL, 0x3feeff76f2fb5e47ULL, 0x3fef199bdd85529cULL, 0x3fef3720dcef9069ULL,
0x3fef5818dcfba487ULL, 0x3fef7c97337b9b5fULL, 0x3fefa4afa2a490daULL, 0x3fefd0765b6e4540ULL};

template <bool FuseAll>
__device__ float glibc_expf(float x) {
    const uint32_t ux = __float_as_uint(x);
    const uint32_t abstop = (ux >> 20) & 0x7ffu;
    if (abstop >= (__float_as_uint(88.0f) >> 20)) {
        if (ux == __float_as_uint(-INFINITY)) return 0.0f;
        if (abstop >= (__float_as_uint(INFINITY) >> 20)) return x + x;
        if (x > 0x1.62e42ep6f) return INFINITY;
        if (x < -0x1.9fe368p6f) return 0.0f;
    }
    const double inv_ln2_n = 0x1.71547652b82fep+0 * 32;
    const double shift = 0x1.8p+52;
    const double c0 = 0x1.c6af84b912394p-5 / 32 / 32 / 32;
    const double c1 = 0x1.ebfce50fac4f3p-3 / 32 / 32;
    const double c2 = 0x1.62e42ff0c52d6p-1 / 32;
    const double xd = static_cast<double>(x);
    double kd, r;
    if (FuseAll) {
        kd = __fma_rn(inv_ln2_n, xd, shift);
        const uint64_t ki0 = static_cast<uint64_t>(__double_as_longlong(kd));
        kd = __dsub_rn(kd, shift);
        r = __fma_rn(inv_ln2_n, xd, -kd);
        const uint64_t t = kTab[ki0 % 32] + (ki0 << 47);
        const double s = __longlong_as_double(static_cast<long long>(t));
        const double z = __fma_rn(c0, r, c1);
        const double r2 = __dmul_rn(r, r);
        double y = __fma_rn(c2, r, 1.0);
        y = __fma_rn(z, r2, y);
        return __double2float_rn(__dmul_rn(y, s));
    }
    const double zz = __dmul_rn(inv_ln2_n, xd);
    kd = __dadd_rn(zz, shift);
    const uint64_t ki = static_cast<uint64_t>(__double_as_longlong(kd));
    kd = __dsub_rn(kd, shift);
    r = __dsub_rn(zz, kd);
    const uint64_t t = kTab[ki % 32] + (ki << 47);
    const double s = __longlong_as_double(static_cast<long long>(t));
    const double z = __fma_rn(c0, r, c1);
    const double r2 = __dmul_rn(r, r);
    double y = __fma_rn(c2, r, 1.0);
    y = __fma_rn(z, r2, y);
    return __double2float_rn(__dmul_rn(y, s));
}

__global__ void eval(uint32_t first, uint32_t n, float * a, float * b) {
    const uint32_t i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i < n) {
        const float x = __uint_as_float(first + i);
        a[i] = glibc_expf<false>(x);
        b[i] = glibc_expf<true>(x);
    }
}

int main() {
    float (*volatile host_expf)(float) = expf;
    const uint32_t first = 0x80000000u;          // -0.0
    const uint32_t last = 0xC2D00000u;           // -104.0
    const uint32_t chunk = 1u << 25;
    float *da, *db;
    cudaMalloc(&da, chunk * sizeof(float));
    cudaMalloc(&db, chunk * sizeof(float));
    std::vector<float> ha(chunk), hb(chunk);
    uint64_t total = 0, bad_poly = 0, bad_all = 0;
    int shown = 0;
    for (uint64_t start = first; start <= last; start += chunk) {
        const uint32_t n = static_cast<uint32_t>(std::min<uint64_t>(chunk, last - start + 1));
        eval<<<(n + 255) / 256, 256>>>(static_cast<uint32_t>(start), n, da, db);
        cudaMemcpy(ha.data(), da, n * sizeof(float), cudaMemcpyDeviceToHost);
        cudaMemcpy(hb.data(), db, n * sizeof(float), cudaMemcpyDeviceToHost);
        for (uint32_t i = 0; i < n; ++i) {
            uint32_t ux = static_cast<uint32_t>(start) + i;
            float x; std::memcpy(&x, &ux, 4);
            const float h = host_expf(x);
            uint32_t uh, ua, ub;
            std::memcpy(&uh, &h, 4); std::memcpy(&ua, &ha[i], 4); std::memcpy(&ub, &hb[i], 4);
            if (ua != uh) { ++bad_poly; if (shown < 5) { std::printf("poly mismatch x=%a host=%a dev=%a\n", x, h, ha[i]); ++shown; } }
            if (ub != uh) ++bad_all;
        }
        total += n;
    }
    std::printf("inputs %llu  mismatches poly %llu  all %llu\n", (unsigned long long) total,
                (unsigned long long) bad_poly, (unsigned long long) bad_all);
    return bad_poly == 0 || bad_all == 0 ? 0 : 1;
}
