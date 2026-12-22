/* (Wonder, Switch 2 main ec47e6f8) The Cheats tab's gameplay cheats, in the game. The lifted code calls these
   (nx2/oot_patches.py, patch_wonder_player_damage / patch_wonder_cheats); what to do with a hit is host/wonder_damage.h's.
   Nothing is written to the save: the tracked state is here, per player, and gone with the process. Behavior reference
   only: SuperWonders by vfjoo888 and BelmanteGu (MIT), independently implemented for the Switch 2 layout.

   The game's layout used here: a damage component's actor at +0x10; its health at +0x38 (s16); the pending hit's cost at
   +0x90 (s16), attack's attribute +0x94, reaction +0x9c, death type +0xa0, table switch +0xa8. An actor's components at +0x210 (count +0x208):
   input 0x21 (+0xcc u32 input slot), PlayerComponent 0x24, damage reaction 0x2b. PlayerComponent: player number +0xc8,
   character type +0xd0. The player manager ([[global 83b22fa0]+0x50]) keeps a death flag per player number at +0xf68,
   two bytes each, the active player count at +0x1808 and the non-zero local-human flag per PlayerNo at +0x1088
   (f_800b3a60). 99 Lives reads the rest manager through the chain starting at global 83b2fff8 (+0x40, +8, +8, +0,
   +0x118, +0x18), where player n's count is at +0x26c+4n, copy at +0x29c+4n and mirrors at +n*0x30 (+0x20), and
   maintains the matching lives property root slot (key 0x7940dc77 in the container at global 83bb5f48). Moon Jump
   reads the actor input component (+0xcc input slot) through global 83b24ef8 (+0x30, then slot index, buttons at +0x1980
   bit 4), and requests velocity in the movement's air state (wonder_air.h).

   A power-up reaches a player as a message from the item: the sender is the item actor's id (+0x388), and the
   message's byte +0x59 is the item's IsEnableItemStock. An item's AI node leads to its context ([[node+8]+8]), which has
   the actor's name at +0x138 (the actor itself does not) and the actor at +0x1f0. The
   player's two receivers of it write the reserve only when that byte is set. So they are where it heals: the pickup that
   heals has the byte cleared first. */
#include "hos.h"
#include "wonder_damage.h"
#include "wonder_air.h"
#include "../gpu/vk/vk_api.h"   /* (HOS_OPT_WONDER_*) */
#include <windows.h>
#include <stdlib.h>
#include <string.h>

int rx_option(int id, int otherwise);
int hos_wonder_online_now(void);   /* (host/nn_vi.c) */
extern volatile uint64_t hos_step_info_addr;   /* (host/mkw_glue.c: the frame's step) */

static SRWLOCK wd_lock = SRWLOCK_INIT;
static WdPlayer wd_players[WD_PLAYERS];
static volatile int wd_dirty;   /* (some state may be left: clear it when the cheat goes off) */

static int wd_verified_build(void) {
    return !strcmp(hos_main_build_id, WONDER_CHEAT_BUILD_ID);
}

/* The added cheats require the verified main module, an enabled option, and no Local Wireless/online lockout. */
static int wd_new_cheat_on(int option) {
    return wd_verified_build() && !hos_wonder_online_now() && rx_option(option, 0) != 0;
}

/* Opt-in local diagnostics (HOS_WONDER_CHEAT_DIAG=1): no save or game files are touched. */
static int wd_diag_on(void) {
    static int on = -1;
    if (on < 0) {
        const char *e = getenv("HOS_WONDER_CHEAT_DIAG");
        on = e && *e && strcmp(e, "0") != 0 && strcmp(e, "false") != 0 && strcmp(e, "off") != 0;
    }
    return on;
}

static int wd_mode(void) {
    /* (never while online play is active, whatever the menu holds) */
    const int mode = hos_wonder_online_now() ? WD_OFF : rx_option(HOS_OPT_WONDER_PLAYER_DAMAGE, WD_OFF);
    if (mode == WD_ONE_HIT || wd_multi(mode)) return mode;
    if (wd_dirty) {
        AcquireSRWLockExclusive(&wd_lock);
        memset(wd_players, 0, sizeof wd_players);
        wd_dirty = 0;
        ReleaseSRWLockExclusive(&wd_lock);
    }
    return WD_OFF;
}

/* Clear only this file's tracking state when Local Wireless/online entry disables the cheats. Never writes guest
   player state or a save. */
void hos_wonder_cheats_clear(void) {
    AcquireSRWLockExclusive(&wd_lock);
    memset(wd_players, 0, sizeof wd_players);
    wd_dirty = 0;
    ReleaseSRWLockExclusive(&wd_lock);
}

/* The player this damage component belongs to (any character, PlayerNo 0..11), or -1 if the component shape is not
   the validated PlayerComponent/damage reaction layout. */
static int wd_owner_any(Ctx *c, uint64_t component, uint32_t *skin) {
    const uint64_t actor = component ? recomp_load64(c, component + 0x10) : 0;
    const uint64_t list = actor ? recomp_load64(c, actor + 0x210) : 0;
    if (!list || recomp_load32(c, actor + 0x208) <= 0x2b || recomp_load64(c, list + 0x2b * 8) != component) return -1;
    const uint64_t player = recomp_load64(c, list + 0x24 * 8);
    if (!player || player == actor || player == component) return -1;
    const uint32_t number = (uint32_t)recomp_load32(c, player + 0xc8);
    *skin = (uint32_t)recomp_load32(c, player + 0xd0);
    return number < WD_PLAYERS ? (int)number : -1;
}

/* The Yoshi or Nabbit this damage component belongs to: its player number, or -1 */
static int wd_owner(Ctx *c, uint64_t component, int *who, uint32_t *skin) {
    const int number = wd_owner_any(c, component, skin);
    if (number < 0) return -1;
    *who = wd_character(*skin);
    return *who ? number : -1;
}

/* The player manager ([[global 83b22fa0]+0x50]); +0x1808 is the active player count and the 12 ints at +0x1088 are
   the local-human flag per PlayerNo (f_800b3a60). f_800b1700 uses the same local flag and f_800b18e0(rest, PlayerNo)
   to synchronise each local player's UI. */
static uint64_t wd_manager(Ctx *c, uint64_t manager_global, int *player_count) {
    const uint64_t holder = manager_global ? recomp_load64(c, manager_global) : 0;
    const uint64_t manager = holder ? recomp_load64(c, holder + 0x50) : 0;
    if (player_count) *player_count = manager ? (int)recomp_load32(c, manager + 0x1808) : 0;
    return manager;
}

static int wd_local_player(Ctx *c, uint64_t manager, uint32_t player_no) {
    if (!manager || player_no >= WD_PLAYERS) return 0;
    return recomp_load32(c, manager + 0x1088 + (uint64_t)player_no * 4) != 0;
}

/* Offline (already required by wd_new_cheat_on), 1..4 active players, and every active player has the local flag. */
static int wd_local_session(Ctx *c, uint64_t manager_global, uint64_t *manager_out) {
    int count = 0;
    const uint64_t manager = wd_manager(c, manager_global, &count);
    if (!manager || count < 1 || count > 4) return 0;
    unsigned local = 0;
    for (uint32_t i = 0; i < WD_PLAYERS; i++)
        if (wd_local_player(c, manager, i)) local++;
    if ((int)local != count) return 0;
    if (manager_out) *manager_out = manager;
    return 1;
}

/* The actor's validated PlayerComponent belongs to a real local human player (any PlayerNo, any character). */
static int wd_actor_local_player(Ctx *c, uint64_t actor, uint64_t manager_global, uint32_t *skin,
                                 uint32_t *player_no) {
    if (!actor) return 0;
    const uint64_t list = recomp_load64(c, actor + 0x210);
    if (!list || recomp_load32(c, actor + 0x208) <= 0x24) return 0;
    const uint64_t player = recomp_load64(c, list + 0x24 * 8);
    if (!player || player == actor) return 0;
    const uint32_t number = (uint32_t)recomp_load32(c, player + 0xc8);
    if (number >= WD_PLAYERS) return 0;
    uint64_t manager = 0;
    if (!wd_local_session(c, manager_global, &manager) || !wd_local_player(c, manager, number)) return 0;
    if (skin) *skin = (uint32_t)recomp_load32(c, player + 0xd0);
    if (player_no) *player_no = number;
    return 1;
}

/* Rest manager chain from f_803b04f0: global 83b2fff8 then +0x40, +8, +8, +0, +0x118, +0x18, null guarded. */
static uint64_t wd_rest_manager(Ctx *c, uint64_t rest_global) {
    if (!rest_global) return 0;
    uint64_t p = recomp_load64(c, rest_global);
    static const uint32_t offsets[] = {0x40, 8, 8, 0, 0x118, 0x18};
    for (unsigned i = 0; i < sizeof offsets / sizeof offsets[0]; i++) {
        if (!p) return 0;
        p = recomp_load64(c, p + offsets[i]);
    }
    return p;
}

/* The lives property is key 0x7940dc77, one slot per PlayerNo, in the property container at global 0x83bb5f48. Its
   array records are 0x40 bytes each with a u32 length/limit at +0x20 and a u32 values pointer at +0x28; the container's
   hash entries are {u32 key, u32 record} at +0x140, bucket count at +0x14c, record base at +0x138 and limit at +0x130. The scalar fallback
   table mirrors that at +0xe0/+0xec/+0xd8/+0xd0 with 0x28-byte records and the value at +0x1c. (f_803b07a0 / f_829f70e0) */
#define WD_LIVES_KEY 0x7940dc77u

static uint64_t wd_lives_property_slot(Ctx *c, uint64_t container_global, uint32_t index) {
    if (!container_global || index >= WD_PLAYERS) return 0;
    const uint64_t container = recomp_load64(c, container_global);
    if (!container) return 0;
    uint64_t entries = recomp_load64(c, container + 0x140);
    uint32_t buckets = (uint32_t)recomp_load32(c, container + 0x14c);
    if (entries && buckets) {
        uint32_t slot = WD_LIVES_KEY % buckets;
        for (uint32_t n = 0; n < buckets; n++) {
            const uint64_t entry = entries + (uint64_t)slot * 8;
            const uint32_t key = (uint32_t)recomp_load32(c, entry);
            if (key == WD_LIVES_KEY) {
                uint32_t rec = (uint32_t)recomp_load32(c, entry + 4);
                if (rec >= (uint32_t)recomp_load32(c, container + 0x130)) rec = 0;
                const uint64_t base = recomp_load64(c, container + 0x138);
                if (!base) return 0;
                const uint64_t record = base + (uint64_t)rec * 0x40;
                const uint64_t values = recomp_load64(c, record + 0x28);
                if (!values || (uint32_t)recomp_load32(c, record + 0x20) <= index) return 0;
                return values + (uint64_t)index * 4;
            }
            if (!key) break;
            if (++slot == buckets) slot = 0;
        }
    }
    if (index != 0) return 0;
    entries = recomp_load64(c, container + 0xe0);
    buckets = (uint32_t)recomp_load32(c, container + 0xec);
    if (entries && buckets) {
        uint32_t slot = WD_LIVES_KEY % buckets;
        for (uint32_t n = 0; n < buckets; n++) {
            const uint64_t entry = entries + (uint64_t)slot * 8;
            const uint32_t key = (uint32_t)recomp_load32(c, entry);
            if (key == WD_LIVES_KEY) {
                uint32_t rec = (uint32_t)recomp_load32(c, entry + 4);
                if (rec >= (uint32_t)recomp_load32(c, container + 0xd0)) rec = 0;
                const uint64_t base = recomp_load64(c, container + 0xd8);
                if (!base) return 0;
                return base + (uint64_t)rec * 0x28 + 0x1c;
            }
            if (!key) break;
            if (++slot == buckets) slot = 0;
        }
    }
    return 0;
}

/* 99 Lives: on each local player's PlayerComponent calc, offline and all-local only, maintain that player's entry in
   the 12-entry story lives array (rest+0x26c+player*4), its rest copy (rest+0x29c+player*4), both per-player mirrors
   (rest+player*0x30 and +0x20) and the matching property-root slot in 0..98 to 99. Other player slots, Rest Battle's
   counter, neighboring fields and saves are untouched. */
void hos_wonder_lives_tick(Ctx *c, uint64_t component, uint64_t manager_global, uint64_t rest_global,
                           uint64_t container_global) {
    if (!wd_new_cheat_on(HOS_OPT_WONDER_LIVES) || !component) return;
    const uint32_t player_no = (uint32_t)recomp_load32(c, component + 0xc8);
    if (player_no >= WD_PLAYERS) return;
    uint64_t manager = 0;
    if (!wd_local_session(c, manager_global, &manager) || !wd_local_player(c, manager, player_no)) return;
    const uint64_t rest = wd_rest_manager(c, rest_global);
    if (!rest) return;
    const uint64_t root = wd_lives_property_slot(c, container_global, player_no);
    if (!root) return;
    const uint64_t record = rest + (uint64_t)player_no * 0x30;
    const uint32_t count = (uint32_t)recomp_load32(c, rest + 0x26c + (uint64_t)player_no * 4);
    const uint32_t copy = (uint32_t)recomp_load32(c, rest + 0x29c + (uint64_t)player_no * 4);
    const uint32_t mirror = (uint32_t)recomp_load32(c, record);
    const uint32_t mirror2 = (uint32_t)recomp_load32(c, record + 0x20);
    const uint32_t root_value = (uint32_t)recomp_load32(c, root);
    int changed = 0;
    if ((int32_t)count >= 0 && (int32_t)count <= 98) recomp_store32(c, rest + 0x26c + (uint64_t)player_no * 4, 99), changed = 1;
    if ((int32_t)copy >= 0 && (int32_t)copy <= 98) recomp_store32(c, rest + 0x29c + (uint64_t)player_no * 4, 99), changed = 1;
    if ((int32_t)mirror >= 0 && (int32_t)mirror <= 98) recomp_store32(c, record, 99), changed = 1;
    if ((int32_t)mirror2 >= 0 && (int32_t)mirror2 <= 98) recomp_store32(c, record + 0x20, 99), changed = 1;
    if ((int32_t)root_value >= 0 && (int32_t)root_value <= 98) recomp_store32(c, root, 99), changed = 1;
    static unsigned said;
    if (changed && wd_diag_on() && said++ < 32)
        hos_log("cheat: 99 Lives P%u story %d copy %d mirrors %d/%d root %d -> 99 (local offline)",
                player_no + 1, (int32_t)count, (int32_t)copy, (int32_t)mirror, (int32_t)mirror2, (int32_t)root_value);
}

/* Called at the entry of the generic property setter f_829f70e0: keep every local player's lives slot at 99, before the
   game's own writer (f_81094cc0, life deltas, checkpoint/load) can enqueue a lower value. Other slots, keys and non-local
   players pass unchanged. */
uint32_t hos_wonder_lives_property_set(Ctx *c, uint64_t container, uint32_t value, uint32_t key, int32_t index,
                                       uint64_t manager_global) {
    if (!container || key != WD_LIVES_KEY || index < 0 || index >= WD_PLAYERS) return value;
    if (!wd_new_cheat_on(HOS_OPT_WONDER_LIVES)) return value;
    uint64_t manager = 0;
    if (!wd_local_session(c, manager_global, &manager) || !wd_local_player(c, manager, (uint32_t)index)) return value;
    const int32_t v = (int32_t)value;
    if (v < 0 || v > 98) return value;
    static unsigned said;
    if (wd_diag_on() && said++ < 8)
        hos_log("cheat: 99 Lives P%d property %d -> 99 (local offline)", index + 1, v);
    return 99;
}

/* With a power-up an enemy's hit costs nothing and has a reaction (shrink); without one it costs the only health there is and has
   a death type instead (seen in the game: cost 1, reaction 1, death 1). Of the deaths only an enemy's fall and an electric
   shock are held back: a pit, being crushed, lava, poison, the time and all others stay, as living on there leads nowhere. */
static int wd_invincible_hit_ok(int health, int attribute, const WdHit *hit) {
    if (health <= 0 || hit->damage < 0 || attribute == WD_BY_CRUSH || attribute == WD_BY_PIT) return 0;
    if (hit->death != -1) return hit->damage >= health && (hit->death == WD_DIE_FALL || hit->death == WD_DIE_ELECTRIC);
    if (hit->damage >= health || (hit->damage == 0 && hit->transition != -1)) return 0;
    return hit->reaction == WD_KNOCKBACK_SMALL || hit->reaction == WD_SHRINK || hit->reaction == WD_ELECTRIC;
}

/* Invincibility: before the original damage hit callbacks, for any real local player of any character in an offline
   all-local session, swallow only ordinary verified hits with wd_hit's swallow metadata. No star flag, timer or
   other player state. */
void hos_wonder_invincible_hit(Ctx *c, uint64_t component, uint64_t manager_global) {
    if (!wd_new_cheat_on(HOS_OPT_WONDER_INVINCIBLE) || !component) return;
    uint32_t skin = 0;
    const int player_no = wd_owner_any(c, component, &skin);
    if (player_no < 0) return;
    (void)skin;
    uint64_t manager = 0;
    if (!wd_local_session(c, manager_global, &manager) || !wd_local_player(c, manager, (uint32_t)player_no)) return;
    const int health = (int16_t)recomp_load16(c, component + 0x38);
    const WdHit hit = {(int16_t)recomp_load16(c, component + 0x90), (int)recomp_load32(c, component + 0x9c),
                       (int)recomp_load32(c, component + 0xa0), (int)recomp_load32(c, component + 0xa8)};
    const int attribute = (int)recomp_load32(c, component + 0x94);
    if (!wd_invincible_hit_ok(health, attribute, &hit)) {
        static unsigned rejected;
        if (wd_diag_on() && (hit.damage || hit.reaction > WD_IGNORE) && rejected++ < 32)
            hos_log("cheat: Invincibility passed P%d attack %d cost %d reaction %d death %d table %d health %d",
                    player_no + 1, attribute, hit.damage, hit.reaction, hit.death, hit.transition, health);
        return;
    }
    recomp_store16(c, component + 0x90, 0);
    recomp_store32(c, component + 0x9c, WD_IGNORE);
    recomp_store32(c, component + 0xa0, (uint32_t)-1);
    recomp_store32(c, component + 0xa8, (uint32_t)-1);
    static unsigned said;
    if (wd_diag_on() && said++ < 32)
        hos_log("cheat: Invincibility swallowed P%d attack %d cost %d reaction %d death %d health %d",
                player_no + 1, attribute, hit.damage, hit.reaction, hit.death, health);
}

/* The actual configured Jump held, as f_800b3c10(actor, 4) reads it: f_800b3b50 gets actor input component 0x21,
   f_800b3c50 passes its +0xcc u32 index to f_800b3c70(_DAT_83b24ef8, index), which selects arr[index] at +0x30 (index
   > 0xb and -1 fall back to slot 0), then buttons at slot+0x1980 bit 4. Each actor has its own input component and
   index, so one player's held Jump never selects another player's input state. */
static int wd_jump_held(Ctx *c, uint64_t actor, uint64_t input_global) {
    if (!actor || !input_global) return 0;
    const uint64_t list = recomp_load64(c, actor + 0x210);
    if (!list || recomp_load32(c, actor + 0x208) <= 0x21) return 0;
    const uint64_t input = recomp_load64(c, list + 0x21 * 8);
    if (!input) return 0;
    uint32_t index = (uint32_t)recomp_load32(c, input + 0xcc);
    if (index >= WD_PLAYERS) index = 0;   /* f_800b3c70 clamps >0xb and -1 to slot 0 */
    uint64_t p = recomp_load64(c, input_global);
    if (!p) return 0;
    p = recomp_load64(c, p + 0x30);
    if (!p) return 0;
    p = recomp_load64(c, p + (uint64_t)index * 8);
    if (!p) return 0;
    return ((uint32_t)recomp_load32(c, p + 0x1980) & (1u << 4)) != 0;
}

/* Moon Jump: called at the completions of PlayerJumpAction's update (f_815a8780 cleanup L_815a8850 and f_815a8a50
   common exit L_815a8ce4) and at the start of PlayerMove's (f_815aa490), which also runs when a fall began without a jump.
   While that local player's own configured Jump is held in the air in an offline all-local session, request velocity 22 in
   the movement's air state (wonder_air.h), as the game's own jump does; f_80b45c70 takes it that step. Otherwise leave the
   state untouched. Normal step integration remains in charge. */
void hos_wonder_moon_jump_tick(Ctx *c, uint64_t node, uint64_t manager_global, uint64_t input_global) {
    if (!wd_new_cheat_on(HOS_OPT_WONDER_MOON_JUMP) || !node) return;
    const uint64_t state = wonder_air_state(c, node, manager_global - 0x83b22fa0ULL);
    if (!state) return;
    const uint64_t actor = recomp_load64(c, recomp_load64(c, recomp_load64(c, node + 8) + 8) + 0x1f0);
    uint32_t skin = 0, player_no = 0;
    if (!wd_actor_local_player(c, actor, manager_global, &skin, &player_no)) return;
    (void)skin;
    if (!wd_jump_held(c, actor, input_global)) return;
    const float v = 22.0f;
    uint32_t bits;
    memcpy(&bits, &v, sizeof bits);
    recomp_store32(c, state + 0x44, bits);
    recomp_store8(c, state + 0x65, 1);
    static unsigned said;
    if (wd_diag_on() && (said < 8 || said % 60 == 0))
        hos_log("cheat: Moon Jump P%u state %#llx velocity 22 (lift %u)", player_no + 1,
                (unsigned long long)state, said);
    said++;
}

static float wd_step(Ctx *c) {
    const uint64_t at = hos_step_info_addr;
    const uint32_t bits = at ? (uint32_t)recomp_load32(c, at) : 0;
    float step = 1.0f;
    if (bits) memcpy(&step, &bits, 4);
    return step > 0.0f && step <= 4.0f ? step : 1.0f;
}

void hos_wonder_damage_tick(Ctx *c, uint64_t component, uint64_t manager_global) {
    const int mode = wd_mode();
    int who, n;
    uint32_t skin;
    if (mode == WD_OFF || (n = wd_owner(c, component, &who, &skin)) < 0) return;
    const uint64_t holder = recomp_load64(c, manager_global);
    const uint64_t manager = holder ? recomp_load64(c, holder + 0x50) : 0;
    const int dead = manager ? (int)recomp_load8(c, manager + 0xf68 + 2 * (uint64_t)n) & 1 : 0;
    const int health = (int16_t)recomp_load16(c, component + 0x38);
    AcquireSRWLockExclusive(&wd_lock);
    const int was_hurt = wd_players[n].hurt;
    if (wd_tick(&wd_players[n], mode, component, dead, health, wd_step(c)) && was_hurt)
        hos_log("damage: player %d died: full again", n + 1);
    wd_players[n].skin = skin;
    wd_players[n].seen_ns = health > 0 ? (uint64_t)hos_now_ns() : 0;
    wd_dirty = 1;
    ReleaseSRWLockExclusive(&wd_lock);
}

void hos_wonder_damage_hit(Ctx *c, uint64_t component) {
    const int mode = wd_mode();
    int who, n;
    uint32_t skin;
    if (mode == WD_OFF || (n = wd_owner(c, component, &who, &skin)) < 0) return;
    WdHit hit = {(int16_t)recomp_load16(c, component + 0x90), (int)recomp_load32(c, component + 0x9c),
                 (int)recomp_load32(c, component + 0xa0), (int)recomp_load32(c, component + 0xa8)};
    const WdHit was = hit;
    const int health = (int16_t)recomp_load16(c, component + 0x38);
    AcquireSRWLockExclusive(&wd_lock);
    /* The immediate hit path can be the first callback on a replacement component. */
    wd_bind(&wd_players[n], component);
    const WdResult result = wd_hit(&wd_players[n], mode, who, health, &hit);
    const int hits_lost = wd_players[n].hurt;
    wd_players[n].skin = skin;
    wd_players[n].seen_ns = health > 0 && result != WD_KILL ? (uint64_t)hos_now_ns() : 0;
    wd_dirty = 1;
    ReleaseSRWLockExclusive(&wd_lock);
    if (result != WD_UNTOUCHED) {
        recomp_store16(c, component + 0x90, (uint16_t)hit.damage);
        recomp_store32(c, component + 0x9c, (uint32_t)hit.reaction);
        recomp_store32(c, component + 0xa0, (uint32_t)hit.death);
        recomp_store32(c, component + 0xa8, (uint32_t)hit.transition);
    }
    /* (every hit the game applies to them, counted or not: a test run's log tells which kinds arrive. An empty request,
       cost 0 and no reaction, is not one) */
    static volatile LONG said;
    if (result != WD_SWALLOWED && (was.damage > 0 || was.reaction > WD_IGNORE) && InterlockedIncrement(&said) <= 400)
        hos_log("damage: player %d (%s) cost %d reaction %d death %d table %d health %d, mode %d, skin %u, hits lost %d: %s", n + 1,
                who == WD_YOSHI ? "Yoshi" : "Nabbit", was.damage, was.reaction, was.death, was.transition, health, mode, skin, hits_lost,
                result == WD_KILL ? "lethal" : result == WD_HURT ? "hurt" : "the game's");
}

void hos_wonder_damage_reset(Ctx *c, uint64_t component) {
    (void)c;
    if (!wd_dirty) return;
    AcquireSRWLockExclusive(&wd_lock);
    for (int n = 0; n < WD_PLAYERS; n++)
        if (wd_players[n].component == component) wd_clear(&wd_players[n]);
    ReleaseSRWLockExclusive(&wd_lock);
}

/* The renderer only decorates exact gameplay albedos. They can be shared by players of the same colour, so do not
   decorate that shared texture when a healthy local player also uses it. Old slots expire when their actor stops updating. */
uint32_t hos_wonder_bandages(void) {
    const int mode = wd_mode();
    if (!wd_multi(mode) || !wd_dirty) return 0;
    const uint64_t now = (uint64_t)hos_now_ns();
    uint32_t injured = 0, clear = 0;
    AcquireSRWLockExclusive(&wd_lock);
    for (unsigned i = 0; i < WD_PLAYERS; ++i) {
        const WdPlayer *p = &wd_players[i];
        if (p->skin < 7 || p->skin > 11 || !p->seen_ns || now - p->seen_ns > 1000000000ULL) continue;
        const uint32_t bit = 1u << (p->skin - 7);
        if (p->hurt && p->mode == mode) injured |= bit;
        else clear |= bit;
    }
    ReleaseSRWLockExclusive(&wd_lock);
    return injured & ~clear;
}

/* The standard power-ups' actors (the Koopa fights' copies included). Not the Super Star or the 1-Up. */
static int wd_power_up(const char *name) {
    if (!strcmp(name, "ItemKinoko") || !strcmp(name, "ItemKinokoKoopaJr")) return WD_MUSHROOM;
    static const char *const names[] = {"ItemFireFlower", "ItemElephantSuit",
                                        "ItemElephantSuitKoopa", "ItemKoopalingsElephantSuit", "ItemDrillSuit",
                                        "ItemAwaFlower", "ItemAwaFlowerKoopa", "ItemFlowerPlayerFlower",
                                        "ItemKoopalingsFlowerPot"};
    for (unsigned i = 0; i < sizeof names / sizeof *names; i++)
        if (!strcmp(name, names[i])) return WD_POWER_UP;
    return 0;
}

/* A bubble, which is how the reserve lets an item out, is an actor of its own. What it holds is the form the message
   gives (+0x20): the forms the item nodes give for the same power-ups as the names above (mushroom 1). */
static int wd_bubbled_power_up(const char *name, uint32_t form) {
    if (strcmp(name, "ItemBalloon")) return WD_NO_ITEM;
    if (form == 1) return WD_MUSHROOM;
    return form == 2 || form == 3 || form == 4 || form == 6 || form == 9 ? WD_POWER_UP : WD_NO_ITEM;
}

/* The items that sent that message lately: it holds no name, only who sent it */
enum { WD_SENDS = 32 };
static struct { uint32_t id; char name[40]; } wd_sends[WD_SENDS];
static unsigned wd_next_send;

static uint64_t wd_context(Ctx *c, uint64_t node) {
    const uint64_t ai = node ? recomp_load64(c, node + 8) : 0;
    return ai ? recomp_load64(c, ai + 8) : 0;
}

/* A newly recorded checkpoint pass (SetRetryPointPassInfo).
   Its AI inputs are PlayerNo at +0x20 and PlayerCharaType at +0x28;
   the low two bits on both input pointers are engine tags. */
void hos_wonder_checkpoint(Ctx *c, uint64_t node) {
    const int mode = wd_mode();
    if (!wd_multi(mode) || !node) return;
    const uint64_t player_no = recomp_load64(c, node + 0x20) & ~3ULL;
    const uint64_t char_type = recomp_load64(c, node + 0x28) & ~3ULL;
    if (!player_no || !char_type) return;
    const uint32_t n = (uint32_t)recomp_load32(c, player_no) & 0xff;
    if (n >= WD_PLAYERS || !wd_character((uint32_t)recomp_load32(c, char_type))) return;
    AcquireSRWLockExclusive(&wd_lock);
    const int healed = wd_checkpoint_heal(&wd_players[n], mode);
    if (healed) wd_dirty = 1;
    ReleaseSRWLockExclusive(&wd_lock);
    hos_log("damage: player %u reached a checkpoint: %s", n + 1,
            healed ? "healed" : "no healing");
}

/* An item's node about to send it (both of the nodes that do) */
void hos_wonder_item_send(Ctx *c, uint64_t node) {
    if (!wd_multi(wd_mode())) return;
    const uint64_t context = wd_context(c, node);
    const uint64_t at = context ? recomp_load64(c, context + 0x138) : 0;
    const uint64_t actor = context ? recomp_load64(c, context + 0x1f0) : 0;
    if (!at || !actor) return;
    const uint32_t id = (uint32_t)recomp_load32(c, actor + 0x388);
    AcquireSRWLockExclusive(&wd_lock);
    unsigned i = 0;
    while (i < WD_SENDS && wd_sends[i].id != id) i++;
    if (i == WD_SENDS) i = wd_next_send++ % WD_SENDS;
    wd_sends[i].id = id;
    strncpy(wd_sends[i].name, (const char *)GP(at), sizeof wd_sends[i].name - 1);
    ReleaseSRWLockExclusive(&wd_lock);
}

/* A player's receiver has the message, before it looks at the reserve. A second receiver of the same one finds the player
   already healed by this item and the byte already clear. */
static void wd_receive(Ctx *c, uint64_t actor, uint32_t sender, uint64_t message) {
    const int mode = wd_mode();
    if (!wd_multi(mode) || !actor || !message) return;
    const uint64_t list = recomp_load64(c, actor + 0x210);
    if (!list || recomp_load32(c, actor + 0x208) <= 0x24) return;
    const uint64_t player = recomp_load64(c, list + 0x24 * 8);
    if (!player) return;
    const uint32_t n = (uint32_t)recomp_load32(c, player + 0xc8);
    const int who = wd_character((uint32_t)recomp_load32(c, player + 0xd0));
    if (n >= WD_PLAYERS || !who) return;
    const uint32_t form = (uint32_t)recomp_load32(c, message + 0x20);
    uint8_t stock = (uint8_t)recomp_load8(c, message + 0x59);
    char name[sizeof wd_sends[0].name] = "";
    AcquireSRWLockExclusive(&wd_lock);
    for (unsigned i = 0; i < WD_SENDS; i++)
        if (wd_sends[i].id == sender) memcpy(name, wd_sends[i].name, sizeof name);
    const int was_hurt = wd_players[n].hurt;
    int item = wd_power_up(name);
    if (item == WD_NO_ITEM) item = wd_bubbled_power_up(name, form);
    const int healed = wd_pickup(&wd_players[n], mode, who, item, &stock);
    ReleaseSRWLockExclusive(&wd_lock);
    if (healed) recomp_store8(c, message + 0x59, stock);
    if (was_hurt && name[0])
        hos_log("damage: player %u got %s: %s", n + 1, name, healed ? "healed, not kept in reserve" : "no healing");
}

/* The player's item AI node: its actor is [[[node+8]+8]+0x1f0] */
void hos_wonder_pickup_node(Ctx *c, uint64_t node, uint32_t sender, uint64_t message) {
    if (!wd_multi(wd_mode())) return;
    const uint64_t context = wd_context(c, node);
    wd_receive(c, context ? recomp_load64(c, context + 0x1f0) : 0, sender, message);
}

/* The player state that only stocks what it gets: its actor at +0x10; the envelope's sender at +0, message at +0x10 */
void hos_wonder_pickup_state(Ctx *c, uint64_t state, uint64_t envelope) {
    if (!wd_multi(wd_mode())) return;
    wd_receive(c, recomp_load64(c, state + 0x10), (uint32_t)recomp_load32(c, envelope), recomp_load64(c, envelope + 0x10));
}
