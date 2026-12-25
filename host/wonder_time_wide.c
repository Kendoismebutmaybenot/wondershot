/* (Wonder) Camera areas on a wider picture (nx2/wonder_time_wide.py). hos_wonder_rewiden_view widens the view-width
   constant; code that uses it as an area's width gets the stock one back. The camera handlers read the constant as it
   is now, so a live aspect change needs nothing; the plates keep where the renderer last placed each layout quad. */
#include "hos.h"
#include <math.h>
#include <string.h>
#include <windows.h>   /* (SRWLOCK; host/posix has its own) */

#define WONDER_WIDTH_BITS 0x41dc71c9u       /* 27.5556 */
#define WONDER_WIDTH_ADDRESS 0x82c72098ull  /* the view width the game reads */

static float wide_float(uint32_t bits) {
    float v;
    memcpy(&v, &bits, sizeof v);
    return v;
}

static uint32_t wide_bits(float v) {
    uint32_t bits;
    memcpy(&bits, &v, sizeof bits);
    return bits;
}

/* after `ldr sN, [view width]` */
void hos_wt_stock_width(Ctx *c, int n) {
    c->vreg[n][0] = WONDER_WIDTH_BITS;
}

/* after the camera loads its left (s1) and right (s0) scroll limits; x19 the camera controller, +0x1d0 its half view
   width. The game clamps left then right, so limits closer than the view end up aligned on the right one. On a wide
   view a stock-width room is such a case: centre it, as the game does for its course bounds (0x8043dd98). */
void hos_wt_centre_limits(Ctx *c) {
    if (!(wide_float(recomp_load32(c, WONDER_WIDTH_ADDRESS)) > wide_float(WONDER_WIDTH_BITS) * 1.005f)) return;
    const float left = wide_float((uint32_t)c->vreg[1][0]), right = wide_float((uint32_t)c->vreg[0][0]);
    const float half = wide_float(recomp_load32(c, c->x[19] + 0x1d0));
    if (!(left > -1e30f && left < 1e30f && right > -1e30f && right < 1e30f)) return;   /* (no limit: +-FLT_MAX) */
    if (!(right - left < 2.0f * half)) return;
    const float middle = 0.5f * (left + right);
    c->vreg[1][0] = wide_bits(middle - half);
    c->vreg[0][0] = wide_bits(middle + half);
}

#define WONDER_ASPECT_ADDRESS 0x82c71b14ull   /* the picture's shape, as the game's cameras read it */

int hos_wonder_view_value(const char *what, int normal);   /* (hos_main.c: the 16:9 view inside a Window-mode picture) */

static void store_float(Ctx *c, uint64_t a, float v) { recomp_store32(c, a, wide_bits(v)); }

extern int hos_wonder_window_aspect;   /* (hos_main.c: the Window mode is applied) */

/* The 16:9 part of the picture that holds a 16:9 layout or framing, as fractions: Window mode's view rect while the
   camera sets it, else the middle. */
static void fitted_view(float frame, float *x, float *y, float *w, float *h) {
    const float game = 16.0f / 9.0f;
    *x = 0.0f, *y = 0.0f, *w = 1.0f, *h = 1.0f;
    if (hos_wonder_view_value("AGE", 1000) <= 10) {
        *x = 1e-6f * hos_wonder_view_value("X", 0), *y = 1e-6f * hos_wonder_view_value("Y", 0);
        *w = 1e-6f * hos_wonder_view_value("W", 1000000), *h = 1e-6f * hos_wonder_view_value("H", 1000000);
    }
    if (!(*w > 0.01f && *h > 0.01f) || (*w > 0.999f && *h > 0.999f)) {   /* (the whole picture: take its middle) */
        *w = frame > game ? game / frame : 1.0f, *h = frame > game ? 1.0f : frame / game;
        *x = 0.5f * (1.0f - *w), *y = 0.5f * (1.0f - *h);
    }
}

/* The course-clear photo (0x806a5510): the whole frame is drawn into the photo's frame buffer (x21+0x118: virtual size
   +0x120, physical area min +0x128, max +0x130). On another picture shape, grow the physical area so that only the 16:9
   framing lands on the photo: the middle of the frame, or in Window mode the game's own 16:9 view. The renderer clamps
   the scissor to the target. x runs right; the area's y is the negated device y of its top. */
void hos_wt_photo_area(Ctx *c) {
    const uint64_t buffer = c->x[21];
    const float frame = wide_float(recomp_load32(c, WONDER_ASPECT_ADDRESS)), game = 16.0f / 9.0f;
    const float width = wide_float(recomp_load32(c, buffer + 0x120)), height = wide_float(recomp_load32(c, buffer + 0x124));
    if (!(frame > 0.0f) || !(width > 0.0f) || !(height > 0.0f) || fabsf(frame / game - 1.0f) <= 0.01f ||
        fabsf(width / height / frame - 1.0f) <= 0.01f) return;
    float x, y, w, h;
    fitted_view(frame, &x, &y, &w, &h);
    const float full_w = width / w, full_h = height / h;
    store_float(c, buffer + 0x128, -x * full_w);
    store_float(c, buffer + 0x12c, y * full_h);
    store_float(c, buffer + 0x130, -x * full_w + full_w);
    store_float(c, buffer + 0x134, y * full_h + full_h);
}

/* Where Window mode placed the layout quads (MkwVkHost.wonder_ui_placed, from the renderer's thread). One slot per quad,
   by its centre and width; a collision or an old entry only costs the fitted fallback below. */
typedef struct {
    float cx, cy, width, tx, sx, ty, sy;
    int64_t at;
} WidePlaced;
enum { PLACED_SLOTS = 1024, PLACED_AGE = 8 };
static WidePlaced placed[PLACED_SLOTS];
static SRWLOCK placed_lock = SRWLOCK_INIT;
extern volatile LONG64 hos_present_count;

void hos_wt_ui_placed(float cx, float cy, float width, float tx, float sx, float ty, float sy) {
    if (!(fabsf(cx) < 1e5f && fabsf(cy) < 1e5f && width > 0.0f && width < 1e5f && sx > 0.0f && sy > 0.0f)) return;
    const uint32_t slot = ((uint32_t)(int32_t)cx * 73856093u ^ (uint32_t)(int32_t)cy * 19349663u ^
                           (uint32_t)(int32_t)width * 83492791u) % PLACED_SLOTS;
    const WidePlaced entry = {cx, cy, width, tx, sx, ty, sy, hos_present_count + 1};
    AcquireSRWLockExclusive(&placed_lock);
    placed[slot] = entry;
    ReleaseSRWLockExclusive(&placed_lock);
}

/* The newest frames' quad at (x, y), else the nearest one within a slide's step: draws that close are placed by the same
   rule. Among quads at one place, the one closest to the plate's width. */
static int placed_near(float x, float y, float width, WidePlaced *out) {
    const int64_t oldest = hos_present_count + 1 - PLACED_AGE;
    float best = 1e30f;
    AcquireSRWLockExclusive(&placed_lock);
    for (int i = 0; i < PLACED_SLOTS; i++) {
        const WidePlaced *e = &placed[i];
        const float dx = e->cx - x, dy = e->cy - y, distance = dx * dx + dy * dy;
        if (!e->at || e->at < oldest || !(distance <= 96.0f * 96.0f)) continue;
        const float score = distance * 16.0f + fabsf(e->width - width);
        if (score < best) best = score, *out = *e;
    }
    ReleaseSRWLockExclusive(&placed_lock);
    return best < 1e30f;
}

/* A frosted plate (0x8010ae30), after it loads the layout's size (s2, s3): it samples the frame where the layout puts
   the plate, taking the layout to cover the whole picture. Window mode draws the layout inside fitted_view and moves some
   groups on from there, so give the plate the size and offset of a layout that covers the picture and puts it where the
   renderer draws it (before the first report: inside fitted_view). s9: the plate's width; s0: its x over that width;
   s1: minus its y. A band as wide as the layout is drawn across the window by the renderer: left alone. */
void hos_wt_plate_layout(Ctx *c) {
    if (!hos_wonder_window_aspect) return;
    const float frame = wide_float(recomp_load32(c, WONDER_ASPECT_ADDRESS)), game = 16.0f / 9.0f;
    const float width = wide_float((uint32_t)c->vreg[2][0]), height = wide_float((uint32_t)c->vreg[3][0]);
    const float plate = wide_float((uint32_t)c->vreg[9][0]);
    if (!(frame > 0.0f) || !(width > 0.0f) || !(height > 0.0f) || !(plate > 0.0f) || plate >= 1900.0f ||
        fabsf(frame / game - 1.0f) <= 0.01f) return;
    const float x = wide_float((uint32_t)c->vreg[0][0]) * plate, y = -wide_float((uint32_t)c->vreg[1][0]);
    WidePlaced at;
    if (!placed_near(x, y, plate, &at)) {
        float vx, vy, vw, vh;
        fitted_view(frame, &vx, &vy, &vw, &vh);
        at.tx = vx + 0.5f * vw, at.sx = vw / width, at.ty = vy + 0.5f * vh, at.sy = vh / height;
    }
    const float full_w = 1.0f / at.sx, full_h = 1.0f / at.sy;
    c->vreg[2][0] = wide_bits(full_w);
    c->vreg[3][0] = wide_bits(full_h);
    c->vreg[0][0] = wide_bits((at.tx + x * at.sx - 0.5f) * full_w / plate);
    c->vreg[1][0] = wide_bits((at.ty - y * at.sy - 0.5f) * full_h);
}
