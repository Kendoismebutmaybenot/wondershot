// The Insert menu's ray tracing rows: the Graphics tab's Ray Tracing section after Resolution and upscaling. The card says
// whether it runs hardware ray tracing (wonder_rt_available) and is told when a row changes (wonder_rt_settings); the
// presets and the rows they set are wonder_rt_options.h's. DLSS Ray Reconstruction's two rows follow the DLSS model: what stops
// it is the renderer's (vk_temporal.h wonder_rr_state). Fenced from a layout-only build (MENU_LAYOUT_ONLY, MENU_HOOK).
#include "menu_module.h"

#include "wonder_rt_menu.h"
#include "wonder_rt_options.h"

#ifndef MENU_LAYOUT_ONLY
#include "vk_dlss.h"       // (wonder_settings)
#include "vk_temporal.h"   // (Ray Reconstruction's state)
#endif

#include <algorithm>
#include <cstdio>
#include <string>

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
// (Ray Reconstruction: hidden only in a build without DLSS. A reason it cannot run locks the row and keeps the saved choice;
// a failed start stays unlocked, so turning it off and on can try again)
bool rr_built() { return wonder_rr_state() != RrState::not_built; }
const char* rr_why(RrState state) {
    switch (state) {
    case RrState::off_by_env: return "Turned off for this run.";
    case RrState::needs_dlss: return "Needs DLSS upscaling.";
    case RrState::needs_rt: return "Needs ray tracing.";
    case RrState::needs_rtx: return "Needs an RTX card.";
    case RrState::needs_driver: return "Update the NVIDIA driver.";
    case RrState::no_runtime: return "Not installed: turn it on in the Builder's Build Tools.";
    case RrState::bad_mode: return "Not for Ultra Quality.";
    case RrState::failed: return "It failed to start. Turn it off and on to try again.";
    default: return nullptr;
    }
}
const char* rr_locked() {
    const RrState state = wonder_rr_state();
    return state == RrState::failed ? nullptr : rr_why(state);
}
const char* rr_hint(int, int variant) {
    return variant <= 0 && wonder_rr_state() == RrState::failed ? rr_why(RrState::failed) : nullptr;
}
bool rr_model_shown() {
    const RrState state = wonder_rr_state();
    return opts.wonder_rr && (state == RrState::ok || state == RrState::failed);
}
// (as the DLSS Model row: the choice, "(?)" until Ray Reconstruction has run, and the preset NVIDIA took instead)
std::string rr_model_text(int v) {
    static const char* const names[] = {"Preset F", "Preset E"};
    v = std::clamp(v, 0, 1);
    const int actual = wonder_rr_effective_model();
    if (actual == 0) return std::string(names[v]) + " (?)";
    if (actual < 0 || 'A' + actual - 1 == names[v][7]) return names[v];
    char label[96];
    snprintf(label, sizeof label, menu::tr("Preset %c (%s selected)"), 'A' + actual - 1, names[v]);
    return label;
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
    menu::tab("graphics").section("resolution")   // (part of DLSS: beside its model)
        .row({.key = "wonder_rr",
              .label = "Ray Reconstruction",
              .help = "NVIDIA's AI removes the noise from ray traced light. Needs an RTX card, DLSS upscaling and ray tracing.",
              .kind = menu::Kind::Toggle,
              .value = &opts.wonder_rr,
              .lo = 0, .hi = 1,
              .preset_exempt = true,
              .shown = MENU_HOOK(rr_built),
              .locked = MENU_HOOK(rr_locked),
              .hint = MENU_HOOK(rr_hint),
              .on_change = MENU_HOOK([](int) { wonder_settings(); })}, menu::after("wonder_model"))
        .row({.key = "wonder_rr_model",
              .label = "Ray Reconstruction Model",
              .value = &opts.wonder_rr_model,
              .lo = 0, .hi = 1,
              .choices = {"Preset F", "Preset E"},
              .preset_exempt = true,
              .shown = MENU_HOOK(rr_model_shown),
              .text = MENU_HOOK(rr_model_text),
              .on_change = MENU_HOOK([](int) { wonder_settings(); })}, menu::after("wonder_rr"));
}

} // namespace mkwvk
