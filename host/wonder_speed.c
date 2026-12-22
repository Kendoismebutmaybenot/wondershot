/* (Wonder, Switch 2 main ec47e6f8) Super Speed's host helper, called once at f_815aa9d0's L_815aac40 target load
   (nx2/oot_patches.py, patch_wonder_super_speed). It reads guest memory only and returns either the original float bits or
   the same signed target multiplied once by the Speed row's factor; it writes no guest memory, timers, acceleration, limits or other values.
   It runs only with the option on, the verified build, offline local play with every active player local, a validated
   local player slot, normal ground/slope action or an ordinary jump or fall, and zero other-movement contribution. */
#include "hos.h"
#include "wonder_speed.h"
#include "wonder_air.h"
#include "../gpu/vk/vk_api.h"   /* (HOS_OPT_WONDER_DOUBLE_SPEED) */
#include "../gpu/vk/compat/longshot_env.h"   /* (env_on) */
#include <string.h>

int rx_option(int id, int otherwise);
int hos_wonder_online_now(void);

/* Opt-in local diagnostics (HOS_WONDER_SUPER_SPEED_DIAG=1): logs only, changes nothing. */
static int ws_diag_on(void) {
    static int on = -1;
    if (on < 0) on = env_on(WONDER_SUPER_SPEED_DIAG_ENV) ? 1 : 0;
    return on;
}

static int ws_build_ok(void) {
    return !strcmp(hos_main_build_id, WONDER_CHEAT_BUILD_ID);
}

/* The player manager: [[global 83b22fa0]+0x50] (f_800b39f0 builds the holder pointer from 83b22fa0 and f_800b3a20
   returns *(holder+0x50)). */
static uint64_t ws_manager(Ctx *c, uint64_t manager_global) {
    if (!manager_global) return 0;
    const uint64_t holder = recomp_load64(c, manager_global);
    return holder ? recomp_load64(c, holder + 0x50) : 0;
}

/* A real local human player, proven from the game's own checks:
   - actor at action+0x40, component list actor+0x210, count actor+0x208;
   - input component slot 0x21 (FUN_800b3b50; needs count >= 0x22) and PlayerComponent slot 0x24 (f_800f0480; needs
     count >= 0x25) both present; both carry PlayerNo at +0xc8;
   - PlayerNo is 0..11 with bit 7 clear (FUN_800b3ae0 rejects bit 7 of input component+0xc8); the input and
     PlayerComponent numbers agree;
   - manager+0x1088[PlayerNo] != 0 is the game's local-player flag (FUN_800b3ae0 / FUN_800b3a60; cleared by 80823ab0
     and set only by 805e63e4 for PlayerNo < the local player-count setting).
   Every active player is local: manager+0x1808 counts the active local flags (incremented at 805e63e4, decremented at
   80823ab0); it must be 1..4 and equal manager+0x1804 (the count of valid PlayerNo handles in manager+0x280 recomputed
   each update at 801ff4e0), the 12 flags must be binary and sum to that count, and no non-local player registration
   slot in manager+0x780 may have its +0x60 byte set (805e63e4 sets it for PlayerNo >= the local count). Fail closed on
   any unproven/inconsistent state. */
static int ws_local_slot(Ctx *c, uint64_t action, uint64_t manager_global, uint32_t *slot_out) {
    if (!action) return 0;
    const uint64_t actor = recomp_load64(c, action + 0x40);
    if (!actor) return 0;
    const uint64_t list = recomp_load64(c, actor + 0x210);
    const uint32_t count = (uint32_t)recomp_load32(c, actor + 0x208);
    if (!list || count <= 0x24u || count > 0x100u) return 0;
    const uint64_t input = recomp_load64(c, list + 0x21 * 8);
    const uint64_t player = recomp_load64(c, list + 0x24 * 8);
    if (!input || !player) return 0;
    const uint32_t input_no = (uint32_t)recomp_load32(c, input + 0xc8);
    const uint32_t player_no = (uint32_t)recomp_load32(c, player + 0xc8);
    if (!wonder_speed_player_slot_ok(input_no) || input_no != player_no) return 0;
    const uint64_t manager = ws_manager(c, manager_global);
    if (!manager) return 0;
    if (recomp_load32(c, manager + 0x1088 + (uint64_t)input_no * 4) != 1u) return 0;
    const uint32_t local_count = (uint32_t)recomp_load32(c, manager + 0x1808);
    if (!wonder_speed_local_count_ok(local_count)) return 0;
    if ((uint32_t)recomp_load32(c, manager + 0x1804) != local_count) return 0;
    uint32_t flags = 0;
    for (uint32_t i = 0; i < 12u; i++) {
        const uint32_t flag = (uint32_t)recomp_load32(c, manager + 0x1088 + (uint64_t)i * 4);
        if (flag > 1u) return 0;
        flags += flag;
        if (recomp_load8(c, manager + 0x780 + (uint64_t)i * 0x68 + 0x60) != 0) return 0;
    }
    if (flags != local_count) return 0;
    *slot_out = input_no;
    return 1;
}

/* action+0x38 is a tagged pointer to the current action id; f_801661b0 folds 0x33/0x34 into w26's bit 0. */
static int ws_action_id(Ctx *c, uint64_t action, uint32_t *out) {
    const uint64_t tagged = recomp_load64(c, action + 0x38);
    const uint64_t ptr = tagged & ~3ULL;
    if (!ptr) return 0;
    *out = (uint32_t)recomp_load32(c, ptr);
    return 1;
}

/* f_80dec5c0: PlayerComponent+0xa28 is non-null and its +0x344 byte is zero in the ordinary movement path; a set byte
   takes PlayerMove's separate speed override (PlayerComponent+0xde8). f_802b6df0 returns actor component slot 0x4f
   (offset 0x278) when count >= 0x50; PlayerMove routes +0x4b == 1 to its f_815ab550 special path. Reject either. */
static int ws_special_override(Ctx *c, uint64_t action) {
    const uint64_t actor = recomp_load64(c, action + 0x40);
    const uint64_t list = actor ? recomp_load64(c, actor + 0x210) : 0;
    const uint64_t player = list ? recomp_load64(c, list + 0x24 * 8) : 0;
    if (!player || !list) return 1;
    const uint64_t special = recomp_load64(c, player + 0xa28);
    if (!special || recomp_load8(c, special + 0x344) != 0) return 1;
    const uint32_t count = (uint32_t)recomp_load32(c, actor + 0x208);
    const uint64_t slot4f = count >= 0x50u ? recomp_load64(c, list + 0x278) : recomp_load64(c, list);
    if (slot4f && recomp_load8(c, slot4f + 0x4b) == 1) return 1;
    return 0;
}

static int32_t ws_surface_state(Ctx *c, uint64_t action) {
    const uint64_t actor = recomp_load64(c, action + 0x40);
    const uint64_t list = actor ? recomp_load64(c, actor + 0x210) : 0;
    const uint64_t player = list ? recomp_load64(c, list + 0x24 * 8) : 0;
    if (!player) return -1;
    return (int32_t)recomp_load32(c, player + 0x11e8);
}

/* What the last target of each local player's move was (f_815ab070 limits that same speed next, on the same thread) */
static uint64_t ws_scaled[12];
static struct { float now, target; } ws_air[12];   /* (and the speed then and the game's own target, in the air; 0 on the ground) */

static float ws_float(uint32_t bits) {
    float f;
    memcpy(&f, &bits, sizeof f);
    return f;
}
/* (diagnostics) Every call off the ground and for a second after, and each change of what decides; at most 6000 lines */
static int ws_diag_said;   /* the step and the limit of the same move are to be told too */
static void ws_diag_target(int local_ok, uint32_t slot, uint32_t w26, int air, int32_t state, uint32_t action_id, int special,
                           int scale, uint32_t prior, uint32_t target, uint32_t other) {
    static uint32_t last[13];
    static unsigned after[13], lines;
    const uint32_t at = local_ok && slot < 12u ? slot : 12u;
    const uint32_t now = 0x80000000u | (w26 & 1u) | (uint32_t)air << 1 | (uint32_t)special << 2 | (uint32_t)scale << 3 |
                         ((uint32_t)state & 0xffu) << 4 | (action_id & 0xffffu) << 12;
    if (!(w26 & 1u) || now != last[at]) after[at] = 60;
    last[at] = now;
    ws_diag_said = after[at] && lines < 6000;
    if (!ws_diag_said) return;
    after[at]--, lines++;
    hos_log("cheat: Super Speed P%u local %d w26 %#x air %d state %d action %#x special %d scaled %d: now %.4f target %.4f other %.4f",
            slot + 1u, local_ok, w26, air, state, action_id, special, scale, ws_float(prior), ws_float(target), ws_float(other));
}

/* Called only at f_815aa9d0 L_815aac40 after its s2 target load (0x815aac50), before the fcmp at 0x815aac54. */
uint32_t hos_wonder_super_speed_target(Ctx *c, uint64_t action, uint32_t w26, uint32_t other_bits,
                                       uint32_t prior_bits, uint32_t target_bits, uint64_t manager_global) {
    const int build_ok = ws_build_ok();
    const int option_on = build_ok && rx_option(HOS_OPT_WONDER_DOUBLE_SPEED, 0) != 0;
    const int offline = option_on && !hos_wonder_online_now();
    uint32_t slot = 0;
    const int local_ok = offline && ws_local_slot(c, action, manager_global, &slot);
    uint32_t action_id = 0;
    const int action_ok = local_ok && ws_action_id(c, action, &action_id);
    const int special = action_ok ? ws_special_override(c, action) : 1;
    const int32_t state = action_ok ? ws_surface_state(c, action) : -1;
    const int air = action_ok && !(w26 & 1u) && wonder_air_state(c, action, manager_global - 0x83b22fa0ULL) != 0;
    if (action_ok) ws_scaled[slot] = 0;
    const int scale = wonder_speed_should_scale(build_ok, option_on, offline, action_ok, w26,
                                                action_id, other_bits, state, special, air);
    if (offline && ws_diag_on())
        ws_diag_target(local_ok, slot, w26, air, state, action_id, special, scale, prior_bits, target_bits, other_bits);
    if (!scale) {
        static unsigned told;   /* (what a report's log shows when a jump is not faster) */
        if (action_ok && !(w26 & 1u) && told < 12) {
            float o;
            memcpy(&o, &other_bits, sizeof o);
            told++, hos_log("cheat: Super Speed left P%u in the air as it is: air state %d, action %#x, other %.3f, special %d", slot + 1u, air,
                            action_id, o, special);
        }
        return target_bits;
    }
    ws_scaled[slot] = action;
    ws_air[slot].now = air ? ws_float(prior_bits) : 0, ws_air[slot].target = air ? ws_float(target_bits) : 0;
    const uint32_t scaled = wonder_speed_scale_target_bits(target_bits, wonder_speed_factor(rx_option(HOS_OPT_WONDER_SPEED_FACTOR, 0)));
    return scaled;
}

/* The last target of this action's player was made faster: by how much; 1 when it was not */
static float ws_faster(Ctx *c, uint64_t action, uint64_t manager_global, uint32_t *whose) {
    if (!action || !rx_option(HOS_OPT_WONDER_DOUBLE_SPEED, 0) || !ws_build_ok() || hos_wonder_online_now()) return 1.0f;
    uint32_t slot = 0;
    if (!ws_local_slot(c, action, manager_global, &slot) || ws_scaled[slot] != action) return 1.0f;
    if (whose) *whose = slot;
    return wonder_speed_factor(rx_option(HOS_OPT_WONDER_SPEED_FACTOR, 0));
}
/* f_815aa9d0 right after its target: how much the speed may change this step, towards the target from either side. `held`: the
   game lets the player change none for now (its timer, PlayerComponent+0x218) */
uint32_t hos_wonder_super_speed_step(Ctx *c, uint64_t action, uint32_t step_bits, uint32_t held, uint64_t manager_global) {
    uint32_t slot = 0, own = step_bits;
    const float factor = ws_faster(c, action, manager_global, &slot);
    if (factor > 1.0f && !(held & 1u)) {
        const float raised = wonder_speed_air_step(ws_float(step_bits), ws_air[slot].now, ws_air[slot].target, factor);
        memcpy(&own, &raised, sizeof own);
    }
    const uint32_t step = wonder_speed_scale_target_bits(own, factor);
    if (ws_diag_said && ws_diag_on()) hos_log("cheat: Super Speed step %.4f -> %.4f", ws_float(step_bits), ws_float(step));
    return step;
}
/* f_815ab070 L_815ab168: the most the speed may be, either way, where it has such a limit (in the air) */
uint32_t hos_wonder_super_speed_limit(Ctx *c, uint64_t action, uint32_t limit_bits, uint64_t manager_global) {
    const uint32_t limit = wonder_speed_scale_target_bits(limit_bits, ws_faster(c, action, manager_global, 0));
    if (ws_diag_said && ws_diag_on()) hos_log("cheat: Super Speed limit %.4f -> %.4f", ws_float(limit_bits), ws_float(limit));
    return limit;
}
