"""Camera areas on a wider picture (nx2/wonder_time_wide.py, host/wonder_time_wide.c, the backdrop margins of
host/hos_wide_size.h): areas keep the stock width, a limit narrower than the wide view is centred, and 16:9, 16:10 and
4:3 keep the game's own values. Compiles the real handlers against emulations of the game's arithmetic; no game data."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import wonder_time_wide as T  # noqa: E402

CC = os.environ.get("WONDER_TEST_CC") or shutil.which("clang") or shutil.which("gcc")

HOS = r'''#pragma once
#include <stdint.h>
typedef struct { uint64_t x[32]; uint64_t vreg[32][2]; uint8_t n, z, c, v; } Ctx;
uint32_t recomp_load32(Ctx *c, uint64_t a);
void recomp_store32(Ctx *c, uint64_t a, uint32_t v);
'''

WINDOWS = r'''#pragma once
typedef long long LONG64;
typedef struct { int held; } SRWLOCK;
#define SRWLOCK_INIT {0}
static inline void AcquireSRWLockExclusive(SRWLOCK *l) { l->held = 1; }
static inline void ReleaseSRWLockExclusive(SRWLOCK *l) { l->held = 0; }
'''

SOURCE = r'''
#include <assert.h>
#include <float.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>
#include "hos.h"
#include "hos_wide_size.h"

void hos_wt_stock_width(Ctx *, int);
void hos_wt_centre_limits(Ctx *);
void hos_wt_photo_area(Ctx *);
void hos_wt_plate_layout(Ctx *);
int hos_wonder_window_aspect;
volatile LONG64 hos_present_count;
static float picture_aspect, buffer[8];   /* +0x118: ... +0x120 size, +0x128 min, +0x130 max */
static int view_age = 1000, view_rect[4];
int hos_wonder_view_value(const char *what, int normal) {
    if (!strcmp(what, "AGE")) return view_age;
    return view_rect[*what == 'X' ? 0 : *what == 'Y' ? 1 : *what == 'W' ? 2 : 3];
}

static uint8_t image[0x3aa0600];
static float camera_half;
static uint32_t bits(float v) { uint32_t u; memcpy(&u, &v, 4); return u; }
static float flt(uint64_t u) { uint32_t w = (uint32_t)u; float v; memcpy(&v, &w, 4); return v; }
static uint32_t at(size_t o) { uint32_t u; memcpy(&u, image + o, 4); return u; }
uint32_t recomp_load32(Ctx *c, uint64_t a) {
    if (a == 0x82c72098ull) return at(0x2c72098);
    if (a == 0x82c71b14ull) return bits(picture_aspect);
    if (a >= 0x2000 + 0x120 && a < 0x2000 + 0x140) return bits(buffer[(a - 0x2000 - 0x120) / 4]);
    assert(a == c->x[19] + 0x1d0);
    return bits(camera_half);
}

void recomp_store32(Ctx *c, uint64_t a, uint32_t v) {
    assert(a >= 0x2000 + 0x128 && a < 0x2000 + 0x138);
    buffer[(a - 0x2000 - 0x120) / 4] = flt(v);
}

#define STOCK_W 0x41dc71c9u
static const struct { size_t o; uint32_t stock; float margin; } backdrop[] = {
    {0x2c71d3c, 0xc18e38e5, -4.0f}, {0x2c71dec, 0x418e38e5, 4.0f}};
/* width, height, wider than 16:9 */
static const struct { unsigned w, h; int wide; } shapes[] = {
    {1920, 1080, 0}, {2560, 1440, 0}, {2560, 1600, 0}, {1440, 1080, 0},
    {5120, 2160, 1}, {3440, 1440, 1}, {3840, 1600, 1}, {7680, 2160, 1}};

static void fill(void) {
    const size_t o[] = {0x2c72098, 0x2c720f4, 0x2c72234, 0x3aa0568, 0x3aa0570, 0x2c722f4, 0x2c71d3c, 0x2c71dec};
    const uint32_t v[] = {STOCK_W, 0xc15c71c9, 0x415c71c9, STOCK_W, STOCK_W, 0x41000002, 0xc18e38e5, 0x418e38e5};
    for (int i = 0; i < 8; i++) memcpy(image + o[i], &v[i], 4);
}

/* 0x8043dc70..0x8043eb10: the camera clamps to the left limit, then to the right one */
static float game_clamp(float x, float left, float right, float half) {
    if (left < FLT_MAX && left + half > x) x = left + half;
    if (right > -FLT_MAX && right - half < x) x = right - half;
    return x;
}

static void limits(Ctx *c, float left, float right, float half) {
    camera_half = half;
    c->vreg[1][0] = bits(left), c->vreg[0][0] = bits(right);
    hos_wt_centre_limits(c);
}

int main(void) {
    static Ctx c;
    c.x[19] = 0x1000;
    fill();
    float was = 16.0f / 9.0f;
    /* every shape in turn, then back to the first: a live change in either direction */
    for (int n = 0; n <= (int)(sizeof shapes / sizeof *shapes); n++) {
        const int i = n % (int)(sizeof shapes / sizeof *shapes);
        const float ratio = (float)shapes[i].w / shapes[i].h;
        hos_wonder_rewiden_view(image, sizeof image, was, ratio);
        was = ratio;
        const float factor = hos_wonder_view_factor(ratio), view = flt(at(0x2c72098));
        assert((factor > 1.0f) == shapes[i].wide);

        /* the backdrop margins: half the view and 4, the stock bits when not wider */
        for (int k = 0; k < 2; k++) {
            if (!shapes[i].wide) assert(at(backdrop[k].o) == backdrop[k].stock);
            else assert(fabsf(flt(at(backdrop[k].o)) - (backdrop[k].margin < 0 ? -0.5f : 0.5f) * view - backdrop[k].margin) < 1e-4f);
        }

        /* the hooked loads give the stock width, whatever the picture */
        const int regs[] = {0, 1, 4, 6};
        for (int k = 0; k < 4; k++) {
            c.vreg[regs[k]][0] = at(0x2c72098);
            hos_wt_stock_width(&c, regs[k]);
            assert(c.vreg[regs[k]][0] == STOCK_W);
            if (!shapes[i].wide) assert(at(0x2c72098) == STOCK_W);   /* (nothing changed) */
        }

        /* 0x80858e80: an area's frame grows by 35.5556 - max(width, area); it must never shrink a one-screen area */
        const float frame = 35.555557f, room = flt(STOCK_W);
        assert(frame - fmaxf(flt(c.vreg[6][0]), room) > 7.9f);
        if (ratio > 2.3f) assert(frame - fmaxf(view, room) < 0.0f);   /* (what the widened load did) */

        /* a one-screen room, and a locked one (35.5556): centred; limits wider than the view: untouched */
        const float half = 0.5f * view, centre = 100.0f;
        const float widths[] = {room, frame, 200.0f};
        for (int k = 0; k < 3; k++) {
            const float l = centre - 0.5f * widths[k], r = centre + 0.5f * widths[k];
            limits(&c, l, r, half);
            const float nl = flt(c.vreg[1][0]), nr = flt(c.vreg[0][0]);
            if (!shapes[i].wide || widths[k] >= view) assert(c.vreg[1][0] == bits(l) && c.vreg[0][0] == bits(r));
            else {
                for (float x = 0.0f; x <= 200.0f; x += 25.0f) assert(fabsf(game_clamp(x, nl, nr, half) - centre) < 1e-3f);
                assert(fabsf(game_clamp(0.0f, l, r, half) - centre) > 0.5f);   /* (stock: off centre) */
            }
        }
        /* no limit on a side: untouched */
        limits(&c, FLT_MAX, 120.0f, half);
        assert(c.vreg[1][0] == bits(FLT_MAX) && c.vreg[0][0] == bits(120.0f));
        limits(&c, 90.0f, -FLT_MAX, half);
        assert(c.vreg[1][0] == bits(90.0f) && c.vreg[0][0] == bits(-FLT_MAX));
    }
    /* the photo: a 1280 x 720 frame buffer over the whole picture */
    c.x[21] = 0x2000;
    for (int i = 0; i < (int)(sizeof shapes / sizeof *shapes) + 1; i++) {
        const int window = i == (int)(sizeof shapes / sizeof *shapes);
        picture_aspect = window ? 32.0f / 9.0f : (float)shapes[i].w / shapes[i].h;
        view_age = window ? 1 : 1000;
        view_rect[0] = 200000, view_rect[1] = 250000, view_rect[2] = 500000, view_rect[3] = 750000;
        const float stock[] = {1280, 720, 0, 0, 1280, 720, 0, 0};
        memcpy(buffer, stock, sizeof stock);
        hos_wt_photo_area(&c);
        assert(buffer[0] == 1280 && buffer[1] == 720);
        const float left = buffer[2], top = -buffer[3], w = buffer[4] - buffer[2], h = buffer[5] - buffer[3];
        /* the part of the picture the photo shows, as fractions of it */
        const float x = -left / w, y = -top / h, pw = 1280 / w, ph = 720 / h;
        if (window) {
            assert(fabsf(x - 0.2f) < 1e-5f && fabsf(y - 0.25f) < 1e-5f && fabsf(pw - 0.5f) < 1e-5f && fabsf(ph - 0.75f) < 1e-5f);
        } else if (fabsf(picture_aspect / (16.0f / 9.0f) - 1.0f) <= 0.01f) {
            assert(!memcmp(buffer, stock, sizeof stock));
        } else {
            assert(fabsf(x + 0.5f * pw - 0.5f) < 1e-5f && fabsf(y + 0.5f * ph - 0.5f) < 1e-5f);   /* centred */
            assert(fabsf(picture_aspect * pw / ph - 16.0f / 9.0f) < 1e-4f);                        /* 16:9 */
            assert(fabsf(pw - 1.0f) < 1e-5f || fabsf(ph - 1.0f) < 1e-5f);                          /* as large as fits */
        }
    }
    /* a frosted plate in Window mode samples what the fitted layout puts it over */
    for (int i = 0; i < (int)(sizeof shapes / sizeof *shapes) + 1; i++) {
        const int tall = i == (int)(sizeof shapes / sizeof *shapes);   /* (play: the view rect, at the bottom) */
        picture_aspect = tall ? 4.0f / 3.0f : (float)shapes[i].w / shapes[i].h;
        view_age = tall ? 1 : 1000;
        view_rect[0] = 0, view_rect[1] = 250000, view_rect[2] = 1000000, view_rect[3] = 750000;
        const float game = 16.0f / 9.0f, ratio = picture_aspect / game;
        const float w = ratio > 1.0f ? 1.0f / ratio : 1.0f, h = ratio > 1.0f ? 1.0f : ratio;
        const float top = tall ? 0.25f : 0.5f * (1.0f - h), left = 0.5f * (1.0f - w);
        const float pw = 400.0f, ph = 200.0f, px = 900.0f, py = 300.0f;   /* (plate size and place, y up) */
        for (int on = 0; on < 2; on++) {
            hos_wonder_window_aspect = on;
            c.vreg[0][0] = bits(px / pw), c.vreg[1][0] = bits(-py), c.vreg[2][0] = bits(1920.0f), c.vreg[3][0] = bits(1080.0f);
            c.vreg[8][0] = bits(ph), c.vreg[9][0] = bits(pw);
            hos_wt_plate_layout(&c);
            /* as 0x8010b24c..6c: the sampled middle and size, fractions of the picture from its middle */
            const float sw = pw / flt(c.vreg[2][0]), sh = ph / flt(c.vreg[3][0]);
            const float u = 0.5f + flt(c.vreg[0][0]) * sw, v = 0.5f + flt(c.vreg[1][0]) / ph * sh;
            if (!on || fabsf(ratio - 1.0f) <= 0.01f) {
                assert(c.vreg[2][0] == bits(1920.0f) && c.vreg[0][0] == bits(px / pw) && c.vreg[1][0] == bits(-py));
                continue;
            }
            assert(fabsf(u - (left + w * (0.5f + px / 1920.0f))) < 1e-4f && fabsf(sw - w * pw / 1920.0f) < 1e-5f);
            assert(fabsf(v - (top + h * (0.5f - py / 1080.0f))) < 1e-4f && fabsf(sh - h * ph / 1080.0f) < 1e-5f);
        }
    }
    puts("ok");
    return 0;
}
'''


class Sites(unittest.TestCase):
    def test_rows(self):
        others = set()
        for name in ("graph", "camera", "actors", "player"):   # (the other groups' rows, where present)
            if (ROOT / "nx2" / ("wonder_time_%s.py" % name)).exists():
                others |= {row[0] for row in __import__("wonder_time_" + name).SITES}
        pcs = [pc for pc, _, _ in T.SITES]
        self.assertEqual(len(pcs), len(set(pcs)))
        self.assertFalse(others & set(pcs))
        for pc, word, code in T.SITES:
            self.assertEqual(pc % 4, 0)
            self.assertTrue(code.startswith("hos_wt_"))


@unittest.skipUnless(CC, "no C compiler (set WONDER_TEST_CC)")
class Handlers(unittest.TestCase):
    def test_areas_and_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "hos.h").write_text(HOS)
            (tmp / "windows.h").write_text(WINDOWS)
            shutil.copy(ROOT / "host" / "wonder_time_wide.c", tmp)
            shutil.copy(ROOT / "host" / "hos_wide_size.h", tmp)
            (tmp / "main.c").write_text(SOURCE)
            exe = tmp / ("t.exe" if os.name == "nt" else "t")
            subprocess.run([CC, "-O1", "-Wall", "-Wno-unused-function", "-I", str(tmp), str(tmp / "main.c"),
                            str(tmp / "wonder_time_wide.c"), "-o", str(exe)] + ([] if os.name == "nt" else ["-lm"]),
                           check=True)
            run = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
