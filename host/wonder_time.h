/* (Wonder) Game time for code that counts updates. The game's step is the frame's own time (host/nn_vi.c realtime_step), so at
   240 fps an update is a quarter of a 60 Hz frame and at 30 fps two of them. Code that adds 1 per update, moves by a constant per
   update or closes a fixed part of a distance per update then runs at fps / 60 times its speed.

   ratio: this update's game time in 60 Hz frames (1 at the console's 60 fps). ticks: the whole 60 Hz frames this update completes,
   of one clock all updates share: 0 or 1 above 60 fps, 1 at 60, 2 at 30. Both are set once a frame, before the game's update
   (hos_wonder_time_begin), and stay for all of its threads. ratio is exactly 1.0f and ticks 1 whenever the game steps whole frames
   (a cap of 60, a load, a pause hold, every tick of an Online Campaign session): a fix then has to be the game's own arithmetic. */
#pragma once
#include <math.h>
#include <stdint.h>

typedef struct {
    double phase;      /* the part of a 60 Hz frame not handed out yet, 0..1 */
    uint64_t total;    /* the whole ones handed out so far */
    uint32_t ticks;
    float ratio;
} WonderTime;

/* One update of `ratio` 60 Hz frames. A step such as 60/137 does not add up to 1 exactly: the boundary has a small tolerance. */
static inline void wonder_time_advance(WonderTime *t, float ratio) {
    if (!(ratio > 0.0f) || ratio > 8.0f) ratio = 1.0f;
    if (fabsf(ratio - 1.0f) < 1e-5f) {   /* whole frames: the phase stays */
        t->ratio = 1.0f, t->ticks = 1, t->total++;
        return;
    }
    const double sum = t->phase + (double)ratio;
    const double whole = floor(sum + 1e-5);
    t->phase = sum > whole ? sum - whole : 0.0;
    t->ratio = ratio, t->ticks = (uint32_t)whole, t->total += (uint64_t)whole;
}

/* the part of a distance closed in `ratio` frames by code that closes `k` of it per 60 Hz frame */
static inline float wonder_time_blend(float k, float ratio) {
    if (ratio == 1.0f || !(k > 0.0f) || k >= 1.0f) return k;
    return -expm1f(ratio * log1pf(-k));
}

/* Game side (host/wonder_time.c) */
float hos_wonder_ratio(void);
uint32_t hos_wonder_ticks(void);
float hos_wonder_phase(void);   /* how far the clock is past its last whole frame, 0..1 */
uint64_t hos_wonder_tick_total(void);
