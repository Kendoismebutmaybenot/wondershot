// DLSS Ray Reconstruction for Wonder's ray tracing: the parts that are plain arithmetic and state (no Vulkan, no NGX), so
// tests/test_wonder_rr.py runs them on their own. The frame is in docs/dev/reference/wonder-ray-tracing.md.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>

namespace mkwvk::wonder_rr {

/// The model row's choice (wonder_rr_model: 0 Preset F, 1 Preset E) as NGX's preset number
constexpr int preset_of(int model) { return model == 1 ? 5 : 6; }
/// What to ask for after a preset is refused: the other one, once, then nothing (-1)
constexpr int next_preset(int asked, int first) { return asked != first ? -1 : asked == 6 ? 5 : 6; }
/// Wonder's Upscaling quality (0 Ultra Quality, 1 Quality, 2 Balanced, 3 Performance, 4 Ultra Performance, 5 DLAA) as NGX's
/// PerfQuality number; -1: Ray Reconstruction has no such mode
constexpr int quality_of(int wonder_quality) {
    constexpr int of[6] = {-1, 2, 1, 0, 3, 5};
    return wonder_quality >= 0 && wonder_quality < 6 ? of[wonder_quality] : -1;
}
/// Ray Reconstruction wants more jitter positions than Super Resolution does (its guide: at least 32)
constexpr int jitter_phases(int dlss, bool rr) { return rr ? std::max(dlss, 32) : dlss; }

/// The mean of x^power from a few rays' raw values x (independent): x^n is the product of n different rays, and a power
/// between two whole ones the line between them, so the answer is right on average with no smoothing before the power.
/// wrt_trace.comp has the same (count 1 to 4, the power held to the count)
inline float occlusion(const float* rays, int count, float power) {
    count = std::clamp(count, 1, 4);
    float e[5] = {1, 0, 0, 0, 0};   // (the elementary symmetric sums of the values seen so far)
    for (int k = 0; k < count; k++)
        for (int m = 4; m > 0; m--) e[m] += rays[k] * e[m - 1];
    float ways[5] = {1, 0, 0, 0, 0};
    for (int k = 0; k < count; k++)
        for (int m = 4; m > 0; m--) ways[m] += ways[m - 1];
    const float p = std::clamp(power, 1.f, (float)count);
    const int n = (int)p;
    const float low = e[n] / ways[n];
    if (n >= count) return low;
    return low + (p - (float)n) * (e[n + 1] / ways[n + 1] - low);
}
/// The occlusion rays a frame for Ray Reconstruction needs: as many different values as the power takes
inline int occlusion_rays(int rays, float power) { return std::clamp(std::max(rays, (int)std::ceil(power)), 1, 4); }

/// World to view and view to clip as NGX wants them: row major, row vectors (a point times the matrix), no jitter, clip z
/// as the depth buffer holds it. vp and projection are the game's, row major for column vectors (clip = M * world);
/// minus_w: its clip z runs from -w. false: the projection has no inverse
inline bool matrices(const float vp[16], const float projection[16], bool minus_w, float world_to_view[16], float view_to_clip[16]) {
    double a[4][8];
    for (int r = 0; r < 4; r++)
        for (int c = 0; c < 8; c++) a[r][c] = c < 4 ? projection[r * 4 + c] : c - 4 == r ? 1.0 : 0.0;
    for (int c = 0; c < 4; c++) {   // (Gauss and Jordan, with pivots)
        int p = c;
        for (int r = c + 1; r < 4; r++)
            if (std::fabs(a[r][c]) > std::fabs(a[p][c])) p = r;
        if (!(std::fabs(a[p][c]) > 1e-14)) return false;
        for (int k = 0; k < 8; k++) std::swap(a[c][k], a[p][k]);
        const double d = a[c][c];
        for (int k = 0; k < 8; k++) a[c][k] /= d;
        for (int r = 0; r < 4; r++) {
            if (r == c) continue;
            const double f = a[r][c];
            for (int k = 0; k < 8; k++) a[r][k] -= f * a[c][k];
        }
    }
    for (int r = 0; r < 4; r++)
        for (int c = 0; c < 4; c++) {
            double view = 0;   // (inverse(projection) * vp)
            for (int k = 0; k < 4; k++) view += a[r][k + 4] * vp[k * 4 + c];
            const double clip = r == 2 && minus_w ? (projection[8 + c] + (double)projection[12 + c]) * 0.5 : projection[r * 4 + c];
            world_to_view[c * 4 + r] = (float)view;   // (turned over: row vectors)
            view_to_clip[c * 4 + r] = (float)clip;
        }
    for (int i = 0; i < 16; i++)
        if (!std::isfinite(world_to_view[i]) || !std::isfinite(view_to_clip[i])) return false;
    return true;
}

/// One choice a frame, made when the light is traced: whether its rays are left noisy for Ray Reconstruction. The resolve
/// says when it took them. A noisy frame nothing took would be seen raw, so after two in a row none is made for a while
class Frames {
public:
    static constexpr uint64_t kHold = 120;
    bool choose(uint64_t frame, bool ready) {
        if (frame == frame_) return for_rr_;
        if (for_rr_) {
            if (taken_) missed_ = 0;
            else if (++missed_ >= 2) missed_ = 0, until_ = frame + kHold;
        }
        frame_ = frame, taken_ = false;
        return for_rr_ = ready && frame >= until_;
    }
    /// The frame's trace did not happen after all
    void withdraw(uint64_t frame) {
        if (frame == frame_) for_rr_ = false;
    }
    bool chosen(uint64_t frame) const { return frame == frame_ && for_rr_; }
    void taken(uint64_t frame) {
        if (frame == frame_) taken_ = true;
    }
    bool held(uint64_t frame) const { return frame < until_; }

private:
    uint64_t frame_ = ~0ull, until_ = 0;
    int missed_ = 0;
    bool for_rr_ = false, taken_ = false;
};

}   // namespace mkwvk::wonder_rr
