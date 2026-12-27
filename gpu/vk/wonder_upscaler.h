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
constexpr unsigned quality(unsigned r, unsigned q) {
    return r == LegacyDlaa ? 5u : (is_fsr(r) && q == 0 ? 1u : q);
}
} // namespace mkwvk::wonder_upscaler
