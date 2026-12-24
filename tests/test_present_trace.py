"""Native returned-frame tracing keeps stalls and leaves pacing unchanged.

python -I -B tests/test_present_trace.py [--cxx clang++]
For MSVC use --cxx cl in a configured developer prompt. No game or GPU.
"""
import argparse
import csv
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cxx", "{cxx}"]


def block(source, marker):
    start = source.index(marker)
    match = re.search(r"^}", source[start:], re.M)
    if not match:
        raise SystemExit("source function has no closing brace")
    return source[start:start + match.end()]


PREFIX = r'''
#define _CRT_SECURE_NO_WARNINGS
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <chrono>
#include <condition_variable>
#include <mutex>
#include <thread>
typedef long long LONG64;
typedef std::mutex SRWLOCK;
// (never destroyed: the writer still waits on it when main returns, and a destructor would wait for it)
struct CONDITION_VARIABLE { std::condition_variable_any *cv = new std::condition_variable_any; };
#define SRWLOCK_INIT {}
#define CONDITION_VARIABLE_INIT {}
#define INFINITE 0
#define WINAPI
typedef unsigned DWORD;
typedef void *HANDLE;
static void AcquireSRWLockExclusive(SRWLOCK *l) { l->lock(); }
static void ReleaseSRWLockExclusive(SRWLOCK *l) { l->unlock(); }
static void SleepConditionVariableSRW(CONDITION_VARIABLE *c, SRWLOCK *l, int, int) { c->cv->wait(*l); }
static void WakeConditionVariable(CONDITION_VARIABLE *c) { c->cv->notify_one(); }
static int thread_refused;
static HANDLE CreateThread(void *, int, DWORD (*f)(void *), void *p, int, void *) {
    if (thread_refused) return nullptr;
    // (never destroyed: the writer outlives main, as in the game)
    std::thread(f, p).detach();
    return &thread_refused;
}
static void CloseHandle(HANDLE) {}
static volatile int present_interval = 1;
static int64_t next_frame_at, window_start, frames_in_window, shown_at[16];
static volatile LONG64 presents, shown_count;
static volatile uint64_t hos_mkw_pacer;
static uint32_t guest32;
static int scans, steps, sleeps, reads, cap_reads;
static int selected_cap = 60, active_cap = 60, stepped_cap, switch_mid_frame;
static int64_t renderer_budget;
int64_t hos_vi_native_present_period_ns(void);
static int64_t clock_now;
static int hos_wonder_coop_unseen(void) { return 0; }   /* (an online co-op session's, with none on) */
typedef struct { uint64_t gpu; struct { unsigned width, height; } d; } nvn_tex;
typedef struct { int ntex, crop[4], presents, active; } nvn_win;
static nvn_win window = {1, {0}, 0, 0};
static int env_on(const char*) { return 0; }
static nvn_tex texture;
volatile LONG64 hos_present_count;
static int has_vcore;
static int64_t renderer_work, back_work;
#define NV(name) static void name(void)
#define P(i) (&window)
#define I(i) 0
static void die(const char *fmt, ...) { (void)fmt; exit(91); }
static void held_flush(void) { clock_now += 2000000; }
#define HOS_CHAIN(kind, key) ((void)(key))   /* (HOS_CHAIN off: host/hos.h) */
static int hos_vcore_away(void) { clock_now += 1000000; return has_vcore; }
static const nvn_tex *win_tex(const nvn_win *o, int i) { (void)o; (void)i; return &texture; }
static void rx_nvn_present(const nvn_tex *t, const int crop[4]) {
    (void)t; (void)crop;
    renderer_budget = hos_vi_native_present_period_ns();
    if (switch_mid_frame) { active_cap = 120; present_interval = 2; }
    clock_now += renderer_work;
}
// The trace fixture uses an ordinary native window with the output preview idle.
struct detached_window { nvn_win window; };
int detached_idle_enabled;
uint64_t detached_boot_addr, detached_published_generation;
uint64_t detached_received_queue, detached_received_instance;
uint64_t detached_last_present_window, detached_last_present_generation;
uint64_t detached_last_present_queue, detached_last_present_instance;
uint64_t h2g(const void *ptr) { return (uintptr_t)ptr; }
void rx_nvn_present_trial(const nvn_tex *t, const int crop[4], uint64_t) { rx_nvn_present(t, crop); }
static void hos_vcore_back(void) { clock_now += back_work; }
#define G32(a) guest32
#define G64(a) ((uint64_t)0)
#define GP(a) ((void *)(uintptr_t)(a))
static int64_t InterlockedIncrement64(volatile LONG64 *p) { return ++*p; }
static int64_t hos_now_ns(void) { ++reads; return clock_now; }
static void hos_sleep_ns(int64_t ns) { (void)ns; ++sleeps; }
static void scan_dt(long long frame) { (void)frame; ++scans; }
static void realtime_step(int64_t now, int64_t step_at, int cap) { (void)now; (void)step_at; stepped_cap = cap; ++steps; }
static void fps_refresh(void) { ++cap_reads; active_cap = selected_cap; }
enum { FPS_UNCAPPED = 1000 };
static int env_on_or(const char *, int def) { return def; }
static void hos_log(const char *fmt, ...) { (void)fmt; }
static int wireless, cheat_frames;
int hos_wonder_online_now(void) { return wireless; }
void hos_cheats_frame(void) { ++cheat_frames; }
static uint64_t hos_ticks(void) { return 0; }
static int fps_max(void) { return active_cap; }
static uint64_t movie_seen_at;
static int wonder_course_load_hold(void) { return 0; }
static int wonder_map_spawn_hold(void) { return 0; }
static int wonder_exit_native_hold(void) { return 0; }
static int wonder_pause_hold(void) { return 0; }
static void hos_slow_stretch_present(int cap, int play) { (void)cap; (void)play; }
'''

SUFFIX = r'''
int main(int argc, char **argv) {
    if (argc != 3) return 90;
    const int enabled = !strcmp(argv[1], "enabled");
    const int64_t times[] = {1000000000LL, 1016666667LL, 1066666667LL, 9066666667LL, 9083333334LL};
    for (int i = 0; i < 5; ++i) {
        has_vcore = i != 4;
        renderer_work = i == 3 ? 300000000 : 7000000;
        back_work = i == 2 ? 40000000 : 3000000;
        clock_now = times[i] - 3000000 - renderer_work - (has_vcore ? back_work : 0);
        wireless = i == 1 || i == 2;
        nvnQueuePresentTexture();
        if (cheat_frames != (i < 3 ? 1 : i - 1)) return 91;
        if (renderer_budget != 1000000000LL / 60 || stepped_cap != 60 ||
            cap_reads != i + 1 || hos_vi_native_present_period_ns()) return 5;
        if (enabled && i == 3) {   /* header + four returned frames, written by the writer thread after the stall */
            int lines = 0;
            for (int tries = 0; tries < 500 && lines != 5; ++tries) {
                std::this_thread::sleep_for(std::chrono::milliseconds(10));
                FILE *probe = fopen(argv[2], "rb");
                if (!probe) continue;
                lines = 0;
                for (int c; (c = fgetc(probe)) != EOF;) if (c == '\n') ++lines;
                fclose(probe);
            }
            if (lines != 5) return 2;
        }
    }
    if (presents != 5 || shown_count != 5 || scans != 5 || steps != 5 || sleeps != 0 ||
        reads != (enabled ? 25 : 5) || window.presents != 5 || hos_present_count != 5) return 3;
    printf("STATE %lld %lld %lld %d %d %d\n", (long long)presents, (long long)shown_count,
           (long long)next_frame_at, scans, steps, sleeps);
    if (!enabled) {
        FILE *probe = fopen(argv[2], "rb");
        if (probe) { fclose(probe); return 4; }
    }
    if (!enabled) {
        switch_mid_frame = 1;
        clock_now = shown_at[(shown_count - 1) & 15] + 1000000;
        const int64_t old_show = shown_at[(shown_count - 1) & 15];
        nvnQueuePresentTexture();
        if (renderer_budget != 1000000000LL / 60 || stepped_cap != 60 || cap_reads != 6 ||
            shown_at[(shown_count - 1) & 15] != old_show + 1000000000LL / 60 ||
            hos_vi_native_present_period_ns()) return 6;
        switch_mid_frame = 0;
        selected_cap = FPS_UNCAPPED;
        nvnQueuePresentTexture();
        if (renderer_budget != 0 || stepped_cap != FPS_UNCAPPED || cap_reads != 7) return 7;
    }
    return 0; /* normal CRT exit flushes the remaining buffered row */
}
'''

def check_csv(path):
    with path.open() as stream:
        rows = list(csv.DictReader(stream))
    times = [1000000000, 1016666667, 1066666667, 9066666667, 9083333334]
    assert list(rows[0]) == ["frame", "return_ns", "interval_ns", "present_begin_ns",
                             "renderer_begin_ns", "renderer_end_ns", "vcore_back_ns"]
    assert [int(r["frame"]) for r in rows] == [1, 2, 3, 4, 5]
    assert [int(r["return_ns"]) for r in rows] == times
    assert [int(r["interval_ns"]) for r in rows] == [0, 16666667, 50000000, 8000000000, 16666667]
    assert sum(int(r["interval_ns"]) for r in rows) == times[-1] - times[0]
    for i, row in enumerate(rows):
        renderer = 300000000 if i == 3 else 7000000
        back = 0 if i == 4 else 40000000 if i == 2 else 3000000
        assert int(row["present_begin_ns"]) == times[i] - back - renderer - 3000000
        assert int(row["renderer_begin_ns"]) == times[i] - back - renderer
        assert int(row["renderer_end_ns"]) == times[i] - back
        assert int(row["vcore_back_ns"]) == times[i]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--cxx", default="clang++")
    args = parser.parse_args()
    source = (args.source / "host/nn_vi.c").read_text(encoding="utf-8")
    native = (args.source / "host/nvn_native.c").read_text(encoding="utf-8")
    enable = block(source, "int hos_vi_present_trace_enabled(") if "int hos_vi_present_trace_enabled(" in source else ""
    helper = source[source.index("static SRWLOCK present_trace_lock"):
                    source.index("/* The renderer snapshots this on the same thread")]
    timing = source[source.index("static _Thread_local struct ViPresentTiming"):
                    source.index("void hos_vi_native_presented(")].replace("_Thread_local", "thread_local")
    actual = timing + block(source, "void hos_vi_native_presented(")
    present = block(native, "NV(nvnQueuePresentTexture) {")
    states = []
    with tempfile.TemporaryDirectory(prefix="present-trace-") as tmp:
        folder = Path(tmp)
        cpp, exe = folder / "fixture.cpp", folder / "fixture.exe"
        body = PREFIX + enable + "\n" + helper + "\n" + actual + "\n" + present + "\n" + SUFFIX
        cpp.write_text(body, encoding="utf-8")
        if Path(args.cxx).name.lower() in ("cl", "cl.exe", "clang-cl", "clang-cl.exe"):
            command = [args.cxx, "/nologo", "/std:c++17", "/EHsc", "/W4", "/WX", str(cpp),
                       "/Fo" + str(folder / "fixture.obj"), "/Fe" + str(exe)]
        else:
            command = [args.cxx, "-std=c++17", "-pthread", "-Wall", "-Wextra", "-Werror", str(cpp), "-o", str(exe)]
        subprocess.run(command, cwd=folder, check=True)
        for mode in ("enabled", "disabled", "empty"):
            path = folder / (mode + ".csv")
            env = os.environ.copy()
            env.pop("HOS_PRESENT_TRACE", None)
            env.pop("HOS_FRAME_SLEEP_MS", None)
            if mode == "enabled":
                env["HOS_PRESENT_TRACE"] = str(path)
            elif mode == "empty":
                env["HOS_PRESENT_TRACE"] = ""
            ran = subprocess.run([str(exe), mode, str(path)], env=env, cwd=folder,
                                 capture_output=True, text=True, check=True)
            states.append(ran.stdout)
            if mode == "enabled":
                check_csv(path)
            else:
                assert not path.exists(), "disabled trace created a file"
        assert states[0] == states[1] == states[2], "tracing changed pacing/counters"
        # A missing renderer-end timestamp loses the renderer/core-wait split.
        anchor = "phases[2] = hos_now_ns();"
        assert body.count(anchor) == 1, "missing renderer-end timestamp anchor"
        cpp.write_text(body.replace(anchor, "phases[2] = (hos_now_ns(), phases[1]);"), encoding="utf-8")
        subprocess.run(command, cwd=folder, check=True)
        env["HOS_PRESENT_TRACE"] = str(folder / "broken.csv")
        subprocess.run([str(exe), "enabled", env["HOS_PRESENT_TRACE"]], env=env, cwd=folder, check=True)
        try:
            check_csv(folder / "broken.csv")
        except AssertionError:
            pass
        else:
            raise SystemExit("the phase check accepted a missing renderer-end timestamp")
    print("PASS: native present phases distinguish renderer/core waits;8s stall kept; unset/empty add no clocks; cap and interval stay pinned through renderer; bad phase rejected")


if __name__ == "__main__":
    main()
