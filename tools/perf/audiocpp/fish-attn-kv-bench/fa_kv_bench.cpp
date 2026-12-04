// Micro-benchmark: one Fish S2 slow-step attention stack (36 layers, 32 q heads, 8 kv heads, head_dim 128, one query row)
// through ggml_flash_attn_ext on the CUDA backend, as ar.cpp builds it (K/V cache [128, 8, N] permuted to [128, N, 8], F16 mask).
// Compares a BF16 KV cache (what Fish S2 uses on CUDA) against an F16 cache holding the same BF16-rounded values,
// for several attention extents N, and checks that both caches give bit-identical outputs.
// Usage: fa_kv_bench   (prints a table; needs a CUDA device)
#include "ggml.h"
#include "ggml-alloc.h"
#include "ggml-backend.h"
#include "ggml-cuda.h"
#include <chrono>
#include <cstdio>
#include <cstring>
#include <random>
#include <vector>

static const int LAYERS = 36, QH = 32, KVH = 8, HD = 128;

struct Run { double ms; std::vector<float> out0; };

static Run run(ggml_backend_t be, ggml_type kvt, int64_t cache_rows, int64_t attn_rows, int64_t valid, int iters) {
    ggml_init_params sp{ size_t(LAYERS) * 2 * ggml_tensor_overhead() + 64 * ggml_tensor_overhead(), nullptr, true };
    ggml_context * sctx = ggml_init(sp);
    ggml_init_params gp{ size_t(LAYERS) * 8 * ggml_tensor_overhead() + ggml_graph_overhead_custom(4096, false) + (1 << 20), nullptr, true };
    ggml_context * gctx = ggml_init(gp);
    ggml_tensor * q = ggml_new_tensor_4d(sctx, GGML_TYPE_F32, HD, 1, QH, 1);
    ggml_tensor * mask = ggml_new_tensor_4d(sctx, GGML_TYPE_F16, attn_rows, 1, 1, 1);
    std::vector<ggml_tensor *> K(LAYERS), V(LAYERS);
    for (int l = 0; l < LAYERS; ++l) {
        K[l] = ggml_new_tensor_4d(sctx, kvt, HD, KVH, cache_rows, 1);
        V[l] = ggml_new_tensor_4d(sctx, kvt, HD, KVH, cache_rows, 1);
    }
    ggml_backend_buffer_t buf = ggml_backend_alloc_ctx_tensors(sctx, be);
    std::mt19937 rng(7);
    std::normal_distribution<float> nd(0.f, 1.f);
    std::vector<float> f(size_t(HD) * KVH * cache_rows);
    std::vector<ggml_bf16_t> b(f.size());
    std::vector<ggml_fp16_t> h(f.size());
    auto fill = [&](ggml_tensor * t) {
        for (auto & x : f) x = nd(rng);
        ggml_fp32_to_bf16_row(f.data(), b.data(), f.size());
        if (kvt == GGML_TYPE_BF16) { ggml_backend_tensor_set(t, b.data(), 0, b.size() * sizeof(ggml_bf16_t)); }
        else { ggml_bf16_to_fp32_row(b.data(), f.data(), f.size()); ggml_fp32_to_fp16_row(f.data(), h.data(), f.size()); ggml_backend_tensor_set(t, h.data(), 0, h.size() * sizeof(ggml_fp16_t)); }
    };
    rng.seed(7);
    for (int l = 0; l < LAYERS; ++l) { fill(K[l]); fill(V[l]); }
    std::vector<float> qv(size_t(HD) * QH); for (auto & x : qv) x = nd(rng);
    ggml_backend_tensor_set(q, qv.data(), 0, qv.size() * sizeof(float));
    std::vector<ggml_fp16_t> mv(attn_rows);
    for (int64_t i = 0; i < attn_rows; ++i) mv[i] = ggml_fp32_to_fp16(i < valid ? 0.f : -INFINITY);
    ggml_backend_tensor_set(mask, mv.data(), 0, mv.size() * sizeof(ggml_fp16_t));
    ggml_cgraph * g = ggml_new_graph_custom(gctx, 4096, false);
    std::vector<ggml_tensor *> outs;
    for (int l = 0; l < LAYERS; ++l) {
        ggml_tensor * k = ggml_permute(gctx, K[l], 0, 2, 1, 3);
        ggml_tensor * v = ggml_permute(gctx, V[l], 0, 2, 1, 3);
        if (attn_rows < cache_rows) {
            k = ggml_view_4d(gctx, k, HD, attn_rows, KVH, 1, k->nb[1], k->nb[2], k->nb[3], 0);
            v = ggml_view_4d(gctx, v, HD, attn_rows, KVH, 1, v->nb[1], v->nb[2], v->nb[3], 0);
        }
        ggml_tensor * o = ggml_flash_attn_ext(gctx, q, k, v, mask, 1.0f / sqrtf(float(HD)), 0.f, 0.f);
        ggml_flash_attn_ext_set_prec(o, GGML_PREC_F32);
        ggml_set_output(o);
        ggml_build_forward_expand(g, o);
        outs.push_back(o);
    }
    ggml_gallocr_t ga = ggml_gallocr_new(ggml_backend_get_default_buffer_type(be));
    ggml_gallocr_alloc_graph(ga, g);
    for (int i = 0; i < 5; ++i) ggml_backend_graph_compute(be, g);
    ggml_backend_synchronize(be);
    auto t0 = std::chrono::steady_clock::now();
    for (int i = 0; i < iters; ++i) ggml_backend_graph_compute(be, g);
    ggml_backend_synchronize(be);
    auto t1 = std::chrono::steady_clock::now();
    Run r; r.ms = std::chrono::duration<double, std::milli>(t1 - t0).count() / iters;
    r.out0.resize(size_t(HD) * QH);
    ggml_backend_tensor_get(outs[0], r.out0.data(), 0, r.out0.size() * sizeof(float));
    ggml_gallocr_free(ga); ggml_backend_buffer_free(buf); ggml_free(gctx); ggml_free(sctx);
    return r;
}

int main() {
    ggml_backend_t be = ggml_backend_cuda_init(0);
    if (!be) { fprintf(stderr, "no CUDA\n"); return 1; }
    printf("%-34s %9s %9s %s\n", "case (rows attended / cache rows)", "BF16 ms", "F16 ms", "outputs");
    struct C { int64_t cache, attn, valid; const char * name; };
    const C cases[] = {
        {1408, 1408, 500, "whole 1408 (not %256), 500 filled"},
        {1536, 1536, 500, "whole 1536 (%256), 500 filled"},
        {1536,  512, 500, "bucket 512 of 1536, 500 filled"},
        {1440, 1440, 500, "whole 1440 (not %256), 500 filled"},
        {1024, 1024, 500, "whole cache 1024, 500 filled"},
        {1024,  512, 500, "bucket 512 of 1024, 500 filled"},
        {1408,  512, 500, "bucket 512 of 1408, 500 filled"},
        {2048, 2048, 1000, "whole 2048, 1000 filled"},
        {2048, 1024, 1000, "bucket 1024 of 2048, 1000 filled"},
        {4096, 4096, 1000, "whole 4096, 1000 filled"},
        {4096, 1024, 1000, "bucket 1024 of 4096, 1000 filled"},
    };
    for (const auto & c : cases) {
        // best of 4 alternating repeats, to ride out clock and CUDA-graph warmup noise
        Run a = run(be, GGML_TYPE_BF16, c.cache, c.attn, c.valid, 60);
        Run b = run(be, GGML_TYPE_F16, c.cache, c.attn, c.valid, 60);
        for (int rep = 0; rep < 3; ++rep) {
            Run a2 = run(be, GGML_TYPE_BF16, c.cache, c.attn, c.valid, 60); if (a2.ms < a.ms) a.ms = a2.ms;
            Run b2 = run(be, GGML_TYPE_F16, c.cache, c.attn, c.valid, 60); if (b2.ms < b.ms) b.ms = b2.ms;
        }
        printf("%-34s %9.3f %9.3f %s\n", c.name, a.ms, b.ms, a.out0 == b.out0 ? "bit-identical" : "DIFFER");
    }
    return 0;
}
