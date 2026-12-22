/* (Wonder, Switch 2 main ec47e6f8) A player action's movement controller and its air state, as the game's own jump finds them
   (f_815a9270: f_8016c920(action), then f_80343430(it, 1)): from the action's context to its actor, component 10, and there.
   Only loads, each checked. Include after hos.h. */
#ifndef WONDER_AIR_H
#define WONDER_AIR_H
#include <stdint.h>

static inline uint64_t wonder_air_at(Ctx *c, uint64_t at) {
    const uint64_t p = at >= 0x1000ULL && !(at & 7) ? recomp_load64(c, at) : 0;
    return p > 0x10000ULL && !(p & 7) ? p : 0;
}
/* 0 none. Its states are at +0x38 (three, the air's the second), which of them is the current one at +0x50 */
static inline uint64_t wonder_air_controller(Ctx *c, uint64_t action) {
    const uint64_t context = wonder_air_at(c, action + 8), owner = context ? wonder_air_at(c, context + 8) : 0;
    const uint64_t actor = owner ? wonder_air_at(c, owner + 0x1f0) : 0;
    if (!actor || (uint32_t)recomp_load32(c, actor + 0x208) <= 10u) return 0;
    const uint64_t list = wonder_air_at(c, actor + 0x210), part = list ? wonder_air_at(c, list + 0x50) : 0;
    const uint64_t body = part ? wonder_air_at(c, part + 0x20) : 0, mover = body ? wonder_air_at(c, body + 0x10) : 0;
    const uint64_t inner = mover ? wonder_air_at(c, mover + 8) : 0;
    return inner ? wonder_air_at(c, inner + 0x48) : 0;
}
/* The air state when the player is in the air now (the current state's kind is 1; 0 is the ground's), 0 otherwise: +0x44 the
   upward speed the next step takes when byte +0x65 is set. `module` is what the image's addresses are moved by */
static inline uint64_t wonder_air_state(Ctx *c, uint64_t action, uint64_t module) {
    const uint64_t controller = wonder_air_controller(c, action);
    if (!controller) return 0;
    const uint64_t air = wonder_air_at(c, controller + 0x40);
    if (!air || recomp_load64(c, air) != module + 0x83724bc0ULL) return 0;   /* (its class) */
    const uint32_t now = (uint32_t)recomp_load32(c, controller + 0x50);
    const uint64_t state = wonder_air_at(c, controller + 0x38 + (now > 2u ? 0 : now * 8ULL));
    return state && (uint32_t)recomp_load32(c, state + 0x10) == 1u ? air : 0;
}
#endif
