// Plain parts of Wonder's temporal upscaler inputs: the Halton jitter at 4K and the reset predicate. The
// reset predicate lines are cut from gpu/vk/vk_temporal.cpp and inserted by test_wonder_upscaler_inputs.py.
#include "dlss_math.h"
#include "wonder_camera.h"
#include "wonder_fsr_depth.h"
#include "wonder_rr.h"
#include "wonder_upscaler.h"

#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>

using namespace mkwvk;
namespace wu = mkwvk::wonder_upscaler;

static int failures = 0;
static void check(bool ok, const char* what) {
    if (!ok) std::fprintf(stderr, "FAIL: %s\n", what), ++failures;
}

// The v0.7.5 sequence: gpu/vk/wonder_coverage_jitter.h before the change (coverage classes on even frames)
namespace old_coverage {
static unsigned divisor(unsigned a, unsigned b) {
    while (b) { unsigned r = a % b; a = b; b = r; }
    return a;
}
static unsigned pattern(unsigned iw, unsigned ih, unsigned ow, unsigned oh, unsigned n) {
    if (!iw || !ih || iw >= ow || ih >= oh) return 0;
    const unsigned x = divisor(iw, ow), y = divisor(ih, oh), denX = ow / x, denY = oh / y;
    if (denX > 4 || denY > 4 || 2 * denX * denY > n || n > 32) return 0;
    return denX | (denY << 4) | (iw / x << 8) | (ih / y << 12);
}
static float center(unsigned cls, unsigned num, unsigned den, bool positiveTie) {
    const float x = .5f - (float(cls) + .5f) * float(num) / float(den);
    float j = x - std::floor(x + .5f);
    if (j < -.49998f) j = positiveTie ? .49998f : -.49998f;
    return j;
}
static void sample(unsigned frame, unsigned n, unsigned plan, float out[2]) {
    if (plan && n) {
        const unsigned phase = frame % n;
        const unsigned dx = plan & 15, dy = (plan >> 4) & 15, nx = (plan >> 8) & 15, ny = (plan >> 12) & 15;
        const unsigned g = dx * dy;
        if (!(phase & 1u) && phase / 2 < g) {
            const unsigned k = phase / 2;
            const unsigned cx = (k / dy + k % dy) % dx, cy = k % dy;
            out[0] = center(cx, nx, dx, (cy & 1) != 0);
            out[1] = center(cy, ny, dy, (cx & 1) != 0);
            return;
        }
    }
    dlss_jitter_pixels(frame, (int)n, out);
}
}   // namespace old_coverage

static bool sequence_ok(const std::vector<std::array<float, 2>>& p, float& mean_x, float& mean_y,
                        const char** why) {
    const int n = (int)p.size();
    double sx = 0, sy = 0;
    bool bounds = true, distinct = true;
    for (int i = 0; i < n; ++i) {
        if (!(std::fabs(p[i][0]) <= .5f && std::fabs(p[i][1]) <= .5f)) bounds = false;
        sx += p[i][0], sy += p[i][1];
        for (int k = 0; k < i; ++k)
            if (p[i][0] == p[k][0] && p[i][1] == p[k][1]) distinct = false;
    }
    mean_x = n ? (float)(sx / n) : 0.f;
    mean_y = n ? (float)(sy / n) : 0.f;
    const bool centered = n > 0 && std::fabs(mean_x) < .07f && std::fabs(mean_y) < .07f;
    *why = !bounds ? "offset outside half a pixel" : !distinct ? "offsets repeat" : !centered ? "mean not under 0.07" : "";
    return n > 0 && bounds && distinct && centered;
}

static std::vector<std::array<float, 2>> current_offsets(int phases) {
    std::vector<std::array<float, 2>> out((size_t)phases);
    for (int f = 0; f < phases; ++f) {
        float p[2];
        dlss_jitter_pixels((unsigned)f, phases, p);
        out[(size_t)f] = {p[0], p[1]};
    }
    return out;
}

// ---- the reset predicate cut from vk_temporal.cpp ----
struct WonderState {
    bool valid = false;
    uint64_t last = 0;
    unsigned generation = 0, ow = 0, oh = 0, renderer = 0;
    bool rr = false, last_rr = false;
    mkwvk::wonder_camera::Sample previous_camera{};
};
struct Frame {
    bool reset = false;
    uint32_t jitter_phases = 0;
    float jitter[2]{};
};
struct ResetResult {
    bool reset, consecutive, have_cam;
    uint32_t phases;
    float jx, jy;
};
static ResetResult decide(WonderState& wc, int ready, uint64_t now, unsigned generation, bool ngx, bool noisy,
                          const mkwvk::wonder_camera::Sample& current_cam, uint32_t w, uint32_t h) {
    Frame f{};
    // RESET_BASE
    // RESET_JITTER
    // RESET_AFTER
    return {f.reset, consecutive, have_cam, f.jitter_phases, f.jitter[0], f.jitter[1]};
}

static mkwvk::wonder_camera::Sample camera(bool valid, bool same_projection = true) {
    mkwvk::wonder_camera::Sample s{};
    for (int i = 0; i < 16; ++i) {
        s.vp[i] = i % 5 == 0 ? 1.f : 0.f;
        s.projection[i] = i % 5 == 0 ? 1.f : 0.f;
    }
    s.valid = valid;
    s.minus_w = true;
    if (!same_projection) s.projection[0] = 1.1f;
    return s;
}

// ---- the viewport-jitter draw condition cut from vk_draw.cpp ----
enum Format {
    VK_FORMAT_B10G11R11_UFLOAT_PACK32 = 101,
    VK_FORMAT_R16G16_SFLOAT = 116,
    VK_FORMAT_R32G32_SFLOAT = 132,
    VK_FORMAT_R8G8B8A8_UNORM = 137,
};
struct JitterTarget {
    int* depth = nullptr;
    int n = 0;
    int color_format[1]{0};
    int depth_format = 0;
    int width = 0, height = 0;
};
struct JitterDyn {
    bool dt = false, dw = false;
    float vp = 0.0f;
};
static int jitter_calls = 0;
static int scene_fmt = 0;
static bool active_flag = false;
static void wonder_jitter(float& vp, int w, int h) { (void)vp, (void)w, (void)h, ++jitter_calls; }
static int scene_depth_format() { return scene_fmt; }
static bool wonder_active() { return active_flag; }
static bool applies_jitter(JitterTarget at, JitterDyn d, bool active, int fmt) {
    scene_fmt = fmt, active_flag = active, jitter_calls = 0;
    // JITTER_CONDITION
    return jitter_calls == 1;
}

int main() {
    // Every 4K mode's phase count, from the game's twelfths of 3840x2160: DLAA, Quality, Balanced,
    // Performance, Ultra Performance. (Ultra Quality's optional mode is covered by the 8..72 sweep.)
    struct Mode { const char* name; unsigned rw, rh; int phases; };
    const Mode modes[] = {
        {"DLAA", 3840, 2160, 8}, {"Quality", 2560, 1440, 18}, {"Balanced", 2240, 1260, 24},
        {"Performance", 1920, 1080, 32}, {"Ultra Performance", 1280, 720, 72},
    };
    for (const Mode& m : modes) {
        const int n = dlss_jitter_phases(m.rw, m.rh, 3840, 2160);
        check(n == m.phases, "a 4K mode's phase count");
        float mx = 0, my = 0;
        const char* why = "";
        const bool ok = sequence_ok(current_offsets(n), mx, my, &why);
        if (!ok) std::fprintf(stderr, "  %s: %s (mean %.4f %.4f)\n", m.name, why, mx, my);
        check(ok, "a 4K mode's dlss_jitter_pixels offsets");
    }
    check(dlss_jitter_phases(480, 270, 3840, 2160) == 72, "the phase cap is 72");
    // XeSS-SR's guide: at least 8 * (output width / render width)^2 frames, rounded up; DLSS keeps its own count.
    check(wu::xess_jitter_phases(2259, 3840) == 24, "XeSS 4K Quality's jitter sequence meets 8 * (output/render)^2");
    check(wu::xess_jitter_phases(1669, 3840) == 43, "XeSS 4K Performance's jitter sequence meets 8 * (output/render)^2");
    check(wu::xess_jitter_phases(2560, 3840) == 18, "XeSS 4K Ultra Quality's jitter sequence");
    check(wu::xess_jitter_phases(1920, 3840) == 32, "XeSS 4K Balanced's jitter sequence");
    check(wu::xess_jitter_phases(1280, 3840) == 72, "XeSS 4K Ultra Performance's jitter sequence");
    check(wu::xess_jitter_phases(3840, 3840) == 8, "XeSS native AA's jitter sequence");
    check(wu::xess_jitter_phases(0, 3840) == 8, "XeSS with no render size");
    check(dlss_jitter_phases(2259, 1271, 3840, 2160) == 23, "DLSS's own phase count is unchanged at 1.7x");
    for (int n = 8; n <= 72; ++n) {
        float mx = 0, my = 0;
        const char* why = "";
        const bool ok = sequence_ok(current_offsets(n), mx, my, &why);
        if (!ok) std::fprintf(stderr, "  phases %d: %s (mean %.4f %.4f)\n", n, why, mx, my);
        check(ok, "dlss_jitter_pixels is centred, bounded and distinct for every phase count");
    }
    // Negative control: v0.7.5's coverage sequence for Quality at 4K (2560x1440 -> 3840x2160, 18 phases).
    {
        const unsigned plan = old_coverage::pattern(2560, 1440, 3840, 2160, 18);
        check(plan == 0x2233u, "the v0.7.5 coverage pattern for 4K Quality");
        std::vector<std::array<float, 2>> old(18);
        for (unsigned f = 0; f < 18; ++f) {
            float p[2];
            old_coverage::sample(f, 18, plan, p);
            old[f] = {p[0], p[1]};
        }
        float mx = 0, my = 0;
        const char* why = "";
        const bool ok = sequence_ok(old, mx, my, &why);
        check(!ok && std::fabs(mx + .163f) < .002f && std::fabs(my + .043f) < .002f,
              "v0.7.5's sequence fails the mean check as the negative control");
        std::printf("v0.7.5 4K Quality mean: x %.3f y %.3f (negative control)\n", mx, my);
    }

    // Reset predicate: the real lines from wonder_resolve.
    const auto far = camera(true);
    const auto same = camera(true);
    const auto differs = camera(true, false);
    const auto invalid = camera(false);
    auto state = [] {
        WonderState s;
        s.valid = true, s.last = 99, s.generation = 5, s.ow = 3840, s.oh = 2160, s.rr = false, s.last_rr = false;
        s.previous_camera = camera(true);
        return s;
    };
    {
        WonderState s = state();
        ResetResult r = decide(s, 1, 100, 5, true, false, same, 2560, 1440);
        check(!r.reset && r.consecutive && r.have_cam, "consecutive same camera keeps history");
        const int np = dlss_jitter_phases(2560, 1440, 3840, 2160);
        float j[2];
        dlss_jitter_pixels(100, np, j);
        check(r.phases == (uint32_t)np && r.jx == j[0] && r.jy == j[1],
              "resolve's jitter is texture frame and phase count's dlss_jitter_pixels");
    }
    {
        WonderState s = state();
        s.valid = false;
        check(decide(s, 1, 100, 5, true, false, same, 2560, 1440).reset, "first frame resets");
        s.valid = true;
        check(decide(s, 2, 100, 5, true, false, same, 2560, 1440).reset, "a made feature resets");
        check(decide(s, 1, 100, 5, true, false, same, 2560, 1440).reset == false, "ready 1 keeps");
        s.last = 98;
        check(decide(s, 1, 100, 5, true, false, same, 2560, 1440).reset, "a missed frame resets");
        s.last = 99;
        check(decide(s, 1, 100, 4, true, false, same, 2560, 1440).reset, "a camera cut generation resets");
        check(decide(s, 1, 100, 5, true, true, same, 2560, 1440).reset, "network switch to noisy resets");
        s.last_rr = true;
        check(decide(s, 1, 100, 5, true, false, same, 2560, 1440).reset, "network switch from noisy resets");
        s.last_rr = false;
        check(decide(s, 1, 100, 5, true, false, differs, 2560, 1440).reset == false,
              "DLSS does not reset for a projection change");
        check(decide(s, 1, 100, 5, false, false, differs, 2560, 1440).reset,
              "FSR resets for a changed projection");
        check(decide(s, 1, 100, 5, false, false, same, 2560, 1440).reset == false,
              "FSR keeps a same projection");
        ResetResult r = decide(s, 1, 100, 5, true, false, invalid, 2560, 1440);
        check(r.reset && r.consecutive && !r.have_cam, "a camera becoming invalid resets");
        auto no_reproject = camera(true);
        no_reproject.minus_w = false;
        r = decide(s, 1, 100, 5, true, false, no_reproject, 2560, 1440);
        check(r.reset && !r.have_cam, "a failed reprojection resets");
        s.rr = true;
        r = decide(s, 1, 100, 5, true, false, same, 2560, 1440);
        const int base_phases = dlss_jitter_phases(2560, 1440, 3840, 2160);
        check(!r.reset && r.phases == 32 &&
                  r.phases == (uint32_t)mkwvk::wonder_rr::jitter_phases(base_phases, true),
              "Ray Reconstruction has at least 32 phases");
    }
    (void)far;

    // The viewport jitter condition over a table of draw formats and states.
    {
        constexpr int SCENE_DEPTH = 77;
        int depth_storage = 0;
        auto target = [&](int format, int depth_fmt = 77, int n = 1, bool depth = true) {
            JitterTarget t;
            t.depth = depth ? &depth_storage : nullptr;
            t.n = n;
            t.color_format[0] = format;
            t.depth_format = depth_fmt;
            t.width = 1920, t.height = 1080;
            return t;
        };
        const JitterDyn dt_dw{true, true, 0.0f}, dt_no_dw{true, false, 0.0f}, no_dt{false, true, 0.0f};
        check(applies_jitter(target(VK_FORMAT_B10G11R11_UFLOAT_PACK32), dt_dw, true, SCENE_DEPTH),
              "the scene's B10G11R11 draws get viewport jitter");
        check(applies_jitter(target(VK_FORMAT_B10G11R11_UFLOAT_PACK32), dt_no_dw, true, SCENE_DEPTH),
              "the scene's B10G11R11 jitter does not need d.dw in the condition");
        check(applies_jitter(target(VK_FORMAT_R16G16_SFLOAT), dt_dw, true, SCENE_DEPTH),
              "an R16G16F depth mask with depth write gets viewport jitter");
        check(!applies_jitter(target(VK_FORMAT_R16G16_SFLOAT), dt_no_dw, true, SCENE_DEPTH),
              "an R16G16F mask without depth write gets no jitter");
        check(applies_jitter(target(VK_FORMAT_R32G32_SFLOAT), dt_dw, true, SCENE_DEPTH),
              "an R32G32F depth mask with depth write gets viewport jitter");
        check(!applies_jitter(target(VK_FORMAT_R32G32_SFLOAT), dt_no_dw, true, SCENE_DEPTH),
              "an R32G32F mask without depth write gets no jitter");
        check(!applies_jitter(target(VK_FORMAT_R8G8B8A8_UNORM), dt_dw, true, SCENE_DEPTH),
              "another colour format gets no jitter");
        check(!applies_jitter(target(VK_FORMAT_B10G11R11_UFLOAT_PACK32), no_dt, true, SCENE_DEPTH),
              "depth test off gets no jitter");
        check(!applies_jitter(target(VK_FORMAT_B10G11R11_UFLOAT_PACK32, SCENE_DEPTH, 1, false), dt_dw, true,
                              SCENE_DEPTH), "no depth target gets no jitter");
        check(!applies_jitter(target(VK_FORMAT_B10G11R11_UFLOAT_PACK32, SCENE_DEPTH, 0), dt_dw, true,
                              SCENE_DEPTH), "no colour attachment gets no jitter");
        check(!applies_jitter(target(VK_FORMAT_B10G11R11_UFLOAT_PACK32, SCENE_DEPTH + 1), dt_dw, true,
                              SCENE_DEPTH), "another depth format gets no jitter");
        check(!applies_jitter(target(VK_FORMAT_B10G11R11_UFLOAT_PACK32), dt_dw, false, SCENE_DEPTH),
              "with Wonder inactive no draw gets jitter");
        check(!applies_jitter(target(VK_FORMAT_R16G16_SFLOAT), dt_dw, false, SCENE_DEPTH),
              "an inactive R16G16F mask gets no jitter");
    }

    if (failures) return 1;
    std::puts("PASS: jitter offsets, reset predicate and viewport-jitter draw condition");
    return 0;
}
