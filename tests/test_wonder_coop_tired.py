"""Online couch co-op, "too much for this PC here" (host/wonder_coop.c strained): a PC stops guessing for a while and starts
again. Alone mode (host/wonder_coop_net.c, the real module) must not stand still for it; over a simulated network the session
(host/wonder_coop_sync.c) goes on, every PC the same ticks, and the input delay comes back to the room's. No game code."""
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
NET = (ROOT / "host" / "wonder_coop_net.c").read_text(encoding="utf-8")
# wonder_coop_net.c's rules for a PC's clock after a tick, copied into the harness below
CLOCK_RULES = ("if (ahead > 0) hos_vi_frame_later(ahead > 4 ? 1000000 : ahead * 250000);",
               "else if (alone_waits && waiting && now - began < WAIT_NS) hos_vi_frame_later(now - began > 2000000 ? 250000 : (now - began) / 8);")

ALONE = r"""
#include <winsock2.h>
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static void hos_log(const char *fmt, ...) { (void)fmt; }
static int64_t hos_now_ns(void) { static LARGE_INTEGER f; LARGE_INTEGER t; QueryPerformanceFrequency(&f); QueryPerformanceCounter(&t); return (int64_t)((double)t.QuadPart * 1e9 / (double)f.QuadPart); }
void hos_vi_frame_later(int64_t ns) { (void)ns; }
static void hos_sleep_ns(int64_t ns) { Sleep((DWORD)(ns / 1000000 ? ns / 1000000 : 1)); }
#include "host/wonder_coop_net.c"
static void others(WcFrame *f, uint32_t tick) { memset(f, 0, sizeof *f); f->in[1].buttons = tick / 7 & 1, f->in[2].buttons = tick / 11 & 1; }
static void still(WcInput *in) { memset(in, 0, sizeof *in); }
static uint32_t t = 1;
static int one(int certain) {
    WcFrame f;
    uint32_t sure;
    for (;;) {
        uint32_t wrong = wcn_look(&sure, 0);
        for (; wrong != WC_NEVER && wcn_again(&f); wrong++) wcn_check(wrong, 1);
        const int got = wcn_frame(still, &f, certain);
        if (!got) return 0;
        if (got == 1) break;
    }
    wcn_check(t++, 1);
    return 1;
}
int main(void) {
    wcn_lab_alone(3, 3, 0, others);
    for (int i = 0; i < 200; i++) if (!one(0)) return 1;
    int tries = 0;
    while (!wcn_guess(0)) { if (!one(2) || ++tries > 100) return 2; }
    for (int i = 0; i < 400; i++) if (!one(2)) return 3;
    puts("no guesses: ran on");
    if (!wcn_guess(3)) return 4;
    for (int i = 0; i < 400; i++) if (!one(0)) return 5;
    printf("ran %u ticks\n", t - 1);
    return 0;
}
"""

SPELLS = r"""
#include "host/wonder_coop_sync.c"
#include <stdio.h>
#include <stdlib.h>
#define MS 1000000LL
enum { STEP = 500000, NET = 4096, LOG = 9000, SECOND_NS = 1000000000, PHASES = 5 };
enum { WAIT_NS = 16666667 };
static const int ends_at[PHASES] = {20, 45, 70, 95, 130};   /* s: all well, one tired, all well, all tired, all well */
static struct { int64_t at; int from, to; unsigned size; uint8_t data[WC_PACKET_MAX]; } net[NET];
static WcSync pc[WC_PLAYERS];
static WcFrame ran[WC_PLAYERS][LOG];
static struct { int64_t due, began, counted, sent; int waiting, saved; } at[WC_PLAYERS];
static uint32_t rng;
static uint32_t draw(void) { rng ^= rng << 13, rng ^= rng >> 17, rng ^= rng << 5; return rng; }
static int players, one_way, room;
static void send_all(int i, int64_t now) {
    for (int to = 0; to < players; to++) if (to != i) {
        int n = 0;
        while (n < NET && net[n].size) n++;
        if (n == NET) exit(9);
        net[n].size = wc_write(&pc[i], to, net[n].data, sizeof net[n].data);
        net[n].at = now + one_way * MS + draw() % (5 * MS), net[n].from = i, net[n].to = to;
    }
    at[i].sent = now;
}
static int phase_of(int64_t now) { int p = 0; while (p < PHASES - 1 && now >= (int64_t)ends_at[p] * SECOND_NS) p++; return p; }
static int tired_in(int i, int phase) { return (phase == 1 && i == 1) || phase == 3; }
static void again(int i) {
    WcFrame f;
    while (wc_wrong(&pc[i]) != WC_NEVER)
        while (wc_again(&pc[i], &f)) ran[i][pc[i].at - 1] = f;
}
/* Spells that come and go every few seconds, with datagrams arriving between the last look at the guesses and wc_guess: a wrong
   one in flight at the switch must be run again all the same (wc_guess must leave it to be found). Many seeds */
static int in_flight(void) {
    long pending = 0, switches = 0;
    uint32_t least = ~0u;
    for (uint32_t seed = 1; seed <= 200; seed++) {
        players = 2 + (int)(seed % 3), room = (int)(seed % 3), one_way = 10 + (int)(seed % 7) * 15;
        memset(net, 0, sizeof net), memset(at, 0, sizeof at), rng = seed * 2654435761u | 1;
        for (int i = 0; i < players; i++) {
            wc_start(&pc[i], 5, i, (uint8_t)((1 << players) - 1), 1, 0);
            pc[i].guesses = WC_GUESSES, wc_floor(&pc[i], room);
            at[i].due = i * 3 * MS;
        }
        int tired[WC_PLAYERS] = {0};
        for (int64_t now = 0; now < 40LL * SECOND_NS; now += STEP) {
            for (int n = 0; n < NET; n++) if (net[n].size && net[n].at <= now) wc_read(&pc[net[n].to], net[n].from, net[n].data, net[n].size), net[n].size = 0;
            for (int i = 0; i < players; i++) {
                WcSync *s = &pc[i];
                const WcInput in = {.buttons = (uint32_t)(s->have[i] / (3 + (unsigned)i) & 1) << i};
                if (!at[i].waiting) {
                    if (now < at[i].due) { if (now - at[i].sent >= 16 * MS) send_all(i, now); continue; }
                    at[i].began = at[i].counted = now, at[i].waiting = 1;
                    again(i);
                    wc_certain(s, tired[i] ? 2 : 0), wc_input(s, &in), send_all(i, now);
                }
                again(i);
                if (wc_short(s) >= 0) {
                    if (now - at[i].counted >= WAIT_NS) {
                        WcFrame none;
                        at[i].counted = now, wc_input(s, &in);
                        if (wc_short(s) >= 0) wc_tick(s, &none);
                        send_all(i, now);
                    }
                    if (now - at[i].began > SECOND_NS) return 5;
                    continue;
                }
                WcFrame f;
                if (wc_tick(s, &f) != WC_OK) continue;
                if (s->next - 1 >= LOG) return 8;
                ran[i][s->next - 1] = f;
                at[i].waiting = 0;
                const int ahead = wc_ahead(s);
                at[i].due += WAIT_NS + (ahead > 4 ? 1000000 : ahead > 0 ? ahead * 250000 : 0);
                if (at[i].due < now - WAIT_NS) at[i].due = now;
                again(i);
                if (!(draw() % 120)) tired[i] = !tired[i];
                for (int n = 0; n < NET; n++)   /* (what arrives meanwhile) */
                    if (net[n].size && net[n].to == i && net[n].at <= now + WAIT_NS && draw() % 2) wc_read(s, net[n].from, net[n].data, net[n].size), net[n].size = 0;
                if (tired[i] != !s->guesses) {
                    const uint32_t was = s->at;
                    pending += wc_wrong(s) != WC_NEVER, s->at = was;
                    switches += wc_guess(s, tired[i] ? 0 : WC_GUESSES);
                }
            }
        }
        for (int i = 1; i < players; i++) {
            const uint32_t sure = pc[i].sure < pc[0].sure ? pc[i].sure : pc[0].sure;
            if (sure < least) least = sure;
            if (sure < 1000) {   /* (spells every two seconds or so, far more often than real ones: only that it goes on) */ printf("seed %u: only %u sure ticks (one way %d ms, %d players)\n", seed, sure, one_way, players); return 7; }
            for (uint32_t t = 1; t < sure; t++)
                for (int k = 0; k < WC_PLAYERS; k++)
                    if (ran[0][t].in[k].buttons != ran[i][t].in[k].buttons) { printf("seed %u tick %u differs\n", seed, t); return 6; }
        }
    }
    printf("in flight: %ld switches, %ld times asked with a wrong guess not yet run again, all the same ticks (slowest seed %u ticks in 40 s)\n", switches, pending, least);
    return !(switches > 1000 && pending > 100);
}
int main(int argc, char **argv) {
    (void)argv;
    if (argc > 1) return in_flight();
    for (players = 2; players <= 4; players += 2)
    for (room = 0; room <= 2; room++)
    for (int w = 0; w < 3; w++) {
        one_way = w == 0 ? 20 : w == 1 ? 40 : 100;
        memset(net, 0, sizeof net), memset(at, 0, sizeof at), rng = 4321;
        for (int i = 0; i < players; i++) {
            wc_start(&pc[i], 5, i, (uint8_t)((1 << players) - 1), 1, 0);
            pc[i].guesses = WC_GUESSES, wc_floor(&pc[i], room);
            at[i].due = i * 3 * MS;
        }
        long ticks[PHASES][WC_PLAYERS] = {{0}};
        int most[PHASES] = {0};
        int64_t longest = 0, back[PHASES] = {0};
        for (int64_t now = 0; now < (int64_t)ends_at[PHASES - 1] * SECOND_NS; now += STEP) {
            const int phase = phase_of(now);
            for (int n = 0; n < NET; n++) if (net[n].size && net[n].at <= now) wc_read(&pc[net[n].to], net[n].from, net[n].data, net[n].size), net[n].size = 0;
            int over = 0;
            for (int i = 0; i < players; i++) {
                if (pc[i].delay > most[phase]) most[phase] = pc[i].delay;
                over |= pc[i].delay > room;
            }
            /* (how long into a phase with nobody tired the last delay above the room's was seen) */
            if ((phase == 2 || phase == 4) && over) back[phase] = now - (int64_t)ends_at[phase - 1] * SECOND_NS;
            for (int i = 0; i < players; i++) {
                WcSync *s = &pc[i];
                const int tired = tired_in(i, phase);
                if (!at[i].waiting) {
                    if (now < at[i].due) { if (now - at[i].sent >= 16 * MS) send_all(i, now); continue; }
                    at[i].began = at[i].counted = now, at[i].waiting = 1;
                    WcInput in = {.buttons = (uint32_t)(s->have[i] / (20 + 3 * i) & 1) << i};
                    again(i);
                    wc_certain(s, tired ? 2 : 0), wc_input(s, &in), send_all(i, now);
                }
                again(i);
                if (wc_short(s) >= 0) {
                    if (now - at[i].counted >= WAIT_NS) {
                        WcInput in = {.buttons = (uint32_t)(s->have[i] / (20 + 3 * i) & 1) << i};
                        WcFrame none;
                        at[i].counted = now, wc_input(s, &in);
                        if (wc_short(s) >= 0) wc_tick(s, &none);
                        send_all(i, now);
                    }
                    if (now - at[i].began > longest) longest = now - at[i].began;
                    continue;
                }
                WcFrame f;
                if (wc_tick(s, &f) != WC_OK) continue;
                if (s->next - 1 >= LOG) return 8;
                ran[i][s->next - 1] = f, ticks[phase][i]++;
                const int64_t waited = now - at[i].began;
                at[i].waiting = 0;
                const int ahead = wc_ahead(s);
                int alone_waits = !s->guesses;
                for (int k = 0; k < players; k++) if (k != i && !s->peer[k].guesses) alone_waits = 0;
                int64_t later = 0;
                if (ahead > 0) later = ahead > 4 ? 1000000 : ahead * 250000;
                else if (alone_waits && waited && waited < WAIT_NS) later = waited > 2000000 ? 250000 : waited / 8;
                at[i].due += WAIT_NS + later;
                if (at[i].due < now - WAIT_NS) at[i].due = now;
                /* (the end of the tick, as host/wonder_coop.c has it) */
                again(i);
                if (tired && s->guesses) { if (wc_guess(s, 0)) at[i].saved = WC_GUESSES; }
                else if (!tired && at[i].saved && wc_guess(s, at[i].saved)) at[i].saved = 0;
            }
        }
        for (int i = 1; i < players; i++) {
            const uint32_t sure = pc[i].sure < pc[0].sure ? pc[i].sure : pc[0].sure;
            if (sure < 7000) return 7;
            for (uint32_t t = 1; t < sure; t++)
                for (int k = 0; k < WC_PLAYERS; k++)
                    if (ran[0][t].in[k].buttons != ran[i][t].in[k].buttons) return 6;
        }
        double rate[PHASES];
        for (int p = 0; p < PHASES; p++) {
            const int secs = ends_at[p] - (p ? ends_at[p - 1] : 0);
            rate[p] = 1e9;
            for (int i = 0; i < players; i++) if ((double)ticks[p][i] / secs < rate[p]) rate[p] = (double)ticks[p][i] / secs;
        }
        printf("%d players delay %d %3d ms | ticks/s %.1f %.1f %.1f %.1f %.1f | delay most %d %d %d %d %d, at the end %d %d %d %d | above the room's %.1f and %.1f s after | longest wait %.0f ms\n",
               players, room, one_way, rate[0], rate[1], rate[2], rate[3], rate[4], most[0], most[1], most[2], most[3], most[4],
               pc[0].delay, pc[1].delay, players > 2 ? pc[2].delay : 0, players > 2 ? pc[3].delay : 0, back[2] / 1e9, back[4] / 1e9, longest / 1e6);
        if (longest > SECOND_NS) return 5;
        if (back[2] > 8LL * SECOND_NS || back[4] > 8LL * SECOND_NS) return 3;   /* (back at the room's soon after a spell) */
        for (int i = 0; i < players; i++) if (pc[i].delay != room || pc[i].guesses != WC_GUESSES) return 4;
    }
    return 0;
}
"""


# when a PC gives up guessing and when it starts again: the real block of host/wonder_coop.c on made-up times
FALLBACK = r"""
#include "host/wonder_coop_sync.c"
#include <stdio.h>
#include <stdlib.h>
enum { WHOLE = 1000000000 / 60, MS = 1000000 };
static uint64_t total_backs;
static int64_t back_cost = 2000000, replay_cost;
static uint32_t tick, backs, agains, longest, uncopied, spells, held_back, lent;
static int64_t spent[16], rerun[16];
static int rate;
static struct { int shown; } betweens;
static struct { int64_t made, paid, dropped, debt; } owed;
static FILE *trace;
enum { LAP_ASIDE, LAP_SETTLE, LAP_QUIET, LAP_KEEP, LAP_BACK, LAP_REWIND, LAP_TICK, LAP_PICTURE, LAP_AGAIN, LAP_WAIT };
static int64_t hos_now_ns(void) { return (int64_t)tick * 1000000000 / 60; }
static void hos_rewind_stats(char *t, size_t n) { (void)n; *t = 0; }
#include "host/wonder_coop_net.h"
void wcn_counts(WcCounts *c) { memset(c, 0, sizeof *c); }
static int calm = 100, early = 1, hos_rewind_on = 1, load, spent_;
static WcCost cost = {.told = 1};
static int loading(void) { return load; }
int wcn_delay_spent(void) { return spent_; }
static void hos_log(const char *fmt, ...) { (void)fmt; }
@BLOCK@
@LAPS@
static int tired;
/* one new tick: `bare` ms without its copy, `copy` ms of copy (none while tired), a go back every `every` ticks of `again` ms */
static void one(int bare, int copy, int every, int again) {
    tick++;
    if (tired) copy = 0, every = 0;
    if (every && tick % (uint32_t)every == 0) total_backs++, backs++, replay_cost = (int64_t)again * MS, wc_cost(&cost, WC_COST_BACK, 2000), wc_cost(&cost, WC_COST_AGAIN, (uint32_t)again * 1000);
    wc_cost(&cost, WC_COST_NEW, (uint32_t)(bare + copy) * 1000);
    if (copy) strain.keep = (int64_t)copy * MS;
    tired = strained((int64_t)(bare + copy) * MS, (int64_t)copy * MS, calm >= 30 && !tired);
    if (early && strain.resume) tired = rested(strain.resume);
}
static int plays(int ticks, int bare, int copy, int every, int again) {   /* the tick it gave up or started again at, 0: neither */
    const int was = tired;
    for (int t = 1; t <= ticks; t++) { one(bare, copy, every, again); if (tired != was) return t; }
    return 0;
}
static void begin(void) { memset(&strain, 0, sizeof strain), memset(&cost, 0, sizeof cost), cost.told = 1, tired = load = spent_ = 0, calm = 100, tick = backs = 0, total_backs = 0, replay_cost = 0; }
#define CHECK(x) do { if (!(x)) { printf("line %d: %s (tick %u)\n", __LINE__, #x, tick); return 1; } } while (0)
int main(int argc, char **argv) {
    int at;
    if (argc > 1 && !strcmp(argv[1], "laps")) {
        begin();
        tick = 200, backs = 5, total_backs = 5;
        CHECK(!plays(60, 11, 2, 0, 0));
        for (int k = 0; k < 100; k++) wc_cost(&cost, WC_COST_BACK, 2000), wc_cost(&cost, WC_COST_AGAIN, 14000);
        CHECK(!plays(39, 11, 2, 0, 0));
        tick++, laps();
        CHECK(!backs && total_backs == 5);
        CHECK(!plays(30, 11, 2, 0, 0));
        total_backs += 2;
        CHECK(!plays(1, 11, 2, 0, 0));
        total_backs++;
        CHECK(plays(1, 11, 2, 0, 0) == 1);
        return 0;
    }
    if (argc > 1 && !strcmp(argv[1], "load")) {
        begin();
        CHECK(plays(2000, 11, 2, 10, 14));
        load = 1;
        CHECK(!plays(40, 11, 0, 0, 0));
        load = 0;
        CHECK(!plays(29, 11, 0, 0, 0));
        CHECK(plays(2, 11, 0, 0, 0) == 1);
        return 0;
    }
    /* a correction does not fit (11 + 2 + 2 + 14 > 25): soon, without the delay at its most */
    begin();
    at = plays(2000, 11, 2, 10, 14);
    CHECK(at && at <= 4 * 60);
    /* it fits (8 + 2 + 2 + 9): never, hitches and all */
    begin();
    CHECK(!plays(3000, 8, 2, 10, 9));
    for (int k = 0; k < 20; k++) { CHECK(!plays(20, 30, 2, 10, 30)); CHECK(!plays(200, 8, 2, 10, 9)); }
    /* it does not fit but nothing is run again (the delay covers the way): never */
    begin();
    for (int k = 0; k < 100; k++) wc_cost(&cost, WC_COST_BACK, 2000), wc_cost(&cost, WC_COST_AGAIN, 14000);
    CHECK(!plays(3000, 11, 2, 0, 0));
    /* a load or a film says nothing, slow as it is */
    begin();
    calm = 0;
    CHECK(!plays(600, 30, 2, 10, 30));

    /* given up: the same cost, or a little less, for any time: no retry */
    begin();
    CHECK(plays(2000, 11, 2, 10, 14));
    CHECK(!plays(20000, 11, 0, 0, 0));
    CHECK(!plays(20000, 8, 0, 0, 0));
    /* clearly less, but not for a while: still not */
    for (int k = 0; k < 20; k++) { CHECK(!plays(100, 6, 0, 0, 0)); CHECK(!plays(100, 11, 0, 0, 0)); }
    at = plays(2000, 6, 0, 0, 0);
    CHECK(at && at <= 2 * EASED);
    /* and what was measured there is gone: the same place again is measured again before it is given up on */
    at = plays(2000, 11, 2, 10, 14);
    CHECK(at >= 60);
    /* A quick relapse requires ten seconds of headroom, and a bad tick restarts that stretch. */
    CHECK(strain.quick);
    CHECK(!plays(1, 6, 0, 0, 0));
    tick += 1000;   /* an idle pause is no evidence of headroom */
    CHECK(!plays(1, 6, 0, 0, 0));
    CHECK(!plays(1, 11, 0, 0, 0));
    CHECK(!plays(600, 6, 0, 0, 0));
    CHECK(plays(1, 6, 0, 0, 0) == 1);
    /* another course or area: fresh calm ticks after it finishes loading */
    begin();
    CHECK(plays(2000, 11, 2, 10, 14));
    load = 1, calm = 0;
    CHECK(!plays(10, 30, 0, 0, 0));
    load = 0;
    CHECK(!plays(20, 11, 0, 0, 0));
    calm = 100;
    CHECK(plays(30, 11, 0, 0, 0) == 30);
    /* the copies alone: within a second or so, and not for one slow moment */
    begin();
    for (int k = 0; k < 20; k++) { CHECK(!plays(30, 10, 8, 0, 0)); CHECK(!plays(90, 10, 2, 0, 0)); }
    at = plays(2000, 10, 8, 0, 0);
    CHECK(at && at <= 2 * SPELL);
    /* Legacy mode still uses its original relative-cost rule. */
    begin();
    early = 0;
    CHECK(plays(60, 18, 0, 0, 0) == 60);
    CHECK(!plays(299, 12, 0, 0, 0));
    CHECK(plays(1, 12, 0, 0, 0) == 1);
    puts("fallback ok");
    return 0;
}
"""


class Tired(unittest.TestCase):
    def build(self, folder, name, code, *more):
        source, program = Path(folder, name + ".c"), Path(folder, name + (".exe" if os.name == "nt" else ""))
        source.write_text(code, encoding="utf-8")
        subprocess.run([CC, "-std=gnu11", "-O2", "-Wall", "-Werror", "-Wno-unused-function", "-I", str(ROOT), str(source), "-o", str(program), *more], check=True)
        return program

    def test_when_it_gives_up_and_starts_again(self):
        coop = (ROOT / "host" / "wonder_coop.c").read_text(encoding="utf-8")
        block = coop[coop.index("enum { SPELL = "):coop.index("/* The end of the newest tick")]
        laps = coop[coop.index("static void laps(void) {"):coop.index("/* The game's own threads done with the frame")]
        with tempfile.TemporaryDirectory() as folder:
            exe = self.build(folder, "fallback", FALLBACK.replace("@BLOCK@", block).replace("@LAPS@", laps))
            for case in ("laps", "load", "policy"):
                with self.subTest(case=case):
                    done = subprocess.run([str(exe), case], capture_output=True, text=True, timeout=60)
                    self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    @unittest.skipUnless(os.name == "nt", "Windows' clock and threads")
    def test_alone_mode_goes_on_without_guesses(self):
        with tempfile.TemporaryDirectory() as folder:
            program = self.build(folder, "alone", ALONE, "-DHOS_H", "-Wno-unknown-pragmas", str(ROOT / "host" / "wonder_coop_sync.c"), "-lws2_32")
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=60)   # (standing still: the timeout)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_wrong_guess_in_flight_at_the_switch(self):
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run([str(self.build(folder, "flight", SPELLS)), "flight"], capture_output=True, text=True, timeout=600)
            print(done.stdout.strip())
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_spells_over_a_network(self):
        for rule in CLOCK_RULES:
            self.assertIn(rule, NET, "wonder_coop_net.c's clock rule changed: copy it here")
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run([str(self.build(folder, "spells", SPELLS))], capture_output=True, text=True, timeout=600)
            if os.environ.get("TIRED_TABLE"):
                print(done.stdout)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual(len(done.stdout.splitlines()), 18, done.stdout)


if __name__ == "__main__":
    if "--cc" in sys.argv:
        at = sys.argv.index("--cc")
        CC = sys.argv[at + 1]
        del sys.argv[at:at + 2]
    unittest.main()
