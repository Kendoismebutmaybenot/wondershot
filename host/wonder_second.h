/* (Wonder) Several local players of one character (Duplicate characters): which of them has another look. Apart from the
   guest (host/wonder_second.c), so tests/test_wonder_second_player.py runs it. */
#ifndef WONDER_SECOND_H
#define WONDER_SECOND_H
#include <stdint.h>
#include <string.h>

enum { WS_PLAYERS = 12 };   /* (the game's PlayerNo) */
#define WS_NOBODY 0xffffffffu

/* Every character has other looks (gpu/vk/outfit_colour.h duplicate_look and duplicate_yoshi) but Toadette and Nabbit */
static inline int ws_has_look(uint32_t character) { return character <= 12u && character != 6u && character != 7u; }

/* How many players before player n, in the players' order, have its character: 1 the second one, to 3 the fourth, 0 the
   first. `character` holds WS_NOBODY for who is not playing */
static inline int ws_second(const uint32_t character[WS_PLAYERS], uint32_t n) {
    if (n >= WS_PLAYERS || !ws_has_look(character[n])) return 0;
    int before = 0;
    for (uint32_t i = 0; i < n; i++) before += character[i] == character[n];
    return before < 3 ? before : 3;
}

/* A character's place in HOS_OPT_WONDER_LOOK_COLOUR's order, -1 none. The game has Yellow Toad before Blue, and Rosalina last */
static inline int ws_look_of(uint32_t character) {
    static const signed char who[13] = {0, 1, 2, 3, 6, 5, -1, -1, 7, 8, 9, 10, 4};
    return character < 13u ? who[character] : -1;
}
/* A transformation's material value is its character's colour (what scripts/wonder_material_colours.py changes in the files) */
static inline int ws_coloured(const char *material, const char *value) {
    if (strncmp(value, "const_color", 11) || !value[11] || value[12]) return 0;
    const char n = value[11];
    if (strstr(material, "SlimeEyeBodyMat")) return n == '4';
    if (strstr(material, "SlimeBodyMat")) return n == '6' || n == '7';
    if (strstr(material, "Ghost")) return n == '2' || n == '3' || n == '5';
    if (!strncmp(material, "PlayerBlockSinkMat", 18) || !strcmp(material, "YoshiBlockSinkFaceMat") ||
        !strcmp(material, "MarioBlockSinkHeadMat") || !strcmp(material, "LuigiBlockSinkHeadMat")) return n == '0';
    return 0;
}
/* How much of a block's value is still its character's: it runs to one orange red all blocks share, which stays */
static inline float ws_block_share(const float v[3]) {
    const float r = v[0] > 1.0f ? (v[0] > 1.35f ? v[0] - 1.35f : 0.0f) : 1.0f - v[0];
    const float g = v[1] > 0.07f ? v[1] - 0.07f : 0.0f, b = v[2] > 0.06f ? v[2] - 0.06f : 0.0f;
    const float away = r + g + b;
    return away <= 0.05f ? 0.0f : away >= 0.3f ? 1.0f : (away - 0.05f) / 0.25f;
}
#endif
