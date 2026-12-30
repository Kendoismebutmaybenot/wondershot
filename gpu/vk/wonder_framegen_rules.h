// Wonder's frame generation: the rules that need no GPU, apart so that tests can build them with the host compiler
// (tests/test_wonder_framegen.py). The UI layer the engines are given is  backbuffer = ui.rgb + (1 - ui.a) * hudless,
// in the encoded values that are presented, so that it is exact for any blend the game used.
#pragma once
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>

#include "wonder_framegen.h"

namespace mkwvk::wonder_fg {

/// A DLL's file version, a.b.c.d in 16 bits each from the top, out of its version resource (its VS_FIXEDFILEINFO, found by
/// signature); 0: none there
inline uint64_t file_version(const void* resource, size_t size) {
    const auto* p = static_cast<const unsigned char*>(resource);
    for (size_t i = 0; p && i + 16 <= size; i += 4) {
        uint32_t v[4];   // (signature, structure version, file version's two halves)
        std::memcpy(v, p + i, sizeof v);
        if (v[0] == 0xFEEF04BDu) return (uint64_t)v[2] << 32 | v[3];
    }
    return 0;
}
/// Whether DLSS Frame Generation may run with this runtime: newer than 310.2.1, the drivers' own copy, which Streamline takes
/// for a DLSS 3 one and which crashed (issue 88). 0, a version that is not known, may
inline bool dlssg_runtime_ok(uint64_t version) {
    return !version || version >> 16 > ((uint64_t)310 << 32 | (uint64_t)2 << 16 | 1);
}

/// One pixel of the UI layer: premultiplied colour and coverage
struct UiPixel { float r = 0, g = 0, b = 0, a = 0; };

/// backbuffer and hudless in presented (encoded) values; transmittance: what is left of the picture under the game's UI draws
/// (1: none went over it); overlay: the renderer's own overlay wrote this pixel (opaque UI). The coverage is at least what
/// the game's draws took and what the two pictures need (a pixel darker than the scene by some factor covers that much);
/// the colour is what is left, so that compositing it over `hudless` gives `backbuffer` back.
/// The shader (shaders/wonder_ui.comp) is this function.
inline UiPixel ui_layer(const float backbuffer[3], const float hudless[3], float transmittance, bool overlay) {
    if (overlay) return {backbuffer[0], backbuffer[1], backbuffer[2], 1.0f};
    float a = 1.0f - transmittance;
    for (int i = 0; i < 3; i++)
        if (hudless[i] > 1.0f / 1024.0f) a = std::max(a, 1.0f - backbuffer[i] / hudless[i]);
    a = std::clamp(a, 0.0f, 1.0f);
    UiPixel u;
    u.a = a;
    u.r = std::max(0.0f, backbuffer[0] - (1.0f - a) * hudless[0]);
    u.g = std::max(0.0f, backbuffer[1] - (1.0f - a) * hudless[1]);
    u.b = std::max(0.0f, backbuffer[2] - (1.0f - a) * hudless[2]);
    return u;
}

/// What the second, coverage-only draw of a UI draw does to the transmittance mask (cleared to 1)
enum class MaskOp {
    skip,       // no second draw: the difference of the two pictures gives its coverage (additive, multiply, screen, ...)
    opaque,     // the pixels it writes take the whole picture under them: T = 0
    coverage,   // T *= 1 - the draw's alpha (ordinary and premultiplied alpha blending)
};
/// NVN's values (nvn_api.h): factors ZERO 1, ONE 2, SRC_ALPHA 5, ONE_MINUS_SRC_ALPHA 6; equation ADD 1; logic op COPY 3.
/// write_mask: the colour channels the draw writes (bit 0 r, 1 g, 2 b, 3 a)
constexpr MaskOp mask_op(bool blend_enabled, int src_rgb, int dst_rgb, int eq_rgb, int logic_op, unsigned write_mask) {
    if (!(write_mask & 7u)) return MaskOp::skip;
    if (logic_op != 0 && logic_op != 3) return MaskOp::skip;
    if (!blend_enabled) return MaskOp::opaque;
    if (eq_rgb != 1) return MaskOp::skip;
    if (dst_rgb == 6 && (src_rgb == 5 || src_rgb == 2)) return MaskOp::coverage;
    if (dst_rgb == 1 && src_rgb == 2) return MaskOp::opaque;
    return MaskOp::skip;
}

/// Which side made the window's surface and swapchain: the driver, or Streamline's proxies. All of the swapchain calls go to
/// one side, and what one side made is destroyed by it: the side changes only while nothing made by the other exists
struct SwapSide {
    bool streamline = false;   // where the calls go now
    bool surface = false;      // a surface made through it exists
    bool swapchain = false;    // a swapchain made through it exists
    constexpr bool must_switch(bool wanted) const { return wanted != streamline; }
    constexpr bool may_switch() const { return !surface && !swapchain; }
};

/// Frames the renderer's display thread shows for each of the game's when it interpolates for Wonder's row (FSR, and DLSS
/// Frame Generation without Streamline): 0 when it does not. FSR makes one frame
constexpr int display_multiplier(Engine e, int saved, const Caps& c) {
    return e == Fsr ? kMinMultiplier : e == Dlss ? multiplier(saved, c) : 0;
}

/// A flat camera's movement of the picture (`flat`: its clip now to its clip before, rows, w 1 on both sides) for clip
/// positions of any w, such as the perspective depth's: x and y slide and scale the same at every distance, z and w stay
constexpr void slide(const float flat[16], float out[16]) {
    for (int i = 0; i < 16; i++) out[i] = i % 5 == 0 ? 1.0f : 0.0f;
    for (int i : {0, 1, 3, 4, 5, 7}) out[i] = flat[i];
}

}   // namespace mkwvk::wonder_fg
