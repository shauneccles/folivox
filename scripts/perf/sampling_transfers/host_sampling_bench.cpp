
#include <vector>
#include <cstdint>
#include <cmath>
#include <algorithm>
#include <limits>
#include <stdexcept>
#include <chrono>
#include <random>
#include <cstdio>
struct SampleCandidate { int32_t index = 0; float probability = 0.0F; };
struct SampleDistribution { size_t source_size = 0; std::vector<SampleCandidate> candidates; };
struct Cfg { int64_t semantic_start_token_id = 151678; int64_t semantic_end_token_id = 151678+4095; };
using FishAudioConfig = Cfg;
SampleDistribution logits_to_distribution(
    const std::vector<float> & logits,
    float temperature,
    float top_p,
    int top_k) {
    if (logits.empty()) {
        throw std::runtime_error("Fish Audio sampling requires non-empty logits");
    }
    std::vector<int32_t> order;
    order.reserve(logits.size());
    float max_logit = -std::numeric_limits<float>::infinity();
    for (size_t i = 0; i < logits.size(); ++i) {
        const float logit = logits[i];
        if (!std::isfinite(logit)) {
            continue;
        }
        order.push_back(static_cast<int32_t>(i));
        max_logit = std::max(max_logit, logit);
    }
    double denom = 0.0;
    for (const int32_t index : order) {
        denom += std::exp(logits[static_cast<size_t>(index)] - max_logit);
    }
    if (denom <= 0.0) {
        throw std::runtime_error("Fish Audio sampling logits produced zero probability mass");
    }
    const size_t candidate_count = std::min(order.size(), static_cast<size_t>(std::max(top_k, 1)));
    const auto by_logit_desc = [&](int32_t lhs, int32_t rhs) {
        return logits[static_cast<size_t>(lhs)] > logits[static_cast<size_t>(rhs)];
    };
    if (candidate_count < order.size()) {
        std::partial_sort(order.begin(), order.begin() + static_cast<std::ptrdiff_t>(candidate_count), order.end(), by_logit_desc);
        order.resize(candidate_count);
    } else {
        std::sort(order.begin(), order.end(), by_logit_desc);
    }
    double cumulative = 0.0;
    std::vector<SampleCandidate> kept;
    kept.reserve(candidate_count);
    for (size_t i = 0; i < order.size(); ++i) {
        const int32_t index = order[i];
        const float logit = logits[static_cast<size_t>(index)];
        const float prob = static_cast<float>(std::exp(logit - max_logit) / denom);
        cumulative += prob;
        const bool remove = cumulative > static_cast<double>(top_p) && i != 0;
        if (!remove) {
            kept.push_back({index, 0.0F});
        }
    }
    float filtered_max = -std::numeric_limits<float>::infinity();
    const float temperature_scale = std::max(temperature, 1.0e-5F);
    for (const auto & candidate : kept) {
        filtered_max = std::max(filtered_max, logits[static_cast<size_t>(candidate.index)] / temperature_scale);
    }
    double filtered_denom = 0.0;
    for (auto & candidate : kept) {
        candidate.probability =
            std::exp(logits[static_cast<size_t>(candidate.index)] / temperature_scale - filtered_max);
        filtered_denom += candidate.probability;
    }
    if (filtered_denom <= 0.0) {
        throw std::runtime_error("Fish Audio sampling filter produced zero probability mass");
    }
    for (auto & candidate : kept) {
        candidate.probability = static_cast<float>(static_cast<double>(candidate.probability) / filtered_denom);
    }
    return {logits.size(), std::move(kept)};
}
std::vector<float> apply_semantic_bias(
    const FishAudioConfig & config,
    int32_t im_end_id,
    const std::vector<float> & logits) {
    std::vector<float> out(logits.size(), -std::numeric_limits<float>::infinity());
    const int64_t begin = std::max<int64_t>(0, config.semantic_start_token_id);
    const int64_t end = std::min<int64_t>(static_cast<int64_t>(logits.size()) - 1, config.semantic_end_token_id);
    for (int64_t i = begin; i <= end; ++i) {
        out[static_cast<size_t>(i)] = logits[static_cast<size_t>(i)];
    }
    if (im_end_id >= 0 && static_cast<size_t>(im_end_id) < logits.size()) {
        out[static_cast<size_t>(im_end_id)] = logits[static_cast<size_t>(im_end_id)];
    }
    return out;
}
int main(){
  Cfg c; const size_t V=155776; std::mt19937 rng(1);
  std::normal_distribution<float> nd(0.f,3.f);
  std::vector<float> full(V); for(auto&x:full)x=nd(rng);
  const int32_t im_end=151645;
  auto now=[]{return std::chrono::steady_clock::now();};
  const int N=2000; double sink=0;
  // current flow: bias (155776 copy) + 2 distributions over 155776 vector
  for(int w=0;w<50;w++){auto b=apply_semantic_bias(c,im_end,full); sink+=logits_to_distribution(b,0.7f,0.8f,30).candidates.size();}
  auto t0=now();
  for(int i=0;i<N;i++){ auto b=apply_semantic_bias(c,im_end,full); auto d1=logits_to_distribution(b,0.7f,0.8f,30); auto d2=logits_to_distribution(b,1.0f,0.9f,30); sink+=d1.candidates.size()+d2.candidates.size(); }
  double cur=std::chrono::duration<double,std::micro>(now()-t0).count()/N;
  // windowed: only the 4097 pickable entries
  std::vector<float> win(4097); for(auto&x:win)x=nd(rng);
  t0=now();
  for(int i=0;i<N;i++){ auto d1=logits_to_distribution(win,0.7f,0.8f,30); auto d2=logits_to_distribution(win,1.0f,0.9f,30); sink+=d1.candidates.size()+d2.candidates.size(); }
  double w2=std::chrono::duration<double,std::micro>(now()-t0).count()/N;
  // bias only
  t0=now(); for(int i=0;i<N;i++){ auto b=apply_semantic_bias(c,im_end,full); sink+=b[151700]; }
  double bo=std::chrono::duration<double,std::micro>(now()-t0).count()/N;
  std::printf("per frame, host sampling on slow logits:\n  current (bias copy + 2 x distribution over %zu entries): %.1f us (bias alone %.1f us)\n  windowed (2 x distribution over 4097 entries): %.1f us\n  sink %f\n",V,cur,bo,w2,sink);
}
