"""Online couch co-op's tick stream (host/wonder_coop_sync.c) over a simulated bad network: every PC runs the same inputs on the
same ticks, whatever is lost, repeated, late or out of order. No game code or game files."""
import argparse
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

TEST = r'''
#include "host/wonder_coop_sync.c"
#include <stdio.h>
#include <stdlib.h>
#define CHECK(x) do { if (!(x)) { printf("line %d: %s (scenario %s)\n", __LINE__, #x, name); return 1; } } while (0)
enum { TICKS = 6000, NET = 8192, LOG = 9000 };
typedef struct { int from, to; unsigned size, at; uint8_t data[WC_PACKET_MAX]; } Packet;
static Packet net[NET];
static WcSync pc[WC_PLAYERS];
static WcFrame ran[WC_PLAYERS][LOG];
static uint32_t state_of[WC_PLAYERS], was[WC_PLAYERS][LOG + 1], rng = 1;   /* (was: the state before each tick) */
static uint32_t draw(void) { rng ^= rng << 13, rng ^= rng >> 17, rng ^= rng << 5; return rng; }
typedef struct { int players, loss, late, jitter, stall, gone, desync, cut, lead, slow, guesses, plain, tires, both; } Net;
static void send(const Net *o, int from, int to, unsigned now, int twice) {
    if (o->cut && ((from == 1 && to == 2) || (from == 2 && to == 1)) && now > 500) return;   /* that pair cannot reach each other */
    for (int copy = 0; copy < 1 + twice; copy++) {
        uint8_t out[WC_PACKET_MAX];
        const unsigned n = wc_write(&pc[from], to, out, sizeof out);
        if (!n || (int)(draw() % 100) < o->loss) continue;
        for (int i = 0; i < NET; i++)
            if (!net[i].size) {
                net[i].from = from, net[i].to = to, net[i].size = n;
                net[i].at = now + (unsigned)o->late + draw() % (unsigned)(o->jitter + 1);
                memcpy(net[i].data, out, n);
                break;
            }
    }
}
static int step(const char *name, Net o, int i, uint32_t t, const WcFrame *f) {
    CHECK(t < LOG);
    ran[i][t] = *f, was[i][t] = state_of[i];
    for (int k = 0; k < WC_PLAYERS; k++) state_of[i] = state_of[i] * 31 + f->in[k].buttons * 7 + (uint16_t)f->in[k].stick[0];
    if (o.desync && i == 1 && t == 3000) state_of[i] ^= 1;
    wc_check(&pc[i], t, state_of[i]);
    return 0;
}
/* Steps of 1/60 s. guesses: ticks run ahead of the others' inputs. stall: PC 1 stops for that long at 1000; gone: PC 2 vanishes at 2000 and the host drops it a second later;
   desync: PC 1's state differs from tick 3000; cut: PCs 1 and 2 lose each other;
   tires (both: every PC): PC 1 stops guessing every other so many ticks; slow: PC 1 misses one step in so many; plain: these PCs do not guess, whatever the others do (a bit each) */
static int run(const char *name, Net o) {
    unsigned pressed[WC_PLAYERS] = {0}, seen[WC_PLAYERS] = {0}, now = 0;
    int later[WC_PLAYERS] = {0}, again[WC_PLAYERS] = {0}, tired_for = 0;
    memset(net, 0, sizeof net);
    for (int i = 0; i < o.players; i++) wc_start(&pc[i], 77, i, (uint8_t)((1 << o.players) - 1), 0, 2), pc[i].guesses = o.plain >> i & 1 ? 0 : o.guesses, state_of[i] = 0;
    for (; now < 30000 && pc[0].next < TICKS; now++) {
        for (int i = 0; i < NET; i++)
            if (net[i].size && net[i].at <= now) {
                if (!(o.gone && net[i].to == 2 && now >= 2000)) wc_read(&pc[net[i].to], net[i].from, net[i].data, net[i].size);
                net[i].size = 0;
            }
        if (o.gone && pc[0].peer[2].silent > 60) wc_drop(&pc[0], 2);
        for (int i = 0; i < o.players; i++) {
            if (o.lead && (later[i] += wc_ahead(&pc[i]) > 0 ? wc_ahead(&pc[i]) : 0) >= 66) { later[i] = 0; continue; }   /* (1/4 ms each) */
            if (o.stall && i == 1 && now >= 1000 && now < 1000u + (unsigned)o.stall) continue;
            if (o.gone && i == 2 && now >= 2000) continue;
            if (o.slow && i == 1 && now % (unsigned)o.slow == 0) continue;
            WcInput in = {0};
            WcFrame f;
            if (draw() % 40 == 0) in.buttons = 1u << (i + 4), pressed[i]++;   /* a press of one step */
            in.stick[0] = (int16_t)(now / (o.guesses ? 20 : 1) * 77 + (unsigned)i);
            wc_input(&pc[i], &in);
            uint32_t wrong;
            while ((wrong = wc_wrong(&pc[i])) != WC_NEVER) {   /* (back to before it, and on from there) */
                CHECK(o.guesses && pc[i].next - wrong <= (unsigned)o.guesses);
                state_of[i] = was[i][wrong], again[i]++;
                while (wc_again(&pc[i], &f)) CHECK(!step(name, o, i, pc[i].at - 1, &f));
            }
            if (o.tires && (i == 1 || o.both)) {
                const int tired = pc[i].next / (unsigned)o.tires & 1;
                if (!wc_guess(&pc[i], tired ? 0 : o.guesses)) wc_certain(&pc[i], 2);
                else tired_for += i == 1 && !pc[i].guesses, wc_certain(&pc[i], 0);
            }
            if (wc_tick(&pc[i], &f) == WC_OK) CHECK(!step(name, o, i, pc[i].next - 1, &f));
            for (int k = 0; k < o.players; k++) if (k != i) send(&o, i, k, now, draw() % 9 == 0);
        }
    }
    CHECK(pc[0].next == TICKS);
    if (o.tires) CHECK(tired_for > TICKS / 3 && tired_for < TICKS * 2 / 3 && again[1]);
    if (o.slow) { printf("%s: delays %d %d\n", name, pc[0].delay, pc[1].delay); CHECK(pc[0].delay <= 4 && pc[1].delay <= 4); return 0; }   /* (PC 0 waits for it each time: no delay helps) */
    if (o.lead && !o.plain) CHECK(pc[0].delay <= 3 && pc[1].delay <= 3 && abs(pc[0].delay - pc[1].delay) <= 2);   /* (PC 0 no longer runs ahead of the one that stopped, but by a step at most: no finer here) */
    for (int i = 1; i < o.players; i++) {
        if (!(o.gone && i == 2)) CHECK(pc[i].next > TICKS - 60);
        for (uint32_t t = 0; t < pc[i].sure && t < pc[0].sure; t++) {
            for (int k = 0; k < WC_PLAYERS; k++) CHECK(same(&ran[0][t].in[k], &ran[i][t].in[k]));
            CHECK(ran[0][t].active == ran[i][t].active);
        }
    }
    for (uint32_t t = 0; t < TICKS; t++)
        for (int k = 0; k < o.players; k++) seen[k] += ran[0][t].in[k].buttons != 0;
    if (!o.stall && !o.gone) for (int k = 0; k < o.players; k++) CHECK(seen[k] + 20 > pressed[k] && seen[k] < pressed[k] + 40);
    if (o.gone) CHECK(ran[0][2200].active == (((1 << o.players) - 1) & ~4) && !ran[0][2200].in[2].buttons);
    CHECK(o.desync ? pc[0].desync_slot == 1 && pc[0].desync_tick >= 3000 && pc[0].desync_tick < 3010 : pc[0].desync_slot < 0);
    CHECK(pc[0].delay <= o.late + o.jitter + 3 + o.loss / 5);   /* (a lost datagram costs a step or more) */
    if (!o.stall && !o.gone && !o.cut && o.loss < 10) CHECK(now < TICKS + TICKS / 50);   /* under 2% of the time waiting */
    printf("%s: ok (%.1f%% waiting, delays", name, 100.0 * (now - TICKS) / TICKS);
    for (int i = 0; i < o.players; i++) printf(" %d", pc[i].delay);
    printf("), run again:");
    for (int i = 0; i < o.players; i++) printf(" %d", again[i]);
    printf("\n");
    if (o.plain) for (int i = 0; i < o.players; i++) {   /* (whoever guesses has no lag for one that does not) */
        CHECK(again[i] == 0 || !(o.plain >> i & 1));
        if (!(o.plain >> i & 1)) CHECK(pc[i].delay == 0);
    }
    if (o.guesses > 2 * (o.late + o.jitter) + 1 && !o.loss && !o.stall) for (int i = 0; i < o.players; i++) CHECK(pc[i].delay == 0);   /* (no lag at all) */
    return 0;
}
static int hostile(void) {
    const char *name = "malformed";
    uint8_t b[WC_PACKET_MAX + 8], good[WC_PACKET_MAX];
    wc_start(&pc[0], 5, 0, 3, 0, 2), wc_start(&pc[1], 5, 1, 3, 0, 2);
    WcInput in = {.buttons = 3};
    wc_input(&pc[1], &in);
    const unsigned n = wc_write(&pc[1], 0, good, sizeof good);
    CHECK(n && !wc_read(&pc[0], 2, good, n) && !wc_read(&pc[0], 0, good, n) && !wc_read(&pc[0], -1, good, n));
    good[4] ^= 1;
    CHECK(!wc_read(&pc[0], 1, good, n));                       /* another session */
    good[4] ^= 1;
    for (unsigned size = 0; size < n; size++) wc_read(&pc[0], 1, good, size);
    for (int i = 0; i < 300000; i++) {
        memcpy(b, good, n);
        for (int k = 0; k < 4; k++) b[8 + draw() % (n - 8)] = (uint8_t)draw();
        b[3] = 0;
        wc_read(&pc[0], 1, b, draw() % (n + 1));
        CHECK(pc[0].have[1] - pc[0].next <= WC_HISTORY && pc[0].have[0] == 0 && pc[0].drop_at[1] == WC_NEVER && !pc[0].frozen);
    }
    return 0;
}
/* A guest cannot play as another: what it says another player pressed is not taken, the host's word is */
static int forged(void) {
    const char *name = "forged";
    for (int from = 0; from < 2; from++) {
        WcSync liar, victim;
        WcFrame f;
        WcInput in = {0};
        uint8_t out[WC_PACKET_MAX];
        wc_start(&liar, 7, from, 7, 0, 2), wc_start(&victim, 7, 2, 7, 0, 2);
        in.buttons = 1;
        wc_input(&liar, &in), wc_input(&victim, &in);
        for (int k = 0; k < 3; k++) liar.log[1 - from][k] = in;
        liar.have[1 - from] = 3;
        for (int k = 0; k < 8; k++) {
            const unsigned n = wc_write(&liar, 2, out, sizeof out);
            CHECK(n && wc_read(&victim, from, out, n));
        }
        CHECK(victim.have[from] == 3 && victim.have[1 - from] == (from ? 0u : 3u));
        CHECK(wc_tick(&victim, &f) == (from ? WC_WAIT : WC_OK));
    }
    return 0;
}
int main(void) {
    if (forged()) return 1;
    return run("two, near", (Net){.players = 2, .late = 1}) || run("four, near", (Net){.players = 4, .late = 1, .jitter = 1}) ||
           run("two, 100 ms round trip", (Net){.players = 2, .late = 3, .jitter = 1, .loss = 1}) ||
           run("four, 20% lost, jitter", (Net){.players = 4, .loss = 20, .late = 2, .jitter = 5}) ||
           run("three, 50% lost", (Net){.players = 3, .loss = 50, .late = 2, .jitter = 6}) ||
           run("three, two of them cut off from each other", (Net){.players = 3, .late = 1, .cut = 1}) ||
           run("two, one stalls 5 s", (Net){.players = 2, .loss = 2, .late = 2, .stall = 300}) ||
           run("two, one falls behind for a moment", (Net){.players = 2, .late = 1, .stall = 8, .lead = 1}) ||
           run("two, one falls 2 s behind", (Net){.players = 2, .late = 1, .stall = 120, .lead = 1}) ||
           run("two, one slower than the other", (Net){.players = 2, .late = 1, .slow = 5, .lead = 1}) ||
           run("four, one vanishes", (Net){.players = 4, .loss = 10, .late = 2, .jitter = 3, .gone = 1}) ||
           run("two, a different state", (Net){.players = 2, .loss = 5, .late = 2, .desync = 1}) ||
           run("two, guessing", (Net){.players = 2, .late = 1, .guesses = 8}) ||
           run("two, guessing, 100 ms round trip", (Net){.players = 2, .late = 3, .guesses = 8}) ||
           run("four, guessing, jitter", (Net){.players = 4, .late = 1, .jitter = 2, .guesses = 8}) ||
           run("four, guessing, 20% lost", (Net){.players = 4, .loss = 20, .late = 2, .jitter = 5, .guesses = 8}) ||
           run("two, guessing less than the way takes", (Net){.players = 2, .late = 6, .jitter = 1, .guesses = 2}) ||
           run("two, guessing, one stalls 5 s", (Net){.players = 2, .loss = 2, .late = 2, .stall = 300, .guesses = 8}) ||
           run("four, guessing, one vanishes", (Net){.players = 4, .loss = 10, .late = 2, .jitter = 3, .gone = 1, .guesses = 8}) ||
           run("two, one guessing", (Net){.players = 2, .late = 1, .guesses = 8, .plain = 2, .lead = 1}) ||
           run("two, the guest guessing, 100 ms round trip", (Net){.players = 2, .late = 3, .guesses = 8, .plain = 1, .lead = 1}) ||
           run("four, two guessing, jitter", (Net){.players = 4, .late = 1, .jitter = 2, .loss = 2, .guesses = 8, .plain = 6, .lead = 1}) ||
           run("two, one guessing, 230 ms round trip", (Net){.players = 2, .late = 7, .guesses = 8, .plain = 2, .lead = 1}) ||
           run("two, one guessing, the other falls 2 s behind", (Net){.players = 2, .late = 1, .stall = 120, .guesses = 8, .plain = 2, .lead = 1}) ||
           run("two, guessing, one tires", (Net){.players = 2, .late = 1, .guesses = 8, .tires = 700, .lead = 1}) ||
           run("two, both tire at once", (Net){.players = 2, .late = 1, .guesses = 8, .tires = 900, .both = 1, .lead = 1}) ||
           run("two, both tire, 100 ms round trip", (Net){.players = 2, .late = 3, .guesses = 8, .tires = 900, .both = 1, .lead = 1}) ||
           run("four, all tire, jitter", (Net){.players = 4, .late = 2, .jitter = 1, .guesses = 8, .tires = 900, .both = 1, .lead = 1}) ||
           run("two, one tires, 100 ms round trip", (Net){.players = 2, .late = 3, .guesses = 8, .tires = 600, .lead = 1}) ||
           run("four, one tires, jitter", (Net){.players = 4, .late = 1, .jitter = 2, .loss = 2, .guesses = 8, .tires = 900, .lead = 1}) ||
           run("two, guessing, a different state", (Net){.players = 2, .loss = 5, .late = 2, .desync = 1, .guesses = 8}) || hostile();
}
'''


NET_TEST = r"""
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static void hos_log(const char *fmt, ...) { (void)fmt; }
static int64_t hos_now_ns(void) { static LARGE_INTEGER f; LARGE_INTEGER t; QueryPerformanceFrequency(&f); QueryPerformanceCounter(&t); return (int64_t)((double)t.QuadPart * 1e9 / (double)f.QuadPart); }
static int64_t later;
void hos_vi_frame_later(int64_t ns) { later += ns; }
#ifndef _WIN32   /* (what it takes from host/posix/win32_posix.c) */
#include <pthread.h>
#include <unistd.h>
void Sleep(DWORD ms) { usleep(ms * 1000); }
BOOL CloseHandle(HANDLE h) { (void)h; return 1; }
static LPTHREAD_START_ROUTINE begins;
static void *run_it(void *arg) { begins(arg); return NULL; }
HANDLE CreateThread(void *sa, SIZE_T stack, LPTHREAD_START_ROUTINE fn, LPVOID arg, DWORD flags, DWORD *id) {
    pthread_t t;
    (void)sa, (void)stack, (void)flags, (void)id;
    begins = fn;
    return pthread_create(&t, NULL, run_it, arg) ? NULL : (HANDLE)1;
}
#endif
#include "host/wonder_coop_net.c"

/* the other PC: a tick for each packet of ours, its state another from tick `differs` */
static WcSync other;
static uint32_t differs;
static uint8_t queue[64][WC_PACKET_MAX];
static unsigned size[64], put_at, got_at;
static void other_send(int to, const void *data, unsigned n) {
    (void)to;
    WcInput none = {.buttons = other.next / 20 & 1};
    WcFrame f;
    wc_read(&other, 0, data, n);
    wc_input(&other, &none);
    if (wc_short(&other) < 0) wc_tick(&other, &f), wc_check(&other, other.next - 1, other.next - 1 >= differs ? 2 : 1);
    if (put_at - got_at < 64) size[put_at % 64] = wc_write(&other, 0, queue[put_at % 64], WC_PACKET_MAX), put_at += size[put_at % 64] > 0;
}
static int other_receive(void *data, unsigned cap, int *from) {
    (void)cap;
    if (got_at == put_at) return -1;
    memcpy(data, queue[got_at % 64], size[got_at % 64]);
    *from = 1;
    return (int)size[got_at++ % 64];
}
static void still(WcInput *in) { memset(in, 0, sizeof *in); }
/* 1: ended for the different state, soon after it. A session that guesses runs the ticks of a wrong guess again */
static int session(uint32_t id, int guesses) {
    static const WcLink l = {other_send, other_receive, NULL};
    int why = 0, again = 0;
    uint32_t t = 1, sure = 0;
    differs = 300, put_at = got_at = 0;
    wc_start(&other, id, 1, 3, 1, 2);
    wcn_start(&l, id, 0, 3, 2, guesses);
    WcFrame f;
    while (t < 600) {
        const int got = wcn_frame(still, &f, t < 50);
        if (!got) break;
        if (got == 2) {
            const uint32_t from = wcn_look(&sure, 0);
            uint32_t n = 0;
            if (from == WC_NEVER || from >= t || from < sure || t - from > (uint32_t)guesses) return 0;
            for (; wcn_again(&f); n++) wcn_check(from + n, 1);
            if (from + n != t) return 0;
            again += (int)n;
            continue;
        }
        if (t < 50 && wcn_look(&sure, 0) == WC_NEVER && guesses && sure != t + 1) return 0;   /* (none of these was to be a guess) */
        wcn_check(t++, 1);
    }
    const int s = wcn_state(&why, NULL);
    printf("%d guesses: ended at %u, state %d, why %d, %d run again\n", guesses, (unsigned)t, s, why, again);
    Sleep(100);   /* (its thread is gone before the next) */
    return s == WCN_OVER && why == WCN_ENDED_DESYNC && t >= 300 && t < 340 && (again > 0) == (guesses > 0);
}
/* the other PC by its own clock, its input for a tick `behind` after ours wants it */
static int64_t first_at, behind;
static int by_clock_receive(void *data, unsigned cap, int *from) {
    WcInput none = {0};
    WcFrame f;
    int ran = 0;
    while (hos_now_ns() >= first_at + (int64_t)other.next * 16666667 + behind) {
        wc_input(&other, &none);
        if (wc_short(&other) >= 0 || wc_tick(&other, &f)) break;
        ran = 1;
    }
    *from = 1;
    return ran ? (int)wc_write(&other, 0, data, cap) : -1;
}
static void by_clock_send(int to, const void *data, unsigned n) { (void)to, wc_read(&other, 0, data, n); }
/* what the last ticks waited, ms each: we guess nothing, the other PC `guesses` */
static double early(uint32_t id, int guesses, int64_t by) {
    static const WcLink l = {by_clock_send, by_clock_receive, NULL};
    behind = by;
    int64_t waited = 0, due = first_at = hos_now_ns() + 20000000;
    wc_start(&other, id, 1, 3, 1, 0);
    other.guesses = guesses, other.fixed_delay = 1, later = 0;
    wcn_start(&l, id, 0, 3, 0, 0);
    WcFrame f;
    for (int t = 1; t <= 150; t++) {
        due += 16666667 + later, later = 0;
        while (hos_now_ns() < due) Sleep(0);
        const int64_t began = hos_now_ns();
        if (!wcn_frame(still, &f, 0)) return 99;
        if (t > 100) waited += hos_now_ns() - began;
    }
    wcn_leave(), wcn_frame(still, &f, 0);
    Sleep(100);
    return waited / 50 / 1e6;
}
int main(int argc, char **argv) {
    (void)argv;
    if (argc < 2) return !(session(7, 0) && session(8, 4));
    const double ms = early(9, 8, 3000000), more = early(10, 8, 9000000);
    printf("waited %.2f and %.2f ms a tick\n", ms, more);
    return ms > 1 || more > 1;
}
"""


class CoopSyncTests(unittest.TestCase):
    def test_same_ticks_over_a_bad_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, program = Path(tmp) / "sync.c", Path(tmp) / ("sync.exe" if os.name == "nt" else "sync")
            source.write_text(TEST)
            subprocess.run([CC, "-std=gnu11", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT), str(source), "-o", str(program)], check=True)
            result = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            print(result.stdout, end="")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_different_state_ends_the_session(self):
        """What another PC's packets told was noted as they were read, and the session never looked: it went on, two games apart"""
        with tempfile.TemporaryDirectory() as tmp:
            source, program = Path(tmp) / "net.c", Path(tmp) / ("net.exe" if os.name == "nt" else "net")
            source.write_text(NET_TEST)
            subprocess.run([CC, "-std=gnu11", "-O1", "-D_GNU_SOURCE", "-DHOS_H", "-I", str(ROOT), *([] if os.name == "nt" else ["-I", str(ROOT / "host" / "posix")]),
                            str(source), str(ROOT / "host" / "wonder_coop_sync.c"), "-o", str(program), "-lws2_32" if os.name == "nt" else "-lpthread"], check=True)
            result = subprocess.run([str(program)], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(program), "early"], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, "early for every tick, its in-between pictures' time spent waiting: " + result.stdout + result.stderr)

    @unittest.skipUnless(sys.platform == "linux", "Linux's headers")
    def test_the_exchange_compiles_with_linux_headers(self):
        """unistd.h, which the host's windows.h stand-in brings in, has functions named sync and link"""
        with tempfile.TemporaryDirectory() as tmp:
            stub = Path(tmp) / "hos_stub.h"
            stub.write_text("#include <windows.h>\n#include <stdint.h>\nvoid hos_log(const char *, ...);\nint64_t hos_now_ns(void);\n")
            subprocess.run([CC, "-std=gnu11", "-fsyntax-only", "-D_GNU_SOURCE", "-DHOS_H", "-I", str(ROOT / "host" / "posix"),
                            "-include", str(stub), str(ROOT / "host" / "wonder_coop_net.c")], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cc", default=CC)
    args, rest = parser.parse_known_args()
    CC = args.cc
    unittest.main(argv=[sys.argv[0]] + rest)
