"""Window mode's frosted plates sample the frame where the renderer draws them: gpu/vk/vk_draw.cpp reports each moved
layout quad (wonder_report_placed), host/wonder_time_wide.c gives the plate's sampling the same map. Compiles both real
functions with gpu/vk/wonder_plan.h and moves a plate by every UI group's rule in wide and tall windows; no game data."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = os.environ.get("WONDER_TEST_CC") or shutil.which("clang") or shutil.which("gcc")
CXX = CC and str(Path(CC).with_name(Path(CC).name.replace("clang", "clang++").replace("gcc", "g++")))

HOS = r'''#pragma once
#include <stdint.h>
typedef struct { uint64_t x[32]; uint64_t vreg[32][2]; uint8_t n, z, c, v; } Ctx;
#ifdef __cplusplus
extern "C" {
#endif
uint32_t recomp_load32(Ctx *c, uint64_t a);
void recomp_store32(Ctx *c, uint64_t a, uint32_t v);
#ifdef __cplusplus
}
#endif
'''

WINDOWS = r'''#pragma once
typedef long long LONG64;
typedef struct { int held; } SRWLOCK;
#define SRWLOCK_INIT {0}
static inline void AcquireSRWLockExclusive(SRWLOCK *l) { l->held = 1; }
static inline void ReleaseSRWLockExclusive(SRWLOCK *l) { l->held = 0; }
'''

HEAD = r'''
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include "hos.h"
#include "wonder_plan.h"
extern "C" {
void hos_wt_plate_layout(Ctx *);
void hos_wt_ui_placed(float, float, float, float, float, float, float);
int hos_wonder_window_aspect = 1;
volatile long long hos_present_count = 1000;
static float picture_aspect, view[4];
static int view_age = 1000;
int hos_wonder_view_value(const char *what, int normal) {
    if (!std::strcmp(what, "AGE")) return view_age;
    return (int)(view[*what == 'X' ? 0 : *what == 'Y' ? 1 : *what == 'W' ? 2 : 3] * 1e6f);
}
uint32_t recomp_load32(Ctx *, uint64_t) { uint32_t u; std::memcpy(&u, &picture_aspect, 4); return u; }
void recomp_store32(Ctx *, uint64_t, uint32_t) { assert(0); }
}
static uint64_t bits(float v) { uint32_t u; std::memcpy(&u, &v, 4); return u; }
static float flt(uint64_t u) { uint32_t w = (uint32_t)u; float v; std::memcpy(&v, &w, 4); return v; }
struct Program {};
struct NvnState {};
struct Targets { uint32_t width, height; };
struct WonderBox { float cx = 0, cy = 0, x0 = 0, x1 = 0, y0 = 0, y1 = 0; };
static WonderBox quad;
static bool wonder_layout_box(const NvnState &, const Program &, WonderBox &b) { b = quad; return true; }
struct Host { void (*wonder_ui_placed)(float, float, float, float, float, float, float); };
static const Host host_table{hos_wt_ui_placed};
static const Host *host = &host_table;
'''

MAIN = r'''
struct Move { float ui_x, ui_y, left, top; };
struct Rect { float u, v, w, h; };

/* what 0x8010b23c..6c samples for a plate at (x, y) of size (w, h): fractions of the picture, y down */
static Rect sample(float x, float y, float w, float h) {
    Ctx c{};
    c.vreg[0][0] = bits(x / w), c.vreg[1][0] = bits(-y), c.vreg[2][0] = bits(1920.0f), c.vreg[3][0] = bits(1080.0f);
    c.vreg[9][0] = bits(w);
    hos_wt_plate_layout(&c);
    const float sw = w / flt(c.vreg[2][0]), sh = h / flt(c.vreg[3][0]);
    return {0.5f + flt(c.vreg[0][0]) * sw, 0.5f + flt(c.vreg[1][0]) / h * sh, sw, sh};
}

/* where the renderer's viewport puts that quad */
static Rect screen(float x, float y, float w, float h, Move m, float W, float H) {
    const float vx = 0.0f * m.ui_x + m.left, vy = 0.0f * m.ui_y + m.top, vw = W * m.ui_x, vh = H * m.ui_y;
    return {(vx + (x + 960.0f) / 1920.0f * vw) / W, (vy + (540.0f - y) / 1080.0f * vh) / H, w / 1920.0f * vw / W,
            h / 1080.0f * vh / H};
}

static bool same(Rect a, Rect b) {
    return std::fabs(a.u - b.u) < 2e-4f && std::fabs(a.v - b.v) < 2e-4f && std::fabs(a.w - b.w) < 2e-4f &&
           std::fabs(a.h - b.h) < 2e-4f;
}

static void draw(float x, float y, float w, float h, Move m, float W, float H) {
    quad = {x, y, x - w / 2, x + w / 2, y - h / 2, y + h / 2};
    wonder_report_placed(NvnState{}, Program{}, Targets{(uint32_t)W, (uint32_t)H}, m.left, m.top, W * m.ui_x, H * m.ui_y);
}

static int check(const char *name, float x, float y, float w, float h, Move m, float W, float H) {
    hos_present_count += 100;   /* (the previous case's quads are old) */
    draw(x, y, w, h, m, W, H);
    hos_present_count += 1;
    const Rect got = sample(x, y, w, h), want = screen(x, y, w, h, m, W, H);
    if (!same(got, want)) {
        std::printf("%s %gx%g: sampled %g %g %g %g, drawn %g %g %g %g\n", name, W, H, got.u, got.v, got.w, got.h, want.u,
                    want.v, want.w, want.h);
        return 1;
    }
    return 0;
}

int main() {
    const float shapes[][2] = {{3840, 1080}, {3440, 1440}, {1440, 1080}, {1920, 1200}, {1080, 1920}, {1080, 2520}};
    int bad = 0;
    for (const auto &shape : shapes) {
        const float W = shape[0], H = shape[1];
        picture_aspect = W / H;
        const float scale = H * (16.0f / 9.0f) / W, ui_x = scale < 1 ? scale : 1, ui_y = 1 / scale < 1 ? 1 / scale : 1;
        const Move fitted{ui_x, ui_y, W * (1 - ui_x) / 2, H * (1 - ui_y) / 2};
        const wonder_plan::Plan p = wonder_plan::plan(W, H);
        auto with = [&](float dx, float dy) { Move m = fitted; m.left += dx; m.top += dy; return m; };
        auto pause = [&](float k, float top) { return Move{1920 * k / W, 1080 * k / H, p.ex, top}; };
        bad += check("fitted", 100, 50, 400, 200, fitted, W, H);
        bad += check("corner HUD", -760, 440, 300, 120, Move{ui_x, ui_y, 0, 0}, W, H);
        bad += check("intro left anchor", -700, -100, 360, 100, Move{ui_x, ui_y, 0, fitted.top}, W, H);
        bad += check("full-width band", 0, 480, 1600, 100, Move{1, ui_y, 0, fitted.top}, W, H);
        bad += check("docked header", -500, 470, 600, 90, with(0, p.header_dy), W, H);
        bad += check("docked footer", -500, -480, 600, 90, with(0, p.footer_dy), W, H);
        bad += check("footer prompts", 650, -480, 500, 80, with(p.prompts_dx, p.footer_dy), W, H);
        bad += check("Saving indicator, bottom right", 760, -440, 320, 90, with(p.prompts_dx, p.footer_dy), W, H);
        bad += check("pause controls", -620, -200, 500, 400, pause(p.pause_k, p.pause_top), W, H);
        bad += check("pause details", 300, 100, 900, 600, pause(p.k, p.pause_detail_top), W, H);
        bad += check("map HUD", -800, 420, 280, 110, Move{ui_x, ui_y, p.map_hud_x, p.map_hud_y}, W, H);
        const wonder_plan::Card card = wonder_plan::map_card(W, H, p, 700, 300);
        bad += check("map card", 700, 300, 342, 250, Move{1920 * card.k / W, 1080 * card.k / H, card.x, card.y}, W, H);

        /* a docked counter sliding in: the report is a step behind and still carries the group's map */
        hos_present_count += 100;
        draw(-800, 440, 300, 120, Move{ui_x, ui_y, 0, 0}, W, H);
        bad += !same(sample(-760, 440, 300, 120), screen(-760, 440, 300, 120, Move{ui_x, ui_y, 0, 0}, W, H));
        /* two groups at one place: the quad of the plate's width wins */
        hos_present_count += 100;
        draw(0, 0, 1920, 1080, Move{1, 1, 0, 0}, W, H);
        draw(0, 0, 500, 300, fitted, W, H);
        bad += !same(sample(0, 0, 500, 300), screen(0, 0, 500, 300, fitted, W, H));
        /* no report, or an old one (the first frame a plate shows): inside the centred 16:9 part, as it was */
        hos_present_count += 100;
        bad += !same(sample(-760, 440, 300, 120), screen(-760, 440, 300, 120, fitted, W, H));
    }
    /* during play the layout sits in the camera's view (bottom of a tall window); reported or not, the plate follows */
    picture_aspect = 4.0f / 3.0f, view_age = 1, view[0] = 0, view[1] = 0.25f, view[2] = 1, view[3] = 0.75f;
    const Move play{1, 0.75f, 0, 1080 * 0.25f};
    hos_present_count += 100;
    bad += !same(sample(100, 50, 400, 200), screen(100, 50, 400, 200, play, 1440, 1080));
    bad += check("view rect", 100, 50, 400, 200, play, 1440, 1080);
    /* 16:9 and a fixed aspect choice: the game's own values, whatever was reported */
    Ctx c{};
    c.vreg[0][0] = bits(0.5f), c.vreg[1][0] = bits(-3.0f), c.vreg[2][0] = bits(1920.0f), c.vreg[3][0] = bits(1080.0f);
    c.vreg[9][0] = bits(300.0f);
    const Ctx stock = c;
    draw(150, 3, 300, 100, Move{0.5f, 0.5f, 10, 20}, 1920, 1080);
    picture_aspect = 16.0f / 9.0f;
    hos_wt_plate_layout(&c);
    bad += std::memcmp(&c, &stock, sizeof c) != 0;
    picture_aspect = 32.0f / 9.0f, hos_wonder_window_aspect = 0;
    hos_wt_plate_layout(&c);
    bad += std::memcmp(&c, &stock, sizeof c) != 0;
    std::printf("%d wrong\n", bad);
    return bad != 0;
}
'''


def renderer():
    return (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")


class Wiring(unittest.TestCase):
    def test_report_follows_every_move(self):
        draw = renderer()
        call = draw.index("        wonder_report_placed(s, p, live_at, vx, vy, vw, vh);")
        place = draw.index("    vh *= ui_y;\n")
        self.assertLess(place, call)
        self.assertNotIn("ui_left", draw[place:call])
        self.assertNotIn("vx =", draw[place:call])
        guard = draw[draw.rindex("    if (", 0, call):call]
        self.assertIn("live && ui_scale != 1.0f", guard)
        self.assertIn("wonder_native_ui_target(live_at)", guard)
        backend = (ROOT / "host/rx_backend.c").read_text(encoding="utf-8")
        self.assertIn("    hos_wt_ui_placed,", backend)
        self.assertIn("h->version < 56 ? offsetof(MkwVkHost, wonder_ui_placed)",
                      (ROOT / "gpu/vk/vk_main.cpp").read_text(encoding="utf-8"))


@unittest.skipUnless(CC, "no C compiler (set WONDER_TEST_CC)")
class Sampling(unittest.TestCase):
    def test_every_group(self):
        draw = renderer()
        start = draw.index("static void wonder_report_placed(")
        report = draw[start:draw.index("\n}\n", start) + 3]
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "hos.h").write_text(HOS)
            (tmp / "windows.h").write_text(WINDOWS)
            shutil.copy(ROOT / "host" / "wonder_time_wide.c", tmp)
            shutil.copy(ROOT / "gpu" / "vk" / "wonder_plan.h", tmp)
            (tmp / "main.cpp").write_text(HEAD + report + MAIN)
            exe = tmp / ("t.exe" if os.name == "nt" else "t")
            flags = ["-O1", "-I", str(tmp)]
            subprocess.run([CC, *flags, "-c", str(tmp / "wonder_time_wide.c"), "-o", str(tmp / "wide.o")], check=True)
            subprocess.run([CXX, *flags, "-std=c++17", str(tmp / "main.cpp"), str(tmp / "wide.o"), "-o", str(exe)],
                           check=True)
            run = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
