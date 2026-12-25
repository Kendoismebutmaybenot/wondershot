/* (Wonder) Course camera by game time (nx2/wonder_time_camera.py). Persistent speeds stay in units per 60 Hz frame. At
   ratio 1 every handler leaves the game's own values. */
#include "hos.h"
#include "wonder_time.h"
#include <string.h>

static float camera_float(uint32_t bits) {
    float v;
    memcpy(&v, &bits, sizeof v);
    return v;
}

static uint32_t camera_bits(float v) {
    uint32_t bits;
    memcpy(&bits, &v, sizeof bits);
    return bits;
}

static float camera_get(Ctx *c, int n) {
    return camera_float((uint32_t)c->vreg[n][0]);
}

static void camera_set(Ctx *c, int n, float v) {
    c->vreg[n][0] = camera_bits(v);
}

void hos_wt_camera_scale(Ctx *c, int n) {
    const float r = hos_wonder_ratio();
    if (r != 1) camera_set(c, n, camera_get(c, n) * r);
}

void hos_wt_camera_normalize(Ctx *c, int n) {
    const float r = hos_wonder_ratio();
    if (r != 1) camera_set(c, n, camera_get(c, n) / r);
}

/* after `sub w8, w8, #1`, each guarded by the game's own w8 > 0 (or != 0) test */
void hos_wt_camera_count(Ctx *c) {
    const uint32_t ticks = hos_wonder_ticks();
    const uint32_t before = (uint32_t)c->x[8] + 1;
    c->x[8] = before > ticks ? before - ticks : 0;
}

void hos_wt_camera_edge(Ctx *c) {
    const float r = hos_wonder_ratio();
    if (r != 1) c->x[8] = camera_bits(camera_float((uint32_t)c->x[8]) * r);
}

void hos_wt_camera_caps(Ctx *c) {
    const float r = hos_wonder_ratio();
    if (r == 1) return;
    const float lo = camera_float((uint32_t)c->x[8]);
    const float hi = camera_float((uint32_t)(c->x[8] >> 32));
    c->x[8] = camera_bits(lo * r) | ((uint64_t)camera_bits(hi * r) << 32);
}

void hos_wt_camera_follow(Ctx *c, int target) {
    /* CourseCameraScroll owns +f4 and the published Y on its call to calc. */
    if (hos_wonder_ratio() == 1 || recomp_load64(c, c->x[29] + 8) == 0x80134728) return;
    if (target) hos_wt_camera_normalize(c, 0);
    else hos_wt_camera_caps(c);
}

void hos_wt_camera_ramp(Ctx *c, int n) {
    const float r = hos_wonder_ratio();
    if (r == 1) return;
    const float growth = expm1f(log1pf(0.3f) * r);
    /* The first FMA already takes step, the second multiplies its sum by q. */
    camera_set(c, n, n == 1 ? growth :
               camera_get(c, n) * (1.3f * growth / (0.3f * r * (1 + growth))));
}

void hos_wt_camera_move(Ctx *c) {
    const float r = hos_wonder_ratio();
    if (r == 1) return;
    const float old = camera_float((uint32_t)recomp_load32(c, c->x[19] + 4));
    const float v = camera_get(c, 1);
    /* s9 is dead until the epilogue restores it. Sum post-acceleration speeds. */
    camera_set(c, 9, v);
    camera_set(c, 1, r * v + 0.5f * (1 - r) * (v - old));
}

void hos_wt_camera_speed(Ctx *c) {
    if (hos_wonder_ratio() == 1) return;
    const float limit = camera_get(c, 12);
    const float pos = camera_get(c, 1);
    if (limit > 0x1p-23f) camera_set(c, 0, fabsf(pos) >= limit ? 0 : camera_get(c, 9));
    /* Returning to 0 without a limit the game keeps the direction it moved in, not the requested speed's sign. */
    else camera_set(c, 0, pos == 0 ? 0 : copysignf(camera_get(c, 9), camera_get(c, 0)));
}
