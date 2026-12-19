"""Wonder's frame-cap holds after the fractional-time fixes.

Compiles the real cap selection, scene/load hooks and realtime_step from
host/nn_vi.c with CPU stubs. Checks:
- the Poplin-house scene and scripted-event activity no longer hold the
  selected frame cap at 60 (90/120/137/240 keep the chosen rate; above 240
  only the preserved course-load hold changes it);
- course and world-map load holds still cap above 240 FPS to 60, publish
  1/60 s while loading, and return the selected rate/cadence afterwards;
- 240 FPS and below are not capped by the load holds;
- the pause hold and movie/cap selection keep their existing behavior.

python -I -B tests/test_wonder_hold_policy.py [--cc clang]
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ENV_ON_H = str(ROOT / "gpu" / "vk" / "compat" / "longshot_env.h")

FIXTURE = r'''#define _CRT_SECURE_NO_WARNINGS
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL:%d %s\n", __LINE__, #x); exit(1); } } while (0)
typedef void Ctx;
static uint64_t recomp_load64(Ctx *ctx, uint64_t addr) { (void)ctx; (void)addr; return 0; }
static uint32_t recomp_load32(Ctx *ctx, uint64_t addr) { (void)ctx; (void)addr; return 0; }
static int hos_mem_region(uint64_t addr, uint64_t size) { (void)addr; (void)size; return 0; }
static volatile int wonder_online_hold;
void rx_option_set(int id, int value) { (void)id; (void)value; }
static uint8_t guest[0x4000];
#define GP(a) ((void *)(guest + (a)))
#define MOD 0x1000u
static int64_t now = 1000000000LL;
static void hos_log(const char *fmt, ...) { (void)fmt; }
int hos_ini_option(const char *key, int otherwise) { (void)key; return otherwise; }
volatile uint64_t hos_gfx_module = 0;
volatile uint64_t hos_step_probe = 0, hos_res_module, hos_wonder_step_probe = 0x2000;
volatile int hos_fixed_resolution, hos_dynres_runs, hos_scene_rgba16f;
volatile uint32_t hos_fixed_scale_bits;
volatile float hos_text_scale, hos_camera_scale;
volatile uint32_t hos_frame_seconds_bits;
@OPTS@
int rx_option(int id, int otherwise) { return id == 0 ? 1 : otherwise; }   /* (Game speed Real time) */
static int64_t hos_now_ns(void) { return now; }
static int64_t fake_frame, fake_draws;
int rx_control_frame_info(int64_t *frame, int64_t *draws, int *width, int *height) {
    (void)width; (void)height;
    if (!frame || !draws || !fake_frame) return 0;
    *frame = fake_frame++; *draws = fake_draws; fake_draws += 200;
    return 1;
}
@HOST@
static int rotation_resets;
void hos_wonder_rotation_reset(void) { ++rotation_resets; }
static uint32_t bits_of(float f) { uint32_t b; memcpy(&b, &f, 4); return b; }
static uint32_t step_bits(void) { return __atomic_load_n(&hos_frame_seconds_bits, __ATOMIC_RELAXED); }
static float step_seconds(void) { float f = 0; const uint32_t b = step_bits(); memcpy(&f, &b, 4); return f; }
static int near(float a, double b) { return a > b * 0.999 && a < b * 1.001; }
static void present(int64_t at) { now = at; realtime_step(now); }
static void frames(int n, double seconds) {
    for (int i = 0; i < n; i++) present(now + (int64_t)(seconds * 1e9));
}
int main(int argc, char **argv) {
    (void)argc;
    const int chosen = atoi(argv[1]);
    const char *mode = argv[2];
    int *limit = (int *)GP(MOD + 0xfc), *rate = (int *)GP(MOD + 0x2c8);
    *limit = 60; *rate = 60;
    realtime_step(now);
    frames(30, 1.0 / 144.0);
    CHECK(fps_max() == chosen);
    if (!strcmp(mode, "normal")) {
        /* Scripted-event activity is only load-release bookkeeping, never a cap hold. */
        hos_wonder_event_tick();
        CHECK(fps_max() == chosen);
        /* Poplin-house scene-open hook still wires the load holds (and no house hold). */
        hos_wonder_scene_open("/Stage/StageLoadInfo/Course510_Course.game__stage__StageLoadInfo.bgyml");
        CHECK(rotation_resets == 1);
        if (chosen > 240) {
            CHECK(fps_max() == 60);              /* (the preserved course-load hold) */
            now += 12001000000LL;                /* (idle timeout expires) */
            CHECK(fps_max() == chosen);          /* (the house scene alone does not hold) */
        } else {
            CHECK(fps_max() == chosen);          /* (240 and below: no house/load hold) */
        }
        /* World-map music clears the course hold; Title also does. */
        hos_wonder_scene_open("/Sound/Resource/Stream/BGM_World_01.bwav");
        CHECK(rotation_resets == 1);
        hos_wonder_scene_open("/Stage/StageLoadInfo/Title.game__stage__StageLoadInfo.bgyml");
        CHECK(rotation_resets == 2);
        CHECK(fps_max() == chosen);
        printf("PASS: cap %d normal/event/house\n", chosen);
        return 0;
    }
    if (!strcmp(mode, "pause")) {
        const int64_t pressed = now;
        hos_wonder_pause_press();
        if (chosen > 60) {
            CHECK(fps_max() == 60);
            CHECK(step_bits() == bits_of(1.0f / 60.0f));
            present(now);
            CHECK(fps_max() == 60);
            now = pressed + 399000000LL;
            CHECK(fps_max() == 60);
            now = pressed + 400000000LL;
            CHECK(fps_max() == chosen);
        } else {
            CHECK(fps_max() == 60);
            present(now);
            CHECK(fps_max() == 60);
        }
        printf("PASS: cap %d pause hold preserved\n", chosen);
        return 0;
    }
    if (!strcmp(mode, "course")) {
        hos_wonder_scene_open("/Stage/StageLoadInfo/Course123_Course.game__stage__StageLoadInfo.bgyml");
        if (chosen > 240) {
            CHECK(fps_max() == 60);
            present(now);
            CHECK(step_bits() == bits_of(1.0f / 60.0f));
            now += 12001000000LL;
            CHECK(fps_max() == chosen);
            present(now);                        /* release: fresh step at 180 warm-up cap */
            CHECK(fps_max() == 180);
            CHECK(step_bits() == bits_of(1.0f / 180.0f));
            now += 3000000001LL;                 /* (warm-up expires, selected rate returns) */
            CHECK(fps_max() == chosen);
        } else {
            CHECK(fps_max() == chosen);
            present(now);
            CHECK(fps_max() == chosen);
        }
        printf("PASS: cap %d course load hold\n", chosen);
        return 0;
    }
    if (!strcmp(mode, "map")) {
        hos_wonder_scene_open("/Stage/StageLoadInfo/World001.game__stage__StageLoadInfo.bgyml");
        if (chosen > 240) {
            CHECK(fps_max() == 60);
            present(now);
            CHECK(step_bits() == bits_of(1.0f / 60.0f));
            now += 1501000000LL;
            CHECK(fps_max() == chosen);
            present(now);
            CHECK(fps_max() == 180);
            CHECK(step_bits() == bits_of(1.0f / 180.0f));
            now += 3000000001LL;
            CHECK(fps_max() == chosen);
        } else {
            CHECK(fps_max() == chosen);
            present(now);
            CHECK(fps_max() == chosen);
        }
        printf("PASS: cap %d world-map spawn hold\n", chosen);
        return 0;
    }
    if (!strcmp(mode, "map_ready")) {
        if (chosen > 240) {
            hos_wonder_scene_open("/Stage/StageLoadInfo/World001.game__stage__StageLoadInfo.bgyml");
            hos_wonder_scene_open("/Sound/Resource/Stream/BGM_World_01.bwav");
            CHECK(fps_max() == 60);
            present(now);
            CHECK(step_bits() == bits_of(1.0f / 60.0f));
            fake_frame = 1; fake_draws = 200;
            int released = 0;
            for (int i = 0; i < 30 && !released; i++) {
                now += 1000000LL;
                present(now);                    /* (transition_render_ready runs in realtime_step) */
                if (fps_max() == chosen && step_bits() == bits_of(1.0f / (float)chosen))
                    released = 1;
                else
                    CHECK(step_bits() == bits_of(1.0f / 60.0f));
            }
            CHECK(released);                     /* (map picture ready releases straight to chosen cap) */
            fake_frame = 0;
        }
        printf("PASS: cap %d world-map render-ready release\n", chosen);
        return 0;
    }
    return 2;
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default=os.environ.get("WONDER_TEST_CC") or shutil.which("clang") or "gcc")
    a = p.parse_args()
    vi = (ROOT / "host" / "nn_vi.c").read_text(encoding="utf-8")
    # Structural guards for the removed holds and preserved shared tracking.
    if "wonder_house_hold" in vi or "wonder_event_hold" in vi:
        raise SystemExit("host/nn_vi.c still has a house/event frame-cap hold")
    for needle in ("hos_wonder_scene_open(", "wonder_map_spawn_open(p);", "wonder_course_load_open(p);",
                   "wonder_load_native_hold()", "wonder_pause_hold()", "hos_wonder_event_tick(void)"):
        if needle not in vi:
            raise SystemExit(f"host/nn_vi.c lost preserved hook: {needle}")
    fps = vi[vi.index("enum { FPS_UNCAPPED"):]
    end = fps.index(block(vi, "static int fps_max(void) {")) + len(block(vi, "static int fps_max(void) {"))
    fps = fps[:end]
    host = "\n".join([block(vi, "static float text_scale("), block(vi, "static float camera_scale("),
                      fps, block(vi, "static int wonder_transition_render_ready("),
                      block(vi, "static int realtime_rate("), block(vi, "static void realtime_step(")])
    opts = "\n".join(re.findall(r"enum \{ HOS_OPT_[^}]*\};",
                               (ROOT / "gpu" / "vk" / "vk_api.h").read_text(encoding="utf-8")))
    fixture = FIXTURE.replace("@OPTS@", opts).replace("@HOST@", host)
    caps = ("60", "90", "120", "137", "240", "241", "360", "1000")
    with tempfile.TemporaryDirectory(prefix="hold-policy-") as tmp:
        c = Path(tmp) / "fixture.c"
        exe = Path(tmp) / "fixture.exe"
        c.write_text(fixture, encoding="utf-8")
        subprocess.run([a.cc, "-std=c11", "-include", ENV_ON_H, "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-function", "-Wno-unused-variable", str(c), "-o", str(exe)], check=True)
        for cap in caps:
            for mode in ("normal", "pause", "course", "map", "map_ready"):
                env = {k: v for k, v in os.environ.items() if not k.startswith("HOS_")}
                env["HOS_FPS_MAX"] = cap
                subprocess.run([str(exe), cap, mode], env=env, check=True,
                               stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    main()
