// CPU microbench for Drama 3's CPU expert banks (perf hunt, 2026-12-01).
// Times ggml_mul_mat_id on Q3_K expert weights shaped like one Drama 3 MoE layer (256 experts, hidden 2048,
// expert FFN 512, 8 experts per token): gate and up (2048 -> 512) and down (512 -> 2048), at a decode batch of
// 1 token and a prefill batch of N tokens, with the ggml CPU backend the binary was built with. Link it against
// a build's libggml-cpu.a and libggml-base.a to compare two builds' CPU kernels without a GPU.
//
//   moe_cpu_bench [threads=16] [prefill_tokens=512] [reps=20]
#include "ggml.h"
#include "ggml-cpu.h"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <vector>

static double now_ms() {
    return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

int main(int argc, char ** argv) {
    const int threads = argc > 1 ? atoi(argv[1]) : 16;
    const int prefill = argc > 2 ? atoi(argv[2]) : 512;
    const int reps = argc > 3 ? atoi(argv[3]) : 20;
    const int64_t hidden = 2048, ff = 512, experts = 256, used = 8;
    const ggml_type wt = GGML_TYPE_Q3_K;

    // One expert's weights quantized from random floats, replicated over the bank.
    std::mt19937 rng(42);
    std::normal_distribution<float> nd(0.0f, 0.02f);
    auto make_bank = [&](int64_t k, int64_t n, std::vector<uint8_t> & bytes) {
        std::vector<float> f(k * n);
        for (auto & v : f) v = nd(rng);
        const size_t row = ggml_row_size(wt, k);
        std::vector<uint8_t> one(row * n);
        ggml_quantize_chunk(wt, f.data(), one.data(), 0, n, k, nullptr);
        bytes.resize(one.size() * experts);
        for (int64_t e = 0; e < experts; ++e) memcpy(bytes.data() + e * one.size(), one.data(), one.size());
    };
    std::vector<uint8_t> gate_b, up_b, down_b;
    make_bank(hidden, ff, gate_b);
    make_bank(hidden, ff, up_b);
    make_bank(ff, hidden, down_b);
    printf("bank bytes per layer: %.1f MiB\n", (gate_b.size() + up_b.size() + down_b.size()) / 1048576.0);

    for (int tokens : {1, prefill}) {
        const size_t mem = 512ull * 1024 * 1024 + (size_t) tokens * used * (ff * 3 + hidden) * sizeof(float) * 4;
        ggml_init_params ip{mem, nullptr, false};
        ggml_context * ctx = ggml_init(ip);
        ggml_tensor * gate = ggml_new_tensor_3d(ctx, wt, hidden, ff, experts);
        ggml_tensor * up = ggml_new_tensor_3d(ctx, wt, hidden, ff, experts);
        ggml_tensor * down = ggml_new_tensor_3d(ctx, wt, ff, hidden, experts);
        memcpy(gate->data, gate_b.data(), gate_b.size());
        memcpy(up->data, up_b.data(), up_b.size());
        memcpy(down->data, down_b.data(), down_b.size());
        ggml_tensor * x = ggml_new_tensor_3d(ctx, GGML_TYPE_F32, hidden, 1, tokens);
        ggml_tensor * ids = ggml_new_tensor_2d(ctx, GGML_TYPE_I32, used, tokens);
        for (int64_t i = 0; i < hidden * tokens; ++i) ((float *) x->data)[i] = nd(rng) * 50.0f;
        std::uniform_int_distribution<int> ed(0, experts - 1);
        for (int t = 0; t < tokens; ++t) {
            std::vector<int> pick;
            while ((int64_t) pick.size() < used) {
                int e = ed(rng);
                if (std::find(pick.begin(), pick.end(), e) == pick.end()) pick.push_back(e);
            }
            for (int64_t j = 0; j < used; ++j) ((int32_t *) ids->data)[t * used + j] = pick[j];
        }
        ggml_tensor * g = ggml_mul_mat_id(ctx, gate, x, ids);   // [ff, used, tokens]
        ggml_tensor * u = ggml_mul_mat_id(ctx, up, x, ids);
        ggml_tensor * h = ggml_mul(ctx, ggml_silu(ctx, g), u);
        ggml_tensor * d = ggml_mul_mat_id(ctx, down, h, ids);   // [hidden, used, tokens]
        ggml_cgraph * gf = ggml_new_graph(ctx);
        ggml_build_forward_expand(gf, d);
        std::vector<double> ms;
        for (int r = 0; r < reps + 2; ++r) {
            const double t0 = now_ms();
            ggml_graph_compute_with_ctx(ctx, gf, threads);
            if (r >= 2) ms.push_back(now_ms() - t0);
        }
        std::sort(ms.begin(), ms.end());
        const double med = ms[ms.size() / 2];
        const double touched = tokens == 1 ? used * (gate_b.size() + up_b.size() + down_b.size()) / (double) experts
                                           : (double) (gate_b.size() + up_b.size() + down_b.size());
        printf("tokens=%d threads=%d median_ms=%.3f min_ms=%.3f max_ms=%.3f weight_GBps=%.1f\n", tokens, threads, med,
               ms.front(), ms.back(), touched / med / 1e6);
        ggml_free(ctx);
    }
    return 0;
}
