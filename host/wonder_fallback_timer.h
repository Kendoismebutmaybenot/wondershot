/* (nx2/oot_patches.py patch_wonder_native_timer) Fractional fallback for the
   f_800fd8c0 60-frame countdown when f_800fdb60 returned no whole-frame delta.
   At 60 FPS and below the stock fallback is kept. Above 60 FPS:
   - while the per-slot clock has a fractional part beyond its last whole
     frame, f_800fdb60 will supply the crossing later; return 0 so the countdown
     does not double count it;
   - when the clock record is absent or stalled, carry the raw frame step per
     countdown object so it still advances one frame per 60 Hz of game time. */
#pragma once
#include <stdint.h>
#include <string.h>

#define WONDER_FALLBACK_SLOTS 64
typedef struct {
    uint64_t key[WONDER_FALLBACK_SLOTS];
    double observed[WONDER_FALLBACK_SLOTS];
    float rem[WONDER_FALLBACK_SLOTS];
    uint32_t used[WONDER_FALLBACK_SLOTS];
    uint32_t calls;
} WonderFallbackCarry;

static inline uint32_t wonder_fallback_amount(WonderFallbackCarry *w, uint64_t key, uint32_t step_bits,
                                              double clock_fraction, int carry) {
    float step;
    memcpy(&step, &step_bits, 4);
    if (!carry || !(step > 0.0f) || step >= 2147483648.0f) {
        uint32_t raw = (step > 0.0f && step < 2147483648.0f) ? (uint32_t)step : 0;
        return raw < 2 ? 1 : raw;
    }
    w->calls++;
    int slot = -1, oldest = 0;
    for (int i = 0; i < WONDER_FALLBACK_SLOTS; i++) {
        if (w->key[i] == key && w->used[i]) { slot = i; break; }
        if (w->used[i] < w->used[oldest]) oldest = i;
    }
    if (slot < 0) {
        slot = oldest;
        w->key[slot] = key;
        w->rem[slot] = 0;
        w->observed[slot] = 0;
    }
    w->used[slot] = w->calls;
    /* A course clock can stop at a fractional value. Only suppress the
       fallback while the clock actually advances between whole ticks. */
    const double previous = w->observed[slot];
    w->observed[slot] = clock_fraction;
    if (clock_fraction > 0 && clock_fraction != previous && step < 1.0f) {
        w->rem[slot] = 0;
        return 0;
    }
    const float sum = w->rem[slot] + step;
    const uint32_t whole = (uint32_t)sum;
    w->rem[slot] = sum - (float)whole;
    return whole;
}
