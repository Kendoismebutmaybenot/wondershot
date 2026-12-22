/* (Wonder, Switch 2 main ec47e6f8) Super Speed: the decision and single target scaling, apart from guest memory
   (host/wonder_speed.c), so tests/test_wonder_super_speed.py can run them. The lift site is f_815aa9d0's signed speed
   target load at L_815aac40 (0x815aac50); that float is made the chosen number of times what it is, once, before the game's own
   compare/accel/clamp, and so is the step the speed may change by (s3), or the higher speed took as much longer to reach.
   In the air (wonder_air.h) the same, and with it the air's own limit, which f_815ab070 may put on the speed right after.
   The host checks the option, the verified build id, offline play, a validated local player slot, all players local,
   the current normal ground/slope action or an ordinary jump or fall, and no other movement contribution. */
#ifndef WONDER_SPEED_H
#define WONDER_SPEED_H
#include <stdint.h>
#include <string.h>

#ifndef WONDER_CHEAT_BUILD_ID
#define WONDER_CHEAT_BUILD_ID "ec47e6f8846d2a7b6892e2682845c7255f7117ae"
#endif

#define WONDER_SUPER_SPEED_DIAG_ENV "HOS_WONDER_SUPER_SPEED_DIAG"
/* The Speed row: how many times the normal speed */
#define WONDER_SUPER_SPEED_LEAST 2
#define WONDER_SUPER_SPEED_MOST 10
static inline float wonder_speed_factor(int chosen) {
    return (float)(chosen < WONDER_SUPER_SPEED_LEAST ? WONDER_SUPER_SPEED_LEAST : chosen > WONDER_SUPER_SPEED_MOST ? WONDER_SUPER_SPEED_MOST : chosen);
}

/* f_801661b0's special action-id values folded into w26 by f_815aa9d0 (0x815aaa5c..0x815aaa80). */
static inline int wonder_speed_action_id_ok(uint32_t id) { return id != 0x33u && id != 0x34u; }

/* s0 (f_815aa9d0's other contribution at L_815aac40): zero in ordinary walking/running; nonzero means another
   contribution (knockback/forced/scripted/etc.) is present. This is a structural zero, never a speed comparison. */
static inline int wonder_speed_other_zero(uint32_t bits) { return (bits & 0x7fffffffu) == 0; }

/* PlayerComponent+0x11e8's normal ground and slope values selected by f_815aa9d0; 2 is the slope-ratio path, while
   4/5 and unverified states stay out. */
static inline int wonder_speed_surface_ok(int32_t state) { return state == 0 || state == 2; }

/* PlayerComponent+0xc8 / input component+0xc8 PlayerNo: 12 entries (0..11), indexed by manager+0x1088 and the
   manager+0x280 player-handle table. Values with bit 7 set or >= 12 are not local player numbers. */
static inline int wonder_speed_player_slot_ok(uint32_t slot) { return slot < 12u; }

/* manager+0x1808 counts the active local players (the set entries of manager+0x1088). Local play is 1..4 players. */
static inline int wonder_speed_local_count_ok(uint32_t count) { return count >= 1u && count <= 4u; }

/* Do not turn a non-finite target into NaN/Inf; every finite target, signed either way, is multiplied exactly once. */
static inline uint32_t wonder_speed_scale_target_bits(uint32_t bits, float factor) {
    if ((bits & 0x7f800000u) == 0x7f800000u) return bits;
    float value;
    memcpy(&value, &bits, sizeof value);
    value *= factor;
    memcpy(&bits, &value, sizeof bits);
    return bits;
}

/* In the air the game's own step is nothing from its normal top speed on, as there is no more to reach: a jump from standing would
   stay at that speed. The step from there to the faster target instead (the game's own are 0.3 from standing, 0.1125 near the top;
   this one takes about as long as running up on the ground), only while the player holds the way they are going */
#define WONDER_SPEED_AIR_STEP 0.2f
static inline float wonder_speed_air_step(float step, float now, float target, float factor) {
    const float speed = now < 0 ? -now : now, top = target < 0 ? -target : target;
    if (!(now * target > 0) || !(speed >= 0.99f * top) || !(speed < top * factor) || !(step >= 0) || step >= WONDER_SPEED_AIR_STEP) return step;
    return WONDER_SPEED_AIR_STEP;
}

static inline int wonder_speed_should_scale(int build_ok, int option_on, int offline,
                                            int local_player_ok, uint32_t w26, uint32_t action_id,
                                            uint32_t other_bits, int32_t surface_state, int special_override, int airborne) {
    return build_ok && option_on && offline && local_player_ok &&
           wonder_speed_action_id_ok(action_id) && wonder_speed_other_zero(other_bits) &&
           ((w26 & 1u) ? wonder_speed_surface_ok(surface_state) : airborne) &&   /* (w26: on the ground) */
           !special_override;
}

#endif
