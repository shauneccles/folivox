// CPU microbench: does ggml's CPU weight repack help Drama 3's CPU expert layers? (perf hunt, 2026-12-02)
// Times ggml_mul_mat_id on expert banks shaped like one Drama 3 MoE layer (256 experts, hidden 2048, expert FFN 512,
// 8 experts per token; gate and up 2048 -> 512, down 512 -> 2048) with the weights in (a) the CPU backend's plain buffer,
// which is where audio.cpp's BackendWeightStore puts them today, and (b) each of the CPU backend's extra buffer types
// (the repacked layouts that core::cpu_extra_buffer_types returns, as Zonos3 and LFM use them), when the type has a
// repack kernel. Decode is 1 token, prefill N tokens. It also prints the largest output difference against the plain run.
//
//   moe_cpu_repack_bench GGML_INCLUDE... [threads=4] [prefill_tokens=256] [reps=15]
// Link against a build's libggml-cpu.a and libggml-base.a (see moe_cpu_bench.sh); CPU only.
#include "ggml.h"
#include "ggml-alloc.h"
#include "ggml-backend.h"
#include "ggml-cpu.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <vector>

static double now_ms() {
    return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

struct Result { double med = 0, mn = 0; std::vector<float> out; bool supported = true; };

// The probe Zonos3 uses: does this buffer type's repack have a MUL_MAT_ID kernel for the bank (so set_tensor is safe)?
static bool buft_supports_bank(ggml_backend_t be, ggml_backend_buffer_type_t buft, ggml_type wt) {
    ggml_context * c = ggml_init({8 * ggml_tensor_overhead(), nullptr, true});
    ggml_tensor * bank = ggml_new_tensor_3d(c, wt, 2048, 512, 256);
    ggml_tensor * in = ggml_new_tensor_3d(c, GGML_TYPE_F32, 2048, 1, 4);
    ggml_tensor * ids = ggml_new_tensor_2d(c, GGML_TYPE_I32, 8, 4);
    ggml_tensor * op = ggml_mul_mat_id(c, bank, in, ids);
    bank->buffer = ggml_backend_buft_alloc_buffer(buft, 0);
    const bool ok = ggml_backend_dev_supports_op(ggml_backend_get_device(be), op);
    ggml_backend_buffer_free(bank->buffer);
    ggml_free(c);
    return ok;
}

static Result run(ggml_backend_t be, ggml_backend_buffer_type_t buft, ggml_type wt, const std::vector<uint8_t> & gate_b,
                  const std::vector<uint8_t> & up_b, const std::vector<uint8_t> & down_b, int tokens, int reps) {
    const int64_t hidden = 2048, ff = 512, experts = 256, used = 8;
    Result res;
    ggml_init_params wp{ggml_tensor_overhead() * 8, nullptr, true};
    ggml_context * wctx = ggml_init(wp);
    ggml_tensor * gate = ggml_new_tensor_3d(wctx, wt, hidden, ff, experts);
    ggml_tensor * up = ggml_new_tensor_3d(wctx, wt, hidden, ff, experts);
    ggml_tensor * down = ggml_new_tensor_3d(wctx, wt, ff, hidden, experts);
    ggml_backend_buffer_t wbuf = ggml_backend_alloc_ctx_tensors_from_buft(wctx, buft);
    if (!wbuf) { res.supported = false; ggml_free(wctx); return res; }
    ggml_backend_buffer_set_usage(wbuf, GGML_BACKEND_BUFFER_USAGE_WEIGHTS);
    ggml_backend_tensor_set(gate, gate_b.data(), 0, gate_b.size());
    ggml_backend_tensor_set(up, up_b.data(), 0, up_b.size());
    ggml_backend_tensor_set(down, down_b.data(), 0, down_b.size());

    ggml_init_params gp{ggml_tensor_overhead() * 64 + ggml_graph_overhead(), nullptr, true};
    ggml_context * ctx = ggml_init(gp);
    ggml_tensor * x = ggml_new_tensor_3d(ctx, GGML_TYPE_F32, hidden, 1, tokens);
    ggml_tensor * ids = ggml_new_tensor_2d(ctx, GGML_TYPE_I32, used, tokens);
    ggml_tensor * g = ggml_mul_mat_id(ctx, gate, x, ids);
    ggml_tensor * u = ggml_mul_mat_id(ctx, up, x, ids);
    ggml_tensor * h = ggml_mul(ctx, ggml_silu(ctx, g), u);
    ggml_tensor * d = ggml_mul_mat_id(ctx, down, h, ids);
    ggml_cgraph * gf = ggml_new_graph(ctx);
    ggml_build_forward_expand(gf, d);
    if (!ggml_backend_supports_op(be, g) || !ggml_backend_supports_op(be, d)) {
        res.supported = false;
    } else {
        ggml_gallocr_t galloc = ggml_gallocr_new(ggml_backend_get_default_buffer_type(be));
        ggml_gallocr_alloc_graph(galloc, gf);
        std::mt19937 rng(7);
        std::normal_distribution<float> nd(0.0f, 1.0f);
        std::vector<float> xv(hidden * tokens);
        for (auto & v : xv) v = nd(rng);
        std::vector<int32_t> iv(used * tokens);
        std::uniform_int_distribution<int> ed(0, experts - 1);
        for (int t = 0; t < tokens; ++t) {
            std::vector<int> pick;
            while ((int64_t) pick.size() < used) { int e = ed(rng); if (std::find(pick.begin(), pick.end(), e) == pick.end()) pick.push_back(e); }
            for (int64_t j = 0; j < used; ++j) iv[t * used + j] = pick[j];
        }
        ggml_backend_tensor_set(x, xv.data(), 0, xv.size() * sizeof(float));
        ggml_backend_tensor_set(ids, iv.data(), 0, iv.size() * sizeof(int32_t));
        std::vector<double> ms;
        for (int r = 0; r < reps + 2; ++r) {
            const double t0 = now_ms();
            ggml_backend_graph_compute(be, gf);
            if (r >= 2) ms.push_back(now_ms() - t0);
        }
        std::sort(ms.begin(), ms.end());
        res.med = ms[ms.size() / 2]; res.mn = ms.front();
        res.out.resize(ggml_nelements(d));
        ggml_backend_tensor_get(d, res.out.data(), 0, res.out.size() * sizeof(float));
        ggml_gallocr_free(galloc);
    }
    ggml_free(ctx);
    ggml_backend_buffer_free(wbuf);
    ggml_free(wctx);
    return res;
}

int main(int argc, char ** argv) {
    setvbuf(stdout, nullptr, _IOLBF, 0);
    const int threads = argc > 1 ? atoi(argv[1]) : 4;
    const int prefill = argc > 2 ? atoi(argv[2]) : 256;
    const int reps = argc > 3 ? atoi(argv[3]) : 15;
    const int64_t hidden = 2048, ff = 512, experts = 256;
    ggml_backend_t be = ggml_backend_cpu_init();
    ggml_backend_cpu_set_n_threads(be, threads);
    ggml_backend_dev_t dev = ggml_backend_get_device(be);
    ggml_backend_reg_t reg = ggml_backend_dev_backend_reg(dev);
    using get_extra_t = ggml_backend_buffer_type_t * (*)(ggml_backend_dev_t);
    auto get_extra = (get_extra_t) ggml_backend_reg_get_proc_address(reg, "ggml_backend_dev_get_extra_bufts");
    std::vector<ggml_backend_buffer_type_t> extra;
    if (get_extra) for (auto * b = get_extra(dev); b && *b; ++b) extra.push_back(*b);
    printf("threads=%d extra buffer types: %zu avx2=%d avx512=%d\n", threads, extra.size(), ggml_cpu_has_avx2(), ggml_cpu_has_avx512());

    std::mt19937 rng(42);
    std::normal_distribution<float> nd(0.0f, 0.02f);
    for (ggml_type wt : {GGML_TYPE_Q3_K, GGML_TYPE_Q2_K, GGML_TYPE_Q4_K, GGML_TYPE_Q4_0, GGML_TYPE_Q8_0}) {
        auto make_bank = [&](int64_t k, int64_t n, std::vector<uint8_t> & bytes) {
            std::vector<float> f(k * n);
            for (auto & v : f) v = nd(rng);
            const size_t row = ggml_row_size(wt, k);
            std::vector<uint8_t> one(row * n);
            ggml_quantize_chunk(wt, f.data(), one.data(), 0, n, k, nullptr);
            bytes.resize(one.size() * experts);
            for (int64_t e = 0; e < experts; ++e) memcpy(bytes.data() + e * one.size(), one.data(), one.size());
        };
        std::vector<uint8_t> gb, ub, db;
        make_bank(hidden, ff, gb); make_bank(hidden, ff, ub); make_bank(ff, hidden, db);
        const double mib = (gb.size() + ub.size() + db.size()) / 1048576.0;
        for (int tokens : {1, prefill}) {
            // Interleave plain and each extra type so machine noise hits them alike.
            std::vector<ggml_backend_buffer_type_t> bufts{ggml_backend_cpu_buffer_type()};
            for (auto * b : extra) bufts.push_back(b);
            std::vector<char> usable(bufts.size(), 1);
            for (size_t i = 1; i < bufts.size(); ++i) usable[i] = buft_supports_bank(be, bufts[i], wt);
            std::vector<Result> plain_runs, other;
            Result plain;
            for (int round = 0; round < 3; ++round) {
                for (size_t i = 0; i < bufts.size(); ++i) {
                    Result r;
                    if (!usable[i]) r.supported = false; else r = run(be, bufts[i], wt, gb, ub, db, tokens, reps);
                    if (i == 0) { if (round == 0 || r.med < plain.med) plain = r; }
                    else {
                        if (round == 0) other.push_back(r);
                        else if (r.supported && (!other[i - 1].supported || r.med < other[i - 1].med)) other[i - 1] = r;
                    }
                }
            }
            printf("%-5s bank %.0f MiB tokens=%-4d plain: med %.3f ms (min %.3f)\n", ggml_type_name(wt), mib, tokens, plain.med, plain.mn);
            for (size_t i = 0; i < other.size(); ++i) {
                const auto & r = other[i];
                if (!r.supported) { printf("        %-22s tokens=%-4d no kernel for this op\n", ggml_backend_buft_name(extra[i]), tokens); continue; }
                double maxd = 0, maxv = 0;
                for (size_t k = 0; k < r.out.size(); ++k) { maxd = std::max(maxd, (double) std::fabs(r.out[k] - plain.out[k])); maxv = std::max(maxv, (double) std::fabs(plain.out[k])); }
                printf("        %-22s tokens=%-4d med %.3f ms (min %.3f)  speedup x%.2f  max|diff|/max|out| = %.2e\n",
                       ggml_backend_buft_name(extra[i]), tokens, r.med, r.mn, plain.med / r.med, maxv > 0 ? maxd / maxv : 0.0);
            }
        }
    }
    ggml_backend_free(be);
    return 0;
}
