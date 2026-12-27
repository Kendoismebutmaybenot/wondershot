"""An online session waits until every loading thread sleeps (host/hos_thread.c, idle_now). Two threads that waited for one
condition variable at a goal froze it: the one a signal had not woken passed for awake, and the one after the lock kept for
the woken one for busy. And a help video's threads, which nobody waits for, spoiled nearly every look at the others. The
real functions, one step after the other; no threads and no game data."""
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
SYNC = (ROOT / "host" / "nn_os_sync.c").read_text(encoding="utf-8")
THREAD = (ROOT / "host" / "hos_thread.c").read_text(encoding="utf-8")


def cut(source, head):
    at = source.index(head)
    return source[at:source.index("\n}\n", at) + 3]


def line(source, text):
    """the one line of the source that starts so"""
    lines = [row.strip() for row in source.splitlines() if row.strip().startswith(text)]
    assert len(lines) == 1, (text, lines)
    return lines[0]


HOST = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
typedef long LONG;
typedef struct HosThread { int started, idle, for_lock, parked, hold_class, astray; const volatile void *idle_at; uint64_t idle_gen; LONG sleeps_to; } HosThread;
typedef struct Obj {
    int cv, reserved, cv_waiting, cv_in, cv_owed, cv_mixed, cv_woken;
    unsigned life;
    HosThread *owner;
    struct Obj *cv_mutex, *cv_owed_mutex[8];
    uint64_t gen, cv_owed_gen[8];
} Obj;
static LONG hold_openings;
static int late_open = 1;
enum { CLASS_LATE = 16 };
static int hold_class(HosThread *t) { return t->hold_class; }
static int handoff_on(void) { return 1; }
#define WakeAllConditionVariable(cv) (void)(cv)
'''

CHECK = r'''
static HosThread self, *cur = &self;
static void hos_idle_begin(int how, const volatile void *at, uint64_t gen) { cur->idle_at = at, cur->idle_gen = gen, cur->idle = how; }
static uint64_t waits(HosThread *t, Obj *cv, Obj *m) {
    const uint64_t gen = cv->gen;
    __atomic_add_fetch(&cv->cv_waiting, 1, __ATOMIC_SEQ_CST);
    cv_enter(cv, m), cur = t;
    @WAIT@
    return gen;
}
static int leaves(HosThread *t, Obj *cv, Obj *m, uint64_t gen) { t->idle = HOS_IDLE_NO; return cv_leave(cv, m, gen, 0); }
static void signal_one(Obj *cv) {
    @WOKEN_ONE@
    cv_reserve(cv);
    cv->gen++;
}
static void signal_all(Obj *cv) {
    @WOKEN_ALL@
    for (int n = cv->cv_in - cv->cv_owed; n > 0; n--) cv_reserve(cv);
    cv->gen++;
}
static void locks(HosThread *t, Obj *m) { cur = t; @LOCK@ }
int main(void) {
    HosThread a = {.started = 1}, b = a, c = a;
    Obj cv = {0}, m = {0};
    uint64_t ga = waits(&a, &cv, &m), gb = waits(&b, &cv, &m);
    assert(idle_now(&a, 0) && idle_now(&b, 0));
    signal_one(&cv);
    assert(!idle_now(&a, 0) && !idle_now(&b, 0));   /* which of them wakes is not known yet */
    assert(leaves(&a, &cv, &m, ga) == 1 && !idle_now(&a, 0));
    assert(idle_now(&b, 0));                         /* it sleeps on, though the signal moved gen */
    locks(&c, &m);                                   /* the lock is a's, which waits for its turn */
    assert(m.reserved == 1 && idle_now(&c, 0));
    assert(mutex_take_owed(&m, &a) && !idle_now(&c, 0) && idle_now(&c, 1));   /* taken: a moment's wait, as any lock's */
    m.owner = NULL;
    assert(!idle_now(&c, 0) && !idle_now(&c, 1));    /* let go: c is on its way */
    ga = waits(&a, &cv, &m);
    signal_all(&cv);
    leaves(&b, &cv, &m, gb);
    assert(!idle_now(&a, 0));                        /* both were woken: one is still to come out */
    leaves(&a, &cv, &m, ga);
    assert(!cv.cv_woken && !cv.cv_in);
    signal_one(&cv);                                 /* nobody there: nothing is on its way */
    ga = waits(&a, &cv, &m);
    assert(idle_now(&a, 0));
    leaves(&a, &cv, &m, ga);                         /* its time ran out */
    assert(!cv.cv_woken);
    HosThread d = {.started = 1, .parked = 1, .hold_class = CLASS_LATE};
    assert(!idle_now(&d, 0));
    late_open = 0;
    assert(idle_now(&d, 0) && !idle_now(&(HosThread){.started = 1, .parked = 1}, 0));   /* it waits for a tick that is sure */
    assert(idle_now(&(HosThread){.started = 1, .parked = 1, .astray = 1}, 0));   /* and so does one in the middle of its work */
    puts("ok");
    return 0;
}
'''


MOVES = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef long long LONG64;
typedef struct { const char *name; int hold_class; } HosThread;
static volatile LONG64 idle_moves;
enum { CLASS_NONE = 1, CLASS_HELD = 2, CLASS_FRAME = 4, CLASS_TURNS = 8, CLASS_LATE = 16 };
static int (*hold_held)(const char *), (*hold_frame)(const char *), (*hold_turns)(const char *), (*hold_late)(const char *);
'''

MOVES_CHECK = r'''
static int moves(const char *name) {
    HosThread t = {name, 0};
    const LONG64 before = idle_moves;
    idle_moved(&t);
    return idle_moves != before;
}
int main(void) {
    assert(moves("Resource Control") && moves("VideoDecoderThread"));   /* no session: no classes yet */
    hold_held = loads, hold_frame = frame, hold_turns = turns, hold_late = late;
    assert(moves("Resource Control") && moves("PlacementMgr") && moves("sead::MainThread") && moves("ModuleSystemWorker1"));
    assert(moves("MovieOperateThread") && moves("AudioFrameworkThread"));   /* it opens a video for the game; the music's beat */
    assert(!moves("VideoDecoderThread") && !moves("MovieEventHandleThread") && !moves("rmbl::VibrationThread"));
    /* a tick that may yet be run again opens no file and starts no thread */
    assert(late("ARes Loading 0") && late("SequenceBackgroundWorker") && late("ResourcePreload"));
    assert(!late("AudioFrameworkThread") && !late("Resource Memory") && !late("sead::MainThread") && !late("VideoDecoderThread"));
    puts("ok");
    return 0;
}
'''

TURNS = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#define AcquireSRWLockShared(lock) (void)0
#define ReleaseSRWLockShared(lock) (void)0
enum { CLASS_NONE = 1, CLASS_HELD = 2, CLASS_FRAME = 4, CLASS_TURNS = 8 };
enum { TURN_NONE, TURN_WAITS, TURN_HAS };
typedef struct { int hold_class, turn, idle; } HosThread;
static HosThread worker = {CLASS_NONE | CLASS_HELD | CLASS_TURNS, 0, 0}, loader = {CLASS_NONE | CLASS_HELD, 0, 0},
                 job = {CLASS_NONE | CLASS_FRAME | CLASS_TURNS, 0, 0}, *threads[] = {&worker, &loader, &job}, *cur = &loader;
static const int nthreads = 3;
static int hold_class(HosThread *t) { return t->hold_class; }
'''

TURNS_CHECK = r'''
int main(void) {
    assert(!turn_runs());
    worker.turn = TURN_WAITS;
    assert(!turn_runs());
    worker.turn = TURN_HAS;
    assert(turn_runs());                     /* it asked for a file: that is read once it sleeps, or it would find it there on a fast PC */
    worker.idle = HOS_IDLE_WHILE_OWNED;
    assert(!turn_runs());                    /* it waits, for a lock the loader has perhaps */
    worker.idle = HOS_IDLE_NO, cur = &worker;
    assert(!turn_runs());                    /* not for itself */
    cur = &loader, worker.turn = TURN_NONE, job.turn = TURN_HAS;
    assert(!turn_runs());                    /* the frame's own have turns of their own */
    puts("ok");
    return 0;
}
'''

SLEEPS = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
enum { CLASS_NONE = 1, CLASS_HELD = 2, CLASS_FRAME = 4, CLASS_TURNS = 8 };
enum { HOLD_OFF, HOLD_ON, HOLD_OPEN, HOLD_LENT };
typedef struct { int hold_class, turn, wakes; const char *name; } HosThread;
static HosThread presents = {CLASS_NONE | CLASS_FRAME, 0, 0, "Presentation Thread"}, job = {CLASS_NONE | CLASS_FRAME | CLASS_TURNS, 0, 0, "BaseProcExecutor1"},
                 loader = {CLASS_NONE | CLASS_HELD, 0, 0, "Resource Control"}, *cur;
static volatile int hold, side_shut;
static int whole, turns_taken;
static int hold_class(HosThread *t) { return t->hold_class; }
static int hos_wonder_coop_whole(void) { return whole; }
static int side(const char *name) { (void)name; return 0; }
static void side_park(void) {}
static void hold_park(HosThread *t) { (void)t; }
static int late_shut(HosThread *t) { (void)t; return 0; }
static void turn_take(HosThread *t) { (void)t; turns_taken++; }
static void turn_let(void) {}
static int hold_held(const char *name) { (void)name; return 1; }
static int64_t settle_for(int (*which)(const char *), int64_t limit, int64_t polls, const char **busy) { (void)which, (void)limit, (void)polls, (void)busy; return 0; }
#define InterlockedIncrement(at) (++*(at))
#define AcquireSRWLockExclusive(lock) (void)0
#define ReleaseSRWLockExclusive(lock) (void)0
'''

SLEEPS_CHECK = r'''
int main(void) {
    cur = &presents;
    assert(frame_sleep(1000000) == 1000000);         /* no session: the game's own sleep */
    hold = HOLD_ON;
    assert(frame_sleep(1000000) == 50000 && frame_sleep(20000) == 20000);
    cur = &loader;
    assert(frame_sleep(1000000) == 1000000);
    cur = NULL;
    assert(frame_sleep(1000000) == 1000000);
    /* the jobs that update the game's objects: one at a time in a tick, at once in a picture that is undone */
    cur = &job, whole = 1;
    hos_idle_woke();
    assert(turns_taken == 1);
    whole = 0;
    hos_idle_woke();
    assert(turns_taken == 1);
    whole = 1, hold = HOLD_OFF;
    hos_idle_woke();
    assert(turns_taken == 1);
    puts("ok");
    return 0;
}
'''


HOME = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { uint64_t x[32]; } Ctx;
typedef struct { Ctx ctx; const char *name; int started, idle, hold_class, home_votes, astray; uint64_t home_sp, home_lr; } HosThread;
static int by_the_clock(const char *name) { return !strcmp(name, "enl::TaskThread"); }
static int (*side)(const char *) = by_the_clock;
static HosThread *threads[1];
static int nthreads = 1, steps;
static int64_t now;
enum { HOS_IDLE_OVER = 99 };
#define AcquireSRWLockShared(l) (void)0
#define ReleaseSRWLockShared(l) (void)0
static int64_t hos_now_ns(void) { return now += 50000; }
static void side_step(void) { if (++steps == 3) threads[0]->ctx.x[31] = 0x900, threads[0]->ctx.x[30] = 0x8019ec0c; }
enum { CLASS_NONE = 1, CLASS_HELD = 2, CLASS_FRAME = 4, CLASS_TURNS = 8, CLASS_LATE = 16 };
static int hold_class(HosThread *t) { return t->hold_class; }
'''

HOME_CHECK = r'''
static void sleeps(HosThread *t, uint64_t sp, uint64_t lr, int ticks) {
    t->ctx.x[31] = sp, t->ctx.x[30] = lr;
    while (ticks--) home_look(t);
}
int main(void) {
    HosThread t = {.name = "PlacementMgr", .hold_class = CLASS_HELD | CLASS_TURNS};
    sleeps(&t, 0x900, 0x8227e144, 200);
    assert(!is_late(&t));                            /* it waits for work: what it does for a guessed tick is undone */
    sleeps(&t, 0x700, 0x800dadec, 1);
    assert(is_late(&t));                             /* a load, half done: it goes on for a sure tick only */
    sleeps(&t, 0x700, 0x800dadec, 100);
    assert(is_late(&t));                             /* however long that takes */
    sleeps(&t, 0x900, 0x8227e144, 1);
    assert(!is_late(&t));
    HosThread sound = {.name = "aal::", .hold_class = CLASS_HELD};    /* sleeps here and there all the time, always the same way */
    sleeps(&sound, 0x900, 1, 9), sleeps(&sound, 0x700, 2, 1);
    assert(!is_late(&sound));
    /* one that goes by the clock, shut while it waited for a lock: it goes on until it is where it mostly sleeps */
    HosThread net = {.name = "enl::TaskThread", .started = 1, .hold_class = CLASS_NONE};
    threads[0] = &net;
    sleeps(&net, 0x900, 0x8019ec0c, 100);
    hos_threads_aside_home();
    assert(!steps);
    sleeps(&net, 0x880, 0x8019ed20, 1);
    hos_threads_aside_home();
    assert(steps == 3 && net.ctx.x[30] == 0x8019ec0c);
    steps = 10, net.ctx.x[30] = 0x8019ed20;           /* never there: no more than a moment is lost */
    const int64_t from = now;
    hos_threads_aside_home();
    assert(now - from < 4000000);
    puts("ok");
    return 0;
}
'''


def run(code):
    with tempfile.TemporaryDirectory() as folder:
        c, exe = Path(folder, "t.c"), Path(folder, "t.exe")
        c.write_text(code, encoding="utf-8")
        subprocess.run([CC, "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)], check=True)
        return subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.strip()


class Idle(unittest.TestCase):
    def test_threads_nobody_waits_for_spoil_no_look(self):
        coop = (ROOT / "host" / "wonder_coop.c").read_text(encoding="utf-8")
        code = "".join(cut(coop, head) for head in ("static int named(", "static int frame(const char *name) {",
                                                    "static int loads(const char *name) {", "static int turns(const char *name) {", "static int late(const char *name) {"))
        code += cut(THREAD, "static int hold_class(HosThread *t) {") + cut(THREAD, "static void idle_moved(HosThread *t) {")
        self.assertEqual(run(MOVES + code + MOVES_CHECK), "ok")

    def test_a_load_starts_once_who_asked_for_it_sleeps(self):
        kinds = line((ROOT / "host" / "hos.h").read_text(encoding="utf-8"), "enum { HOS_IDLE_NO,")
        self.assertEqual(run(kinds + TURNS + cut(THREAD, "static int turn_runs(void) {") + TURNS_CHECK), "ok")
        woke = cut(THREAD, "void hos_idle_woke(void) {")
        self.assertIn("if (kind & CLASS_TURNS) turn_take(t);\n    else turn_let();", woke)

    def test_the_frames_own_threads(self):
        code = cut(THREAD, "static int64_t frame_sleep(int64_t ns) {") + cut(THREAD, "void hos_idle_woke(void) {")
        self.assertEqual(run(SLEEPS + code + SLEEPS_CHECK), "ok")

    def test_a_thread_let_go_is_seen_to_be_on_its_way(self):
        """it still passed for parked after it had let go of the lock: shut again then, it ran while memory was kept"""
        park = cut(THREAD, "static void side_park(void) {")
        self.assertLess(park.index("while (side_shut)"), park.index("hos_idle_end();"))
        self.assertLess(park.index("hos_idle_end();"), park.index("ReleaseSRWLockExclusive(&side_lock);"))

    def test_a_thread_in_the_middle_of_its_work_waits_for_a_sure_tick(self):
        """PlacementMgr went on with a scene change in a tick that was guessed wrong, and the session ended: not to be had back"""
        code = line(THREAD, "static int is_late(") + "\n" + cut(THREAD, "static void home_look(HosThread *t) {")
        code += cut(THREAD, "static HosThread *side_strays(void) {") + cut(THREAD, "void hos_threads_aside_home(void) {")
        self.assertEqual(run(HOME + code + HOME_CHECK), "ok")
        coop = cut((ROOT / "host" / "wonder_coop.c").read_text(encoding="utf-8"), "void hos_wonder_coop_frame(Ctx *c) {")
        self.assertLess(coop.index("course = tick >= SEEDED && in_course();"), coop.index("if (!over && !course && sure <= tick && wcn_guesses()) {"))
        self.assertLess(coop.index("const uint32_t wrong = tick_sure();"), coop.index("        settle();"))

    def test_waiters_and_the_lock_kept_for_one(self):
        kinds = line((ROOT / "host" / "hos.h").read_text(encoding="utf-8"), "enum { HOS_IDLE_NO,")
        code = kinds + "\n" + "\n".join(cut(SYNC, head) for head in (
            "static int mutex_take_owed(Obj *m, HosThread *self) {", "static void cv_enter(Obj *cv, Obj *m) {",
            "static int cv_leave(Obj *cv, Obj *m, uint64_t gen, unsigned life) {", "static void cv_reserve(Obj *cv) {"))
        code = code.replace("static int cv_leave(", line(SYNC, "static int cv_same_life(") + "\nstatic int cv_leave(")
        check = CHECK
        for mark, text in (("@WAIT@", "hos_idle_begin(HOS_IDLE_WHILE_ZERO, &cv->"), ("@WOKEN_ONE@", "if (cv->cv_woken < cv->cv_in)"),
                           ("@WOKEN_ALL@", "__atomic_store_n(&cv->cv_woken"),
                           ("@LOCK@", "hos_idle_begin(HOS_IDLE_WHILE_OWNED, &m->owner, (uint64_t)")):
            check = check.replace(mark, line(SYNC, text))
        self.assertEqual(run(HOST + code + line(THREAD, "static int is_late(") + "\n" + cut(THREAD, "static int idle_now(HosThread *t, int polling) {") + check), "ok")


if __name__ == "__main__":
    if "--cc" in sys.argv:
        at = sys.argv.index("--cc")
        CC = sys.argv[at + 1]
        del sys.argv[at:at + 2]
    unittest.main()
