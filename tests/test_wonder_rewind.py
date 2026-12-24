"""An online session goes back to an earlier tick (host/wonder_rewind.c) and shows pictures between two (host/wonder_coop.c,
next_picture). The real code over a small memory and a clock of its own; no game data.
Memory: random writes, going back by any number of kept ticks, against whole copies; with the pages copied by several threads,
marks the renderer took first (a count two of them changed at once was lost, and the game stood still), and too much written for one go. Pictures: at any rate, 90 and 137 too, none late, none twice,
as many as the cap asks where there is time, and evenly spread where there is not."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "{cc}"]
CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
REWIND = (ROOT / "host" / "wonder_rewind.c").read_text(encoding="utf-8")
COOP = (ROOT / "host" / "wonder_coop.c").read_text(encoding="utf-8")

HOST = r'''
#include <assert.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef pthread_mutex_t SRWLOCK;
typedef pthread_cond_t CONDITION_VARIABLE;
typedef unsigned long DWORD;
typedef void *HANDLE;
typedef struct { DWORD dwNumberOfProcessors; } SYSTEM_INFO;
#define WINAPI
#define INFINITE 0
#define SRWLOCK_INIT PTHREAD_MUTEX_INITIALIZER
#define CONDITION_VARIABLE_INIT PTHREAD_COND_INITIALIZER
#define AcquireSRWLockExclusive pthread_mutex_lock
#define ReleaseSRWLockExclusive pthread_mutex_unlock
#define AcquireSRWLockShared pthread_mutex_lock
#define ReleaseSRWLockShared pthread_mutex_unlock
#define SleepConditionVariableSRW(cv, lock, ms, flags) pthread_cond_wait(cv, lock)
#define WakeAllConditionVariable pthread_cond_broadcast
#define YieldProcessor() (void)0
#define SwitchToThread() sched_yield()
#define GetSystemInfo(info) ((info)->dwNumberOfProcessors = 8)
#define CloseHandle(h) free(h)
static HANDLE CreateThread(void *sec, size_t stack, DWORD (*run)(void *), void *arg, DWORD flags, void *id) {
    pthread_t *t = malloc(sizeof *t);
    (void)sec, (void)stack, (void)flags, (void)id;
    return t && !pthread_create(t, NULL, (void *(*)(void *))(uintptr_t)run, arg) ? (HANDLE)t : NULL;
}
enum { PAGES = 1024 };
#define A64_DIRTY_PAGES 1024ull
#define HOS_SYSTEM_BASE 0x10000ull
#define HOS_HEAP_BASE 0x200000ull
#define HOS_GUEST_SPACE 0x400000ull
static uint8_t memory[PAGES * 4096], a64_dirty[PAGES], a64_gpu_pages[PAGES / 8];
#define A64_PTR(at) (memory + (at))
static uint64_t hos_image_base = 0x20000, hos_image_end = 0x40000, hos_heap_size = 0x100000;
static int hos_rewind_on;
enum { HOS_MARK_SEEN = 2 };
static uint64_t hos_region_lowest(void) { return 0x380000; }
static void *hos_xrealloc(void *p, size_t n, const char *what) { (void)what; p = realloc(p, n); assert(p); return p; }
static void *hos_xcalloc(size_t n, size_t size, const char *what) { (void)what; void *p = calloc(n, size); assert(p); return p; }
#define hos_log(...) (void)0
static void hos_audio_rewind(int at, int places, int back) { (void)at, (void)places, (void)back; }
static void hos_fs_rewind(uint32_t tick, uint32_t oldest, int back) { (void)tick, (void)oldest, (void)back; }
static void hos_nvn_rewind(uint32_t tick, uint32_t oldest, int back) { (void)tick, (void)oldest, (void)back; }
static void hos_obj_undo_mark(uint32_t tick) { (void)tick; }
static int hos_obj_undo_to(uint32_t tick) { (void)tick; return 1; }
static void hos_obj_undo_forget(uint32_t tick) { (void)tick; }
static void hos_threads_keep(uint32_t tick) { (void)tick; }
static int hos_threads_back(uint32_t tick, int stacks) { (void)tick, (void)stacks; return 1; }
'''

CHECK = r'''
enum { GOES = 3000 };
static uint8_t whole[TICKS][sizeof memory];
static uint64_t seed = 88172645463325252ull;
static uint32_t any(uint32_t below) { seed ^= seed << 13, seed ^= seed >> 7, seed ^= seed << 17; return (uint32_t)((seed >> 11) % below); }
static void writes(int n) {   /* (where the game writes: the image, the heap, the regions) */
    static const uint32_t part[3][2] = {{0x10, 0x40}, {0x200, 0x300}, {0x380, 0x400}};
    while (n--) {
        const uint32_t *p = part[any(3)], page = p[0] + any(p[1] - p[0]);
        memory[page * 4096u + any(4096)] = (uint8_t)any(256);
        a64_dirty[page] = 1;
        if (!any(4)) hos_rewind_marks[page] = 1, a64_dirty[page] = 0;   /* the renderer took the mark */
    }
}
int main(void) {
    int number = 0;
    hos_rewind_host(&number, sizeof number);
    memset(memory + hos_image_base, 7, hos_image_end - hos_image_base);   /* (there before the first store) */
    hos_rewind_begin();
    assert(hos_rewind_on);
    hos_rewind_gpu_pages(0x240, 0x280);   /* (some the renderer looks at, if it does) */
    uint32_t tick = 0, oldest = 0, times = 0, short_of = 0;
    int from[TICKS] = {0};
    for (int go = 0; go < GOES; go++) {
        tick++;
        writes((int)any(40)), number = (int)tick;
        if (any(400) == 0) for (int i = 0; i < 9; i++) writes(100);   /* a level is loaded */
        if (!hos_rewind_keep(tick, 0)) {   /* nothing before it, nor itself, is to be had back; the next is */
            assert(!hos_rewind_back(tick) && !hos_rewind_back(tick - 1));
            oldest = tick + 1, short_of++;
            continue;
        }
        memcpy(whole[tick % TICKS], memory, sizeof memory), from[tick % TICKS] = (int)tick;
        if (any(3) == 0) {   /* pictures between this tick and the next */
            for (int n = (int)any(3) + 1; n; n--) {
                writes((int)any(60)), number = -1;
                assert(hos_rewind_back(tick) && number == (int)tick && !memcmp(memory, whole[tick % TICKS], sizeof memory));
            }
        }
        if (any(4) == 0) {   /* a guess was wrong */
            const uint32_t back = any(13);
            if (back > tick || tick - back < (oldest ? oldest : 1)) continue;
            writes((int)any(60));
            tick -= back;
            assert(from[tick % TICKS] == (int)tick && hos_rewind_back(tick));
            assert(number == (int)tick && !memcmp(memory, whole[tick % TICKS], sizeof memory));
            times++;
        }
        if (any(8) == 0) hos_rewind_forget(tick), oldest = tick;
    }
    assert(times > 250 && short_of >= 3 && in_use < TICKS * 1024);   /* (what nobody asks for is let go) */
    assert(hos_rewind_keep(++tick, 1) && hos_rewind_keep(++tick, 1) && !nfound);   /* a mark the renderer leaves is no new write */
    int left = 0;
    for (int p = 0x240; p < 0x280; p++) left += a64_dirty[p] != 0;
    assert(left > 32);                     /* and is still there for it */
    puts("ok");
    return 0;
}
'''

CLOCK = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
enum { PARTS = 16 };
#define WC_NEVER 0xffffffffu
static uint32_t tick, newest;
static int part, parts_most = PARTS, rate, cap;
static float shown_part;
static int64_t clock_ns = 1000000000;
static int64_t hos_now_ns(void) { return clock_ns; }
static void hos_sleep_ns(int64_t ns) { if (ns > 0) clock_ns += ns; }
static int64_t hos_vi_frames_later(void) { return 0; }
static int hos_vi_wanted(void) { return cap; }
static int wcn_on(void) { return 0; }
static uint32_t wcn_look(uint32_t *s, int waits) { (void)s, (void)waits; return WC_NEVER; }
static int hos_wonder_coop_on(void) { return 1; }
'''

PICTURES = r'''
static int64_t cost_tick, cost_picture;
/* a session of `ticks` ticks: how many pictures were seen, and the longest time between the moments two show */
static int plays(int asked, double tick_ms, double picture_ms, int ticks, double *longest) {
    cap = asked, rate = asked > PARTS * 60 ? 0 : asked, cost_tick = (int64_t)(tick_ms * 1e6), cost_picture = (int64_t)(picture_ms * 1e6);
    int pictures = 0;
    int64_t last = 0;
    due = clock_ns, takes = 0, part = 0, missed = 0, *longest = 0;
    for (int n = 0; n < ticks; n++) {
        clock_ns += cost_tick;   /* the tick, begun at its time */
        if (n > 60 && llabs(due - (clock_ns - cost_tick)) > 3500000) { printf("late: rate %d tick %d %lld\n", asked, n, (long long)(clock_ns - cost_tick - due)); exit(1); }
        due += WHOLE;
        if (missed) missed--;
        part = 0, shown_part = 0, tick++;
        for (;;) {
            const float was = shown_part, f = next_picture(1);
            /* (the tick itself is a picture where its time is one's, or where those before it did not all fit) */
            const int seen = f > 0 || missed || !rate || (tick + 1ull) * (uint64_t)rate % 60 == 0;
            if (seen && n > 60) {
                assert(moment > last);
                if (last && (double)(moment - last) / 1e6 > *longest) *longest = (double)(moment - last) / 1e6;
                last = moment, pictures++;
            }
            if (f <= 0) break;
            assert(f > was && f < 1);
            part++, clock_ns += cost_picture;
            const int64_t took = clock_ns - began;
            takes += (took - takes) / (took > takes ? 2 : 8);
        }
    }
    return pictures;
}
int main(void) {
    static const int rates[] = {75, 90, 105, 120, 137, 144, 165, 200, 240};
    const double secs = 600 / 60.0;
    double longest;
    for (size_t i = 0; i < sizeof rates / sizeof *rates; i++) {
        const int n = plays(rates[i], 3, 1, 661, &longest);   /* time for all of them: the cap, evenly */
        if (abs(n - (int)(rates[i] * secs)) > 3 || longest > 1000.0 / rates[i] + 0.1) { printf("rate %d: %d pictures, longest %.2f ms\n", rates[i], n, longest); return 1; }
    }
    int n = plays(240, 6, 5, 661, &longest);                   /* two of the four fit */
    if (n < 1700 || longest > 8.6) { printf("a slow PC at 240: %d pictures, longest %.2f ms\n", n, longest); return 1; }
    n = plays(240, 15, 5, 661, &longest);                      /* no time for any: the ticks alone, each in time */
    if (n < 595 || longest > 33.5) { printf("no time: %d pictures, longest %.2f ms\n", n, longest); return 1; }
    n = plays(1000, 3, 1, 661, &longest);                      /* no cap: as many as there is time for */
    if (n < 6000) { printf("no cap: %d pictures\n", n); return 1; }
    puts("ok");
    return 0;
}
'''


def run(code, *flags):
    with tempfile.TemporaryDirectory() as folder:
        c, exe = Path(folder, "t.c"), Path(folder, "t.exe")
        c.write_text(code, encoding="utf-8")
        subprocess.run([CC, "-std=gnu11", "-O1", "-Wall", "-Werror", "-Wno-unused-function", str(c), "-o", str(exe), *flags], check=True)
        done = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
        return done.stdout.strip() + done.stderr.strip()


class Rewind(unittest.TestCase):
    def test_memory_is_as_it_was(self):
        code = "".join(row for row in REWIND.splitlines(True) if not row.startswith("#include") and not row.startswith("extern "))
        small = code.replace("BUDGET = 24000", "BUDGET = 200").replace("ncopies > 256", "ncopies > 16")
        self.assertEqual(small.count("BUDGET = 200") + small.count("ncopies > 16"), 2)
        self.assertEqual(run(HOST + small + CHECK, "-pthread"), "ok")

    def test_pictures_between_ticks(self):
        begin = COOP.index("static int64_t due, made_at, takes;")
        end = COOP.index("/* How long ago the time was that the picture being presented shows")
        code = COOP[begin:end].replace("int64_t hos_vi_frames_later(void);\n", "")
        self.assertEqual(run(CLOCK + code + PICTURES), "ok")


if __name__ == "__main__":
    if "--cc" in sys.argv:
        at = sys.argv.index("--cc")
        CC = sys.argv[at + 1]
        del sys.argv[at:at + 2]
    unittest.main()
