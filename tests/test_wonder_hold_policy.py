"""Wonder's frame-cap holds after the fractional-time fixes.

Compiles the real cap selection, scene/load hooks and realtime_step from
host/nn_vi.c with CPU stubs. Checks:
- the Poplin-house scene and scripted-event activity no longer hold the
  selected frame cap at 60 (90/120/137/240 keep the chosen rate; above 240
  only the preserved course-load hold changes it);
- course and world-map load holds still cap above 240 FPS to 60, publish
  1/60 s while loading, and return the selected rate/cadence afterwards;
- 240 FPS and below are not capped by the load holds;
- an early 60-to-360 handoff needs fresh physics, accepted input and a real
  picture; the transition discards its last 60-Hz frame, not time-warp gameplay;
- only a confirmed regular pause-menu exit at >240 FPS takes the teardown
  guard; a normal map handoff and a watchdog timeout are both checked;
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
static uint8_t guest[0x4000];
static int fixture_memory;
static int hos_mem_region(uint64_t addr, uint64_t size) {
    return fixture_memory && addr && addr < sizeof guest && size <= sizeof guest - addr;
}
static uint64_t recomp_load64(Ctx *ctx, uint64_t addr) {
    (void)ctx; uint64_t v = 0; if (hos_mem_region(addr, 8)) memcpy(&v, guest + addr, 8); return v;
}
static uint32_t recomp_load32(Ctx *ctx, uint64_t addr) {
    (void)ctx; uint32_t v = 0; if (hos_mem_region(addr, 4)) memcpy(&v, guest + addr, 4); return v;
}
static volatile int wonder_online_hold;
void rx_option_set(int id, int value) { (void)id; (void)value; }
void hos_wonder_cheats_clear(void) {}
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
    *frame = fake_frame; *draws = fake_draws;
    return 1;
}
@HOST@
static int rotation_resets;
void hos_wonder_rotation_reset(void) { ++rotation_resets; }
static uint32_t bits_of(float f) { uint32_t b; memcpy(&b, &f, 4); return b; }
static uint32_t step_bits(void) { return __atomic_load_n(&hos_frame_seconds_bits, __ATOMIC_RELAXED); }
static float step_seconds(void) { float f = 0; const uint32_t b = step_bits(); memcpy(&f, &b, 4); return f; }
static int near(float a, double b) { return a > b * 0.999 && a < b * 1.001; }
static void present(int64_t at) { if (fake_frame) { ++fake_frame; fake_draws += 200; } now = at; fps_refresh(), realtime_step(now, now, fps_max()); }
static void frames(int n, double seconds) {
    for (int i = 0; i < n; i++) present(now + (int64_t)(seconds * 1e9));
}
int main(int argc, char **argv) {
    (void)argc;
    const int chosen = atoi(argv[1]);
    const char *mode = argv[2];
    int *limit = (int *)GP(MOD + 0xfc), *rate = (int *)GP(MOD + 0x2c8);
    *limit = 60; *rate = 60;
    fps_refresh(), realtime_step(now, now, fps_max());
    frames(30, 1.0 / 144.0);
    CHECK(fps_max() == chosen);
    if (!strncmp(mode, "exit_", 5)) {
        const uint64_t node = 0x600, key_ref = 0x700, key = 0x800;
        uint32_t element = 4;
        /* A complete synthetic guest setter; never a real game file. */
        fixture_memory = 1;
        memcpy(GP(node + 0x1c), &element, 4); memcpy(GP(node + 0x48), &key_ref, 8); memcpy(GP(key_ref), &key, 8);
        memcpy(GP(key), "IsSelectExit", sizeof "IsSelectExit");
        hos_wonder_pause_exit(NULL, node); CHECK(!wonder_exit_native_hold());  /* not in a course */
        hos_wonder_scene_open("/Stage/StageLoadInfo/Course040_Course.game__stage__StageLoadInfo.bgyml");
        now += 13000000000LL;  /* this case starts in stable, already playable gameplay */
        CHECK(fps_max() == chosen);
        hos_wonder_pause_exit(NULL, node); CHECK(!wonder_exit_native_hold());  /* no pause yet */
        hos_wonder_pause_press(); present(now); present(now + 500000000LL); CHECK(fps_max() == chosen);
        hos_wonder_pause_exit(NULL, 0xffff); CHECK(!wonder_exit_native_hold());
        memcpy(GP(key), "IsSelectExit2", sizeof "IsSelectExit2"); /* hash collision/prefix not sufficient */
        hos_wonder_pause_exit(NULL, node); CHECK(!wonder_exit_native_hold());
        memcpy(GP(key), "IsSelectContinue", sizeof "IsSelectContinue");
        hos_wonder_pause_exit(NULL, node); CHECK(!wonder_exit_native_hold());
        memcpy(GP(key), "IsSelectRetry", sizeof "IsSelectRetry");
        hos_wonder_pause_exit(NULL, node); CHECK(!wonder_exit_native_hold());
        memcpy(GP(key), "IsSelectExit", sizeof "IsSelectExit");
        element = 11; memcpy(GP(node + 0x1c), &element, 4);
        hos_wonder_pause_exit(NULL, node); CHECK(!wonder_exit_native_hold()); /* Attraction */
        element = 4; memcpy(GP(node + 0x1c), &element, 4);
        hos_wonder_pause_exit(NULL, node);
        if (chosen <= 240 || !strcmp(mode, "exit_off")) {
            CHECK(!wonder_exit_native_hold() && fps_max() == chosen); return 0;
        }
        CHECK(wonder_exit_native_hold() && fps_max() == 60);
        CHECK(step_bits() == bits_of(1.0f / 60));  /* same guest frame: before next present */
        present(now); present(now + 300000000LL);
        if (!strcmp(mode, "exit_timeout")) {
            present(wonder_exit_guard_until - 1); CHECK(fps_max() == 60);
            present(wonder_exit_guard_until); CHECK(!wonder_exit_native_hold() && fps_max() == 180);
            CHECK(step_bits() == bits_of(1.0f / 180));
            present(now + 3000000001LL); CHECK(fps_max() == chosen);
        } else {
            hos_wonder_scene_open("/Stage/StageLoadInfo/World005.game__stage__StageLoadInfo.bgyml");
            CHECK(!wonder_exit_native_hold() && !wonder_exit_guard_until && fps_max() == 60);
            present(now); CHECK(step_bits() == bits_of(1.0f / 60));
            /* World-spawn not a side door back into the course exit arm. */
            hos_wonder_pause_exit(NULL, node); CHECK(!wonder_exit_native_hold());
        }
        return 0;
    }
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

    if (!strncmp(mode, "witness", 7)) {
        const char *stage = "/Stage/StageLoadInfo/Course040_Course.game__stage__StageLoadInfo.bgyml";
        const char *music = "/Sound/Resource/Stream/BGM_Course_Test.bwav";
        hos_wonder_scene_open(stage);
        hos_wonder_scene_open(music);
        if (chosen <= 240) { CHECK(!hos_wonder_load_watch() && fps_max() == chosen); return 0; }
        const uint64_t epoch = hos_wonder_load_watch();
        CHECK(epoch && fps_max() == 60);
        fake_frame = 1; fake_draws = 200;
        present(now);
        if (!strcmp(mode, "witness_stale")) {
            hos_wonder_scene_open("/Stage/StageLoadInfo/Title.game__stage__StageLoadInfo.bgyml");
            now += 40000000;
            hos_wonder_scene_open(stage); hos_wonder_scene_open(music);
            CHECK(hos_wonder_load_watch() != epoch);
            hos_wonder_load_observe(epoch, 1, 1); hos_wonder_load_observe(epoch, 4, 1);
            frames(2, 1.0 / 60);
            CHECK(fps_max() == 60 && !wonder_course_prewarm());
            return 0;
        }
        hos_wonder_load_observe(epoch, 4, 1);       /* too early: no collision completion yet */
        hos_wonder_load_observe(epoch, 1, 1);
        CHECK((wonder_load_observation & LOAD_FLAGS) == (LOAD_WATCH | LOAD_WORKER));
        hos_wonder_load_observe(epoch, 4, 1);
        hos_wonder_event_tick();
        if (!strcmp(mode, "witness_reject")) {
            hos_wonder_load_observe(epoch, 4, 0); /* revoked by native operation gate */
            frames(5, 1.0 / 60);
            CHECK(fps_max() == 60 && hos_wonder_load_watch() == epoch);
            hos_wonder_load_observe(epoch, 4, 1);
            hos_wonder_event_tick(); present(now + 4000000);
            CHECK(hos_wonder_load_watch() == epoch);
            hos_wonder_pause_press(); present(now + 50000000); CHECK(fps_max() == 60);
            return 0;
        }
        const int64_t event_time = now;
        const int warm = chosen < 360 ? chosen : 360;
        for (int i = 0; i < 4; ++i) {
            const int before = wonder_course_prewarm();
            present(now + 16666667);
            if (!before && wonder_course_prewarm())
                CHECK(step_bits() == bits_of(1.0f / (float)warm));
        }
        CHECK(wonder_course_prewarm() && !hos_wonder_load_watch());
        CHECK(fps_max() == warm && step_seconds() <= 1.0 / 59.0);
        hos_wonder_scene_open(music);
        CHECK(wonder_course_prewarm() && !hos_wonder_load_watch()); /* multiple music streams */
        if (!strcmp(mode, "witness_timeout")) {
            fake_frame = 0;  /* renderer telemetry lost: old 3s/180 fallback, never straight to uncapped */
            now = wonder_course_load_until + 1; present(now);
            CHECK(fps_max() == 180 && !wonder_course_prewarm());
            CHECK(step_bits() == bits_of(1.0f / 180));
            return 0;
        }
        if (!strcmp(mode, "witness_map")) {
            hos_wonder_scene_open("/Stage/StageLoadInfo/World005.game__stage__StageLoadInfo.bgyml");
            present(now + 16666667);
            CHECK(!wonder_course_prewarm() && fps_max() == 60);
            CHECK(step_bits() == bits_of(1.0f / 60));
            return 0;
        }
        /* No building up progress at the new rate counts toward the old quiet
           period or lets the full post-readiness 1.5s guard expire early. */
        frames(122, 1.0 / 360);
        CHECK(wonder_load_recover_until >= event_time + 1800000000LL);
        CHECK(fps_max() == warm);
        present(wonder_load_recover_until - 1); CHECK(fps_max() == warm);
        present(wonder_load_recover_until + 1); CHECK(fps_max() == chosen);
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
                      fps, block(vi, "static int wonder_transition_play_ready("), block(vi, "static int wonder_transition_render_ready("),
                      block(vi, "static int realtime_rate("), block(vi, "static void realtime_step(")])
    opts = "\n".join(re.findall(r"enum \{ HOS_OPT_[^}]*\};",
                               (ROOT / "gpu" / "vk" / "vk_api.h").read_text(encoding="utf-8")))
    fixture = FIXTURE.replace("@OPTS@", opts).replace("@HOST@", host)
    caps = ("60", "90", "120", "137", "240", "241", "360", "1000")
    with tempfile.TemporaryDirectory(prefix="hold-policy-") as tmp:
        c = Path(tmp) / "fixture.c"
        exe = Path(tmp) / "fixture.exe"
        c.write_text('#include "' + (ROOT / "host" / "wonder_step_filter.h").as_posix() + '"\n' + COOP_STUBS + fixture, encoding="utf-8")
        subprocess.run([a.cc, "-std=c11", "-include", ENV_ON_H, "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-function", "-Wno-unused-variable", str(c), "-o", str(exe)], check=True)
        for cap in caps:
            for mode in ("normal", "pause", "course", "map", "map_ready", "witness_pass", "witness_reject", "witness_stale", "witness_timeout", "witness_map",
                         "exit_timeout", "exit_map", "exit_off"):
                env = {k: v for k, v in os.environ.items() if not k.startswith("HOS_")}
                env["HOS_FPS_MAX"] = cap
                if mode == "exit_off":
                    env["HOS_WONDER_EXIT_HANDOFF"] = "0"
                if mode.startswith("witness"):
                    env["HOS_WONDER_READY_HANDOFF"] = "1"
                subprocess.run([str(exe), cap, mode], env=env, check=True,
                               stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    main()
