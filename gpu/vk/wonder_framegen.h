// Wonder's frame generation: the options' stored values, what a backend says about itself, and the rules that need no GPU.
// The settings (vk_menu.h: wonder_fg, wonder_fg_multiplier, wonder_fg_model) are apart from the upscaler's and from
// Longshot's own frame generation rows, which stay hidden in Wonder. docs/dev/reference/wonder-frame-generation.md
#pragma once
#include <cstdint>

namespace mkwvk::wonder_fg {
/// wonder_fg, as saved
enum Engine : int { Off = 0, Dlss = 1, Fsr = 2 };
/// wonder_fg_model, as saved: the DLSS Frame Generation presets. B comes first: the default, and it alone recomposes the UI
enum Model : int { PresetB = 0, PresetA = 1, PresetC = 2 };
constexpr int kMinMultiplier = 2, kMaxMultiplier = 6;

/// Why an engine cannot run, or that it can. Never "supported" from a guess: `unknown` until the runtime answered
enum class State : int {
    ok,            // its runtime runs here
    unknown,       // not asked yet (it is loaded the first time it is chosen): offered, nothing promised
    starting,      // being loaded, on a thread of its own: the game's own frames meanwhile
    not_built,     // this build has none
    no_runtime,    // its files are not beside the game
    bad_runtime,   // files there that are not the vendor's own (signature or hash)
    no_gpu,        // the GPU cannot
    old_driver,
    no_gpu_scheduling,   // Windows' hardware-accelerated GPU scheduling is off
    old_windows,
    failed,        // it said no; the log has its words
};

/// What the runtime itself reported. Zero and false until it did
struct Caps {
    State state = State::unknown;
    int max_multiplier = 0;      // 1 + the most frames it makes
    unsigned models = 0;         // a bit for each Model its API can select, not for each the vendor's documents name
    bool vsync = false;          // it can pace on a display with V-Sync
    bool ml = false;             // (FSR) the machine-learning generation is what runs
    char version[24]{};          // the running provider's own version, for the row's line
};

/// The multiplier that runs for a saved one
constexpr int multiplier(int saved, const Caps& c) {
    const int most = c.max_multiplier >= kMinMultiplier ? (c.max_multiplier < kMaxMultiplier ? c.max_multiplier : kMaxMultiplier)
                                                        : kMinMultiplier;
    return saved < kMinMultiplier ? kMinMultiplier : saved > most ? most : saved;
}
constexpr bool model_offered(int model, const Caps& c) { return model >= 0 && model < 3 && (c.models >> model & 1u); }
/// The model that runs for a saved one: B where the saved one cannot be selected
constexpr int model(int saved, const Caps& c) { return model_offered(saved, c) ? saved : (int)PresetB; }

/// Whether made frames may stand between the last two game frames
struct Moment {
    bool gameplay = false;     // a 3D scene was tone mapped into this picture, with this frame's depth and motion
    bool cut = false;          // camera cut, teleport, load, rollback correction, settings or size change
    bool menu = false;         // the Insert menu, PC Settings, the game's full-screen menus, loading, pause
    bool window = true;        // shown, focused, and not being resized
};
enum class Use { off, reset, on };
constexpr Use use(const Moment& m) { return !m.gameplay || m.menu || !m.window ? Use::off : m.cut ? Use::reset : Use::on; }

/// The backends' answers and what runs now (wonder_framegen.cpp)
Caps caps(Engine e);
/// The engine that made the frames shown lately; Off when none did, whatever is chosen
Engine running();
/// Frames shown a second (made and the game's), as the backend counted them; 0 unknown. Never the game's own rate
float presented_fps();
/// The preset the runtime says it uses (a Model), -1 no report. A driver profile can make it another than asked
int reported_model();
/// A row changed: taken at the next present, no restart
void settings();
}   // namespace mkwvk::wonder_fg
