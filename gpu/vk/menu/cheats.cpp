// The Insert menu's Cheats tab (Wonder): off by default. The gameplay cheats here do not work while Local Wireless or
// online play is active (the host disables and clears them before session entry, and host/wonder_damage.c checks the
// lockout itself). The skins and colours have a tab of their own (skins.cpp, yoshi.cpp).
#include "menu_module.h"
#include "../wonder_cheats.h"

namespace mkwvk {

namespace {
const char* const kOnlineLock = "Not available while playing online.";
const char* const kUnverifiedLock =
    "Unavailable: runtime support for this cheat has not been verified for this game version.";
const char* cheat_lock(wonder_cheats::Feature feature) {
    if (menu_wonder_online()) return kOnlineLock;
    return wonder_cheats::runtime_verified(feature) ? nullptr : kUnverifiedLock;
}
MODULE_HINTS(hn_damage, 0, "The game as it is: Yoshi and Nabbit take no damage.", "The first hit is lethal.",
             "The first hit knocks back, the next one is lethal. A power-up heals.",
             "Two hits knock back; the third is lethal. A mushroom or checkpoint restores one hit only from critical health. Other power-ups heal fully.")
} // namespace

MENU_MODULE(cheats) {
    menu::tab("cheats")
        .row({.key = "yoshi_nabbit_damage",
              .label = "Yoshi & Nabbit damage",
              .help = "Lets the four Yoshis and Nabbit be hurt. Hazards that already defeat them stay as they are. Offline only.",
              .value = &opts.player_damage,
              .lo = 0, .hi = 3,
              .choices = {"Off", "1 hit", "2 hits", "3 hits"},
              .preset_exempt = true,
              .locked = []() -> const char* { return menu_wonder_online() ? kOnlineLock : nullptr; },
              .hint = hn_damage})
        .row({.key = "wonder_99_lives",   // gitleaks:allow (a setting's name)
              .label = "99 Lives",
              .help = "Keeps every local player at 99 lives. Offline only; saves are left alone.",
              .kind = menu::Kind::Toggle,
              .value = &opts.wonder_lives,
              .lo = 0, .hi = 1,
              .preset_exempt = true,
              .locked = []() -> const char* { return cheat_lock(wonder_cheats::Lives); }})
        .row({.key = "wonder_invincibility",
              .label = "Invincibility",
              .help = "Enemy hits do nothing to any local player, small or powered up. Pits, lava, being crushed and running out of time still cost a life. Offline only.",
              .kind = menu::Kind::Toggle,
              .value = &opts.wonder_invincibility,
              .lo = 0, .hi = 1,
              .preset_exempt = true,
              .locked = []() -> const char* { return cheat_lock(wonder_cheats::Invincibility); }})
        .row({.key = "wonder_moon_jump",
              .label = "Moon Jump",
              .help = "Holds each local player's normal jump at a stronger upward speed while their Jump is held. Offline only.",
              .kind = menu::Kind::Toggle,
              .value = &opts.wonder_moon_jump,
              .lo = 0, .hi = 1,
              .preset_exempt = true,
              .locked = []() -> const char* { return cheat_lock(wonder_cheats::MoonJump); }})
        .row({.key = "wonder_double_movement_speed",
              .label = "Super Speed",
              .help = "Makes walking, running and jumping faster. Offline only.",
              .kind = menu::Kind::Toggle,
              .value = &opts.wonder_double_speed,
              .lo = 0, .hi = 1,
              .preset_exempt = true,
              .locked = []() -> const char* { return cheat_lock(wonder_cheats::DoubleMovementSpeed); }})
        .row({.key = "wonder_super_speed_factor",
              .label = "Speed",
              .help = "How fast Super Speed is, from 2 to 10 times the normal speed. The highest speeds are hard to control.",
              .kind = menu::Kind::Slider,
              .value = &opts.wonder_speed_factor,
              .lo = 2, .hi = 10,
              .preset_exempt = true,
              .shown = [] { return opts.wonder_double_speed != 0; },
              .locked = []() -> const char* { return cheat_lock(wonder_cheats::DoubleMovementSpeed); },
              .text = [](int v) { return std::to_string(v) + "x"; }})
        .row({.key = "wonder_duplicate_characters",
              .label = "Duplicate characters",
              .help = "Lets local players pick a character another local player already chose. Offline only.",
              .kind = menu::Kind::Toggle,
              .value = &opts.wonder_duplicate_characters,
              .lo = 0, .hi = 1,
              .preset_exempt = true,
              .locked = []() -> const char* { return cheat_lock(wonder_cheats::DuplicateCharacters); }});
}

} // namespace mkwvk
