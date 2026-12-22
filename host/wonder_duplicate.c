/* (Wonder, Switch 2 main ec47e6f8) Duplicate characters' host helpers, called from f_80157060's confirm availability
   result and f_80973400's normal-branch occupancy check (nx2/oot_patches.py, patch_wonder_duplicate_characters). They
   read guest memory only and write nothing: the game's own selection writes follow as before. When a course or the world map
   loads, the game takes repeated characters away again (f_805acd40, f_805adcf0): there the second player's is written back.

   f_80157060 / f_809142a0 layout: actor+0x304 mode byte, +0x2c8 char type (or +0x2cc in mode), +0x2c0 bit 0 block,
   +0x302 bit 0 block, +0x2b0 u16 local owner mask. f_80973400's special/Random branch (char 14, or 0x1f in mode) is
   never hooked; its normal branch only rejects a non-zero mask, after which the game ORs in the new player's bit.
   The selected slot at +0x690+index*0xe0 carries its player index at +0x10 and the focused actor at +0x48; the
   enclosing select screen is at slot-0x690-index*0xe0, whose +0xb14 is the player count and +0xb19 the network-mode
   flag. */
#include "hos.h"
#include "wonder_duplicate.h"
#include "../gpu/vk/vk_api.h"   /* (HOS_OPT_WONDER_DUPLICATE_CHARACTERS) */
#include "../gpu/vk/compat/longshot_env.h"   /* (env_on) */
#include <string.h>

int rx_option(int id, int otherwise);
int hos_wonder_online_now(void);

/* Opt-in local diagnostics (HOS_WONDER_DUPLICATE_DIAG=1): logs only, changes nothing. */
static int wd_dup_diag_on(void) {
    static int on = -1;
    if (on < 0) on = env_on(WONDER_DUPLICATE_DIAG_ENV) ? 1 : 0;
    return on;
}

static int wd_dup_build_ok(void) {
    return !strcmp(hos_main_build_id, WONDER_CHEAT_BUILD_ID);
}

static int wd_dup_gate(void) {
    const int build_ok = wd_dup_build_ok();
    return build_ok && !hos_wonder_online_now() &&
           rx_option(HOS_OPT_WONDER_DUPLICATE_CHARACTERS, 0) != 0;
}

static int wd_dup_actor_ok(Ctx *c, uint64_t actor, uint32_t *character_out, uint32_t *mask_out) {
    if (!actor) return 0;
    const uint32_t mode = (uint32_t)recomp_load8(c, actor + 0x304);
    const uint32_t char_2c8 = (uint32_t)recomp_load32(c, actor + 0x2c8);
    const uint32_t field_2cc = (uint32_t)recomp_load32(c, actor + 0x2cc);
    const uint32_t block_2c0 = (uint32_t)recomp_load8(c, actor + 0x2c0);
    const uint32_t block_302 = (uint32_t)recomp_load8(c, actor + 0x302);
    const uint32_t mask_2b0 = (uint32_t)recomp_load16(c, actor + 0x2b0);
    if (!wonder_duplicate_actor_ok(mode, char_2c8, field_2cc, block_2c0, block_302, mask_2b0)) return 0;
    if (character_out) *character_out = wonder_duplicate_character(mode, char_2c8, field_2cc);
    if (mask_out) *mask_out = mask_2b0;
    return 1;
}

/* The select screen that owns slot +0x690 + index*0xe0, validated by the slot's player index, the screen's player
   count at +0xb14 and the guest range. Returns 0 when the shape is not proven (fail closed). */
static uint64_t wd_dup_screen_from_slot(Ctx *c, uint64_t slot, uint32_t *player_out) {
    if (!slot) return 0;
    const uint32_t player = (uint32_t)recomp_load32(c, slot + 0x10);
    if (player > 3u) return 0;
    const uint64_t back = 0x690ULL + (uint64_t)player * 0xe0ULL;
    if (slot < back) return 0;
    const uint64_t screen = slot - back;
    if (screen < 0x10000ULL) return 0;
    const uint32_t count = (uint32_t)recomp_load32(c, screen + 0xb14);
    if (count < 1u || count > 4u || player >= count) return 0;
    if (player_out) *player_out = player;
    return screen;
}

/* Called immediately after f_80157060's f_809142a0 call (0x80157220/0x80157224). Returns 1 when the character remains
   taken (the original result), or 0 when the duplicate gate allows it. Never alters the game's +0x302 or char-13
   checks that follow. */
uint64_t hos_wonder_duplicate_confirm(Ctx *c, uint64_t taken, uint64_t slot) {
    if (!taken) return 0;
    const int gate = wd_dup_gate();
    int gate_ok = 0, actor_ok = 0;
    uint32_t player = 0, character = 0, mask = 0;
    if (gate) {
        const uint64_t screen = wd_dup_screen_from_slot(c, slot, &player);
        if (screen && recomp_load8(c, screen + 0xb19) == 0) {
            const uint64_t actor = recomp_load64(c, slot + 0x48);
            actor_ok = wd_dup_actor_ok(c, actor, &character, &mask);
            gate_ok = 1;
        }
    }
    const uint64_t result = wonder_duplicate_confirm_result(taken, gate_ok, actor_ok);
    if (result == 0 && wd_dup_diag_on()) {
        static unsigned said;
        if (said++ < 32)
            hos_log("cheat: Duplicate characters confirm char %u player %u mask %#x (offline)",
                    character, player + 1u, mask);
    }
    return result;
}

/* Called in f_80973400's normal branch when the occupancy mask is non-zero. Returns 1 to fall through with the
   existing mask intact so the game's own OR/store keeps every owner's bit. Random's branch is never hooked. */
uint64_t hos_wonder_duplicate_claim(Ctx *c, uint64_t actor, uint64_t player) {
    uint32_t character = 0, mask = 0;
    const int gate = wd_dup_gate();
    int actor_ok = 0;
    if (gate && player <= 3u) actor_ok = wd_dup_actor_ok(c, actor, &character, &mask);
    if (!wonder_duplicate_claim_allowed(gate, actor_ok)) return 0;
    if (wd_dup_diag_on()) {
        static unsigned said;
        if (said++ < 32)
            hos_log("cheat: Duplicate characters claim char %u player %u mask %#x (offline)",
                    character, (uint32_t)player + 1u, mask);
    }
    return 1;
}

/* The characters of the four players at `list` (u32 each), as they are before the game's own pass over them */
void hos_wonder_duplicate_asked(Ctx *c, uint64_t list, uint32_t asked[4]) {
    for (int i = 0; i < 4; i++) asked[i] = list ? (uint32_t)recomp_load32(c, list + 4ULL * i) : 0xffffffffu;
}
/* The pass is over (f_805acd40's and f_805adcf0's return): `count` players play */
void hos_wonder_duplicate_restore(Ctx *c, uint64_t list, const uint32_t asked[4], uint32_t count) {
    if (!list || count < 2u || count > 4u || !wd_dup_gate()) return;
    uint32_t given[4];
    for (int i = 0; i < 4; i++) given[i] = (uint32_t)recomp_load32(c, list + 4ULL * i);
    for (uint32_t n = 1; n < count; n++) {
        if (!wonder_duplicate_keep(asked, given, count, n)) continue;
        recomp_store32(c, list + 4ULL * n, asked[n]);
        static unsigned said;   /* (said without the diagnostics too: a report's log shows whether the pick was kept) */
        if (said++ < 16) hos_log("cheat: Duplicate characters: P%u keeps character %u (the game gave %u)", n + 1u, asked[n], given[n]);
        given[n] = asked[n];
    }
}
/* f_80837e00, the select screen opened again: whether a slot's character that an earlier slot has too may stay (else Random) */
int hos_wonder_duplicate_reopen(void) { return wd_dup_gate(); }

/* Read-only diagnostic in f_803653c0's per-player timer writes: the 14-entry per-character array is at base, and a
   second local player of the same character writes 300 over a cell that is already 300 in the same update. */
void hos_wonder_duplicate_timer_note(Ctx *c, uint64_t base, uint32_t character) {
    if (!wd_dup_diag_on() || !base || !wd_dup_gate()) return;
    const uint64_t slot = base + (character < 0x0eu ? (uint64_t)character * 4u : 0u);
    if ((uint32_t)recomp_load32(c, slot) != 300u) return;
    static unsigned said;
    if (said++ < 16)
        hos_log("cheat: Duplicate characters timer entry char %u already 300: local players share it", character);
}
