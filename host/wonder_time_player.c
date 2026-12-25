/* Player input windows, airborne gravity and Havok sleep (nx2/wonder_time_player.py). Counts advance by whole 60 Hz frames;
   an update of exactly one frame is the game's own arithmetic. */
#include "hos.h"
#include "wonder_rewind.h"
#include "wonder_time.h"
#include <string.h>

/* The air mover (f_80b45c70) does v = v + g * dt and the game moves by v * dt. At 60 fps v is constant for a whole tick after it
   is set (a launch moves by its speed, then gravity applies once a tick), and the game picks each gravity phase from that v. So
   here v steps once per 60 Hz frame counted from that mover's launch, while the position moves every update. v only ever holds 60
   fps values, so the game's phases are its 60 fps ones. A step whose frame edge falls inside an update goes to that update or
   the next, whichever keeps the height nearer the 60 fps path. Between two steps v
   stands still, so the gravity the game picks changes only when the player does something (lets go of the button): that difference
   is taken at once, for the rest of the frame, and does not wait for the frame's edge (unless it comes with the first update
   after a step, where it looks like a phase: then it waits, as at 60 fps). */
#define AIR_SLOTS 256
#define AIR_SET 0.02f /* a rise to an upward speed by more than this a frame, from outside, is a new launch */
typedef struct {
    uint64_t obj, serial;
    float u;      /* game time (60 Hz frames) since the running velocity step was due */
    float e;      /* gravity steps times how late they were taken: what the height is off by */
    float r;      /* the last update's length */
    float out[3]; /* the velocity it left */
    float g[3]; /* the gravity picked from that velocity, a 60 Hz frame's */
    int picked; /* g is known: an update has run since the step */
    int launched;
} WonderAir;
static struct {
    uint64_t serial;
    WonderAir air[AIR_SLOTS];
} s_player;

static float get_f(uint32_t bits) {
    float v;
    memcpy(&v, &bits, sizeof v);
    return v;
}

static uint32_t put_f(float v) {
    uint32_t bits;
    memcpy(&bits, &v, sizeof bits);
    return bits;
}

static float load_f(Ctx *c, uint64_t addr) { return get_f((uint32_t)recomp_load32(c, addr)); }

void hos_wt_player_begin(Ctx *c) {
    (void)c;
    s_player.serial++;
}

/* (hos_main.c) before the first tick: a tick kept earlier would hold nothing of this */
void hos_wt_player_rewind_state(void) { hos_rewind_host(&s_player, sizeof s_player); }

/* The slot stays its mover's while the mover runs: only one unused for longest is given away. Movers may run on several threads. */
static WonderAir *air_slot(uint64_t obj) {
    static int busy;
    while (__atomic_exchange_n(&busy, 1, __ATOMIC_ACQUIRE)) {}
    const uint32_t at = (uint32_t)((obj >> 4) * 0x9E3779B97F4A7C15ull >> 40); /* high bits: objects often lie a round distance apart */
    WonderAir *oldest = 0;
    for (int i = 0; i < 8; i++) {
        WonderAir *a = &s_player.air[(at + i) % AIR_SLOTS];
        if (a->obj == obj) {
            oldest = a;
            break;
        }
        if (!oldest || a->serial < oldest->serial) oldest = a;
    }
    if (oldest->obj != obj) {
        memset(oldest, 0, sizeof *oldest);
        oldest->obj = obj;
    }
    __atomic_store_n(&busy, 0, __ATOMIC_RELEASE);
    return oldest;
}

/* x19: the mover, x20: the step (gravity +0x18, up +0x24, dt +0x44), sp: velocity + gravity * dt, before the clamp */
void hos_wt_player_gravity(Ctx *c) {
    const uint64_t info = c->x[20], at = c->x[31];
    const float dt = load_f(c, info + 0x44); /* seconds */
    float r = hos_wonder_ratio();
    /* The movers run on several threads, next to the update's start: the latched ratio and serial can be a neighbouring update's */
    if (r != 1 && dt > 0.0005f && dt < 0.05f) r = dt * 60;
    WonderAir *a = air_slot(c->x[19]);
    const int live = a->serial && s_player.serial - a->serial <= 2;
    const float r_before = live && a->r > 0 ? a->r : r;
    a->r = r;
    float g[3], up[3], vu = 0, lu = 0, gu = 0;
    for (int i = 0; i < 3; i++) {
        g[i] = load_f(c, info + 0x18 + 4 * i);
        up[i] = load_f(c, info + 0x24 + 4 * i);
        const float v = load_f(c, at + 4 * i) - g[i] * dt; /* what came in */
        vu += v * up[i], lu += a->out[i] * up[i], gu += g[i] * up[i];
    }
    a->serial = s_player.serial;
    if (recomp_load8(c, c->x[19] + 0x65) & 1) { /* a launch here: it replaces the vertical velocity further on */
        a->u = r, a->launched = 1, a->picked = 0;
        return;
    }
    const int rest = fabsf(vu) < 1e-4f && (!live || fabsf(lu - vu) > 1e-4f);
    const int launch = !rest && (!live || (vu > 0 && (vu - lu) * dt > AIR_SET * r && !a->launched));
    a->launched = launch;
    if (rest || launch) a->picked = 0;
    if (rest) /* a fall starting: the first step is due at once */
        a->u = 1, a->e = 0;
    else if (launch) /* set after the last update's mover, which has moved by it for that update already; with no gravity in
                        this step the launch is this update's own */
        a->u = gu == 0 ? 0 : r_before, a->e = 0;
    /* a dt of exactly 1 at another ratio is not the frame's step: leave it */
    if (!(dt > 0) || (r != 1 && dt == 1)) {
        a->u = 1, a->picked = 0;
        return;
    }
    if (r == 1 && r_before == 1 && a->u == 1) { /* the game's own arithmetic, untouched */
        a->e = 0, a->picked = 0;
        return;
    }
    const float left = 1 - a->u; /* of the running step, from this update's start */
    int n = 0; /* velocity steps due in this update */
    /* one an update at most up to a frame's length: the game picks each step's gravity from the speed the last one left */
    for (const float step = gu * dt * dt / r; n < (int)ceilf(r - 1e-3f); n++) {
        const float late = a->u - (float)(n + 1); /* of a step taken now; below 0 the frame's edge is still ahead */
        if (late < -1e-4f && (late + r <= 1e-4f || fabsf(a->e + step * late) >= fabsf(a->e + step * (late + r)) - 1e-7f)) break;
        a->e += step * late;
    }
    a->u += r - (float)n;
    const float share = (float)n / r - 1; /* of this update's g * dt; 0 at one step in one frame: the game's own arithmetic */
    const int change = !n && a->picked && left > 0 && fabsf(vu - lu) < 1e-3f;
    for (int i = 0; i < 3 && share != 0; i++) {
        const float frame = g[i] * dt / r;
        recomp_store32(c, at + 4 * i, put_f(load_f(c, at + 4 * i) + g[i] * dt * share + (change ? (frame - a->g[i]) * left : 0)));
        a->g[i] = frame;
    }
    a->picked = !n;
}

/* sp: the velocity the mover is about to add to its output, after the clamp and any launch */
void hos_wt_player_velocity(Ctx *c) {
    WonderAir *a = air_slot(c->x[19]);
    for (int i = 0; i < 3; i++) a->out[i] = load_f(c, c->x[31] + 4 * i);
}

/* after `add w8, count, #1` */
void hos_wt_player_count(Ctx *c) {
    const uint32_t ticks = hos_wonder_ticks();
    if (ticks != 1) c->x[8] = (uint32_t)(c->x[8] - 1 + ticks);
}

/* after `fmov s1, #1.0`, the step of a float count of updates */
void hos_wt_player_step(Ctx *c) {
    const uint32_t ticks = hos_wonder_ticks();
    if (ticks != 1) c->vreg[1][0] = put_f((float)ticks);
}

/* after `add w9, w8, #1` */
void hos_wt_player_sleep_count(Ctx *c) {
    const uint32_t ticks = hos_wonder_ticks();
    if (ticks != 1) c->x[9] = (uint32_t)(c->x[8] + ticks);
}

/* after `tst w8, w9` (mask, count): run the test when this update passed a multiple of the period */
void hos_wt_player_sleep_test(Ctx *c) {
    const uint32_t ticks = hos_wonder_ticks();
    if (ticks == 1) return;
    c->z = ticks && ((uint32_t)c->x[9] & (uint32_t)c->x[8]) < ticks;
    c->n = 0, c->c = 0, c->v = 0;
}
