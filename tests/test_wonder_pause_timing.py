"""A Wonder pause press holds console 60 Hz timing long enough for the blur snapshot.

Above 60 fps the host's real-time step (host/nn_vi.c realtime_step) publishes each frame's fractional seconds
(hos_frame_seconds_bits). A course's pause screen snapshots the world into its blur chain as the transition opens; with the
fractional step, a transition frame came before the world was drawn, the copy read an emptied target, and the right side of
the pause screen was flat blue. npad_states (host/nn_hid.c) calls hos_wonder_pause_press on a new PLUS/MINUS press; the
host then holds the frame cap at 60 and publishes a whole 1/60 s step for 400 ms from the first present that sees the press,
so the transition runs at console timing, and gives the chosen cap back afterwards.

Here the real cap selection, pause hold and realtime_step are cut out of host/nn_vi.c and compiled with CPU stubs. Checks:
- at a cap above 60 the fixture's 144 fps frames publish 1/144 s before the press;
- a press publishes exactly 1/60 s and activates the 60 cap at once (the press frame may already use the step), even
  across a long frame before its first present; that present starts the 400 ms window and keeps 1/60 s, and the following
  fast frames keep 1/60 s instead of averaging their own time;
- the hold ends at 400 ms, restores the chosen cap, and the measured frame time returns;
- at the console's own 60 cap the press does not change the ordinary measured step;
- npad_states calls hos_wonder_pause_press on the PLUS/MINUS rising edge before hold-toggle handling.

python -I -B tests/test_wonder_pause_timing.py [--cc gcc]
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block  # noqa: E402

RUN_ALL_ARGS = ["--cc", "{cc}"]
ROOT = Path(__file__).resolve().parents[1]
COOP_STUBS = (ROOT / "tests" / "coop_stubs.h").read_text(encoding="utf-8")
ENV_ON_H = str(ROOT / "gpu" / "vk" / "compat" / "longshot_env.h")

FIXTURE = r'''#define _CRT_SECURE_NO_WARNINGS
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL:%d %s\n", __LINE__, #x); exit(1); } } while (0)
typedef void Ctx;
/* No guest named-event manager in this timing fixture. */
static uint64_t recomp_load64(Ctx *ctx, uint64_t addr) { (void)ctx; (void)addr; return 0; }
/* No gateway info or renderer present in these frame-timing fixtures. */
static int hos_mem_region(uint64_t addr, uint64_t size) { (void)addr; (void)size; return 0; }
static uint32_t recomp_load32(Ctx *ctx, uint64_t addr) { (void)ctx; (void)addr; return 0; }
static volatile int wonder_online_hold;
void rx_option_set(int id, int value) { (void)id; (void)value; }
void hos_wonder_cheats_clear(void) {}
static uint8_t guest[0x4000];
#define GP(a) ((void *)(guest + (a)))
#define MOD 0x1000u
static int64_t now = 1000000000LL;
static void hos_log(const char *fmt, ...) { (void)fmt; }
int hos_ini_option(const char *key, int otherwise) { (void)key; return otherwise; }
volatile uint64_t hos_gfx_module = 0;   /* (Wonder: its own step branch) */
volatile uint64_t hos_step_probe = 0, hos_res_module, hos_wonder_step_probe = 0x2000;
volatile int hos_fixed_resolution, hos_dynres_runs, hos_scene_rgba16f;
volatile uint32_t hos_fixed_scale_bits;
volatile float hos_text_scale, hos_camera_scale;
volatile uint32_t hos_frame_seconds_bits;
@OPTS@
int rx_option(int id, int otherwise) { return id == 0 ? 1 : otherwise; }   /* (Game speed Real time) */
static int64_t hos_now_ns(void) { return now; }
int rx_control_frame_info(int64_t *frame, int64_t *draws, int *width, int *height) {
    (void)frame; (void)draws; (void)width; (void)height; return 0;
}
@HOST@
void hos_wonder_rotation_reset(void) {}
static uint32_t bits_of(float f) { uint32_t b; memcpy(&b, &f, 4); return b; }
static uint32_t step_bits(void) { return __atomic_load_n(&hos_frame_seconds_bits, __ATOMIC_RELAXED); }
static float step_seconds(void) { float f = 0; const uint32_t b = step_bits(); memcpy(&f, &b, 4); return f; }
static int near(float a, double b) { return a > b * 0.999 && a < b * 1.001; }
static void present(int64_t at) { now = at; fps_refresh(), realtime_step(now, now, fps_max()); }
static void frames(int n, double seconds) {
    for (int i = 0; i < n; i++) present(now + (int64_t)(seconds * 1e9));
}
int main(int argc, char **argv) {
    (void)argc;
    const double fps = 144.0;
    const int chosen = atoi(argv[1]);
    int *limit = (int *)GP(MOD + 0xfc), *rate = (int *)GP(MOD + 0x2c8);
    *limit = 60, *rate = 60;
    fps_refresh(), realtime_step(now, now, fps_max());
    frames(30, 1.0 / fps);
    CHECK(fps_max() == chosen);
    CHECK(near(step_seconds(), 1.0 / fps));   /* (the fractional step this fix has to replace at the press) */
    const int64_t pressed = now;
    hos_wonder_pause_press();
    if (chosen == 60) {
        /* The console cap already has its own ordinary step: the press does not force 1/60 s over a measured frame. */
        CHECK(fps_max() == 60);
        frames(5, 1.0 / fps);
        CHECK(near(step_seconds(), 1.0 / fps));
        printf("PASS: cap 60 keeps its ordinary measured step after a pause press\n");
        return 0;
    }
    CHECK(fps_max() == 60);   /* (the cap holds at once, before the first present after the press) */
    CHECK(step_bits() == bits_of(1.0f / 60.0f));   /* (the press frame itself gets the console step) */
    /* A hitch before that first present must not use up the 400 ms window: armed holds until the present and starts it. */
    now = pressed + 500000000LL;
    CHECK(fps_max() == 60);
    present(now);
    CHECK(step_bits() == bits_of(1.0f / 60.0f));   /* (exact 1/60 s, not the 1/144 s average) */
    const int64_t started = now;
    for (int i = 1; i <= 5; i++) {
        present(started + (int64_t)(i * 1e9 / fps));
        CHECK(fps_max() == 60);
        CHECK(step_bits() == bits_of(1.0f / 60.0f));
    }
    present(started + 399000000LL);
    CHECK(fps_max() == 60);
    CHECK(step_bits() == bits_of(1.0f / 60.0f));
    now = started + 400000000LL;
    CHECK(fps_max() == chosen);   /* (the hold ends at 400 ms: the chosen cap returns) */
    fps_refresh(), realtime_step(now, now, fps_max());
    CHECK(step_bits() != bits_of(1.0f / 60.0f));
    frames(30, 1.0 / fps);
    CHECK(fps_max() == chosen);
    CHECK(near(step_seconds(), 1.0 / fps));
    printf("PASS: cap %d pauses at exact 60 Hz / 1/60 s for 400 ms, then returns to %d\n", chosen, chosen);
    return 0;
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="gcc")
    a = p.parse_args()

    hid = (ROOT / "host" / "nn_hid.c").read_text(encoding="utf-8")
    npad = block(hid, "static void npad_states(")
    pause = "const uint64_t pause = buttons & ~toggles.previous & ((1ULL << B_PLUS) | (1ULL << B_MINUS));"
    call = "if (pause) { void hos_wonder_pause_press(void); hos_wonder_pause_press(); }"
    if pause not in npad or call not in npad or not npad.index(pause) < npad.index(call) < npad.index("hold_toggle_apply("):
        raise SystemExit("host/nn_hid.c: npad_states does not hold the pause timing on the PLUS/MINUS rising edge")

    vi = (ROOT / "host" / "nn_vi.c").read_text(encoding="utf-8")
    fps = vi[vi.index("enum { FPS_UNCAPPED"):]
    end = fps.index(block(vi, "static int fps_max(void) {")) + len(block(vi, "static int fps_max(void) {"))
    fps = fps[:end]
    host = "\n".join([block(vi, "static float text_scale("), block(vi, "static float camera_scale("), fps] +
                     [block(vi, m) for m in ("static int wonder_transition_play_ready(", "static int wonder_transition_render_ready(", "static int realtime_rate(", "static void realtime_step(")])
    opts = "\n".join(re.findall(r"enum \{ HOS_OPT_[^}]*\};", (ROOT / "gpu" / "vk" / "vk_api.h").read_text(encoding="utf-8")))
    fixture = FIXTURE.replace("@OPTS@", opts).replace("@HOST@", host)
    with tempfile.TemporaryDirectory(prefix="pause-timing-") as tmp:
        c = Path(tmp) / "fixture.c"
        exe = Path(tmp) / "fixture.exe"
        c.write_text('#include "' + (ROOT / "host" / "wonder_step_filter.h").as_posix() + '"\n' + COOP_STUBS + fixture, encoding="utf-8")
        subprocess.run([a.cc, "-std=c11", "-include", ENV_ON_H, "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                        str(c), "-o", str(exe)], check=True)
        for cap in ("60", "144", "1000"):
            env = {k: v for k, v in os.environ.items() if not k.startswith("HOS_")}
            env["HOS_FPS_MAX"] = cap
            subprocess.run([str(exe), cap], env=env, check=True)


if __name__ == "__main__":
    main()
