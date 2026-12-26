"""An online tick waits until the loading threads and the job workers all sleep (host/hos_thread.c, all_idle). The answer of
a thread's name is kept (named_so, HOS_SETTLE_FAST, on by default): it must be that of reading the name each time
(HOS_SETTLE_FAST=0), through renamings and threads that come and go in the same memory. The real functions over random
thread states, with the session's own questions of a name (host/wonder_coop.c); no threads and no game data.
--times: how long one look takes."""
import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cc", "{cc}"]
ROOT = Path(__file__).resolve().parents[1]

HOST = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>
typedef struct HosThread { char name[48]; int started, idle, for_lock, parked, hold_class, astray, serial; const volatile void *idle_at;
    uint64_t idle_gen; LONG sleeps_to; volatile uint32_t renamed, named_as[8]; HANDLE handle; } HosThread;
enum { HOS_IDLE_NO, HOS_IDLE_WHILE_ASLEEP, HOS_IDLE_POLLING, HOS_IDLE_WHILE_OWNED, HOS_IDLE_JOINS, HOS_IDLE_WHILE_SET, HOS_IDLE_OVER };
enum { CLASS_LATE = 16 };
static LONG hold_openings = 5;
static int late_open = 1;
enum { HOLD_OFF, HOLD_ON, HOLD_OPEN, HOLD_LENT };
static volatile int hold;
static int hold_class(HosThread *t) { return t->hold_class; }
static volatile LONG64 idle_moves;
static SRWLOCK threads_lock = SRWLOCK_INIT;
static HosThread *threads[1024], *cur;
static int nthreads;
static int serial_name(const char *name) { return name[0] == 'M'; }
static void hos_thread_pin(HANDLE h, const char *name) { (void)h, (void)name; }
'''
MAIN = r'''
static const char *const some[] = {"sead::MainThread", "MainThread", "ModuleSystemWorker0", "ModuleSystemWorker12", "BaseProcExecutor1",
    "Presentation Thread", "VibrationThread", "rmbl::x", "enl::Transport", "Pia", "MovieDrawer", "VideoDecoderThread",
    "\xe3\x83\xa0\xe3\x83\xbc\xe3\x83\x93\xe3\x83\xbc", "Resource Control", "PlacementMgr", "ARes Loading 0", "SceneLowPriority",
    "BaseProc", "Thread_7100001234", "", "a name longer than the forty seven characters a thread's record holds"};
static int (*const ask[])(const char *) = {loads_and_workers, frame, films, aside, frame_and_picture, loads};
enum { ASK = sizeof ask / sizeof *ask, SOME = sizeof some / sizeof *some };
static int words[8];
static void stir(HosThread *t) {
    t->started = rand() % 8 != 0;
    t->idle = rand() % 7;
    t->for_lock = rand() % 4 == 0;
    t->parked = rand() % 4 == 0, t->astray = rand() % 4 == 0, t->hold_class = rand() % 2 ? CLASS_LATE : 1;
    t->sleeps_to = rand() % 10;
    words[rand() % 8] = rand() % 3 - 1;
    if (t->idle == HOS_IDLE_JOINS) t->idle_at = threads[rand() % nthreads], t->idle_gen = 0;
    else if (t->idle == HOS_IDLE_WHILE_OWNED) {
        static void *owner[2] = {0, &nthreads};
        t->idle_at = &owner[rand() % 2], t->idle_gen = 0;
    } else t->idle_at = &words[rand() % 8], t->idle_gen = 0;
}
static HosThread *made(void) {
    HosThread *t = calloc(1, sizeof *t);
    snprintf(t->name, sizeof t->name, "%s", some[rand() % SOME]);
    return t;
}
static const char *plain(int (*which)(const char *), int polling) {
    for (int i = 0; i < nthreads; i++)
        if (threads[i] != cur && which(threads[i]->name) && !idle_now(threads[i], polling)) return threads[i]->name;
    return 0;
}
static int times(void) {
    for (int i = 0; i < 150; i++) {
        threads[nthreads] = made(), threads[nthreads]->started = 1, threads[nthreads]->idle = HOS_IDLE_WHILE_ASLEEP;
        static const int zero;
        threads[nthreads++]->idle_at = &zero;
    }
    LARGE_INTEGER f, a, b;
    QueryPerformanceFrequency(&f), QueryPerformanceCounter(&a);
    const char *busy = 0;
    int all = 0;
    for (int k = 0; k < 20000; k++) all += all_idle(loads_and_workers, 0, &busy);
    QueryPerformanceCounter(&b);
    assert(all == 20000);
    printf("  150 threads, all idle: %.2f us a look\n", (double)(b.QuadPart - a.QuadPart) * 1e6 / (double)f.QuadPart / 20000);
    return 0;
}
/* A load the tick asked for is held until that tick is over (hold_park). The end of the tick waits for the loads to stand still
   before a go back: it waited for that one, which waited for it, and the game stood still for 20 s. One still at work counts */
static void parked(void) {
    HosThread *t = threads[nthreads++] = calloc(1, sizeof *t);
    strcpy(t->name, "Resource Control"), t->started = 1, t->hold_class = 1, t->idle = HOS_IDLE_NO, t->parked = 1;
    const char *busy = 0;
    hold = HOLD_ON;
    assert(!all_idle(frame_and_picture, 1, &busy) && !strcmp(busy, "Resource Control"));
    hos_threads_parked_still(1);
    assert(all_idle(frame_and_picture, 1, &busy));
    hold = HOLD_LENT;   /* (it is on its way) */
    assert(!all_idle(frame_and_picture, 1, &busy));
    hold = HOLD_OPEN;
    assert(!all_idle(frame_and_picture, 1, &busy));
    hold = HOLD_ON, t->parked = 0;   /* (in the middle of its work) */
    assert(!all_idle(frame_and_picture, 1, &busy));
    hos_threads_parked_still(0);
    hold = HOLD_OFF, nthreads = 0;
    free(t);
}
int main(int argc, char **argv) {
    (void)argv;
    if (argc > 1) return times();
    parked();
    int asked_busy = 0, asked_idle = 0;
    while (nthreads < 12) threads[nthreads++] = made();
    for (int step = 0; step < 400000; step++) {
        const int what = rand() % 20, i = rand() % nthreads;
        if (what == 0 && nthreads > 1) {   /* one ends, another may get its memory */
            HosThread *gone = threads[i];
            threads[i] = threads[--nthreads];
            for (int j = 0; j < nthreads; j++)
                if (threads[j]->idle_at == gone) threads[j]->idle = HOS_IDLE_NO;
            if (cur == gone) cur = 0;
            free(gone);
        } else if (what == 1 && nthreads < 40) threads[nthreads] = made(), nthreads++;
        else if (what == 2) hos_thread_set_name(threads[i], some[rand() % SOME]);
        else if (what == 3) cur = rand() % 2 ? threads[i] : 0;
        else if (what < 8) late_open = rand() % 2;
        else {
            if (rand() % 3) stir(threads[i]);
            else threads[i]->idle = HOS_IDLE_OVER;
            const int q = rand() % ASK, polling = rand() % 2;
            const char *busy = "none", *want = plain(ask[q], polling);
            const int got = all_idle(ask[q], polling, &busy);
            assert(got == !want);
            assert(!want || busy == want);
            got ? asked_idle++ : asked_busy++;
        }
    }
    assert(asked_idle > 1000 && asked_busy > 1000);
    printf("%d looks idle, %d busy: as by the name (kept answers: %d)\n", asked_idle, asked_busy, ask_at(loads_and_workers) >= 0);
    return 0;
}
'''


def cut(source, head):
    at = source.index(head)
    return source[at:source.index("\n}\n", at) + 3]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="clang")
    parser.add_argument("--times", action="store_true")
    args = parser.parse_args()
    thread = (ROOT / "host" / "hos_thread.c").read_text(encoding="utf-8")
    coop = (ROOT / "host" / "wonder_coop.c").read_text(encoding="utf-8")
    questions = "".join(cut(coop, "static int %s(const char *name" % n) for n in ("named", "frame", "loads", "aside"))
    for name in ("films", "frame_and_picture", "loads_and_workers"):
        rows = [row for row in coop.splitlines() if row.startswith("static int %s(" % name)]
        assert len(rows) == 1, name
        questions += rows[0] + "\n"
    late = [row for row in thread.splitlines() if row.startswith("static int is_late(")]
    assert len(late) == 1
    start = thread.index("static int (*volatile asked[8])(const char *);")
    code = (questions + late[0] + "\n" + cut(thread, "static int idle_now(HosThread *t, int polling) {")
            + thread[start:thread.index("static int all_idle(", start)] + cut(thread, "static int all_idle(")
            + cut(thread, "void hos_thread_set_name("))
    cc = shutil.which(args.cc)
    if not cc:
        raise SystemExit("no C compiler %r (pass --cc)" % args.cc)
    with tempfile.TemporaryDirectory(prefix="settle-") as temp:
        c, exe = Path(temp) / "t.c", Path(temp) / "t.exe"
        c.write_text(HOST + code + MAIN, encoding="utf-8")
        posix = [] if os.name == "nt" else ["-Wno-error", "-I", str(ROOT / "host" / "posix"), str(ROOT / "host" / "posix" / "win32_posix.c"), "-pthread", "-ldl", "-lm"]
        subprocess.run([cc, "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", str(c), "-o", str(exe)] + posix, check=True)
        for way in ("1", "0"):
            env = dict(os.environ, HOS_SETTLE_FAST=way)
            if args.times:
                print("HOS_SETTLE_FAST=%s" % way, flush=True)
            subprocess.run([str(exe)] + (["times"] if args.times else []), check=True, env=env)


if __name__ == "__main__":
    main()
