/* (Wonder, Switch 2 main ec47e6f8) Duplicate characters: the selection rules apart from guest memory
   (host/wonder_duplicate.c), so tests/test_wonder_duplicate_characters.py can run them. The lift sites are f_80157060's
   confirm availability result (f_809142a0 at 0x80157220/0x80157224) and f_80973400's normal-branch occupancy rejection
   (0x80973454-0x80973458). Only characters 0..12 with neither the +0x2c0 nor +0x302 block may share an actor; Random
   (14) and the mode-specific 0x1f placeholder keep their own branches. */
#ifndef WONDER_DUPLICATE_H
#define WONDER_DUPLICATE_H
#include <stdint.h>

#ifndef WONDER_CHEAT_BUILD_ID
#define WONDER_CHEAT_BUILD_ID "ec47e6f8846d2a7b6892e2682845c7255f7117ae"
#endif

#define WONDER_DUPLICATE_DIAG_ENV "HOS_WONDER_DUPLICATE_DIAG"
#define WONDER_DUPLICATE_LAST_PLAYABLE 12u   /* 12: Rosalina; 13 has a guard of its own in f_80157060 */

/* f_809142a0 / f_80973400: special/Random when +0x304 != 0 uses +0x2cc == 0x1f, else +0x2c8 == 0xe. */
static inline int wonder_duplicate_special(uint32_t mode, uint32_t char_2c8, uint32_t field_2cc) {
    return mode ? field_2cc == 0x1fu : char_2c8 == 0x0eu;
}

/* The selected character type in the game's own mode-dependent field. */
static inline uint32_t wonder_duplicate_character(uint32_t mode, uint32_t char_2c8, uint32_t field_2cc) {
    return mode ? field_2cc : char_2c8;
}

/* Normal playable character 0..12, neither block bit set, and an existing local owner (mask non-zero). */
static inline int wonder_duplicate_actor_ok(uint32_t mode, uint32_t char_2c8, uint32_t field_2cc,
                                            uint32_t block_2c0, uint32_t block_302, uint32_t mask_2b0) {
    if (wonder_duplicate_special(mode, char_2c8, field_2cc)) return 0;
    if (wonder_duplicate_character(mode, char_2c8, field_2cc) > WONDER_DUPLICATE_LAST_PLAYABLE) return 0;
    if (block_2c0 & 1u) return 0;
    if (block_302 & 1u) return 0;
    return mask_2b0 != 0u;
}

/* Verified build, option on, offline Local Wireless/online lockout clear, and not the select screen's +0xb19 mode. */
static inline int wonder_duplicate_gate_ok(int build_ok, int option_on, int offline, int network_mode) {
    return build_ok && option_on && offline && !network_mode;
}

/* Confirm filter: leave an available actor available; override only a taken actor when the gate and actor allow it. */
static inline uint64_t wonder_duplicate_confirm_result(uint64_t taken, int gate_ok, int actor_ok) {
    if (!taken) return 0;
    return (gate_ok && actor_ok) ? 0 : 1;
}

/* Claim filter: allow the normal branch to fall through with its existing mask. Never called on the Random branch. */
static inline int wonder_duplicate_claim_allowed(int gate_ok, int actor_ok) {
    return gate_ok && actor_ok;
}

/* The game's own pass over the players' characters when a course or the world map loads (f_805acd40, f_805adcf0) gives a second
   player of one character the first free one (Mario). `asked` is what the players had before it and `given` after: whether player
   n gets theirs back. Only one an earlier player asked for too and was let keep: a course's own restrictions stay */
static inline int wonder_duplicate_keep(const uint32_t asked[4], const uint32_t given[4], uint32_t count, uint32_t n) {
    if (n >= 4u || n >= count || given[n] == asked[n] || asked[n] > WONDER_DUPLICATE_LAST_PLAYABLE) return 0;
    for (uint32_t i = 0; i < n; i++)
        if (asked[i] == asked[n] && given[i] == asked[i]) return 1;
    return 0;
}

#endif
