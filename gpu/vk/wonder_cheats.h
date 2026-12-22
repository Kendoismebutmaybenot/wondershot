// (Wondershot) Shared rules for the offline Wonder cheats in both settings views and the options file. The runtime
// addresses and shape checks are in nx2/oot_patches.py, host/wonder_damage.c, host/wonder_speed.c and
// host/wonder_duplicate.c (Switch 2 main ec47e6f8); features without individually verified runtime support stay off
// and unavailable.
#pragma once

namespace mkwvk::wonder_cheats {

enum Feature { Lives, Invincibility, MoonJump, DoubleMovementSpeed, DuplicateCharacters };

/// Runtime sites verified for the supported Switch 2 main ec47e6f8 build. A feature here is still locked while a
/// Local Wireless or online session is active, and the host runtime also checks the verified build id.
inline bool runtime_verified(Feature feature) {
    return feature == Lives || feature == Invincibility || feature == MoonJump || feature == DoubleMovementSpeed ||
           feature == DuplicateCharacters;
}

/// Clears the five new options before a Local Wireless or online session starts. Returns whether any value changed.
inline bool clear_options(int &lives, int &invincibility, int &moon_jump, int &double_movement_speed,
                          int &duplicate_characters) {
    const bool changed = lives != 0 || invincibility != 0 || moon_jump != 0 || double_movement_speed != 0 ||
                         duplicate_characters != 0;
    lives = invincibility = moon_jump = double_movement_speed = duplicate_characters = 0;
    return changed;
}

/// Resets settings whose runtime support is not verified for this build (a stale options file cannot enable them).
inline bool sanitize_new_options(int &lives, int &invincibility, int &moon_jump, int &double_movement_speed,
                                 int &duplicate_characters) {
    bool changed = false;
    if (!runtime_verified(Lives) && lives) lives = 0, changed = true;
    if (!runtime_verified(Invincibility) && invincibility) invincibility = 0, changed = true;
    if (!runtime_verified(MoonJump) && moon_jump) moon_jump = 0, changed = true;
    if (!runtime_verified(DoubleMovementSpeed) && double_movement_speed) double_movement_speed = 0, changed = true;
    if (!runtime_verified(DuplicateCharacters) && duplicate_characters) duplicate_characters = 0, changed = true;
    return changed;
}

} // namespace mkwvk::wonder_cheats
