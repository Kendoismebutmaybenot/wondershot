// Stable on-disk Wonder values; independent of the upstream/OoT Upscaler row.
#pragma once
#include <cstdint>

namespace mkwvk::wonder_upscaler {
enum Renderer : unsigned { Off = 0, Dlss = 1, LegacyDlaa = 2, Fsr3 = 3, Fsr4 = 4, Xess = 5 };
constexpr unsigned renderer(unsigned packed) { return packed & 15u; }
constexpr bool is_dlss(unsigned r) { return r == Dlss || r == LegacyDlaa; }
constexpr bool is_fsr(unsigned r) { return r == Fsr3 || r == Fsr4; }
constexpr bool quality_enabled(unsigned mask, int q) {
    return q == -1 ? mask != 0 : q >= 0 && q < 6 && (mask & (1u << q));
}
struct Size { unsigned w, h; };
constexpr Size fsr_size(unsigned w, unsigned h, int q) {
    // AMD's linear scale factors: Quality 1.5, Balanced 1.7, Performance 2,
    // Ultra Performance 3, Native AA 1. Ultra Quality (0) is an NGX-only choice.
    constexpr unsigned num[] = {0, 2, 10, 1, 1, 1}, den[] = {1, 3, 17, 2, 3, 1};
    if (q < 1 || q > 5 || !w || !h || w > 65535 || h > 65535) return {};
    return {w * num[q] / den[q], h * num[q] / den[q]};
}
constexpr unsigned fsr_mask(unsigned w, unsigned h) {
    unsigned mask = 0;
    for (int i = 1; i <= 5; ++i) {
        const auto size = fsr_size(w, h, i);
        if (size.w && size.h) mask |= 1u << i;
    }
    return mask;
}
/// The step past log2(render / output) each maker's guide asks of the textures' LOD bias
constexpr float detail_step(unsigned r) { return is_dlss(r) || is_fsr(r) ? -1.0f : 0.0f; }
/// XeSS-SR's jitter sequence length: its guide asks at least 8 * (output width / render width)^2 frames, so round up
/// (the shared round-to-nearest count falls short at 1.7x and 2.3x scaling). DLSS and FSR keep their own counts.
constexpr int xess_jitter_phases(unsigned render_w, unsigned output_w) {
    if (!render_w || !output_w) return 8;
    const uint64_t den = (uint64_t)render_w * render_w;
    const uint64_t n = (8ull * output_w * output_w + den - 1) / den;
    return n < 8 ? 8 : n > 72 ? 72 : (int)n;
}
constexpr unsigned quality(unsigned r, unsigned q) {
    return r == LegacyDlaa ? 5u : (is_fsr(r) && q == 0 ? 1u : q);
}
} // namespace mkwvk::wonder_upscaler
