// (longshot) The GPU's clock on the Steam Deck: whether the renderer asks amdgpu for a stable power state (vk_gpu_clock.cpp
// asks), and which. The GPU performance row (System managed, Balanced, Maximum; Balanced by default) and RX_VK_GPU_CLOCK
// choose, on a Steam Deck only (measured_deck): every other machine keeps its driver's clocks and nothing is read or asked.
// The rules, and one read of the firmware's names: no Vulkan (tests/test_gpu_clock.cpp).
//
// The Deck's automatic clocks hold its GPU at about 1040 MHz of its 1600 in play, while the GPU is what the frame waits for:
// 99% busy, the APU at about 9 W of its 15 W cap (Kokiri Forest, 2026-11-14, docs/user/steam-deck-playbook.md). An amdgpu context may ask
// the driver for a stable power state, as profilers do (RADV's RADV_PROFILE_PSTATE): no privilege, only the render node every
// user has. On the Deck's APU the peak state holds the GPU at 1300 MHz: 13.9 fps where automatic clocks gave 11.7 (three
// interleaved runs each), the APU at about 13.4 W, still under its cap. The driver gives the level back when the context goes
// (the game's end, a crash too), and a write to the device's power_dpm_force_performance_level (the player's tools,
// SteamOS's GPU clock) goes over it.
#pragma once

#include <cstdio>
#include <cstring>
#include <initializer_list>

namespace gpu_clock {

/// amdgpu's stable power states (include/uapi/drm/amdgpu_drm.h, AMDGPU_CTX_STABLE_PSTATE_*): NONE the driver's own clocks,
/// STANDARD a fixed middle clock (1100 MHz on the Deck), PEAK the profile's peak (1300 MHz on the Deck)
enum Pstate : unsigned { NONE = 0, STANDARD = 1, PEAK = 4 };

/// The Steam Deck's own APU by its name: LCD (Custom GPU 0405) or OLED (Custom GPU 0932)
inline bool deck_apu(const char* device_name) {
    return device_name && (strstr(device_name, "Custom GPU 0405") || strstr(device_name, "Custom GPU 0932"));
}
/// Whether the text is this word, over ASCII case, with nothing after it but the kernel's white space
inline bool firmware_word(const char* at, const char* word) {
    for (; *word; ++word, ++at) {
        char a = *at, b = *word;
        if (a >= 'A' && a <= 'Z') a = (char)(a - 'A' + 'a');
        if (b >= 'A' && b <= 'Z') b = (char)(b - 'A' + 'a');
        if (a != b) return false;
    }
    while (*at == ' ' || *at == '\n' || *at == '\r' || *at == '\t') ++at;
    return *at == 0;
}
/// (longshot #4518) Whether the machine's firmware (dmi: /sys/devices/virtual/dmi/id) names a computer that is not a Steam
/// Deck: a vendor that answered and is not Valve, or a product that answered and is neither the LCD's ("Jupiter") nor the
/// OLED's ("Galileo"). False where nothing can be read
inline bool firmware_names_other(const char* dmi) {
    const auto read = [dmi](const char* name, char (&out)[64]) {
        char path[256];
        snprintf(path, sizeof path, "%s/%s", dmi, name);
        FILE* f = fopen(path, "r");
        if (!f) return false;
        const size_t n = fread(out, 1, sizeof out - 1, f);
        fclose(f);
        out[n] = 0;
        return n > 0;
    };
    char text[64];
    for (const char* name : {"sys_vendor", "board_vendor"})
        if (read(name, text) && !firmware_word(text, "Valve")) return true;
    return read("product_name", text) && !firmware_word(text, "Jupiter") && !firmware_word(text, "Galileo");
}
/// The Steam Deck: its own APU as the integrated GPU, by the name its driver reports, on firmware that does not name another
/// computer. SteamDeck=1 and the firmware's names admit nothing by themselves
inline bool measured_deck(bool integrated, bool other_firmware, const char* device_name) {
    return integrated && !other_firmware && deck_apu(device_name);
}

struct Facts {
    bool amd = false;              // (the GPU's vendor is AMD, 0x1002)
    bool deck = false;             // (measured_deck)
    const char* level = nullptr;   // (the device's power_dpm_force_performance_level, its newline cut; null: not read)
    const char* env = nullptr;     // (RX_VK_GPU_CLOCK, or the GPU performance row's word: setting_word)
};
struct Choice {
    unsigned pstate = NONE;
    const char* why = "";
};

/// The GPU performance row (saved as wonder_gpu_clock) as the switch's word: 0 System managed, 1 Balanced (the default, as
/// an unset switch), 2 Maximum
inline const char* setting_word(int row) {
    return row == 0 ? "0" : row == 2 ? "maximum" : nullptr;
}

/// Whether a set RX_VK_GPU_CLOCK asks for anything: empty, 0 or off do not (the clocks stay the driver's, nothing is read).
/// Unset is the default, the Steam Deck's rule (choose)
inline bool asked(const char* env) {
    return env && *env && strcmp(env, "0") && strcmp(env, "off");
}

/// Unset or 1 (Balanced): the peak state while the GPU's level is auto, so that a level someone chose (manual, a profile)
/// stays theirs. It costs about 4 W where the APU is under its 15 W limit (the same where it is at it), for +19% to +46%
/// (the OLED) and +8% to +20% (the LCD) against automatic clocks. maximum: the same here (it is what Maximum falls back to
/// where SteamOS's 1600 MHz cannot be had: deck_clock.h). peak or standard: that state, whatever the level (asked by name).
/// Empty, 0 or off (System managed): the driver's own. Anything but a Steam Deck: the driver's own, whatever is asked
inline Choice choose(const Facts& f) {
    const char* e = f.env;
    if (e && !asked(e)) return {NONE, "RX_VK_GPU_CLOCK=0 or GPU performance: System managed"};
    if (!f.amd || !f.deck) return {NONE, "for the Steam Deck only"};
    if (e && !strcmp(e, "peak")) return {PEAK, "RX_VK_GPU_CLOCK=peak"};
    if (e && !strcmp(e, "standard")) return {STANDARD, "RX_VK_GPU_CLOCK=standard"};
    if (e && strcmp(e, "1") && strcmp(e, "maximum")) return {NONE, "RX_VK_GPU_CLOCK is not 0, 1, peak, standard or maximum"};
    if (!f.level) return {NONE, "the GPU's power level could not be read"};
    if (strcmp(f.level, "auto")) return {NONE, "the GPU's power level was chosen (not auto): it stays"};
    return {PEAK, !e ? "Balanced, the Steam Deck's default" : !strcmp(e, "1") ? "RX_VK_GPU_CLOCK=1" : "Maximum's fallback"};
}

/// Whether anything is read or opened at all: a Steam Deck, and not System managed or RX_VK_GPU_CLOCK=0
inline bool looked_at(const Facts& f) {
    return f.amd && f.deck && (!f.env || asked(f.env));
}

/// The state's name for the log
inline const char* name(unsigned pstate) {
    return pstate == PEAK ? "peak" : pstate == STANDARD ? "standard" : "none";
}

} // namespace gpu_clock
