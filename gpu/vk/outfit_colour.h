// (Wonder) Skins for Mario, Luigi, Peach, Daisy and Rosalina, and the two Toads' cap spots: which texels of their textures are cap,
// letter, shirt, overalls, shoes, dress, hair, jewels or spots, and what they become. Like the Yoshi colours (yoshi_colour.h), whose arithmetic it uses: decoded
// RGBA8 at upload, no Vulkan, the game's files and memory never changed. outfit_textures.h knows the textures.
//
// The models keep cap and clothes in flat colours, taken by hue. A picture also needs places (kPoses): the cap, to tell it from
// the shirt of the same colour; the letter's disc; the face, whose eyes and mouth have the clothes' hues; a Toad's cap, to tell
// its spots from the vest. Fire, bubble and drill outfits keep their own cap and shirt, or dress, as the game's do: the skin is in
// what says who it is, the overalls, the letter and the shoes (power()), or the sash and hems (power_trim()). The Toads' are not
// in the table.
#pragma once
#include "yoshi_colour.h"
#include <cmath>

namespace outfit_colour {
using yoshi_colour::Hsv;
using yoshi_colour::band;
using yoshi_colour::ramp;
using yoshi_colour::remap;
using yoshi_colour::to_hsv;
using yoshi_colour::to_rgb;

enum Who : uint8_t { Mario, Luigi, Peach, Daisy, Rosalina, BlueToad, YellowToad, kWho };
constexpr int kPlumbers = 2, kSkinned = 5, kToads = 2;   // (Mario and Luigi; the ones with skins; the ones with a spots' colour)
enum Kind : uint8_t {
    Cap,       // the cap's model texture, the letter in its corner
    Body,      // the clothes' model texture (a princess's: the dress)
    Elephant,  // the same, elephant: pink palms
    Flower,    // the flower transformation's: only the shirt or dress
    AllCap,    // all of it in the cap's colour (the spiked ball, icons without a face, the shop's silhouettes)
    Jump,      // the bouncing transformation: cap's colour and overalls round a red mouth
    Letter,    // a letter alone
    Flag,      // a flag: the cap's colour, two discs with the letter
    GoalFlag,
    Picture,   // a standee, portrait or icon: kPoses says what is where
    Spots,     // a Toad's cap, icon or flag: every texel of the spots' colour
    SpotsJump, // the bouncing transformation: only the spots below its mouth
    Hair,      // a princess's hair, with a ball's face: the dress too
    Metal,     // her crown, earrings and brooch
    Trim,      // all of it in the trim's colour (the spiked ball's spikes)
    PowerCap,  // a fire or bubble cap: only the letter
    Power,     // a fire or bubble outfit's clothes: overalls and shoes
    Drill,     // the drill outfit's, and the drill's band: its shoes are its own
};

// ---- the skins: 0 is the game's own ----
struct Skin { int cap, letter, shirt, overalls, shoes; bool flip; bool custom = false; };   // 0xRRGGBB, -1 as it is; flip: the letter upside down
constexpr int kMaxSkins = 8;
constexpr int kSkins[kSkinned] = {6, 6, 6, 8, 8};   // (the ready-made ones; this number itself is Custom)
constexpr Skin kSkin[kPlumbers][6] = {
    {{-1, -1, -1, -1, -1, false},
     {0xf2f2f2, -1, 0xf2f2f2, 0xa81c1c, -1, false},                // White
     {0x2a48c8, 0x2a48c8, 0x2a48c8, 0x8c2020, -1, false},          // Blue
     {0xf2c800, 0x3a3ac8, 0xf2c800, 0x7a2c92, 0x1e9430, true},     // Wario: the M over is his W
     {0x3a302e, 0x2c2422, 0xf0f0f0, 0x2e2c30, -1, false},          // Black
     {0x4c9a34, 0x4c9a34, 0x4c9a34, 0x7a5424, -1, false}},         // Green
    {{-1, -1, -1, -1, -1, false},
     {0xf08a1c, 0xf08a1c, 0xf08a1c, 0x2c8a9c, -1, false},          // Orange
     {0xe86a8c, 0xe86a8c, 0xe86a8c, 0xb02c34, -1, false},          // Pink
     {0x38b4dc, 0x2a6cc0, 0x38b4dc, 0x5c4484, -1, false},          // Light blue
     {0xf2f2f2, -1, 0xf2f2f2, 0x4c9030, -1, false},                // White
     {0x5a22a0, 0xf0cc00, 0x5a22a0, 0x20264c, 0xe0640c, true}},    // Waluigi: the L over is his
};
struct Gown { int dress, trim, hair, gem, jewel, crown; bool custom = false; };   // gem: earrings and brooch; jewel: the one in the crown
constexpr Gown kGown[kSkinned - kPlumbers][kMaxSkins] = {
    {{-1, -1, -1, -1, -1, -1},
     {0xf4b41c, 0xdc6018, 0xb04c18, 0x18b48c, 0x18b48c, -1},       // Daisy
     {0xd84444, 0x941820, -1, 0xd82030, 0x8a30c0, -1},             // Red
     {0x8a80e4, 0x6a90ec, -1, 0xe83090, 0xe83090, 0xc4c8d8},       // Blue
     {0x8ccc30, 0x1c8a3c, -1, 0x9030c0, 0x2848d0, -1},             // Green
     {0xf2f2f2, 0xd4d4de, -1, -1, 0x28b868, 0xccd0da}},            // White
    {{-1, -1, -1, -1, -1, -1},
     {0x3ca048, 0xf0cc20, -1, 0xe0409a, 0xe0409a, -1},             // Green
     {0xf49a94, 0xe24a4a, -1, 0x8a50d0, 0x8a50d0, -1},             // Pink
     {0x5c90ec, 0x6e54cc, -1, -1, -1, -1},                         // Blue
     {0xd43434, 0x3a3838, -1, 0xe0a828, 0xe0a828, -1},             // Red
     {0xb47adc, 0x58baa8, -1, 0xe04a90, 0xe04a90, -1},             // Purple
     {0xf0f0f0, 0xf0b4cc, -1, 0xd0c428, 0xd0c428, -1},             // White
     {0x343438, 0x1c6444, -1, 0xd07028, 0xd07028, -1}},            // Black
    {{-1, -1, -1, -1, -1, -1},                                     // (Rosalina: the crown's colour is her icon's alone)
     {0xf07aa8, 0xf4bcd0, -1, -1, -1, 0xf07ab8},                   // Pink
     {0xd8b010, 0xf2e6a0, -1, -1, -1, 0xe4bc18},                   // Yellow
     {0x4cc878, 0xc0f0d8, -1, -1, -1, 0x4cc878},                   // Green
     {0xc01c24, 0xf0a0a8, -1, -1, -1, 0xd02830},                   // Red
     {0xa86cdc, 0xdccff2, -1, -1, -1, 0xa86cdc},                   // Purple
     {0x343438, 0xe8d020, -1, -1, -1, 0x4a4a52},                   // Black
     {0xe8e8ee, 0xcc2c50, -1, -1, -1, 0xf2f2f6}},                  // White
};
/// The spots' own colour (the model texture's), blue and yellow
constexpr uint32_t kSpots[kToads] = {0x020a96, 0xc4be22};

// ---- the player's choices: the menu's values, read by the texture uploads. By character, not by player ----
inline int g_skin[kSkinned];                    // (the menu's own rows write them, on its thread)
inline std::atomic<uint32_t> g_spots[kToads];   // yoshi_colour::kSet over 0xRRGGBB, 0 the game's
inline std::atomic<bool> g_shared{false};       // playing online: each character has the look of whoever plays it (host/wonder_looks.c)
inline int skin(int who) {
    const int v = std::atomic_ref<int>(g_skin[who]).load(std::memory_order_relaxed);
    return v > 0 && v <= kSkins[who] ? v : 0;
}
/// The Custom skin's two colours a character, each yoshi_colour::kSet over 0xRRGGBB, 0 the game's: the hat, shirt and letter, and
/// the overalls; the dress, and its trim. The rest of the outfit stays the game's
constexpr int kParts = 2;
inline std::atomic<uint32_t> g_custom[kSkinned][kParts];
inline std::atomic<uint32_t> g_custom_serial{1};   // (counts the changes)
/// The game's own (the model textures')
constexpr uint32_t kOwnParts[kSkinned][kParts] = {{0xcf1414, 0x1044a2}, {0x2c971a, 0x30365c}, {0xff80b0, 0xda4a7a}, {0xffbe2c, 0xf26a30}, {0x6cd6cc, 0xc8e8e8}};
inline int custom(int who, int part) {
    const uint32_t v = g_custom[who][part].load();
    return v ? (int)(v & 0xffffff) : -1;
}
inline void set_custom(int who, int part, int rgb) {
    if (who < 0 || who >= kSkinned || part < 0 || part >= kParts) return;
    const uint32_t v = rgb < 0 ? 0 : yoshi_colour::kSet | ((uint32_t)rgb & 0xffffff);
    if (g_custom[who][part].exchange(v) != v) g_custom_serial.fetch_add(1);
}
/// What is worn: the player's own choice, or while playing online that of whoever plays the character
inline std::atomic<int> g_their_skin[kSkinned];
inline std::atomic<uint32_t> g_their_spots[kToads], g_their_custom[kSkinned][kParts];
inline void set_their_skin(int who, int v) { g_their_skin[who].store(v > 0 && v <= kSkins[who] ? v : 0); }
inline void set_their_custom(int who, int part, int rgb) {
    const uint32_t v = rgb < 0 ? 0 : yoshi_colour::kSet | ((uint32_t)rgb & 0xffffff);
    if (g_their_custom[who][part].exchange(v) != v) g_custom_serial.fetch_add(1);
}
inline void set_their_spots(int toad, int rgb) { g_their_spots[toad].store(rgb < 0 ? 0 : yoshi_colour::kSet | ((uint32_t)rgb & 0xffffff)); }
inline void set_shared(bool on) { if (g_shared.exchange(on) != on) g_custom_serial.fetch_add(1); }
inline int worn_skin(int who) { return g_shared.load() ? g_their_skin[who].load() : skin(who); }
inline int worn_custom(int who, int part) {
    if (!g_shared.load()) return custom(who, part);
    const uint32_t v = g_their_custom[who][part].load();
    return v ? (int)(v & 0xffffff) : -1;
}
/// Skin number `chosen` of a plumber, and of a princess
inline Skin plumber_skin(int who, int chosen) {
    if (chosen < kSkins[who]) return kSkin[who][chosen];
    const int hat = worn_custom(who, 0);
    return {hat, hat, hat, worn_custom(who, 1), -1, false, true};
}
inline Gown princess_gown(int who, int chosen) {
    if (chosen < kSkins[who]) return kGown[who - kPlumbers][chosen];
    const int dress = worn_custom(who, 0);
    return {dress, worn_custom(who, 1), -1, -1, -1, who == Rosalina ? dress : -1, true};
}
/// (look()'s for Custom: this over a count that changes with its colours)
constexpr uint32_t kCustomLook = 0x80000000;
inline uint32_t skin_look(int who) {
    const int v = worn_skin(who);
    return v < kSkins[who] ? (uint32_t)v : kCustomLook | (g_custom_serial.load() & 0x7fffffff);
}
inline int chosen_of(int who, uint32_t look) { return look & kCustomLook ? kSkins[who] : (int)look; }
inline void set_spots(int toad, int rgb) {
    if (toad >= 0 && toad < kToads) g_spots[toad].store(rgb < 0 ? 0 : yoshi_colour::kSet | ((uint32_t)rgb & 0xffffff));
}
/// The chosen spots' colour; -1 the game's
inline int spots(int toad) {
    const uint32_t v = g_spots[toad].load();
    return v ? (int)(v & 0xffffff) : -1;
}
/// What this character's textures are recoloured with now, 0 the game's own look: a texture uploaded with another is uploaded again
inline uint32_t look(int who) {
    return who < kSkinned ? skin_look(who) : who < kWho ? (g_shared.load() ? g_their_spots : g_spots)[who - kSkinned].load() : 0;
}

/// Several local players of one character (host/wonder_second.c): the skins the second, third and fourth one wear, unless the
/// menu's Different colours for duplicates is off. Wario, Waluigi, red Peach, green Daisy and white Rosalina first
inline int g_duplicates = 1;   // (the menu's own row writes it)
constexpr int kMaxDuplicates = 3;
constexpr int kDuplicate[kSkinned][kMaxDuplicates] = {{3, 2, 4}, {5, 1, 3}, {2, 3, 4}, {1, 3, 4}, {7, 1, 2}};
/// And the Toads' spots and the Yoshis
constexpr uint32_t kDuplicateSpots[kMaxDuplicates] = {0xc81e1e, 0x1e9a3c, 0x8a3cc8};
constexpr uint32_t kDuplicateYoshi[kMaxDuplicates] = {0xf08a1c, 0x9a50d8, 0xf07ab0};
inline bool duplicates_differ() { return !g_shared.load() && std::atomic_ref<int>(g_duplicates).load(std::memory_order_relaxed) != 0; }
/// Two colours too near to tell two players apart
inline bool alike(uint32_t a, uint32_t b, int least = 110) {
    int away = 0;
    for (int k = 0; k < 3; k++) away += std::abs((int)(a >> (8 * k) & 255) - (int)(b >> (8 * k) & 255));
    return away < least;
}
/// look() for the nth more player (1, 2, 3) of a character: never the first one's, which the game's own replaces
inline uint32_t duplicate_look(int who, int n) {
    if (who < 0 || who >= kWho || n < 1 || n > kMaxDuplicates || !duplicates_differ()) return look(who);
    if (who < kSkinned) {
        const int mine = kDuplicate[who][n - 1];
        const int theirs = skin(who) == kSkins[who] ? custom(who, 0) : -1, own = who < kPlumbers ? kSkin[who][mine].cap : kGown[who - kPlumbers][mine].dress;
        return skin(who) == mine || (theirs >= 0 && alike((uint32_t)theirs, (uint32_t)own)) ? 0 : (uint32_t)mine;
    }
    const uint32_t first = look(who), mine = kDuplicateSpots[n - 1];
    return first && alike(first & 0xffffff, mine) ? 0 : yoshi_colour::kSet | mine;
}
/// The same for a Yoshi's body: 0xRRGGBB, -1 the game's own
inline int duplicate_yoshi(int variant, int n) {
    const int first = yoshi_colour::worn(variant);
    if (n < 1 || n > kMaxDuplicates || !duplicates_differ()) return first;
    const uint32_t mine = kDuplicateYoshi[n - 1];
    return first >= 0 && alike((uint32_t)first, mine) ? -1 : (int)mine;
}

// ---- the pictures: places in percent of the picture ----
struct Point { float x, y; };
struct Pose {
    Point cap[7];     // the cap (a Toad's: where its spots are; a princess's: her head, or Rosalina's crown, no dress there). None: everywhere (nowhere)
    Point face[8];    // left as it is
    Point disc;       // the letter's disc
    float radius, tilt;   // its radius, and how far the letter leans, degrees clockwise
    bool overalls;    // clothes in the picture, not only a cap (then the shoes are the character's too)
};
/// Per character: standees 00-04, 08-11, then the portrait and the icon; not the Toads': then 05-07, fire, bubble and drill
constexpr int kPoseCount = 14;
constexpr int kPortrait = 9, kIcon = 10, kFire = 11, kDrill = 13;
constexpr Pose kPoses[kWho][kPoseCount] = {
    {   // Mario
        {{{20, 5}, {56, 5}, {60.5f, 19}, {60.5f, 26}, {40, 28}, {35, 43}, {20, 43}}, {{44, 28.5f}, {56.5f, 28.5f}, {60, 33}, {57, 47.5f}, {48, 47.5f}, {44, 40}}, {48.7f, 17}, 4.2f, 2, true},
        {{{30, 45}, {76, 45}, {76, 70}, {55, 73}, {36, 71}, {30, 71}}, {}, {60.8f, 60.5f}, 3.9f, -6, true},
        {{{24, 5}, {66, 5}, {66, 28}, {45, 31}, {34, 38}, {24, 38}}, {{46, 30}, {60, 30}, {60, 47}, {46, 47}}, {52.2f, 18.4f}, 4.1f, 0, true},
        {{{41, 14}, {73, 14}, {73, 37}, {41, 37}}, {{49, 35.5f}, {67, 35.5f}, {67, 46}, {49, 46}}, {59.8f, 24.6f}, 4.6f, 0, true},
        {{{30, 0}, {66, 0}, {66, 17.5f}, {30, 17.5f}}, {{20, 17.5f}, {60, 17.5f}, {60, 28}, {37, 28}, {31, 39}, {20, 39}}, {50, 7.6f}, 3.1f, 2, true},
        {{}, {}, {57.3f, 71.2f}, 4.6f, 18, true},
        {{{38, 0}, {75, 0}, {75, 29}, {64, 29}, {64, 27}, {38, 27}}, {{47.5f, 19}, {61, 19}, {61, 25}, {47.5f, 25}}, {55.8f, 11.8f}, 4.2f, 8, true},
        {{}, {{0, 62}, {100, 62}, {100, 100}, {0, 100}}, {56, 47.6f}, 4.8f, 0, false},
        {{}, {}, {44.6f, 10.2f}, 3.2f, -4, false},
        {{{25, 8}, {62, 8}, {62, 25}, {40, 31.5f}, {36, 39}, {25, 39}}, {{43.5f, 30}, {57, 28.5f}, {60.5f, 34}, {58.5f, 47.5f}, {48, 47.5f}, {43, 45}, {32.5f, 44.5f}, {32.5f, 37.5f}}, {49, 17.2f}, 4.3f, -12, true},
        {{}, {}, {34.6f, 26.8f}, 7.9f, 0, false},
        {{}, {{36, 40}, {50, 30}, {68, 30}, {73, 42}, {66.5f, 55}, {61, 57.5f}, {53, 57.5f}, {50, 53}}, {61, 25.6f}, 4.3f, 2, true},
        {{}, {{34, 32}, {44, 20}, {66, 17}, {72, 30}, {66, 43.5f}, {58, 44}, {50, 41.5f}, {38, 39}}, {57.8f, 10.6f}, 3.9f, 8, true},
        {{}, {}, {}, 0, 0, true},
    },
    {   // Luigi
        {{{20, 0}, {60, 0}, {59.5f, 22}, {38, 37}, {20, 37}}, {{44, 21}, {54.5f, 21}, {54.5f, 29}, {44, 29}}, {48.2f, 9.9f}, 4.2f, -8, true},
        {{{28, 45}, {72, 45}, {72, 64}, {50, 70}, {28, 70}}, {}, {58.5f, 56.2f}, 4, -10, true},
        {{{42, 33}, {85, 33}, {85, 60}, {42, 60}}, {{59, 55}, {76, 55}, {76, 66}, {59, 66}}, {75.2f, 47.6f}, 4.1f, 6, true},
        {{{27, 0}, {63, 0}, {63, 25}, {36, 28}, {27, 30}}, {{43, 22.5f}, {56.5f, 22.5f}, {56.5f, 31}, {43, 31}}, {49.4f, 11.7f}, 4.9f, -4, true},
        {{{30, 0}, {66, 0}, {66, 17.5f}, {30, 17.5f}}, {{46, 17.5f}, {60, 17.5f}, {60, 28}, {46, 28}}, {50.2f, 9}, 3.7f, 2, true},
        {{}, {}, {63.4f, 69.4f}, 4.6f, 18, true},
        {{{45, 0}, {78, 0}, {78, 27}, {69, 27}, {66, 12}, {52, 15}, {45, 19}}, {{58.5f, 13.5f}, {66, 13.5f}, {66, 19.5f}, {58.5f, 19.5f}}, {68, 7}, 4, 10, true},
        {{}, {}, {47.8f, 29.4f}, 5, -3, false},
        {{}, {}, {61.7f, 19.4f}, 3.6f, 0, false},
        {{{25, 0}, {60, 0}, {60, 20}, {40, 24}, {33, 34}, {25, 34}}, {{42, 19}, {57, 19}, {57, 30}, {42, 30}}, {46.3f, 10.6f}, 4.3f, -14, true},
        {{}, {}, {35.6f, 25.6f}, 8, -3, false},
        {{}, {}, {64.4f, 21.2f}, 4.3f, 0, true},
        {{}, {}, {58.7f, 19.8f}, 3.7f, -6, true},
        {{}, {}, {}, 0, 0, true},
    },
    {   // Peach
        {{{5, 0}, {80, 0}, {80, 35.5f}, {5, 35.5f}}, {{40, 20}, {57, 20}, {57, 35}, {42, 35}}, {}, 0, 0, false},
        {{{15, 40}, {85, 40}, {85, 69}, {15, 69}}, {}, {}, 0, 0, false},
        {{{57, 20}, {95, 20}, {95, 60}, {68, 60}, {63, 50}, {57, 49}}, {{66, 44}, {79, 44}, {79, 58}, {68, 58}}, {}, 0, 0, false},
        {{{15, 0}, {60, 0}, {60, 30}, {55, 36}, {45, 38}, {15, 45}}, {{40, 20}, {54, 20}, {54, 34}, {44, 36}}, {}, 0, 0, false},
        {{{15, 0}, {95, 0}, {95, 30}, {72, 45}, {57, 46}, {54, 42}, {33, 33}}, {{70.5f, 62}, {82, 62}, {82, 72}, {70.5f, 72}}, {}, 0, 0, false},
        {{{38, 28}, {62, 28}, {62, 45.5f}, {38, 45.5f}}, {{55, 82}, {66, 81}, {69, 87}, {60, 86.5f}}, {}, 0, 0, false},
        {{{20, 0}, {68, 0}, {68, 25}, {20, 25}}, {{38, 17}, {54, 17}, {54, 25}, {38, 25}}, {}, 0, 0, false},
        {{{0, 0}, {100, 0}, {100, 100}, {0, 100}}, {{0, 55}, {100, 55}, {100, 100}, {0, 100}}, {}, 0, 0, false},
        {{}, {}, {}, 0, 0, false},
        {{{15, 0}, {85, 0}, {85, 35.5f}, {15, 35.5f}}, {{49, 20}, {63, 20}, {63, 35}, {50, 35}}, {}, 0, 0, false},
        {{{0, 0}, {100, 0}, {100, 100}, {0, 100}}, {{25, 47}, {58, 47}, {60, 62}, {55, 80}, {38, 84}, {25, 66}}, {}, 0, 0, false},
        {{{40, 0}, {80, 0}, {80, 35}, {40, 35}}, {{55, 19}, {72, 19}, {72, 29}, {66.3f, 30.5f}, {65, 35}, {55, 35}}, {}, 0, 0, false},
        {{{38, 8}, {78, 8}, {78, 46}, {38, 46}}, {{52, 26}, {70, 26}, {70, 40}, {64.2f, 42}, {63, 46}, {54, 46}}, {}, 0, 0, false},
        {{{18, 0}, {60, 0}, {60, 36}, {44, 44}, {36, 57}, {28, 57}, {18, 30}}, {{40, 14}, {54, 14}, {54, 31}, {44, 31}, {39, 27}}, {}, 0, 0, false},
    },
    {   // Daisy (her head: only her hair, the trim's hue)
        {{{0, 0}, {100, 0}, {100, 44}, {0, 44}}, {{42, 23}, {57, 23}, {57, 36}, {42, 36}}, {}, 0, 0, false},
        {{{0, 0}, {100, 0}, {100, 72.5f}, {0, 72.5f}}, {}, {}, 0, 0, false},
        {{{47, 10}, {92, 10}, {92, 45}, {47, 45}}, {{59, 33}, {74, 33}, {74, 45}, {59, 45}}, {}, 0, 0, false},
        {{{0, 0}, {100, 0}, {100, 53.5f}, {0, 53.5f}}, {{41, 28}, {57, 28}, {57, 41}, {43, 41}}, {}, 0, 0, false},
        {{{0, 0}, {100, 0}, {100, 36}, {0, 36}}, {{70.5f, 62}, {82, 62}, {82, 72}, {70.5f, 72}}, {}, 0, 0, false},
        {{{38, 38}, {64, 38}, {64, 56}, {38, 56}}, {}, {}, 0, 0, false},
        {{{10, 0}, {52, 0}, {48, 18}, {42, 24}, {30, 30}, {15, 30}}, {{28, 15}, {44, 15}, {44, 25}, {28, 25}}, {}, 0, 0, false},
        {{{0, 0}, {100, 0}, {100, 100}, {0, 100}}, {{0, 53}, {100, 53}, {100, 100}, {0, 100}}, {}, 0, 0, false},
        {{{37.5f, 44}, {46, 34}, {50, 26.5f}, {86, 30}, {87.5f, 52}, {74, 43}, {52, 47.5f}}, {}, {}, 0, 0, false},
        {{{0, 0}, {100, 0}, {100, 40}, {0, 40}}, {{51, 18}, {69, 18}, {69, 33}, {51, 33}}, {}, 0, 0, false},
        {{{0, 0}, {100, 0}, {100, 100}, {0, 100}}, {{25, 48}, {62, 48}, {60, 66}, {50, 80}, {38, 80}, {26, 62}}, {}, 0, 0, false},
        {{{34, 10}, {75, 10}, {75, 46}, {63, 42.5f}, {50, 42.5f}, {48, 50}, {34, 50}}, {{52, 28}, {68, 28}, {68, 42.5f}, {54, 42.5f}}, {}, 0, 0, false},
        {{{58, 6}, {77, 6}, {77, 18}, {58, 18}}, {{60, 22}, {76, 22}, {76, 36}, {62, 36}}, {}, 0, 0, false},
        {{{25, 0}, {60, 0}, {60, 41}, {47, 42.5f}, {46, 50}, {33, 50}, {25, 37}}, {{41, 18}, {54, 18}, {54, 30}, {43, 30}}, {}, 0, 0, false},
    },
    {   // Rosalina (her crown and her eye: both have the dress's blues)
        {{{37, 0}, {50.5f, 0}, {50.5f, 11}, {37, 11}}, {{51, 21}, {56.5f, 21}, {56.5f, 28.5f}, {51, 28.5f}}, {}, 0, 0, false},
        {{{46, 34}, {62, 34}, {62, 46}, {46, 46}}, {}, {}, 0, 0, false},
        {{{64, 4}, {82, 4}, {82, 16}, {64, 16}}, {{77.5f, 30}, {84, 30}, {84, 38}, {77.5f, 38}}, {}, 0, 0, false},
        {{{38, 0}, {55, 0}, {55, 13}, {38, 13}}, {{53, 22.5f}, {60, 22.5f}, {60, 30}, {53, 30}}, {}, 0, 0, false},
        {{{54, 4}, {69, 4}, {69, 14}, {54, 14}}, {{69, 23.6f}, {70.5f, 23}, {72.6f, 24}, {72.7f, 27}, {71, 28.7f}, {68.2f, 28.4f}, {68.1f, 25.5f}}, {}, 0, 0, false},
        {{{39, 40}, {63, 40}, {63, 56.5f}, {39, 56.5f}}, {{50, 84}, {54, 82}, {64, 82}, {69, 85}, {69, 92.5f}, {48, 92.5f}, {48, 86}}, {}, 0, 0, false},
        {{{54, 0}, {72, 0}, {72, 10}, {54, 10}}, {{60.5f, 18.5f}, {68.5f, 18.5f}, {68.5f, 24}, {60.5f, 24}}, {}, 0, 0, false},
        {{}, {{0, 0.1f}, {100, 0}, {100, 100}, {0, 100}}, {}, 0, 0, false},
        {{}, {{74.8f, 50}, {76.5f, 48}, {79.5f, 48}, {80, 52}, {79.5f, 55}, {78, 57.3f}, {74.4f, 57}, {74, 53}}, {}, 0, 0, false},
        {{{36, 0}, {52, 0}, {52, 11}, {36, 11}}, {{52, 20}, {58, 20}, {58, 26.5f}, {52, 26.5f}}, {}, 0, 0, false},
        {{}, {{0, 23}, {100, 23}, {100, 100}, {0, 100}}, {}, 0, 0, false},
        {{{46, 8}, {64, 8}, {64, 18.5f}, {46, 18.5f}}, {{61, 27}, {68, 27}, {68, 43}, {58, 43}}, {}, 0, 0, false},
        {{{45, 11}, {61, 11}, {61, 22}, {45, 22}}, {{60, 29}, {67, 29}, {67, 44}, {58, 44}}, {}, 0, 0, false},
        {{}, {{38, 15}, {46, 15}, {46, 30}, {38, 30}}, {}, 0, 0, false},
    },
    {   // Blue Toad
        {{{10, 5}, {90, 5}, {90, 57}, {10, 57}}, {}, {}, 0, 0, false},
        {{{10, 5}, {90, 5}, {90, 74}, {10, 74}}, {}, {}, 0, 0, false},
        {{{10, 5}, {90, 5}, {90, 62}, {10, 62}}, {}, {}, 0, 0, false},
        {{{10, 5}, {90, 5}, {90, 62}, {10, 62}}, {}, {}, 0, 0, false},
        {{{10, 5}, {90, 5}, {90, 31}, {10, 31}}, {}, {}, 0, 0, false},
        {{{30, 85}, {31, 74}, {38, 67}, {45, 67.5f}, {46, 75}, {41.5f, 84}, {36, 86.5f}}, {}, {}, 0, 0, false},
        {{{78, 57}, {100, 57}, {100, 100}, {54, 100}, {55, 84.5f}, {63, 80}, {74, 79}}, {}, {}, 0, 0, false},
        {{}, {}, {}, 0, 0, false},
        {{}, {{64, 56}, {83, 56}, {83, 69}, {64, 69}}, {}, 0, 0, false},
        {{{10, 5}, {90, 5}, {90, 52}, {10, 52}}, {}, {}, 0, 0, false},
        {{}, {}, {}, 0, 0, false},
    },
    {   // Yellow Toad
        {{{10, 5}, {90, 5}, {90, 57}, {10, 57}}, {}, {}, 0, 0, false},
        {{{10, 5}, {90, 5}, {90, 74}, {10, 74}}, {}, {}, 0, 0, false},
        {{{10, 5}, {90, 5}, {90, 61}, {10, 61}}, {}, {}, 0, 0, false},
        {{{10, 5}, {90, 5}, {90, 62}, {10, 62}}, {}, {}, 0, 0, false},
        {{{10, 5}, {90, 5}, {90, 31}, {10, 31}}, {}, {}, 0, 0, false},
        {{{28, 85}, {29, 77}, {35, 72}, {43.5f, 72}, {43.5f, 79}, {37.5f, 84.5f}, {31, 86}}, {}, {}, 0, 0, false},
        {{{10, 0}, {58, 0}, {58, 25.5f}, {35, 26}, {28, 34}, {10, 37}}, {}, {}, 0, 0, false},
        {{}, {}, {}, 0, 0, false},
        {{}, {{58, 48}, {81, 48}, {81, 58}, {58, 58}}, {}, 0, 0, false},
        {{{10, 5}, {90, 5}, {90, 45}, {10, 45}}, {}, {}, 0, 0, false},
        {{}, {}, {}, 0, 0, false},
    },
};
/// Inside the polygon (its unused last points are 0, 0)?
template <int N> bool inside(const Point (&p)[N], float x, float y) {
    int n = N;
    while (n && p[n - 1].x == 0 && p[n - 1].y == 0) n--;
    bool in = false;
    for (int i = 0, j = n - 1; i < n; j = i++)
        if ((p[i].y > y) != (p[j].y > y) && x < (p[j].x - p[i].x) * (y - p[i].y) / (p[j].y - p[i].y) + p[i].x) in = !in;
    return in;
}
template <int N> constexpr bool none(const Point (&p)[N]) { return p[1].x == 0 && p[1].y == 0; }

// ---- how much of a texel is one of the character's colours, 0..1 ----
/// The cap's and shirt's: Mario's red, Luigi's green. Down to the pale rim round the letter's disc
inline float cloth(int who, Kind kind, Hsv c) {
    if (who == Mario) {
        const float v = kind == Jump ? ramp(c.v, 0.14f, 0.24f) : ramp(c.v, 0.04f, 0.10f);
        const float h = c.h >= 180 ? c.h - 360 : c.h;   // (hair and Goomba browns start at 12, skin at 17)
        return v * band(h, -14, 7, 3) * (kind == Elephant ? ramp(c.s, 0.5f, 0.65f) : ramp(c.s, 0.12f, 0.35f));
    }
    if (kind == Flower) return band(c.h, 95, 115, 5) * ramp(c.s, 0.3f, 0.5f);   // (its leaves are two other greens)
    return ramp(c.v, 0.17f, 0.28f) * band(c.h, 85, 150, 8) * ramp(c.s, 0.12f, 0.35f);   // (the icons' outline is a green black)
}
/// The overalls': Mario's blue, Luigi's navy. Not an elephant's pale skin, nor the gloves' shade. The portrait's cloth shines
inline float overalls(int who, Hsv c, bool portrait) {
    if (who == Mario) return ramp(c.v, 0.06f, 0.14f) * band(c.h, 203, portrait ? 246.f : 232.f, 5) * (portrait ? ramp(c.s, 0.2f, 0.36f) : ramp(c.s, 0.42f, 0.6f));
    if (portrait) return ramp(c.v, 0.06f, 0.14f) * band(c.h, 168, 262, 6) * std::max(ramp(c.s, 0.13f, 0.18f), ramp(c.s, 0.08f, 0.18f) * (1 - ramp(c.v, 0.62f, 0.72f)));
    return ramp(c.v, 0.12f, 0.22f) * band(c.h, 215, 246, 6) * ramp(c.s, 0.32f, 0.44f) * (1 - ramp(c.v, 0.72f, 0.85f));
}
/// The shoes: brown, and their paler soles. Not the buttons, nor hair and skin
inline float shoes(int who, Hsv c, bool portrait) {   // (portrait: only below the waist, where nothing else is brown)
    // The raised sole catches yellow light along the seam, and the leather has pale highlights.
    if (portrait) return ramp(c.v, 0.06f, 0.14f) * band(c.h, 4, 60, 4) * ramp(c.s, 0.15f, 0.3f);
    return ramp(c.v, 0.12f, 0.2f) * band(c.h, 27, 41, 3) * (who == Mario ? ramp(c.s, 0.72f, 0.85f) : ramp(c.s, 0.58f, 0.72f));   // (Luigi's leather is a duller brown)
}
/// A Toad's spots. Not Blue's elephant skin or the cap's shade, nor the orange beside Yellow's
inline float spot(int toad, Hsv c, bool portrait, bool plain, bool amber) {   // (plain: a cap alone, its spots' soft edges too)
    if (toad == 0) return band(c.h, plain ? 212.f : 222.f, 250, 5) * (portrait ? ramp(c.s, 0.16f, 0.3f) : ramp(c.s, 0.25f, 0.4f)) * ramp(c.v, 0.12f, 0.25f);
    return band(c.h, amber ? 43.f : 47.f, plain ? 90.f : 66.f, 4) * (portrait ? ramp(c.s, 0.16f, 0.3f) : ramp(c.s, 0.3f, 0.42f)) * ramp(c.v, 0.15f, 0.3f);
}

/// One texel moved from `own` to `rgb`, its shading kept, by m of 1
inline void paint(uint8_t* p, uint32_t own, int rgb, float m) {
    if (rgb < 0 || m <= 0) return;
    const Hsv from = to_hsv(own >> 16, own >> 8 & 255, own & 255), to = to_hsv(rgb >> 16 & 255, rgb >> 8 & 255, rgb & 255),
              c = to_hsv(p[0], p[1], p[2]);
    const uint32_t out = to_rgb({to.h, remap(c.s, from.s, to.s), remap(c.v, from.v, to.v)});
    for (int k = 0; k < 3; k++) p[k] = (uint8_t)(p[k] + ((int)(out >> (16 - 8 * k) & 255) - p[k]) * m + 0.5f);
}
/// Luigi's lowered glove in his portrait: its creases are the overalls' shine
constexpr Point kLuigiGlove[8] = {{23, 55}, {36, 55}, {36.4f, 57.8f}, {40.3f, 59.6f}, {43.2f, 63.4f}, {43.2f, 67}, {39, 71.5f}, {23, 71.5f}};
/// Shoes, leather and sole, in one colour by m of 1: one curve for both, so the sole stays the lighter of the two and no line
/// shows where a texel is between them
inline void paint_shoe(uint8_t* p, int who, int rgb, float m) {
    if (rgb < 0 || m <= 0) return;
    const Hsv c = to_hsv(p[0], p[1], p[2]), to = to_hsv(rgb >> 16 & 255, rgb >> 8 & 255, rgb & 255);
    const float leather = who == Mario ? 0.51f : 0.40f, v = c.v <= leather ? to.v * c.v / leather : std::min(1.0f, to.v + (c.v - leather) * 0.42f);
    const uint32_t out = to_rgb({to.h, to.s * std::min(1.0f, c.s / 0.8f), v});
    for (int k = 0; k < 3; k++) p[k] = (uint8_t)(p[k] + ((int)(out >> (16 - 8 * k) & 255) - p[k]) * m + 0.5f);
}
constexpr uint32_t kCloth[kPlumbers] = {0xcf1414, 0x2c971a}, kOveralls[kPlumbers] = {0x1044a2, 0x30365c};

/// The white disc a picture's letter is on: the hull of the pale texels round `at`, whatever hides or tilts it. A texel is
/// inside when it is at least `edge` texels in from the hull's sides
constexpr float kRim = -0.35f;   // (the hull goes through texels' middles)
/// How far in from the disc's edge a texel of the cap's colour is letter: the cap's peak cuts a little into the disc
constexpr float inset(int w) { return w == 320 ? 2.2f : w == 300 ? 1.2f : 0.7f; }
struct Disc {
    std::vector<Point> hull;
    Disc(const std::vector<uint8_t>& src, int w, int h, Point at, float radius) {
        const float cx = at.x * w / 100, cy = at.y * h / 100, r = radius * 1.12f * w / 100;
        std::vector<Point> pale;   // (in order of x, then y)
        for (int x = std::max(0, (int)(cx - r)); x <= std::min(w - 1, (int)(cx + r + 1)); x++)
            for (int y = std::max(0, (int)(cy - r)); y <= std::min(h - 1, (int)(cy + r + 1)); y++) {
                const uint8_t* p = &src[4 * ((size_t)y * w + x)];
                const float dx = x + 0.5f - cx, dy = y + 0.5f - cy;
                if (dx * dx + dy * dy <= r * r && to_hsv(p[0], p[1], p[2]).s < 0.2f && std::max({p[0], p[1], p[2]}) > 130) pale.push_back({x + 0.5f, y + 0.5f});
            }
        if (pale.size() < 6) return;
        const auto turn = [](Point a, Point b, Point c) { return (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x); };
        const auto half = [&](auto from, auto to) {
            const size_t base = hull.size();
            for (auto i = from; i != to; ++i) {
                while (hull.size() >= base + 2 && turn(hull[hull.size() - 2], hull.back(), *i) <= 0) hull.pop_back();
                hull.push_back(*i);
            }
            hull.pop_back();
        };
        half(pale.begin(), pale.end()), half(pale.rbegin(), pale.rend());
    }
    bool in(float x, float y, float edge) const {
        if (hull.size() < 3) return false;
        for (size_t i = 0, j = hull.size() - 1; i < hull.size(); j = i++) {
            const float ex = hull[i].x - hull[j].x, ey = hull[i].y - hull[j].y;
            if ((ex * (y - hull[j].y) - ey * (x - hull[j].x)) < edge * std::sqrt(ex * ex + ey * ey)) return false;
        }
        return true;
    }
};

/// Wario's W and Waluigi's turned L, drawn: how much of the texel at (along, down) from the letter's middle they cover.
/// In units of half the letter's width and height
inline float drawn(int who, float along, float down, float texel_x, float texel_y) {
    static constexpr Point w_shape[13] = {{-1, -1}, {-0.62f, -1}, {-0.42f, 0.18f}, {-0.02f, -0.62f}, {0.04f, -0.62f}, {0.42f, 0.18f}, {0.62f, -1}, {1, -1}, {0.68f, 1}, {0.36f, 1}, {0, 0.22f}, {-0.36f, 1}, {-0.68f, 1}};
    static constexpr Point l_shape[6] = {{-0.8f, -1}, {0.8f, -1}, {0.8f, -0.45f}, {-0.2f, -0.45f}, {-0.2f, 1}, {-0.8f, 1}};
    int hit = 0;
    for (int i = 0; i < 16; i++) {
        const float x = along + ((i & 3) - 1.5f) / 4 * texel_x, y = down + ((i >> 2) - 1.5f) / 4 * texel_y;
        hit += who == Mario ? inside(w_shape, x, y) : inside(l_shape, x, y);
    }
    return hit / 16.0f;
}
/// The letter in a disc (percent of the picture) in its new colour and, for a flip, upside down along its own lean. The disc
/// is white around it: a texel becomes white and letter by how much letter is at the place it mirrors
inline void letter(uint8_t* rgba, const std::vector<uint8_t>& src, int w, int h, int who, Point at, float radius, float tilt,
                   const Skin& skin, const Disc* disc) {
    const float cx = at.x * w / 100, cy = at.y * h / 100, r = radius * (disc ? 1.12f : 1) * w / 100;
    const int x0 = std::max(0, (int)(cx - r)), x1 = std::min(w - 1, (int)(cx + r + 1)), y0 = std::max(0, (int)(cy - r)),
              y1 = std::min(h - 1, (int)(cy + r + 1));
    const float a = tilt * 0.01745329f, ux = std::cos(a), uy = std::sin(a);   // (along the letter's foot)
    const auto within = [&](int x, int y) {
        if (disc) {
            const uint8_t* p = &src[4 * ((size_t)y * w + x)];
            return disc->in(x + 0.5f, y + 0.5f, to_hsv(p[0], p[1], p[2]).s < 0.5f ? 0.8f : y + 0.5f > cy ? inset(w) : 0.2f);   // (the peak is below)
        }
        const float dx = x + 0.5f - cx, dy = y + 0.5f - cy;
        return dx * dx + dy * dy <= r * r;
    };
    const auto ink = [&](int x, int y) -> float {
        if (x < x0 || x > x1 || y < y0 || y > y1 || !within(x, y)) return 0;
        const uint8_t* p = &src[4 * ((size_t)y * w + x)];
        const Hsv c = to_hsv(p[0], p[1], p[2]), own = to_hsv(kCloth[who] >> 16, kCloth[who] >> 8 & 255, kCloth[who] & 255);
        return cloth(who, Letter, c) > 0 ? std::min(1.0f, c.s / (own.s * 0.92f)) : 0;
    };
    // (the letter's middle, up and down: what it is turned about)
    float lo = 1e9f, hi = -1e9f, left = 1e9f, right = -1e9f;
    for (int y = y0; y <= y1; y++)
        for (int x = x0; x <= x1; x++)
            if (ink(x, y) > 0.5f) {
                const float dx = x + 0.5f - cx, dy = y + 0.5f - cy, along = dx * ux + dy * uy, down = dy * ux - dx * uy;
                lo = std::min(lo, down), hi = std::max(hi, down), left = std::min(left, along), right = std::max(right, along);
            }
    if (lo > hi) return;
    const float middle = (lo + hi) / 2;
    float mx = cx, my = cy, half_w = 1, half_h = 1;   // (a drawn letter: in the middle of the disc)
    if (disc) {
        float l = 1e9f, r2 = -1e9f, u = 1e9f, d = -1e9f;
        for (const Point& q : disc->hull) {
            const float dx = q.x - cx, dy = q.y - cy, along = dx * ux + dy * uy, down = dy * ux - dx * uy;
            l = std::min(l, along), r2 = std::max(r2, along), u = std::min(u, down), d = std::max(d, down);
        }
        const float a0 = (l + r2) / 2, d0 = (u + d) / 2;
        mx = cx + a0 * ux - d0 * uy, my = cy + a0 * uy + d0 * ux;
        half_w = std::max(1.0f, (r2 - l) / 2 * 0.70f), half_h = std::max(1.0f, (d - u) / 2 * 0.62f);
    }
    // the disc's white, from its own texels
    int white[3] = {0, 0, 0}, n = 0;
    for (int y = y0; y <= y1; y++)
        for (int x = x0; x <= x1; x++) {
            const uint8_t* p = &src[4 * ((size_t)y * w + x)];
            if (!within(x, y) || to_hsv(p[0], p[1], p[2]).s > 0.08f || std::max({p[0], p[1], p[2]}) < 150) continue;
            for (int k = 0; k < 3; k++) white[k] += p[k];
            n++;
        }
    for (int k = 0; k < 3; k++) white[k] = n ? white[k] / n : 240;
    const int rgb = skin.letter >= 0 ? skin.letter : (int)kCloth[who];
    for (int y = y0; y <= y1; y++)
        for (int x = x0; x <= x1; x++) {
            if (!within(x, y)) continue;
            uint8_t* p = rgba + 4 * ((size_t)y * w + x);
            const float was = ink(x, y);
            float now = was;
            if (skin.flip && disc) {   // (a few texels of a leaning letter do not turn over well)
                const float dx = x + 0.5f - mx, dy = y + 0.5f - my;
                now = drawn(who, (dx * ux + dy * uy) / half_w, (dy * ux - dx * uy) / half_h, 1 / half_w, 1 / half_h);
            } else if (skin.flip) {
                const float dx = x + 0.5f - cx, dy = y + 0.5f - cy, along = dx * ux + dy * uy, down = 2 * middle - (dy * ux - dx * uy);
                const float sx = cx + along * ux - down * uy - 0.5f, sy = cy + along * uy + down * ux - 0.5f;
                const int ix = (int)std::floor(sx), iy = (int)std::floor(sy);
                const float fx = sx - ix, fy = sy - iy;
                now = (ink(ix, iy) * (1 - fx) + ink(ix + 1, iy) * fx) * (1 - fy) + (ink(ix, iy + 1) * (1 - fx) + ink(ix + 1, iy + 1) * fx) * fy;
            }
            // (a turned letter's old soft edge is paler than ink() counts: it goes too)
            const uint8_t* o = &src[4 * ((size_t)y * w + x)];
            const Hsv old = to_hsv(o[0], o[1], o[2]);
            const bool ghost = skin.flip && disc && old.s > 0.008f && cloth(who, Letter, {old.h, 1, old.v}) > 0;
            if (was <= 0.02f && now <= 0.02f && !ghost) continue;
            for (int k = 0; k < 3; k++) p[k] = (uint8_t)(white[k] + ((rgb >> (16 - 8 * k) & 255) - white[k]) * now + 0.5f);
        }
}

/// How much a texel of Rosalina's is trim, 0..1: told by how pale it is, not by its hue, as it has a lighter stripe of the
/// dress's. An elephant's skin is between the two; the portrait's shine is as pale as trim, but not as blue; and a dark pale
/// texel is the dress's edge on the outline
inline float rosalina_trim(Hsv c, bool elephant, bool portrait) {
    if (c.h < 155 || c.h > 223 || c.s < 0.1f) return 0;
    return (1 - (elephant ? ramp(c.s, 0.31f, 0.38f) : ramp(c.s, 0.36f, 0.45f))) * ramp(c.v, 0.58f, 0.68f) * (portrait ? ramp(c.h, 190, 198) : 1);
}
/// Rosalina's dress into its pale trim. Her elephant has the dress's colour too, as the game's own has
inline void rosalina(uint8_t* p, Hsv c, Kind kind, bool icon, float t, const Gown& gown) {   // (t: rosalina_trim())
    const float lit = ramp(c.v, 0.08f, 0.18f);
    if (icon) {   // (only the crown above her hair: greys, not the outline's near black)
        const float m = (1 - ramp(c.s, 0.16f, 0.24f)) * ramp(c.v, 0.2f, 0.3f) * (1 - ramp(c.v, 0.9f, 0.97f));
        if (gown.crown < 0) return;
        const uint32_t to = (uint32_t)gown.crown;
        const float light = std::min(1.35f, c.v / 0.5f);
        for (int k = 0; k < 3; k++) p[k] = (uint8_t)(p[k] + (std::min(255.0f, (to >> (16 - 8 * k) & 255) * light) - p[k]) * m + 0.5f);
        return;
    }
    if (kind == AllCap || kind == Flag || kind == GoalFlag)
        return paint(p, kind == AllCap ? 0x5cd8e0 : 0x84ccd0, gown.dress, lit * band(c.h, 95, 205, 5) * ramp(c.s, 0.03f, 0.10f));
    // (past the dress: the crown's jewels, purer and bluer. Not the pale blue greys of the stand's rim and the outline)
    const float m = lit * band(c.h, 160, 219, 4) * ramp(c.s, 0.08f, 0.15f) *
                    (1 - ramp(c.h, 183, 189) * ramp(c.s, 0.72f, 0.8f)) * (1 - ramp(c.h, 194, 198) * (1 - ramp(c.s, 0.15f, 0.20f))) *
                    std::max(ramp(c.s, 0.3f, 0.42f), ramp(c.v, 0.5f, 0.62f));
    if (m <= 0) return;
    uint8_t a[4] = {p[0], p[1], p[2], 0};
    paint(a, c.h > 181 ? 0x7cf0ff : 0x6cd6cc, gown.dress, m);
    if (gown.trim < 0) {
        for (int k = 0; k < 3; k++) p[k] = (uint8_t)(a[k] + (p[k] - a[k]) * t + 0.5f);
        return;
    }
    // (the stripe stays a little lighter, in the trim's own colour)
    const Hsv to = to_hsv(gown.trim >> 16 & 255, gown.trim >> 8 & 255, gown.trim & 255);
    const uint32_t trim = to_rgb({to.h, to.s * std::min(1.0f, 0.72f + 0.28f * c.s / 0.23f), remap(c.v, 0.85f, to.v)});
    for (int k = 0; k < 3; k++) {
        const float b = p[k] + ((int)(trim >> (16 - 8 * k) & 255) - p[k]) * m;
        p[k] = (uint8_t)(a[k] + (b - a[k]) * t + 0.5f);
    }
}
/// Rosalina's portrait: its trim is as white as the underskirt, so it has places, in percent: the hem on both sides of the slit,
/// the collar and the cuffs
inline bool rosalina_portrait_trim(float x, float y) {
    static constexpr Point hem_left[16] = {{21, 85.5f}, {24, 84.4f}, {40, 83.7f}, {47, 82.8f}, {52, 81.4f}, {56, 79.4f}, {58.5f, 76.8f}, {59.9f, 72.5f},
                                           {60.2f, 75}, {59.3f, 78}, {57.2f, 80.7f}, {53.5f, 82.7f}, {49, 84.7f}, {42, 86}, {27, 86.7f}, {21, 89.5f}},
                           hem_right[10] = {{60.6f, 72.5f}, {61.8f, 75.6f}, {63.6f, 78.4f}, {66.4f, 80.7f}, {70.2f, 82.6f}, {71.6f, 85.4f}, {70.8f, 86.4f}, {66.8f, 83.4f}, {63.4f, 80.6f}, {61.2f, 77}},
                           collar[8] = {{42.8f, 38.5f}, {46, 35.2f}, {49.4f, 36.6f}, {54.6f, 37.7f}, {54.6f, 39.4f}, {50, 40.4f}, {45, 40.2f}, {42.8f, 39.5f}},
                           shoulder[4] = {{56, 34.6f}, {58, 34.6f}, {61, 38.2f}, {59.4f, 37.8f}},
                           cuff_left[8] = {{29.5f, 47.3f}, {36, 48.8f}, {36.2f, 57}, {34.8f, 64}, {32, 64}, {29, 60}, {28.4f, 54}, {29.5f, 50}},
                           cuff_right[6] = {{63.4f, 54.4f}, {65.2f, 51.2f}, {70, 52.2f}, {69.6f, 54}, {67.8f, 56.2f}, {65.4f, 57}};
    return inside(hem_left, x, y) || inside(hem_right, x, y) || inside(collar, x, y) || inside(shoulder, x, y) || inside(cuff_left, x, y) || inside(cuff_right, x, y);
}
/// One of its whites in the trim's colour. Not skin, a warm white, nor the dress's cyan beside it
inline void rosalina_white(uint8_t* p, Hsv c, int trim) {
    if (trim < 0) return;
    const float cool = c.s < 0.05f || (c.h > 150 && c.h < 235) ? 1.0f : 0.0f;
    const float m = cool * (1 - ramp(c.s, 0.16f, 0.30f)) * ramp(c.v, 0.42f, 0.62f);
    const Hsv to = to_hsv(trim >> 16 & 255, trim >> 8 & 255, trim & 255);
    const uint32_t out = to_rgb({to.h, to.s, remap(c.v, 0.96f, to.v)});
    for (int k = 0; k < 3; k++) p[k] = (uint8_t)(p[k] + ((int)(out >> (16 - 8 * k) & 255) - p[k]) * m + 0.5f);
}
/// The texels of `rest`, one-texel mixes of an old colour with what is beside it, as the mean of their neighbours that are not
inline void between(uint8_t* rgba, int w, int h, std::vector<uint8_t>& rest) {
    for (int turn = 0; turn < 3; turn++) {
        const std::vector<uint8_t> before = rest;
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++) {
                if (!before[(size_t)y * w + x]) continue;
                int sum[3] = {}, n = 0;
                for (int v = std::max(0, y - 1); v <= std::min(h - 1, y + 1); v++)
                    for (int u = std::max(0, x - 1); u <= std::min(w - 1, x + 1); u++)
                        if (const size_t i = (size_t)v * w + u; !before[i] && rgba[4 * i + 3] > 127) {
                            for (int k = 0; k < 3; k++) sum[k] += rgba[4 * i + k];
                            n++;
                        }
                if (!n) continue;
                for (int k = 0; k < 3; k++) rgba[4 * ((size_t)y * w + x) + k] = (uint8_t)(sum[k] / n);
                rest[(size_t)y * w + x] = 0;
            }
    }
}
/// A princess's power-up outfit: the parts that are her own, its sash, collar, cuffs and hems, and the drill's band. `power` 0
/// fire, 1 bubble, 2 drill. How much of a texel is one: the fire's red on Peach, orange on Daisy, white on Rosalina; the
/// bubble's pink, gold and cyan; the drill's pink, orange and cyan
inline float power_trim(int who, int power, Hsv c, bool pic, float x, float y) {
    const float red = c.h >= 180 ? c.h - 360 : c.h;
    if (who == Peach) return power == 0 ? band(red, -14, 10, 4) * ramp(c.s, 0.35f, 0.6f) * ramp(c.v, 0.1f, 0.25f)
                                        : band(c.h, 314, 353, 5) * ramp(c.s, power == 1 ? 0.18f : 0.26f, power == 1 ? 0.32f : 0.45f) * ramp(c.v, 0.12f, 0.25f);
    if (who == Daisy) {
        // (her hair has the orange: the band of the drill's hat by its place, the rest below her head)
        static constexpr Point hat[8] = {{44, 7}, {50, 8.3f}, {50, 11.5f}, {46, 12.5f}, {41, 17.5f}, {36.5f, 25}, {31, 36.5f}, {26.5f, 35}};
        if (pic && power == 2 && inside(kPoses[Daisy][kDrill].cap, x, y) && !inside(hat, x, y)) return 0;
        return (power == 1 ? band(c.h, 34, 53, 4) : band(c.h, 9, 30, 5)) * ramp(c.s, 0.45f, 0.62f) * ramp(c.v, 0.14f, 0.28f);
    }
    if (power) return band(c.h, 160, 199, 5) * ramp(c.s, 0.14f, 0.3f) * ramp(c.v, 0.2f, 0.35f);
    if (!pic) return (1 - ramp(c.s, 0.02f, 0.045f)) * ramp(c.v, 0.4f, 0.5f);
    static constexpr Point tail[8] = {{6, 84}, {6.5f, 74}, {15, 70}, {31, 70.6f}, {31, 75}, {48.5f, 88}, {48.5f, 92.5f}, {24, 87}},
                           hem[6] = {{61, 84}, {68, 84}, {68.5f, 94}, {60, 95.6f}, {58.5f, 94}, {62, 92.6f}}, collar[4] = {{48.6f, 42.8f}, {57.5f, 43}, {57.5f, 46.6f}, {48.6f, 49}},
                           front[6] = {{53.8f, 49.5f}, {67.5f, 49.5f}, {67.5f, 53}, {62.5f, 52.2f}, {57.6f, 52.2f}, {53.8f, 53.2f}},
                           cuff[7] = {{67.4f, 44}, {72, 40}, {78, 40}, {83, 47}, {83.6f, 56}, {70, 58.5f}, {66.5f, 56}};
    if (!inside(tail, x, y) && !inside(hem, x, y) && !inside(collar, x, y) && !inside(front, x, y) && !inside(cuff, x, y)) return 0;
    return (c.s < 0.05f || (c.h > 190 && c.h < 280) ? 1.0f : 0.0f) * (1 - ramp(c.s, 0.18f, 0.3f)) * ramp(c.v, 0.42f, 0.58f);
}
/// The skin's colour for them: its dress's (a Custom trim's, when chosen), or the other one where that is lost beside the power-up's
/// own dress; -1 when both are
inline int power_colour(int who, int power, const Gown& gown) {
    constexpr uint32_t dress[3] = {0xdcdcdc, 0x9b45b9, 0x4a4a4e};
    const uint32_t beside = power == 0 && who == Rosalina ? 0xc80808 : dress[power];
    const int first = gown.custom && gown.trim >= 0 ? gown.trim : gown.dress, other = first == gown.trim ? gown.dress : gown.trim;
    if (first >= 0 && !alike((uint32_t)first, beside, 90)) return first;
    if (other >= 0 && !alike((uint32_t)other, beside, 60)) return other;
    return gown.custom ? first : -1;
}
/// Peach's, Daisy's and Rosalina's textures
inline void princess(uint8_t* rgba, int w, int h, int who, Kind kind, int pose, const Gown& gown) {
    if (kind == Trim) {
        if (gown.trim < 0) return;
        for (int i = 0; i < w * h; i++)
            for (int k = 0; k < 3; k++) rgba[4 * i + k] = (uint8_t)(gown.trim >> (16 - 8 * k));
        return;
    }
    const Pose& at = kPoses[who][pose];
    const bool pic = kind == Picture, portrait = pic && pose == kPortrait;
    const int powered = pose >= kFire ? pose - kFire : -1;
    std::vector<uint8_t> done;   // (a power-up's own parts: coloured already)
    if (powered >= 0) {
        constexpr uint32_t own[3][3] = {{0xd00a0a, 0xff80b0, 0xe6508c}, {0xf26a30, 0xffbe2c, 0xf26a30}, {0xd6d6d8, 0x6cd6cc, 0x6cd6cc}};
        const int mine = power_colour(who, powered, gown);
        const std::vector<uint8_t> src(rgba, rgba + (size_t)w * h * 4);
        std::vector<uint8_t> rest((size_t)w * h);
        done.assign((size_t)w * h, 0);
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++) {
                const float px = (x + 0.5f) * 100 / w, py = (y + 0.5f) * 100 / h;
                if (pic && (inside(at.face, px, py) || (powered < 2 && !none(at.cap) && inside(at.cap, px, py)))) continue;
                uint8_t* p = rgba + 4 * ((size_t)y * w + x);
                const Hsv c = to_hsv(p[0], p[1], p[2]);
                const float m = power_trim(who, powered, c, pic, px, py);
                done[(size_t)y * w + x] = m >= 0.9f ? 2 : m > 0;
                if (m <= 0 || mine < 0) continue;
                if (who == Rosalina && !powered) {   // (white has no strength of colour to scale: the skin's, as light as it is)
                    const float lit = std::min(1.12f, c.v / (pic ? 0.95f : 0.82f));
                    for (int k = 0; k < 3; k++) p[k] = (uint8_t)(p[k] + (std::min(255.0f, (float)(mine >> (16 - 8 * k) & 255) * lit) - p[k]) * m + 0.5f);
                } else paint(p, who == Rosalina && c.h > 181 ? 0x7cf0ff : own[who - kPlumbers][powered], mine, m);
            }
        for (int y = 0; y < h && mine >= 0; y++)
            for (int x = 0; x < w; x++) {
                const size_t i = (size_t)y * w + x;
                if (done[i] == 2 || (pic && inside(at.face, (x + 0.5f) * 100 / w, (y + 0.5f) * 100 / h))) continue;
                const Hsv c = to_hsv(src[4 * i], src[4 * i + 1], src[4 * i + 2]);
                const float red = c.h >= 180 ? c.h - 360 : c.h;
                const bool pale = who == Rosalina && !powered && pic && c.s < 0.35f && c.v > 0.32f && c.v < 0.88f;   // (the white's edge to the outline)
                if (!pale && (c.s < 0.07f || !(who == Peach ? red > -66 && red < 32 : who == Daisy ? red > -30 && red < 60 : powered && c.h > 140 && c.h < 232))) continue;
                bool beside = false;
                for (int v = std::max(0, y - 1); v <= std::min(h - 1, y + 1); v++)
                    for (int u = std::max(0, x - 1); u <= std::min(w - 1, x + 1); u++) beside |= done[(size_t)v * w + u] == 2;
                rest[i] = beside;
            }
        for (size_t i = 0; i < rest.size(); i++) if (rest[i]) done[i] = 1;
        between(rgba, w, h, rest);
        if (!pic || who == Rosalina) return;   // (her hair and jewels below)
    }
    const Point discs[2] = {kind == Cap ? Point{16, 14} : kind == Flag ? Point{67.8f, 25} : Point{23.8f, 35.6f}, kind == Flag ? Point{65.8f, 74} : Point{76, 66}};
    // (Rosalina's trim: a texel with pale neighbours. The one-texel mix where her dress meets skin or white is as pale, and is dress)
    std::vector<float> trim;
    if (who == Rosalina) {
        const bool elephant = (pic && pose == 4) || kind == Elephant || kind == Hair;
        std::vector<uint8_t> pale((size_t)w * h);
        trim.resize((size_t)w * h);
        for (int i = 0; i < w * h; i++) {
            trim[i] = rosalina_trim(to_hsv(rgba[4 * i], rgba[4 * i + 1], rgba[4 * i + 2]), elephant, portrait);
            pale[i] = trim[i] > 0.5f;
        }
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++) {
                int n = 0, all = 0;
                for (int dy = -1; dy <= 1; dy++)
                    for (int dx = -1; dx <= 1; dx++)
                        if (x + dx >= 0 && x + dx < w && y + dy >= 0 && y + dy < h) all++, n += pale[(size_t)(y + dy) * w + x + dx];
                if (n * 9 < 4 * all) trim[(size_t)y * w + x] = 0;
            }
    }
    const bool emblems = kind == Cap || kind == Flag || kind == GoalFlag;
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++) {
            const float px = (x + 0.5f) * 100 / w, py = (y + 0.5f) * 100 / h;
            if (!done.empty() && done[(size_t)y * w + x]) continue;
            const bool face = pic && inside(at.face, px, py);   // (only hair over it changes)
            bool emblem = false;
            for (int k = 0; emblems && k < (kind == Cap ? 1 : 2); k++)
                emblem |= (px - discs[k].x) * (px - discs[k].x) + (py - discs[k].y) * (py - discs[k].y) <= (kind == Cap ? 15 * 15 : 17.5f * 17.5f);
            if (emblem) continue;
            uint8_t* p = rgba + 4 * ((size_t)y * w + x);
            const Hsv c = to_hsv(p[0], p[1], p[2]);
            if (who == Rosalina) {
                if (portrait && rosalina_portrait_trim(px, py)) {
                    rosalina(p, c, kind, false, 0, gown);
                    rosalina_white(p, c, gown.trim);
                    continue;
                }
                if (pic && pose == 0) {
                    // Below the hem is the stand's blue-grey rim. The slit starts with a pale edge above the trim.
                    if (py > 94) continue;
                    if (px > 52 && px < 56 && py > 76 && py < 81) trim[(size_t)y * w + x] = 0;
                }
                if (!face && !(pic && !none(at.cap) && inside(at.cap, px, py)))
                    rosalina(p, c, kind, pic && pose == kIcon, trim[(size_t)y * w + x], gown);
                continue;
            }
            const float lit = ramp(c.v, 0.10f, 0.22f);
            if (kind == AllCap || kind == Flag || kind == GoalFlag) {
                const float m = ramp(c.s, 0.03f, 0.12f) * (who == Peach ? band(c.h < 180 ? c.h + 360 : c.h, 305, kind == AllCap ? 378.f : 352.f, 5) : band(c.h, 14, 50, 3)) * lit;
                paint(p, who == Peach ? 0xff80b0 : c.h > 40 ? 0xffbe2c : 0xf08018, gown.dress, m);
                continue;
            }
            const bool head = pic && !none(at.cap) && inside(at.cap, px, py), bare = pic && (pose == kIcon || pose == 7);
            // the dress and its darker trim: Peach's two pinks run into each other, Daisy's yellow and orange do not
            if (kind != Metal && !bare && !face && powered < 0) {
                if (who == Peach && !head) {
                    const float m = lit * band(c.h, pic ? 296.f : 312.f, 345.5f, 3) * (portrait ? ramp(c.s, 0.03f, 0.08f) : ramp(c.s, 0.06f, 0.16f)) * (1 - ramp(c.s, 0.82f, 0.9f));
                    if (m > 0) {
                        const float t = pic ? ramp(c.s, 0.46f, 0.58f) : ramp(c.s, 0.54f, 0.64f);
                        uint8_t a[4] = {p[0], p[1], p[2], 0}, b[4] = {p[0], p[1], p[2], 0};
                        paint(a, 0xff80b0, gown.dress, m), paint(b, 0xda4a7a, gown.trim, m);
                        for (int k = 0; k < 3; k++) p[k] = (uint8_t)(a[k] + (b[k] - a[k]) * t + 0.5f);
                        continue;
                    }
                } else if (who == Daisy) {
                    // (between them lie the skirt's shaded folds. On her head only the yellow: her hair is the trim's orange,
                    // and skin is a paler one)
                    const bool hair = head || kind == Hair;
                    const float t = ramp(c.h, 26, 38);
                    const bool low = py > (none(at.face) ? 66 : at.face[0].y + 10);   // (below the crown, whose gold is near the course boards' yellow)
                    const bool shiny = portrait && (t > 0.9f || (py > 43 && py < 89));
                    float m = lit * band(c.h, hair ? (pic && !low ? 44.f : 37.f) : 8.f, 62, 3) * (shiny ? ramp(c.s, 0.24f, 0.38f) : ramp(c.s, 0.3f + 0.16f * (1 - t), 0.44f + 0.16f * (1 - t)));
                    if (c.h > 21 && c.h < 34 && !shiny) m *= ramp(c.s, 0.56f, 0.68f);
                    if (m > 0) {
                        uint8_t a[4] = {p[0], p[1], p[2], 0}, b[4] = {p[0], p[1], p[2], 0};
                        paint(a, 0xf26a30, gown.trim, m), paint(b, 0xffbe2c, gown.dress, m);
                        for (int k = 0; k < 3; k++) p[k] = (uint8_t)(a[k] + (b[k] - a[k]) * t + 0.5f);
                        continue;
                    }
                }
            }
            const bool crown = pose != 4 || (px > 47 && px < 67 && py < 15.5f);   // (an elephant's ears are the crown's gold)
            // hair (Peach's alone changes), crown and jewels: by hue, wherever they are
            if (who == Peach && kind != Metal && kind != Body && kind != Flower && kind != Jump) {
                // (the crown's gold starts where the hair's shade ends: told apart by height on the portrait and icon)
                const bool shade = kind == Hair || (portrait && py > 11) || (pic && pose == kIcon && py > 26) || (pic && !crown);
                const float m = lit * ramp(c.s, 0.3f, 0.48f) * band(c.h, shade ? 28.f : 44.f, 66, 2);
                if (m > 0) {
                    paint(p, 0xf4c80c, gown.hair, m);
                    continue;
                }
            }
            if ((kind != Metal && !pic) || face) continue;
            if (powered >= 0 && who == Peach && !head && (c.h < 60 || c.h > 300)) continue;   // (the fire's hems are no jewel)
            const float full = ramp(c.s, 0.5f, 0.68f) * lit;
            if (who == Peach) {
                if (const float m = full * band(c.h, 186, kind == Metal ? 226.f : 212.f, 3); m > 0) paint(p, 0x28a4f8, gown.gem, m);
                else if (const float j = (kind == Metal || head) * full * band(c.h >= 180 ? c.h - 360 : c.h, -32, 4, 3); j > 0) paint(p, 0xf01468, gown.jewel, j);
                else if (const float g = (kind == Metal || (crown && (head || none(at.cap)))) * full * band(c.h, 27, 41, 2); g > 0) paint(p, 0xd88420, gown.crown, g);
            } else {
                if (const float m = full * band(c.h, 158, 178, 4); m > 0) paint(p, 0x04bc9c, head || kind == Metal ? gown.jewel : gown.gem, m);
            }
        }
}

/// The buttons of the fire and bubble standees
constexpr Point kButtons[kPlumbers][2][2] = {{{{53, 67.3f}, {60.8f, 68.2f}}, {{44.4f, 52.6f}, {56.8f, 58}}}, {{{41.6f, 52.8f}, {53.4f, 59}}, {{46.2f, 63.8f}, {55.6f, 66.8f}}}};
/// Mario's or Luigi's power-up outfits. The cap and shirt stay the power-up's; the overalls, which are the character's red or green
/// in the game, get the skin's own colour (a white one, lost beside the fire's white: its overalls'), the letter and shoes the skin's.
/// A Custom skin's overalls are the colour chosen for them, or the hat's when none is.
/// Wario's buttons are white: yellow ones would be lost on his yellow
inline void power(uint8_t* rgba, int w, int h, int who, Kind kind, int pose, const Skin& skin) {
    const Pose& at = kPoses[who][pose];
    const bool pic = kind == Picture, shod = kind == Power || (pic && pose != kDrill);
    if (skin.cap < 0 && skin.letter < 0 && skin.shoes < 0 && skin.overalls < 0) return;   // (Custom, no colour chosen)
    const Hsv own = to_hsv(skin.cap >> 16 & 255, skin.cap >> 8 & 255, skin.cap & 255);
    const int mine = skin.custom ? (skin.overalls >= 0 ? skin.overalls : skin.cap) : own.s < 0.1f && own.v > 0.8f ? skin.overalls : skin.cap;
    const std::vector<uint8_t> src(rgba, rgba + (size_t)w * h * 4);
    const Point disc = kind == PowerCap ? Point{19, 13.5f} : pic ? at.disc : Point{};
    const float radius = kind == PowerCap ? 12.5f : pic ? at.radius : 0;
    const Disc found = pic && radius > 0 ? Disc(src, w, h, disc, radius) : Disc(src, 0, 0, {}, 0);
    for (int y = 0; y < h && kind != PowerCap; y++)
        for (int x = 0; x < w; x++) {
            const float px = (x + 0.5f) * 100 / w, py = (y + 0.5f) * 100 / h;
            if (pic && inside(at.face, px, py)) continue;
            if (radius > 0 && (px - disc.x) * (px - disc.x) + (py - disc.y) * (py - disc.y) <= radius * radius * 1.4f) continue;
            uint8_t* p = rgba + 4 * ((size_t)y * w + x);
            const Hsv c = to_hsv(p[0], p[1], p[2]);
            bool button = false;
            for (int b = 0; pic && pose < kDrill && b < 2; b++) {
                const Point& q = kButtons[who][pose - kFire][b];
                button |= (px - q.x) * (px - q.x) + (py - q.y) * (py - q.y) < 3.8f * 3.8f;
            }
            const bool white = who == Mario && skin.flip && (pic ? button : true);
            if (const float t = !white ? 0 : pic ? ramp(c.h, 6, 40) * (1 - ramp(c.h, 62, 70)) * ramp(c.s, 0.5f, 0.7f) : band(c.h, 47, 57, 3) * ramp(c.s, 0.72f, 0.8f); t > 0) {
                const float lit = std::min(1.0f, c.v / 0.86f) * 240;
                paint(p, kCloth[who], mine, cloth(who, Body, c));
                for (int k = 0; k < 3; k++) p[k] = (uint8_t)(p[k] + (lit - p[k]) * t + 0.5f);
            } else if (const float a = cloth(who, Body, c); a > 0) paint(p, kCloth[who], mine, a);
            else if (button) continue;   // (its orange edge is no shoe)
            else if (shod && (!pic || py > 45)) paint_shoe(p, who, skin.shoes, shoes(who, c, false));
        }
    if (radius > 0) letter(rgba, src, w, h, who, disc, radius, pic ? at.tilt : 0, skin, pic ? &found : nullptr);
    // (the one-texel mixes of the old red or green with what is beside it, and what the disc's edge kept of the letter: between
    // their new neighbours)
    if (kind == PowerCap || (mine < 0 && skin.letter < 0)) return;
    std::vector<uint8_t> rest((size_t)w * h);
    const auto hue = [&](Hsv c) {   // (towards pink and white; towards the shoes' brown and the buttons' yellow, purer than skin)
        if (who == Mario) return std::max(band(c.h >= 180 ? c.h - 360 : c.h, -48, 9, 4), band(c.h, 0, c.v > 0.7f ? 44.f : 28.f, 2) * ramp(c.s, 0.72f, 0.8f));
        return band(c.h, c.v < 0.5f ? 44.f : 60.f, 178, 3);
    };
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++) {
            const float px = (x + 0.5f) * 100 / w, py = (y + 0.5f) * 100 / h;
            if (pic && inside(at.face, px, py)) continue;
            const size_t i = (size_t)y * w + x;
            const Hsv was = to_hsv(src[4 * i], src[4 * i + 1], src[4 * i + 2]), now = to_hsv(rgba[4 * i], rgba[4 * i + 1], rgba[4 * i + 2]);
            if (was.s < 0.12f || hue(was) <= 0 || cloth(who, Body, was) >= 0.98f) {
                // (inside the disc all of the letter is meant to be gone)
                const bool near_letter = pic && radius > 0 && skin.letter >= 0 && (px - disc.x) * (px - disc.x) + (py - disc.y) * (py - disc.y) <= radius * radius * 1.4f;
                if (!near_letter || was.s < 0.3f || cloth(who, Letter, was) < 0.3f || cloth(who, Letter, now) < 0.3f || std::abs(now.h - was.h) > 4) continue;
                rest[i] = 1;
                continue;
            }
            bool beside = false;
            for (int v = std::max(0, y - 1); v <= std::min(h - 1, y + 1); v++)
                for (int u = std::max(0, x - 1); u <= std::min(w - 1, x + 1); u++) {
                    const uint8_t* q = &src[4 * ((size_t)v * w + u)];
                    beside |= cloth(who, Body, to_hsv(q[0], q[1], q[2])) >= 0.98f;
                }
            rest[i] = beside;
        }
    between(rgba, w, h, rest);
}

/// A whole w x h RGBA8 level recoloured for one skin (a plumber) or spots' colour (a Toad). Alpha is untouched
inline void recolour(uint8_t* rgba, int w, int h, int who, Kind kind, int pose, int chosen, int spots_rgb) {
    if (who < 0 || who >= kWho || w <= 0 || h <= 0 || pose < 0 || pose >= kPoseCount) return;
    const Pose& at = kPoses[who][pose];
    if (who >= kSkinned) {
        const int toad = who - kSkinned;
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++) {
                const float px = (x + 0.5f) * 100 / w, py = (y + 0.5f) * 100 / h;
                if (kind == SpotsJump && py < 62) continue;
                if (kind == Picture && ((!none(at.cap) && !inside(at.cap, px, py)) || inside(at.face, px, py))) continue;
                uint8_t* p = rgba + 4 * ((size_t)y * w + x);
                const Hsv c = to_hsv(p[0], p[1], p[2]);
                // Yellow's HUD spots turn amber at the bottom. Only the two spots are this saturated above the face.
                const bool amber = toad && kind == Picture && pose == kIcon;
                if (amber && py >= 50 && px <= 67) continue;
                paint(p, kSpots[toad], spots_rgb, kind == AllCap ? band(c.h, toad ? 42.f : 215.f, toad ? 68.f : 252.f, 5) * ramp(c.s, 0.03f, 0.12f) : spot(toad, c, kind == Picture && pose == kPortrait, kind == Spots, amber));
            }
        return;
    }
    if (chosen <= 0 || chosen > kSkins[who]) return;
    if (who >= kPlumbers) return princess(rgba, w, h, who, kind, pose, princess_gown(who, chosen));
    const Skin skin = plumber_skin(who, chosen);
    if (kind == PowerCap || kind == Power || kind == Drill || (kind == Picture && pose >= kFire)) return power(rgba, w, h, who, kind, pose, skin);
    Point discs[2] = {};
    float radius = 0, tilt = 0;
    switch (kind) {
    case Cap: discs[0] = {19, 13.5f}, radius = 12.5f; break;
    case Letter: discs[0] = {50, 49}, radius = 47; break;
    case Flag: discs[0] = {67.8f, 22.3f}, discs[1] = {66.6f, 74.6f}, radius = 16.5f; break;
    case GoalFlag: discs[0] = {23.8f, 35.4f}, discs[1] = {75.8f, 66}, radius = 16; break;
    case Picture: discs[0] = at.disc, radius = at.radius, tilt = at.tilt; break;
    default: break;
    }
    const std::vector<uint8_t> src(rgba, rgba + (size_t)w * h * 4);
    const bool portrait = kind == Picture && pose == kPortrait;
    const Disc found = kind == Picture ? Disc(src, w, h, at.disc, at.radius) : Disc(src, 0, 0, {}, 0);
    // (a picture's shoes and the two texels round them, where their soft edge runs into the outline: skin has the edge's colours)
    std::vector<uint8_t> shoe;
    if (kind == Picture && at.overalls && skin.shoes >= 0) {
        std::vector<uint8_t> core((size_t)w * h);
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++) {
                const uint8_t* p = &src[4 * ((size_t)y * w + x)];
                // (the portraits' buttons have the soles' yellow: their shoes by place)
                const float px = (x + 0.5f) * 100 / w, py = (y + 0.5f) * 100 / h;
                const bool here = !portrait || (who == Mario ? (px > 60 && py > 54.5f) || (px < (py > 75 ? 50 : 47) && py > 62) : py > 80);
                core[(size_t)y * w + x] = here && !(!portrait && !none(at.cap) && inside(at.cap, px, py)) && !inside(at.face, (x + 0.5f) * 100 / w, (y + 0.5f) * 100 / h) &&
                                          shoes(who, to_hsv(p[0], p[1], p[2]), portrait) > 0.5f;
            }
        shoe.resize((size_t)w * h);
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++)
                if (core[(size_t)y * w + x]) {
                    // (a patch of shoe, not the few texels where an eyebrow meets the cap or the face)
                    int n = 0;
                    for (int v = std::max(0, y - 2); v <= std::min(h - 1, y + 2); v++)
                        for (int u = std::max(0, x - 2); u <= std::min(w - 1, x + 2); u++) n += core[(size_t)v * w + u];
                    if (n < 11) continue;
                    for (int v = std::max(0, y - 2); v <= std::min(h - 1, y + 2); v++)
                        for (int u = std::max(0, x - 2); u <= std::min(w - 1, x + 2); u++) shoe[(size_t)v * w + u] = 1;
                }
    }
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++) {
            const float px = (x + 0.5f) * 100 / w, py = (y + 0.5f) * 100 / h;
            if (kind == Picture && inside(at.face, px, py)) continue;
            if (kind == Jump && (px - 50) * (px - 50) + (py - 50) * (py - 50) < 17 * 17) continue;   // (the mouth)
            bool lettered = kind == Picture && found.in(x + 0.5f, y + 0.5f, kRim);
            for (const Point& d : discs) lettered |= kind != Picture && radius > 0 && d.x > 0 && (px - d.x) * (px - d.x) + (py - d.y) * (py - d.y) <= radius * radius;
            uint8_t* p = rgba + 4 * ((size_t)y * w + x);
            const Hsv c = to_hsv(p[0], p[1], p[2]);
            // (the disc's outermost texels are its white and the cap mixed, not letter)
            if (lettered && kind == Picture && !found.in(x + 0.5f, y + 0.5f, c.s < 0.5f ? 0.8f : py > at.disc.y ? inset(w) : 0.2f)) lettered = false;
            if (lettered) continue;
            const bool rim = kind == Picture && !lettered && found.in(x + 0.5f, y + 0.5f, -2.2f);
            const bool body = kind == Body || kind == Elephant || kind == Flower || (kind == Picture && at.overalls && !none(at.cap) && !inside(at.cap, px, py));
            float a = rim && cloth(who, Letter, {c.h, 1, c.v}) > 0 ? ramp(c.s, 0.02f, 0.06f) : kind == AllCap ? band(who == Mario && c.h >= 180 ? c.h - 360 : c.h, who == Mario ? -14.f : 80.f, who == Mario ? 14.f : 155.f, 3) * ramp(c.s, 0.03f, 0.12f)
                                           : cloth(who, kind, c);
            // (Mario's raised sleeve and collar: red towards orange where the light falls; no skin there)
            const bool sleeve = portrait && who == Mario && ((px > 61.5f && py > 37 && py < 52) || (px > 51 && px < 61.5f && py > 48 && py < 52));
            if (sleeve) a = std::max(a, band(c.h >= 180 ? c.h - 360 : c.h, -14, 22, 3) * ramp(c.s, 0.5f, 0.65f) * ramp(c.v, 0.1f, 0.2f));
            // The reddish seam of Mario's raised shoe falls in the shirt's hue range.
            if (a > 0 && !(portrait && who == Mario && px > 60 && py > 53.5f)) {
                paint(p, kCloth[who], body ? skin.shirt : skin.cap, a);
            } else if (kind == Body || kind == Elephant || kind == Jump || (kind == Picture && at.overalls)) {
                const float b = portrait && (py < (who == Mario ? 43 : 42) || (who == Luigi && c.v > 0.56f && inside(kLuigiGlove, px, py))) ? 0 : overalls(who, c, portrait);   // (above them: the eyes)
                if (b > 0) paint(p, kOveralls[who], skin.overalls, b);
                else if (kind == Body) paint_shoe(p, who, skin.shoes, shoes(who, c, false));
                else if (!shoe.empty() && shoe[(size_t)y * w + x]) paint_shoe(p, who, skin.shoes, std::max(shoes(who, c, portrait), band(c.h, 4, 48, 4) * ramp(c.s, 0.10f, 0.3f) * ramp(c.v, 0.05f, 0.12f)));
            }
        }
    for (const Point& d : discs)
        if (radius > 0 && d.x > 0) letter(rgba, src, w, h, who, d, radius, tilt, skin, kind == Picture ? &found : nullptr);
}
/// The same with a look() read earlier
inline void recolour(uint8_t* rgba, int w, int h, int who, Kind kind, int pose, uint32_t look) {
    if (look) recolour(rgba, w, h, who, kind, pose, who < kSkinned ? chosen_of(who, look) : 0, who < kSkinned ? -1 : (int)(look & 0xffffff));
}

/// The main colour of a look (cap, dress or spots), and the other one (overalls or trim), -1 the game's own: for what is no texture
/// (host/wonder_palette.c)
inline int colour_of(int who, uint32_t look) {
    if (!look || who < 0 || who >= kWho) return -1;
    return who < kPlumbers ? plumber_skin(who, chosen_of(who, look)).cap : who < kSkinned ? princess_gown(who, chosen_of(who, look)).dress : (int)(look & 0xffffff);
}
inline int second_colour_of(int who, uint32_t look) {
    if (!look || who < 0 || who >= kSkinned) return -1;
    return who < kPlumbers ? plumber_skin(who, chosen_of(who, look)).overalls : princess_gown(who, chosen_of(who, look)).trim;
}
inline int look_colour(int who) { return who >= 0 && who < kWho ? colour_of(who, look(who)) : -1; }
inline int look_second_colour(int who) { return who >= 0 && who < kSkinned ? second_colour_of(who, look(who)) : -1; }

} // namespace outfit_colour
