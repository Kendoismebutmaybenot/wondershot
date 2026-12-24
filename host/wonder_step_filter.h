/* The frame time Game speed Real time steps Wonder by (host/nn_vi.c realtime_step), filtered. After Longshot's StepFilter
   (#4387). The mean of the last 5 raw frame times stored a stall before clamping it, so one 240 ms hitch ran the next four
   frames at several times the game's speed, and after a load or a cap change old slow frames did the same to fast ones.

   Here: a frame past 4/60 s steps 4/60 s for that frame alone and is not stored; a cap change starts again; two frames in a
   row agreeing well outside the settled time (a scene cut) take it at once; else an exponential mean (1/4 new), with the
   time it left over or ran ahead paid back a quarter at a time, so the game clock keeps to the wall clock. */
#pragma once

#define WONDER_STEP_MAX (4.0 / 60.0)

typedef struct {
    double est, settled, prev, err;   /* (est, prev: 0 none) */
    int cap;
} WonderStepFilter;

static inline void wonder_step_reset(WonderStepFilter *f, int cap) {
    f->est = f->settled = f->prev = f->err = 0;
    f->cap = cap;
}

static inline double wonder_step_within(double v, double lo, double hi) { return v < lo ? lo : v > hi ? hi : v; }

/* dt: the seconds since the last present (over 0); the step, between min_step and 4/60 s. A step within 6% of target (the
   cap's frame time) is the target itself, but only while the time the game is behind or ahead stays under half of one: a PC
   holding 117 of a 120 cap then steps 1/120 and now and then a longer one, not 2.5% slow for good. */
static inline double wonder_step_update(WonderStepFilter *f, double dt, int cap, double min_step, double target) {
    if (f->cap && cap != f->cap) wonder_step_reset(f, cap);
    f->cap = cap;
    if (dt > WONDER_STEP_MAX) {
        f->prev = 0;   /* (the time owed from the frames before stays owed, a quarter a frame at most) */
        return WONDER_STEP_MAX;
    }
    if (f->est <= 0) {
        f->est = f->settled = f->prev = dt;
        const double first = dt > target * 0.94 && dt < target * 1.06 ? target : wonder_step_within(dt, min_step, WONDER_STEP_MAX);
        f->err = dt - first;
        return first;
    }
    const double old = f->est, prev = f->prev;
    double next = 0;
    if (prev > 0) {
        const double lo = 0.65 * f->settled, hi = 1.50 * f->settled;
        const int fast = prev < lo && dt < lo && f->err < 0.5 * WONDER_STEP_MAX;
        const int slow = prev > hi && dt > hi && f->err > -0.5 * WONDER_STEP_MAX;
        const int agree = (prev > dt ? prev : dt) <= 1.35 * (prev < dt ? prev : dt);
        if ((fast || slow) && agree) f->settled = next = 0.5 * (prev + dt);
    }
    if (next <= 0) {
        if (prev > 0 && prev >= 0.65 * old && prev <= 1.50 * old) f->settled = old;
        next = 0.75 * old + 0.25 * dt;
    }
    f->est = next;
    f->prev = dt;
    const double raw = next + wonder_step_within(f->err * 0.25, -0.25 * next, 0.25 * next);
    double out = wonder_step_within(raw, min_step, WONDER_STEP_MAX);
    const double owed = f->err + dt - target;
    if (out > target * 0.94 && out < target * 1.06 && owed < 0.5 * target && owed > -0.5 * target) out = target;
    /* (no debt kept that the shortest step can never pay) */
    if (!(raw < min_step && dt - out < 0))
        f->err = wonder_step_within(f->err + (dt - out), -2 * WONDER_STEP_MAX, 2 * WONDER_STEP_MAX);
    return out;
}
