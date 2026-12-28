// The ray tracing rows' values and presets, shared by both settings menus and the renderer. Pure: no Vulkan, no menu state
// (tests/test_wonder_rt_options.py compiles it on its own). The saved numbers are kept: never renumber a value.
#pragma once
namespace mkwvk::wonder_rt {
enum Preset : int { kOff = 0, kLow = 1, kMedium = 2, kHigh = 3, kCustom = 4 };
/// Ambient occlusion, global illumination and reflections: 0 off, 1 low, 2 medium, 3 high. Shadows and glow: 0 off, 1 on.
/// Resolution: 0 half the scene's size each way, 1 the scene's size.
struct Rows {
    int ao = 0, sun = 0, local = 0, gi = 0, reflections = 0, emissive = 0, resolution = 0;
    constexpr bool operator==(const Rows& o) const {
        return ao == o.ao && sun == o.sun && local == o.local && gi == o.gi && reflections == o.reflections &&
               emissive == o.emissive && resolution == o.resolution;
    }
    /// An effect is on (the resolution alone traces nothing)
    constexpr bool any() const { return ao || sun || local || gi || reflections || emissive; }
};
constexpr Rows rows_of(int preset) {
    switch (preset) {
    case kLow: return {1, 1, 0, 0, 0, 0, 0};
    case kMedium: return {2, 1, 1, 1, 1, 1, 0};
    case kHigh: return {3, 1, 1, 2, 2, 1, 1};
    default: return {};
    }
}
/// The preset row's value for the rows as they stand: the preset they are, Off when nothing is traced, else Custom
constexpr int preset_of(const Rows& r) {
    if (!r.any()) return kOff;
    for (int p = kLow; p <= kHigh; ++p)
        if (rows_of(p) == r) return p;
    return kCustom;
}
/// The rows after the preset row is set: a preset's own; Custom keeps them, from Medium when nothing is on
constexpr Rows with_preset(int preset, const Rows& now) {
    if (preset == kCustom) return now.any() ? now : rows_of(kMedium);
    return rows_of(preset);
}
}   // namespace mkwvk::wonder_rt
