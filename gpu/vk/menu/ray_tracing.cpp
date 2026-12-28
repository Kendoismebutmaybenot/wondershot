// The Insert menu's ray tracing rows: the Graphics tab's Ray Tracing section after Resolution and upscaling. The card says
// whether it runs hardware ray tracing (wonder_rt_available) and is told when a row changes (wonder_rt_settings); the
// presets and the rows they set are wonder_rt_options.h's. Fenced from a layout-only build (MENU_LAYOUT_ONLY, MENU_HOOK).
#include "menu_module.h"

#include "wonder_rt_menu.h"
#include "wonder_rt_options.h"

#include <algorithm>

namespace mkwvk {

namespace rt = wonder_rt;

namespace {
void write_rows(const rt::Rows& r) {
    opts.rt_ao = r.ao, opts.rt_sun = r.sun, opts.rt_local = r.local, opts.rt_gi = r.gi;
    opts.rt_reflections = r.reflections, opts.rt_emissive = r.emissive, opts.rt_resolution = r.resolution;
}
#ifndef MENU_LAYOUT_ONLY
rt::Rows read_rows() {
    return {opts.rt_ao, opts.rt_sun, opts.rt_local, opts.rt_gi, opts.rt_reflections, opts.rt_emissive, opts.rt_resolution};
}
#endif
} // namespace

/// The saved rows after the options file is read: out-of-range values clamp, a hand-edited preset with every effect off
/// turns its rows on, and the preset row agrees with the rows (preset_of).
void wonder_rt_load() {
    rt::Rows r{std::clamp(opts.rt_ao, 0, 3), std::clamp(opts.rt_sun, 0, 1), std::clamp(opts.rt_local, 0, 1),
               std::clamp(opts.rt_gi, 0, 3), std::clamp(opts.rt_reflections, 0, 3), std::clamp(opts.rt_emissive, 0, 1),
               std::clamp(opts.rt_resolution, 0, 1)};
    const int preset = std::clamp(opts.rt_preset, (int)rt::kOff, (int)rt::kCustom);
    if (!r.any()) r = rt::with_preset(preset, r);
    write_rows(r);
    opts.rt_strength = std::clamp(opts.rt_strength, 0, 2);
    opts.rt_preset = rt::preset_of(r);
}

#ifndef MENU_LAYOUT_ONLY
namespace {
bool effect_shown() { return wonder_rt_available() && opts.rt_preset != rt::kOff; }
void preset_changed(int v) {
    write_rows(rt::with_preset(v, read_rows()));
    wonder_rt_settings();
}
void effect_changed(int) {
    opts.rt_preset = rt::preset_of(read_rows());
    wonder_rt_settings();
}
} // namespace
#endif

MENU_MODULE(ray_tracing) {
    menu::tab("graphics")
        .heading("ray_tracing", "Ray Tracing", menu::after("resolution").order(-10))
        .row({.key = "wonder_rt",
              .label = "Ray tracing",
              .help = "Needs a graphics card with hardware ray tracing and lowers the frame rate.",
              .value = &opts.rt_preset,
              .lo = 0, .hi = rt::kCustom,
              .choices = {"Off", "Low", "Medium", "High", "Custom"},
              .preset_exempt = true,
              .shown = MENU_HOOK([] { return wonder_rt_available(); }),
              .on_change = MENU_HOOK(preset_changed)})
        .row({.key = "wonder_rt_ao",
              .label = "Ambient occlusion",
              .help = "Ray-traced ambient occlusion darkens creases and corners. Needs ray tracing on.",
              .value = &opts.rt_ao,
              .lo = 0, .hi = 3,
              .choices = {"Off", "Low", "Medium", "High"},
              .preset_exempt = true,
              .shown = MENU_HOOK(effect_shown),
              .on_change = MENU_HOOK(effect_changed)})
        .row({.key = "wonder_rt_sun",
              .label = "Sunlight shadows",
              .help = "Ray-traced shadows from the sun. Needs ray tracing on.",
              .kind = menu::Kind::Toggle,
              .value = &opts.rt_sun,
              .lo = 0, .hi = 1,
              .preset_exempt = true,
              .shown = MENU_HOOK(effect_shown),
              .on_change = MENU_HOOK(effect_changed)})
        .row({.key = "wonder_rt_local",
              .label = "Local light shadows",
              .help = "Ray-traced shadows from lamps and other local lights. Needs ray tracing on.",
              .kind = menu::Kind::Toggle,
              .value = &opts.rt_local,
              .lo = 0, .hi = 1,
              .preset_exempt = true,
              .shown = MENU_HOOK(effect_shown),
              .on_change = MENU_HOOK(effect_changed)})
        .row({.key = "wonder_rt_gi",
              .label = "Global illumination",
              .help = "Ray-traced bounce light that adds colour from nearby surfaces. Needs ray tracing on.",
              .value = &opts.rt_gi,
              .lo = 0, .hi = 3,
              .choices = {"Off", "Low", "Medium", "High"},
              .preset_exempt = true,
              .shown = MENU_HOOK(effect_shown),
              .on_change = MENU_HOOK(effect_changed)})
        .row({.key = "wonder_rt_reflections",
              .label = "Reflections",
              .help = "Ray-traced reflections on glossy surfaces. Needs ray tracing on.",
              .value = &opts.rt_reflections,
              .lo = 0, .hi = 3,
              .choices = {"Off", "Low", "Medium", "High"},
              .preset_exempt = true,
              .shown = MENU_HOOK(effect_shown),
              .on_change = MENU_HOOK(effect_changed)})
        .row({.key = "wonder_rt_emissive",
              .label = "Emissive lighting",
              .help = "Lets glowing surfaces cast light with ray tracing. Needs ray tracing on.",
              .kind = menu::Kind::Toggle,
              .value = &opts.rt_emissive,
              .lo = 0, .hi = 1,
              .preset_exempt = true,
              .shown = MENU_HOOK(effect_shown),
              .on_change = MENU_HOOK(effect_changed)})
        .row({.key = "wonder_rt_strength",
              .label = "Effect strength",
              .help = "How strongly ray tracing changes the picture. Natural stays closest to the game's own look. Needs ray tracing on.",
              .value = &opts.rt_strength,
              .lo = 0, .hi = 2,
              .choices = {"Natural", "Strong", "Very strong"},
              .preset_exempt = true,
              .shown = MENU_HOOK(effect_shown),
              .on_change = MENU_HOOK([](int) { wonder_rt_settings(); })})
        .row({.key = "wonder_rt_resolution",
              .label = "Ray resolution",
              .help = "The resolution ray tracing is traced at: Half is faster, Full is sharper. Needs ray tracing on.",
              .value = &opts.rt_resolution,
              .lo = 0, .hi = 1,
              .choices = {"Half", "Full"},
              .preset_exempt = true,
              .shown = MENU_HOOK(effect_shown),
              .on_change = MENU_HOOK(effect_changed)});
}

} // namespace mkwvk
