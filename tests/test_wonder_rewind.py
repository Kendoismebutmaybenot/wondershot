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
static int mark_late;
static void late_mark(void) { if (mark_late) hos_rewind_marks[0x242] = 1, mark_late = 0; }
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
static void once(void) {   /* a go back lists each of its pages one time */
    static uint8_t seen[PAGES];
    memset(seen, 0, sizeof seen);
    for (size_t i = 0; i < nfound; i++) assert(!seen[found[i]]++);
}
static void touch(uint32_t page) { memory[page * 4096u + 5] ^= 0x5a, a64_dirty[page] = 1; }
/* a go back with each kind of page: written since the last keep and on a later tick's list, only on the lists (two of
   them), only written; 0x240 on are pages the renderer looks at itself */
static void kinds(uint32_t tick) {
    static uint8_t before[sizeof memory];
    static const uint32_t pages[] = {0x210, 0x211, 0x212, 0x241, 0x242, 0x243, 0x390};
    assert(hos_rewind_keep(++tick, 1));
    memcpy(before, memory, sizeof memory);
    touch(0x210), touch(0x211), touch(0x241), touch(0x242), touch(0x390);
    assert(hos_rewind_keep(++tick, 1));
    touch(0x211), memory[0x242 * 4096u + 6] ^= 0x5a, a64_dirty[0x242] = 1;
    assert(hos_rewind_keep(++tick, 1));
    touch(0x210), touch(0x212), touch(0x241), touch(0x243);
    assert(a64_dirty[0x242] == HOS_MARK_SEEN && !hos_rewind_marks[0x242]);   /* (a mark the renderer has not taken is no write) */
    const uint32_t later = newest[0x242];
    mark_late = 1;
    assert(hos_rewind_back(tick - 2) && !memcmp(memory, before, sizeof memory));
    assert(newest[0x242] != later);
    once();
    assert(nfound == sizeof pages / sizeof *pages);
    for (size_t i = 0; i < nfound; i++) assert(!hos_rewind_marks[pages[i]] && a64_dirty[pages[i]] == (gpu_page(pages[i]) ? HOS_MARK_SEEN : 0));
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
                once();
            }
        }
        if (any(4) == 0) {   /* a guess was wrong */
            const uint32_t back = any(13);
            if (back > tick || tick - back < (oldest ? oldest : 1)) continue;
            writes((int)any(60));
            tick -= back;
            assert(from[tick % TICKS] == (int)tick && hos_rewind_back(tick));
            assert(number == (int)tick && !memcmp(memory, whole[tick % TICKS], sizeof memory));
            once();
            times++;
        }
        if (any(8) == 0) hos_rewind_forget(tick), oldest = tick;
    }
    assert(times > 250 && short_of >= 3 && in_use < TICKS * 1024);   /* (what nobody asks for is let go) */
    assert(hos_rewind_keep(++tick, 1) && hos_rewind_keep(++tick, 1) && !nfound);   /* a mark the renderer leaves is no new write */
    int left = 0;
    for (int p = 0x240; p < 0x280; p++) left += a64_dirty[p] != 0;
    assert(left > 32);                     /* and is still there for it */
    kinds(tick);

    /* A cold confirmed loading scene can pay down a large dirty backlog, but
       no prime tick itself may be rewound. Writes to already primed memory
       must still be captured by the first real checkpoint. */
    tick += 4;
    for (uint32_t p = 0x200; p < 0x300; ++p) touch(p);
    for (uint32_t p = 0x380; p < 0x400; ++p) touch(p);
    look(); const size_t cold = nfound;
    assert(cold > BUDGET);
    hos_rewind_prime(tick);
    assert(!hos_rewind_back(tick));
    look();
    assert(nfound == cold - BUDGET);
    touch(0x210); /* write again to a primed page */
    while (nfound > BUDGET) {
        hos_rewind_prime(++tick);
        assert(!hos_rewind_back(tick));
        look();
    }
    number = (int)++tick;
    assert(hos_rewind_keep(tick, 0));
    memcpy(whole[tick % TICKS], memory, sizeof memory);
    writes(100), number = -1;
    assert(hos_rewind_back(tick) && number == (int)tick &&
           !memcmp(memory, whole[tick % TICKS], sizeof memory));

    puts("ok");
    return 0;
}
'''

SYNCED = r'''
/* The whole chain: players' inputs through host/wonder_coop_sync.c, this PC's game in the memory above, gone back with
   host/wonder_rewind.c, every tick kept. One turn of the loop is one tick, new or run
   again, and the others' datagrams keep coming: a new wrong guess can land in the middle of a catch-up. With `skip`, a tick
   already known to be wrong at its end is not kept, only gone back from (wonder_coop.c skips_wrong) */
enum { LAST = 4000, WIRE = 4096 };
static WcSync pc[4];
static struct { int at, to, from, size; uint8_t data[WC_PACKET_MAX]; } wire[WIRE];
static int players, late, turn, skip;
#define newest newest_tick   /* (wonder_rewind.c has a `newest` of its own, by page) */
static uint32_t tick, newest, state[LAST + 64];
static uint8_t snap[TICKS][sizeof memory];
static WcFrame truth[LAST + 64];
static uint32_t mix(uint32_t a) { a ^= a >> 16, a *= 0x7feb352du, a ^= a >> 15, a *= 0x846ca68bu; return a ^ a >> 16; }
static uint32_t pressed(int player, uint32_t t) { return mix((uint32_t)player * 7919u + t / 3) % 3 ? 0 : 1u << player; }
/* what one tick writes: from the tick, its inputs and what is there already, so a wrong byte anywhere stays wrong */
static void game(uint32_t t, const WcFrame *f) {
    static const uint32_t part[3][2] = {{0x10, 0x40}, {0x200, 0x300}, {0x380, 0x400}};
    uint32_t r = mix(t);
    for (int i = 0; i < players; i++) r = mix(r ^ f->in[i].buttons);
    const int n = t % 700 > 690 ? 300 : 30;   /* (a load: more than is followed in one go) */
    for (int i = 0; i < n; i++) {
        r = mix(r + (uint32_t)i);
        const uint32_t *p = part[r % 3], page = p[0] + (r >> 4) % (i < 20 ? 8 : p[1] - p[0]);
        uint8_t *at = &memory[page * 4096u + (r >> 16) % 4096];
        *at = (uint8_t)(*at * 31 + r + 1);
        a64_dirty[page] = 1;
        if (!(r & 3)) hos_rewind_marks[page] = 1, a64_dirty[page] = 0;
    }
}
static uint32_t sum(void) {
    uint32_t h = 2166136261u;
    for (size_t i = 0; i < sizeof memory; i += 4) { uint32_t v; memcpy(&v, memory + i, 4); h = (h ^ v) * 16777619u; }
    return h;
}
static void send_all(int from) {
    for (int to = 0; to < players; to++) if (to != from) {
        int n = 0;
        while (n < WIRE && wire[n].size) n++;
        assert(n < WIRE);
        wire[n].size = (int)wc_write(&pc[from], to, wire[n].data, sizeof wire[n].data);
        wire[n].at = turn + late + (int)(mix((uint32_t)(turn * 4 + to)) % 3), wire[n].to = to, wire[n].from = from;
    }
}
static void deliver(void) {
    for (int n = 0; n < WIRE; n++) if (wire[n].size && wire[n].at <= turn && mix((uint32_t)(wire[n].from * 977 + turn / 5)) % 4)   /* (one player's stall for a while) */ wc_read(&pc[wire[n].to], wire[n].from, wire[n].data, (unsigned)wire[n].size), wire[n].size = 0;
}
static int main_of(void) {
    long goes = 0, chained = 0, pictures = 0, skipped = 0, skipped_nested = 0;
    uint32_t known = WC_NEVER;
    hos_image_base = 0x20000;
    hos_rewind_begin();
    for (int i = 0; i < players; i++) {
        wc_start(&pc[i], 9, i, (uint8_t)((1u << players) - 1), 1, 0);
        pc[i].guesses = WC_GUESSES, pc[i].early = 1;
    }
    WcSync *const s = &pc[0];
    uint32_t done = 0;   /* (the state of every tick below is the real one) */
    for (turn = 0; newest < LAST || tick < newest || s->sure < s->next; turn++) {
        assert(turn < LAST * 40);
        deliver();
        for (int i = 1; i < players; i++) {   /* the others: their controllers, and nothing else */
            WcSync *o = &pc[i];
            const int runs = o->next < LAST + 40 && mix((uint32_t)(turn * 8 + i)) % 8 != 0;
            if (runs) {
                WcInput in = {.buttons = pressed(i, o->have[i])};
                wc_input(o, &in);
                WcFrame f;
                if (wc_short(o) < 0) wc_tick(o, &f);
                wc_wrong(o);
                while (wc_again(o, &f)) ;
            }
            send_all(i);
        }
        uint32_t wrong = wc_wrong(s);
        if (known < wrong) wrong = known;
        known = WC_NEVER;
        if (wrong != WC_NEVER) {
            const uint32_t to = wrong - 1;
            assert(to + 16 > newest);
            chained += tick < newest;
            assert(hos_rewind_back(to) && !memcmp(memory, snap[to % TICKS], sizeof memory));
            once();
            tick = to, goes++;
        }
        WcFrame f;
        int replay = tick < newest;
        if (replay) assert(wc_again(s, &f));
        else {
            if (newest >= LAST) { send_all(0); continue; }
            WcInput in = {.buttons = pressed(0, s->have[0])};
            wc_input(s, &in), send_all(0);
            if (wc_short(s) >= 0) continue;
            assert(wc_tick(s, &f) == WC_OK);
            newest++;
        }
        tick++;
        game(tick, &f), state[tick] = sum();
        if (skip) turn++, deliver(), turn--, known = wc_wrong(s);   /* (with what came while the tick ran) */
        if (known != WC_NEVER) {   /* (no copy of this one: the go back is from here) */
            assert(known <= tick);
            skipped++, skipped_nested += tick < newest;
            continue;
        }
        if (hos_rewind_keep(tick, s->sure <= tick)) {
            memcpy(snap[tick % TICKS], memory, sizeof memory);
            if (tick == newest && mix(tick) % 5 == 0) {   /* a picture between two ticks */
                memory[0x250 * 4096] ^= 1, a64_dirty[0x250] = 1;
                assert(hos_rewind_back(tick) && !memcmp(memory, snap[tick % TICKS], sizeof memory));
                pictures++;
            }
        } else assert(s->sure > tick);
        wc_wrong(s);
        for (; done < s->sure && done < tick; done++) if (done) frame_of(s, done, &truth[done]);
    }
    assert(goes > 50 && chained > 0 && pictures > 100 && done > LAST - 50);
    assert(!skip || (skipped > 50 && skipped_nested > 0));
    /* the same game run straight through on what was really pressed: every state is the one */
    memset(memory, 0, sizeof memory);
    for (uint32_t t = 1; t < done; t++) game(t, &truth[t]), assert(state[t] == sum());
    puts("ok");
    return 0;
}
int main(int argc, char **argv) {
    assert(argc == 4);
    players = atoi(argv[1]), late = atoi(argv[2]), skip = atoi(argv[3]);
    return main_of();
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
static int early;   /* (subframe rollback off: the pictures as ever) */
static int part, parts_most = PARTS, rate, cap;
static float shown_part;
static int64_t clock_ns = 1000000000;
static int64_t hos_now_ns(void) { return clock_ns; }
static void hos_sleep_ns(int64_t ns) { if (ns > 0) clock_ns += ns; }
static int64_t hos_vi_frames_later(void) { return 0; }
static int hos_vi_wanted(void) { return cap; }
static int wcn_on(void) { return 0; }
static uint32_t wcn_look(uint32_t *s, int waits) { (void)s, (void)waits; return WC_NEVER; }
static void hos_audio_coop_confirm(uint32_t sure) { (void)sure; }
static void hos_ach_play_confirm(uint32_t sure) { (void)sure; }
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
        # A producer marks a page after look() omitted it, without changing its bytes.
        back = small.index("int hos_rewind_back(uint32_t tick) {")
        before, after = small[:back], small[back:]
        after = after.replace("    look();", "    look();\n    late_mark();", 1)
        self.assertEqual(run(HOST + "static void late_mark(void);\n" + before + after + CHECK, "-pthread"), "ok")

    def test_goes_back_through_the_sync_to_the_same_states(self):
        code = "".join(row for row in REWIND.splitlines(True) if not row.startswith("#include") and not row.startswith("extern "))
        small = code.replace("BUDGET = 24000", "BUDGET = 200").replace("ncopies > 256", "ncopies > 16")
        sync = (ROOT / "host" / "wonder_coop_sync.c").read_text(encoding="utf-8")
        once = CHECK[CHECK.index("static void once(void)"):CHECK.index("static void touch(")]
        with tempfile.TemporaryDirectory() as folder:
            c, exe = Path(folder, "t.c"), Path(folder, "t.exe")
            c.write_text(HOST + sync + small + once + SYNCED, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-O2", "-Wall", "-Werror", "-Wno-unused-function", "-I", str(ROOT / "host"), str(c), "-o", str(exe), "-pthread"], check=True)
            for players, late in ((2, 1), (2, 6), (3, 4), (4, 2), (4, 6)):   # (datagrams under way, in ticks)
              for skip in (0, 1):
                with self.subTest(players=players, late=late, skip=skip):
                    done = subprocess.run([str(exe), str(players), str(late), str(skip)], capture_output=True, text=True, timeout=300)
                    self.assertEqual((done.returncode, done.stdout.strip()), (0, "ok"), done.stderr)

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
