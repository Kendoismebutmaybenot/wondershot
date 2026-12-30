// The Insert menu's Wonder frame generation rows (Graphics, after DLSS Ray Reconstruction's; PC Settings shows the same
// ones): who makes the frames, and for NVIDIA DLSS how many and by which preset. What a runtime can do is its own answer
// (wonder_framegen.h Caps): an engine that answered no is not offered, and the row's line says why. One not asked yet is
// offered, with nothing promised. Longshot's frame generation rows stay hidden in Wonder. Fenced from a layout-only build
// (MENU_LAYOUT_ONLY, MENU_HOOK).
#include "menu_module.h"

#include "wonder_upscaler_menu.h"   // (wonder_menu::next)

#ifndef MENU_LAYOUT_ONLY
#include "wonder_framegen.h"
#endif

#include <algorithm>
#include <cstdio>
#include <string>

namespace mkwvk {

#ifndef MENU_LAYOUT_ONLY
namespace {

namespace fg = wonder_fg;

fg::Engine chosen() { return (fg::Engine)std::clamp(opts.wonder_fg, (int)fg::Off, (int)fg::Fsr); }
const char* engine_name(int e) {
    return e == fg::Dlss ? "NVIDIA DLSS Frame Generation" : e == fg::Fsr ? "AMD FSR Frame Generation" : "Off";
}
/// Why an engine that answered is not offered, or what to know about one that is (nullptr: nothing to say)
const char* why(int e, fg::State state) {
    switch (state) {
    case fg::State::not_built: return "This game was built without it.";
    case fg::State::no_runtime: return "Not installed: turn it on in the Builder's Build Tools.";
    case fg::State::bad_runtime: return "Its files are not the maker's own. Install them again from the Builder's Build Tools.";
    case fg::State::no_gpu: return e == fg::Dlss ? "Needs an RTX 40 series card or newer." : "This graphics card cannot run it.";
    case fg::State::old_driver: return e == fg::Dlss ? "Update the NVIDIA driver." : "Update the graphics driver.";
    case fg::State::no_gpu_scheduling:
        return "Turn on hardware-accelerated GPU scheduling in Windows' graphics settings, then restart the PC.";
    case fg::State::old_windows: return "Needs a newer version of Windows.";
    case fg::State::failed: return "It failed to start. The log says why.";
    case fg::State::starting: return "Starting...";
    default: return nullptr;
    }
}
bool offered(int e) {
    if (e == fg::Off) return true;
    switch (fg::caps((fg::Engine)e).state) {
    case fg::State::ok:
    case fg::State::unknown:
    case fg::State::starting:
    case fg::State::failed: return true;
    default: return false;
    }
}
bool engine_shown() {
    return opts.wonder_fg != fg::Off || fg::caps(fg::Dlss).state != fg::State::not_built ||
           fg::caps(fg::Fsr).state != fg::State::not_built;
}
std::string engine_text(int v) {
    v = std::clamp(v, 0, 2);
    return offered(v) ? engine_name(v) : "Unavailable";
}
int engine_step(int v, int dir) { return wonder_menu::next(v, dir, 3, offered); }

/// The row's line: the chosen engine's state, then why each other one is not offered
const char* engine_hint(int, int variant) {
    if (variant > 0) return nullptr;
    static std::string line;
    line.clear();
    const auto add = [](const std::string& s) {
        if (!line.empty()) line += ' ';
        line += s;
    };
    const fg::Engine now = chosen();
    if (now != fg::Off) {
        const fg::Caps c = fg::caps(now);
        if (const char* reason = why(now, c.state)) add(std::string(engine_name(now)) + ": " + menu::tr(reason));
        else if (c.state == fg::State::ok && c.version[0]) {
            char text[96];
            snprintf(text, sizeof text,
                     menu::tr(now == fg::Fsr && c.ml ? "AMD's machine learning, version %.23s." : "Version %.23s."), c.version);
            add(text);
        }
    }
    for (int e = fg::Dlss; e <= fg::Fsr; e++)
        if (e != now && !offered(e))
            if (const char* reason = why(e, fg::caps((fg::Engine)e).state))
                add(std::string(engine_name(e)) + ": " + menu::tr(reason));
    return line.empty() ? nullptr : line.c_str();
}

bool dlss_shown() { return opts.wonder_fg == fg::Dlss && offered(fg::Dlss); }

/// The most the multiplier row offers: the runtime's own once it said, every step before
int multiplier_top() {
    const fg::Caps c = fg::caps(fg::Dlss);
    return c.max_multiplier >= fg::kMinMultiplier ? std::min(c.max_multiplier, fg::kMaxMultiplier) : fg::kMaxMultiplier;
}
std::string multiplier_text(int v) {
    char b[8];
    snprintf(b, sizeof b, "%dx", std::clamp(v, fg::kMinMultiplier, multiplier_top()));
    return b;
}
int multiplier_step(int v, int dir) {
    const int top = multiplier_top();
    v = std::clamp(v, fg::kMinMultiplier, top) + (dir < 0 ? -1 : 1);
    return v > top ? fg::kMinMultiplier : v < fg::kMinMultiplier ? top : v;
}

constexpr const char* kModelNames[] = {"Preset B", "Preset A", "Preset C"};
/// The preset asked for: the saved one, or B where the runtime cannot select it. Before it answered, the saved one
int asked_model() {
    const fg::Caps c = fg::caps(fg::Dlss);
    return c.models ? fg::model(opts.wonder_fg_model, c) : std::clamp(opts.wonder_fg_model, 0, 2);
}
std::string model_text(int) {
    const int asked = asked_model(), actual = fg::reported_model();
    if (actual < 0 || actual > 2) return std::string(kModelNames[asked]) + " (?)";
    if (actual == asked) return kModelNames[asked];
    char label[96];
    snprintf(label, sizeof label, menu::tr("Preset %c (%s selected)"), "BAC"[actual], kModelNames[asked]);
    return label;
}
int model_step(int v, int dir) {
    const fg::Caps c = fg::caps(fg::Dlss);
    return wonder_menu::next(std::clamp(v, 0, 2), dir, 3, [&](int m) { return fg::model_offered(m, c); });
}
const char* model_hint(int, int variant) {
    static const char* const t[] = {"Keeps the HUD apart from the made frames (UI recomposition). The default.",
                                    "NVIDIA's base model.", "A lighter model, with less work for the graphics card."};
    if (variant > 0) return nullptr;
    const int actual = fg::reported_model();
    if (actual >= 0 && actual <= 2 && actual != asked_model()) {
        static char line[256];
        snprintf(line, sizeof line, menu::tr("The NVIDIA App or driver profile chose Preset %c instead."), "BAC"[actual]);
        return line;
    }
    return t[asked_model()];
}
void changed(int) { fg::settings(); }

} // namespace

/// DLSS Frame Generation's line under V-Sync, while it cannot wait for the display there
const char* wonder_fg_vsync_note() {
    if (chosen() != fg::Dlss) return nullptr;
    const fg::Caps c = fg::caps(fg::Dlss);
    return c.state == fg::State::ok && !c.vsync ? "V-Sync cannot apply with NVIDIA DLSS Frame Generation on Vulkan." : nullptr;
}
/// ... and under Reflex, which it needs
const char* wonder_fg_reflex_note() {
    return chosen() == fg::Dlss && fg::caps(fg::Dlss).state == fg::State::ok
               ? "On for NVIDIA DLSS Frame Generation, which needs it."
               : nullptr;
}
#endif

MENU_MODULE(wonder_framegen) {
    menu::tab("graphics").section("resolution")
        .row({.key = "wonder_fg",
              .label = "Frame Generation",
              .help = "Shows made frames between the game's own, for smoother motion. It adds frames, not game speed, adds a "
                      "little input delay, and works best from 60 FPS.",
              .value = &opts.wonder_fg,
              .lo = 0, .hi = 2,
              .preset_exempt = true,
              .shown = MENU_HOOK(engine_shown),
              .text = MENU_HOOK(engine_text),
              .hint = MENU_HOOK(engine_hint),
              .step_fn = MENU_HOOK(engine_step),
              .on_change = MENU_HOOK(changed)}, menu::after("wonder_rr_model"))
        .row({.key = "wonder_fg_multiplier",
              .label = "DLSS Frame Generation Multiplier",
              .help = "Frames shown for each of the game's. NVIDIA's runtime sets the most this graphics card can make.",
              .value = &opts.wonder_fg_multiplier,
              .lo = 2, .hi = 6,
              .preset_exempt = true,
              .shown = MENU_HOOK(dlss_shown),
              .text = MENU_HOOK(multiplier_text),
              .step_fn = MENU_HOOK(multiplier_step),
              .on_change = MENU_HOOK(changed)}, menu::after("wonder_fg"))
        .row({.key = "wonder_fg_model",
              .label = "DLSS Frame Generation Model",
              .value = &opts.wonder_fg_model,
              .lo = 0, .hi = 2,
              .choices = {"Preset B", "Preset A", "Preset C"},
              .preset_exempt = true,
              .shown = MENU_HOOK(dlss_shown),
              .text = MENU_HOOK(model_text),
              .hint = MENU_HOOK(model_hint),
              .step_fn = MENU_HOOK(model_step),
              .on_change = MENU_HOOK(changed)}, menu::after("wonder_fg_multiplier"));
}

} // namespace mkwvk
