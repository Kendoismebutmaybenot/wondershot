// What the Insert menu's own code (vk_menu.cpp) needs of the Yoshi colour rows (menu/yoshi.cpp): their hex fields, the
// preview swatch and their line in the settings file. A Yoshi's colour is saved as yoshi_colour_<name>=#RRGGBB, only while
// it is the player's own: the sliders are a view of it, saved nowhere.
#pragma once

#include <cstdio>

#include "../outfit_colour.h"
#include "../yoshi_colour.h"

namespace mkwvk {

/// The colour pickers: the four Yoshis' bodies, then Blue Toad's and Yellow Toad's cap spots, then the Custom skins' (one picker for
/// the part g_skin_part says: a character's first or other colour, outfit_colour::g_custom). The Toads' lines are
/// toad_colour_<name>, the skins' skin_colour_<name>, and their colours rest while playing online (outfit_colour.h)
constexpr int kSkinPicker = yoshi_colour::kVariants + outfit_colour::kToads, kColourPickers = kSkinPicker + 1;
constexpr int kSkinParts = outfit_colour::kSkinned * outfit_colour::kParts;
inline int g_skin_part;   // (a character's place times two, plus the part)
inline bool picker_toad(int v) { return v >= yoshi_colour::kVariants; }
/// The colour chosen, -1 the game's; and the game's
inline int picker_colour(int v) {
    if (v == kSkinPicker) return outfit_colour::custom(g_skin_part / 2, g_skin_part % 2);
    return picker_toad(v) ? outfit_colour::spots(v - yoshi_colour::kVariants) : yoshi_colour::custom(v);
}
inline uint32_t picker_default(int v) {
    if (v == kSkinPicker) return outfit_colour::kOwnParts[g_skin_part / 2][g_skin_part % 2];
    return picker_toad(v) ? outfit_colour::kSpots[v - yoshi_colour::kVariants] : yoshi_colour::kDefault[v];
}
inline void picker_store(int v, int rgb) {
    if (v == kSkinPicker) outfit_colour::set_custom(g_skin_part / 2, g_skin_part % 2, rgb);
    else if (picker_toad(v)) outfit_colour::set_spots(v - yoshi_colour::kVariants, rgb);
    else yoshi_colour::set_custom(v, rgb);
}

/// The value of a preset row or a slider of these rows (not a setting of its own in the file)
bool yoshi_transient(const int* value);
/// The picker (0..6) a row's key belongs to, when it is a hex colour row; -1 any other
int yoshi_hex_row(const char* key);
/// The colour set (0xRRGGBB, -1 the game's): the sliders follow, the textures are uploaded again
void yoshi_set(int variant, int rgb);
/// "#RRGGBB" or "RRGGBB" into *rgb; false anything else
bool yoshi_parse(const char* text, int* rgb);
/// One line of the settings file; false when its key is not one of these
bool yoshi_load_line(const char* key, const char* value);
/// The settings file's lines for the colours of the player's own
void yoshi_save(FILE* f);
bool yoshi_key(const char* key);
/// A skin row changed: its character's parts are the ones the Custom skins' picker shows, when it is Custom now
void skin_chosen(int who);

} // namespace mkwvk
