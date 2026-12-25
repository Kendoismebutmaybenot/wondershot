/* Actor and enemy code that counts updates (nx2/wonder_time_actors.py). Counts in guest memory advance by whole 60 Hz frames,
   rates by the update's share of one; an update of exactly one frame is the game's own arithmetic. */
#include "hos.h"
#include "wonder_time.h"
#include <string.h>

static float actor_get(Ctx *c, int n) {
    float v;
    const uint32_t bits = (uint32_t)c->vreg[n][0];
    memcpy(&v, &bits, sizeof v);
    return v;
}

static void actor_set(Ctx *c, int n, float v) {
    uint32_t bits;
    memcpy(&bits, &v, sizeof bits);
    c->vreg[n][0] = bits;
}

/* s[n] is a per-frame amount (a +1.0 timer step, a ramp step). */
void hos_wt_actor_rate(Ctx *c, int n) {
    const float r = hos_wonder_ratio();
    if (r != 1) actor_set(c, n, actor_get(c, n) * r);
}

/* after `subs w8, count, #1` of a count that is checked when it reaches 0 (ServerKakashiDataMgr poll) */
void hos_wt_actor_poll(Ctx *c) {
    const int32_t old = (int32_t)((uint32_t)c->x[8] + 1);
    const uint32_t ticks = hos_wonder_ticks();
    if (ticks == 1 || old <= 0) return;
    const int32_t v = old > (int64_t)ticks ? old - (int32_t)ticks : 0;
    c->x[8] = (uint32_t)v;
    c->n = 0, c->z = v == 0, c->c = 1, c->v = 0;
}

/* after `count = max(count - 1, 0)` into w8, with count - 1 still in w9 (SlimeMario hold) */
void hos_wt_actor_hold(Ctx *c) {
    const uint32_t ticks = hos_wonder_ticks();
    const int32_t old = (int32_t)((uint32_t)c->x[9] + 1);
    if (ticks != 1) c->x[8] = old > (int64_t)ticks ? (uint32_t)old - ticks : 0;
}

/* after `add w[n], count, #1` of a count only compared with < or >= */
void hos_wt_actor_count(Ctx *c, int n) {
    const uint32_t ticks = hos_wonder_ticks();
    if (ticks != 1) c->x[n] = (uint32_t)((uint32_t)c->x[n] + ticks - 1);
}

/* BlinkModel: after `msub w8, count + 1, period` (w9 period, count + 1 already at +0x2c); w8 = 0 toggles and clears the
   count. A tickless update must not toggle and two ticks must not step over the multiple. w10 (dead) keeps the overshoot. */
void hos_wt_actor_blink(Ctx *c) {
    const uint32_t ticks = hos_wonder_ticks();
    if (ticks == 1) return;
    const int32_t count = (int32_t)((uint32_t)recomp_load32(c, c->x[19] + 0x2c) - 1 + ticks);
    const int32_t period = (int32_t)c->x[9];
    recomp_store32(c, c->x[19] + 0x2c, (uint32_t)count);
    const int toggle = ticks && period > 0 && count >= period;
    c->x[8] = !toggle;
    /* (at most this update's frames: a period shorter than an update cannot toggle more often than once an update) */
    c->x[10] = !toggle ? 0 : count - period < (int32_t)ticks ? (uint32_t)(count - period) : ticks;
}

/* after the toggle's `str wzr, [x19, #0x2c]` */
void hos_wt_actor_blink_carry(Ctx *c) {
    if (hos_wonder_ticks() != 1) recomp_store32(c, c->x[19] + 0x2c, (uint32_t)c->x[10]);
}

/* after `fadd s0, timer, #1.0` of a float frame timer at x[n] + 0x20 whose 1.0 stays in use as a clamp */
void hos_wt_actor_timer(Ctx *c, int n) {
    const float r = hos_wonder_ratio();
    if (r == 1) return;
    uint32_t bits = (uint32_t)recomp_load32(c, c->x[n] + 0x20);
    float old;
    memcpy(&old, &bits, sizeof old);
    actor_set(c, 0, old + r);
}

/* after `sdiv w8, 60, (int)step` (updates per second; QueryDownDokan adds velocity / w8 per update), s0 = the step */
void hos_wt_actor_per_second(Ctx *c) {
    const float step = actor_get(c, 0);
    if (step == 1 || !(step > 0)) return;
    const long n = lroundf(60.0f / step);
    c->x[8] = n > 0 ? (uint32_t)n : 1;
}

/* after `ucvtf s0, w8` of SyncFrame: w8 is the floored global frame modulo the period. The frame clock (f_804dd390:
   double at +0x30 less the start count at +0x38) keeps the fraction of the updates above 60 fps. */
void hos_wt_actor_sync_frame(Ctx *c) {
    if (hos_wonder_ratio() == 1) return;
    const uint64_t clock = recomp_load64(c, recomp_load64(c, 0x83B30200ULL) + 0x48);
    if (!clock) return;
    const uint64_t bits = recomp_load64(c, clock + 0x30);
    double at;
    memcpy(&at, &bits, sizeof at);
    at -= (double)(uint32_t)recomp_load32(c, clock + 0x38);
    if (at > 0) actor_set(c, 0, actor_get(c, 0) + (float)(at - floor(at)));
}

/* Koopa knuckle: w8 = round(step) is what each sleep counter adds, s0 the step. Above 60 fps it is 0; give the whole 60 Hz
   frames of this update times the rounded time scale. */
void hos_wt_actor_sleep_frames(Ctx *c) {
    const float r = hos_wonder_ratio();
    if (r == 1) return;
    const float scale = actor_get(c, 0) / r;
    c->x[8] = scale > 0 ? hos_wonder_ticks() * (uint32_t)floorf(scale + 0.5001f) : 0;
}

/* after `add w9, w8, #1` of the latch count; the game then latches if the old count w8 >= 6 */
void hos_wt_actor_latch(Ctx *c) {
    const uint32_t ticks = hos_wonder_ticks();
    if (ticks == 1) return;
    const uint32_t count = (uint32_t)c->x[8] + ticks;
    c->x[9] = count;
    c->x[8] = count ? count - 1 : 0;
}

/* Hebimushi's body. The game records the head once an update in a ring of 810 and each segment shows a fixed entry behind the
   newest one, so an entry has to be one 60 Hz frame. Above or below 60 fps: a slot gets the head where it was on its whole
   frame (between the last update's head and this one's), and a segment k entries back is shown at now - k, between two slots
   by the clock's phase. The head's last position waits in a slot 16 ahead of the newest, the game's own write of an update
   goes to one 8 or so ahead: those are the ring's oldest entries, which nothing reads. All of it is guest memory. */
#define RING 810
#define TELEPORT 2.0f   /* more than this many units a 60 Hz frame is a jump, not motion (a unit is a block) */

static uint64_t ring_slot(uint64_t actor, uint32_t i) { return actor + 0x20 + 12 * (uint64_t)(i % RING); }
static float load_float(Ctx *c, uint64_t at) {
    const uint32_t bits = (uint32_t)recomp_load32(c, at);
    float v;
    memcpy(&v, &bits, sizeof v);
    return v;
}
static uint32_t float_bits(float v) {
    uint32_t bits;
    memcpy(&bits, &v, sizeof bits);
    return bits;
}
static void load_point(Ctx *c, uint64_t at, float v[3]) {
    for (int i = 0; i < 3; i++) v[i] = load_float(c, at + 4 * i);
}
static int jumped(const float a[3], const float b[3], float frames) {
    const float x = b[0] - a[0], y = b[1] - a[1], z = b[2] - a[2], far_ = TELEPORT * frames;
    return x * x + y * y + z * z > far_ * far_;
}
/* The phase a segment is read at: 0 at 60 fps and while the head rests on the newest slot (the game's own "nothing moved"). */
static float body_phase(Ctx *c, uint64_t actor) {
    if (hos_wonder_ratio() == 1) return 0;
    float head[3], newest[3];
    load_point(c, actor + 0x36c8, head);
    load_point(c, ring_slot(actor, (uint32_t)recomp_load32(c, actor + 0x3730)), newest);
    if (head[0] == newest[0] && head[1] == newest[1] && head[2] == newest[2]) return 0;
    return hos_wonder_phase();
}

/* after `w1 = floor(step)`, the 60 Hz frames of this update, before 81534430 reads the head's new position */
void hos_wt_actor_body_frames(Ctx *c) {
    if (hos_wonder_ratio() == 1) return;
    c->x[1] = hos_wonder_ticks();
    const uint64_t actor = c->x[20];
    const uint64_t keep = ring_slot(actor, (uint32_t)recomp_load32(c, actor + 0x3730) + 16);
    for (int i = 0; i < 3; i++) recomp_store32(c, keep + 4 * i, recomp_load32(c, actor + 0x36c8 + 4 * i));
}

/* after `ldrb w9, [ring started]`, w10 = newest index: write this update's whole frames here, and send the game's own write
   to a slot nothing reads (w9 = 0 is its no-advance branch). The first entry after a reset stays the game's. */
void hos_wt_actor_body_ring(Ctx *c) {
    const float r = hos_wonder_ratio();
    if (r == 1) return;
    const uint64_t actor = c->x[20];
    recomp_store8(c, actor + 0x3734, 0);
    if ((uint32_t)c->x[9] != 1) return;
    const uint32_t newest = (uint32_t)c->x[10];
    const uint32_t n = hos_wonder_ticks() < 4 ? hos_wonder_ticks() : 4;
    const float phase = hos_wonder_phase();
    float head[3], last[3];
    load_point(c, actor + 0x36c8, head);
    load_point(c, ring_slot(actor, newest + 16), last);
    const int cut = jumped(last, head, r > 1 ? r : 1);
    const uint64_t height = recomp_load32(c, recomp_load64(c, actor + 0x37c0) & ~3ULL);
    const uint64_t ground = recomp_load8(c, actor + 0x36d4);
    for (uint32_t j = 1; j <= n; j++) {
        /* (slot newest + j is the whole frame n - j before the last one, which is `phase` frames old) */
        float t = cut ? 1 : (r - phase - (float)(n - j)) / r;
        t = t < 0 ? 0 : t > 1 ? 1 : t;
        const uint32_t k = (newest + j) % RING;
        for (int i = 0; i < 3; i++)
            recomp_store32(c, ring_slot(actor, k) + 4 * i, float_bits(last[i] + (head[i] - last[i]) * t));
        recomp_store32(c, actor + 0x2618 + 4 * (uint64_t)k, height);
        recomp_store8(c, actor + 0x32c0 + (uint64_t)k, ground);
    }
    if (n) recomp_store32(c, actor + 0x3730, newest + n);
    c->x[10] = newest + n + 8;
    c->x[9] = 0;
}

/* after the segment's last store of its position (sp + 0x50: entry - head, sp + 0x68: its height); x19 = actor, w24 = entry */
void hos_wt_actor_body_read(Ctx *c) {
    const uint64_t actor = c->x[19];
    const float phase = body_phase(c, actor);
    const int32_t entry = (int32_t)c->x[24];
    if (phase == 0 || entry < 0) return;
    const int32_t newest = (int32_t)recomp_load32(c, actor + 0x3730);
    const uint64_t next = entry < newest ? ring_slot(actor, (uint32_t)entry + 1) : actor + 0x36c8;
    float old[3], newer[3], head[3];
    load_point(c, ring_slot(actor, (uint32_t)entry), old);
    load_point(c, next, newer);
    load_point(c, actor + 0x36c8, head);
    if (jumped(old, newer, 1)) return;
    for (int i = 0; i < 3; i++)
        recomp_store32_sp(c, c->x[31] + 0x50 + 4 * i, float_bits(old[i] + (newer[i] - old[i]) * phase - head[i]));
    if (entry < newest) {
        const float a = load_float(c, actor + 0x2618 + 4 * (uint64_t)((uint32_t)entry % RING));
        const float b = load_float(c, actor + 0x2618 + 4 * (uint64_t)(((uint32_t)entry + 1) % RING));
        recomp_store32_sp(c, c->x[31] + 0x68, float_bits(a + (b - a) * phase));
    }
}

/* after `fcmp s0, #0` of the other segment read (81534f30), s0 = how many entries back, already between slots */
void hos_wt_actor_body_lag(Ctx *c) {
    const float phase = body_phase(c, c->x[0]);
    const float lag = actor_get(c, 0);
    if (phase != 0 && lag >= 0) actor_set(c, 0, lag > phase ? lag - phase : 0);
}
