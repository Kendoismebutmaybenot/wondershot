/* The player's input histories by game time (nx2/wonder_time_input.py).

   Each history is a ring of 10 {pressed, duration} entries, one pushed per update, and a reader takes a press whose newer entries'
   durations add up to less than its window (jump buffer 4 or 8 frames, wall kick 3, others up to 10 or more). The durations are
   already game time; the ring's 10 entries are not: at 240 fps they are 2.5 frames, so every longer window is cut to that.

   An update shorter than a frame that brings no press is folded into the newest entry while that entry has no press and is under a
   frame, so ten entries hold ten frames again. A press always gets an entry of its own in its own update, and every duration newer
   than it is kept, so what a reader finds and the age it sees do not change. A whole-frame update pushes as the game does. */
#include "hos.h"
#include "wonder_time.h"
#include <string.h>

/* the merged duration, between the two hooks of one push (same thread, nothing in between but the push itself) */
static _Thread_local float s_carry;

static float bits_f(uint32_t bits) {
    float v;
    memcpy(&v, &bits, sizeof v);
    return v;
}

static uint32_t f_bits(float v) {
    uint32_t bits;
    memcpy(&bits, &v, sizeof bits);
    return bits;
}

/* ring: {u64 entries, +8 capacity, +0xc newest index, +0x10 count}. count_reg holds the count the push goes on with. */
static void fold(Ctx *c, uint64_t ring, int count_reg, int pressed, float dur) {
    s_carry = 0.0f;
    if (hos_wonder_ratio() >= 1.0f) return;   /* (slow motion at 60 fps has short durations too: the game's own) */
    if (pressed || !(dur > 0.0f) || dur >= 0.999f) return;
    const int32_t count = (int32_t)c->x[count_reg];
    const int32_t cap = (int32_t)recomp_load32(c, ring + 8), head = (int32_t)recomp_load32(c, ring + 0xc);
    if (count <= 0 || cap <= 0 || count > cap || head < 0 || head >= cap) return;
    const uint64_t newest = recomp_load64(c, ring) + (uint64_t)head * 8;
    const float held = bits_f((uint32_t)recomp_load32(c, newest + 4));
    if ((recomp_load8(c, newest) & 1) || !(held > 0.0f) || held >= 0.999f) return;
    /* take the newest entry out: the push writes its slot again, and the second hook gives it the time back */
    recomp_store32(c, ring + 0xc, (uint32_t)((head + 1) % cap));
    recomp_store32(c, ring + 0x10, (uint32_t)(count - 1));
    c->x[count_reg] = (uint32_t)(count - 1);
    s_carry = held;
}

static void unfold(Ctx *c, uint64_t entry) {
    if (s_carry == 0.0f) return;
    recomp_store32(c, entry + 4, f_bits(bits_f((uint32_t)recomp_load32(c, entry + 4)) + s_carry));
    s_carry = 0.0f;
}

static float s8_of(const Ctx *c) { return bits_f((uint32_t)c->vreg[8][0]); }

/* the inline pushes: x19 the object, s8 the update's time, w9 the count; the flag is in w0, or in w22 */
#define PUSH_W0(name, ring) \
    void name(Ctx *c) { fold(c, c->x[19] + (ring), 9, (int)(c->x[0] & 1), s8_of(c)); }
#define PUSH_W22(name, ring) \
    void name(Ctx *c) { fold(c, c->x[19] + (ring), 9, (int)(c->x[22] & 1), s8_of(c)); }
PUSH_W0(hos_wt_input_3e8, 0x3e8)
PUSH_W0(hos_wt_input_450, 0x450)
PUSH_W0(hos_wt_input_4b8, 0x4b8)
PUSH_W0(hos_wt_input_5f0, 0x5f0)
PUSH_W0(hos_wt_input_7b0, 0x7b0)
PUSH_W0(hos_wt_input_818, 0x818)
PUSH_W22(hos_wt_input_520, 0x520)
PUSH_W22(hos_wt_input_588, 0x588)

/* 80292cd0's last two: the flag is made after the count is loaded. s0 is the block timer (+0x950), open at <= 2^-23. */
void hos_wt_input_880(Ctx *c) {
    const int open = bits_f((uint32_t)c->vreg[0][0]) <= 1.1920929e-07f;
    fold(c, c->x[19] + 0x880, 11, (int)(c->x[8] & c->x[21] & 1) && open, s8_of(c));
}

void hos_wt_input_8e8(Ctx *c) {
    const int open = bits_f((uint32_t)c->vreg[0][0]) <= 1.1920929e-07f;
    fold(c, c->x[19] + 0x8e8, 10, (int)(c->x[9] & c->x[20] & 1) && open, s8_of(c));
}

/* f_80292c60(ring, entry): the other three rings */
void hos_wt_input_push(Ctx *c) {
    const uint64_t from = c->x[1];
    fold(c, c->x[0], 9, recomp_load8(c, from) & 1, bits_f((uint32_t)recomp_load32(c, from + 4)));
}

/* after the entry is written: x8, x9 (+0x880's) or x0 (f_80292c60) point at it */
void hos_wt_input_done_x8(Ctx *c) { unfold(c, c->x[8]); }
void hos_wt_input_done_x9(Ctx *c) { unfold(c, c->x[9]); }
void hos_wt_input_done_x0(Ctx *c) { unfold(c, c->x[0]); }
