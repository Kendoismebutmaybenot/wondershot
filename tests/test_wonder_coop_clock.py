#!/usr/bin/env python3
"""Online Campaign's clock when going back made a tick late (host/wonder_coop.c due_step), without the game.

The clock's own code is cut out of wonder_coop.c and run by several PCs that share the real host/wonder_coop_sync.c over a
made-up network: 40 ms one way, buttons that change now and then, so that guesses prove wrong and ticks are run again, each PC
at its own cost, and a PC that runs first slowing down as wonder_coop_net.c has it. Every scenario is run twice: as it was
(nothing owed, a tick more than one late is thrown away) and catching up.
"""
import argparse, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = os.environ.get("CC", "clang")
RUN_ALL_ARGS = ["--cc", "{cc}"]
COOP = (ROOT / "host" / "wonder_coop.c").read_text(encoding="utf-8")
NET = (ROOT / "host" / "wonder_coop_net.c").read_text(encoding="utf-8")
# wonder_coop_net.c's rule for the PC that runs first, copied into the harness below
AHEAD = "if (ahead > 0) hos_vi_frame_later(ahead > 4 ? 1000000 : ahead * 250000);"

HARNESS = r'''
#include "host/wonder_coop_sync.c"
#include <stdio.h>
#include <stdlib.h>
enum { WHOLE = 1000000000 / 60 };
static int64_t due;
@CLOCK@
#define MS 1000000LL
#define CHECK(x) do { if (!(x)) { printf("line %d: %s (%s)\n", __LINE__, #x, name); return 1; } } while (0)
enum { STEP = 100000, NET = 4096, LATE_NS = 40 * 1000000, WORK = 9000000, SECONDS = 65, FROM = 5 };
enum { RESTING, ASKING, BUSY };
typedef struct {
    WcSync s;
    __typeof__(owed) owed;
    int64_t due, busy, span, start, asked, counted, sent, replay, began_at, pause_at, pause_for;
    int state, moved, dirty, buttons, ticks_from;
    int64_t spacing_least, last_start, later, slowed;
    int made, per[SECONDS + 1], gobacks, again, known_next;
} Pc;
typedef struct { int to, from; unsigned size; int64_t at; uint8_t data[WC_PACKET_MAX]; } Packet;
static Pc pcs[WC_PLAYERS];
static Packet net[NET];
static uint32_t rng;
static uint32_t draw(void) { rng ^= rng << 13, rng ^= rng >> 17, rng ^= rng << 5; return rng; }
typedef struct { int players, catch_up, changes, pause; int64_t replay[WC_PLAYERS], head[WC_PLAYERS]; } Run;
typedef struct { double rate[WC_PLAYERS], low, high, low5, high5, made, paid, dropped, apart, slowed; int most_apart, gobacks, again, known_next; int64_t spacing_least; } Got;

static void write_all(const Run *o, int i, int64_t now) {
    for (int k = 0; k < o->players; k++) {
        if (k == i) continue;
        for (int n = 0; n < NET; n++) {
            if (net[n].size) continue;
            net[n].size = wc_write(&pcs[i].s, k, net[n].data, sizeof net[n].data);
            net[n].to = k, net[n].from = i, net[n].at = now + LATE_NS + draw() % (4 * MS);
            break;
        }
    }
    pcs[i].sent = now;
}
/* the first tick that ran on a wrong guess, without putting the session back to it */
static uint32_t peek_wrong(const WcSync *s) {
    static WcSync copy;
    copy = *s;
    return wc_wrong(&copy);
}
static int go_back(Pc *p, int64_t now) {
    WcFrame f;
    const uint32_t wrong = wc_wrong(&p->s);
    if (wrong == WC_NEVER) return 0;
    int n = 0;
    while (wc_again(&p->s, &f)) {
        const uint32_t t = p->s.at - 1;
        int known = t + 1 < p->s.next;   /* (all of the next tick's inputs in hand: this one could not be gone back to) */
        for (int k = 0; k < WC_PLAYERS; k++) if (wc_active(&p->s, k) && p->s.have[k] <= t + 1) known = 0;
        p->known_next += known, n++;
    }
    if (!p->span) p->span = now;
    p->gobacks++, p->again += n;
    p->busy = now + n * p->replay, p->state = BUSY;
    return 1;
}
static int simulate(const Run *o, Got *got) {
    const char *name = "simulate";
    memset(pcs, 0, sizeof pcs), memset(net, 0, sizeof net), memset(got, 0, sizeof *got);
    rng = 12345;
    for (int i = 0; i < o->players; i++) {
        Pc *p = &pcs[i];
        wc_start(&p->s, 9, i, (uint8_t)((1u << o->players) - 1), 1, 2);
        p->s.guesses = WC_GUESSES;
        p->replay = o->replay[i], p->due = o->head[i], p->spacing_least = INT64_MAX;
        if (i == 0 && o->pause) p->pause_at = 20000 * MS, p->pause_for = 500 * MS;
    }
    int64_t samples = 0, apart = 0;
    for (int64_t now = 0; now < SECONDS * 1000 * MS; now += STEP) {
        for (int n = 0; n < NET; n++)
            if (net[n].size && net[n].at <= now) {
                wc_read(&pcs[net[n].to].s, net[n].from, net[n].data, net[n].size);
                pcs[net[n].to].dirty = 1, net[n].size = 0;
            }
        for (int i = 0; i < o->players; i++) {
            Pc *p = &pcs[i];
            if (p->pause_for && now >= p->pause_at && now < p->pause_at + p->pause_for) continue;
            due = p->due, owed = p->owed;
            if (p->state == BUSY && now >= p->busy) {
                if (!go_back(p, now)) {
                    const int64_t gone = o->catch_up && p->span ? now - p->span : 0;
                    if (p->moved) owe(now, gone);
                    else due_step(now, p->later, gone, 1), p->later = 0, p->moved = 1;
                    p->span = 0, p->state = RESTING;
                }
            } else if (p->state == RESTING) {
                int went = 0;
                if (p->dirty) {
                    const uint32_t wrong = peek_wrong(&p->s);
                    if (wrong == WC_NEVER) p->dirty = 0;
                    else if (now >= due - (int64_t)(p->s.next - wrong) * p->replay - MS) went = go_back(p, now);
                }
                if (!went && now >= due) p->state = ASKING, p->asked = 0;
            } else if (p->state == ASKING) {
                if (!(p->dirty && go_back(p, now))) {
                    WcInput in = {0};
                    if (!p->asked) {
                        if (o->changes && draw() % (unsigned)o->changes == 0) p->buttons ^= 1 << (i + 4);
                        in.buttons = (uint32_t)p->buttons;
                        wc_input(&p->s, &in), p->asked = now, p->counted = now;
                        write_all(o, i, now);
                    }
                    if (wc_short(&p->s) < 0) {
                        WcFrame f;
                        CHECK(wc_tick(&p->s, &f) == WC_OK);
                        const int ahead = wc_ahead(&p->s);
                        @AHEAD@
                        if (now >= FROM * 1000 * MS && ahead > 0) p->slowed += ahead > 4 ? 1000000 : ahead * 250000;
                        if (p->last_start && now - p->last_start < p->spacing_least && now > FROM * 1000 * MS) p->spacing_least = now - p->last_start;
                        p->last_start = now, p->state = BUSY, p->busy = now + WORK, p->moved = 0;
                        if (now >= FROM * 1000 * MS) p->per[now / (1000 * MS)]++;
                    } else if (now - p->counted >= WHOLE) {
                        WcFrame none;
                        in.buttons = (uint32_t)p->buttons;
                        wc_input(&p->s, &in), p->counted = now;
                        if (wc_short(&p->s) >= 0) wc_tick(&p->s, &none);
                        write_all(o, i, now);
                    } else if (now - p->sent >= 8 * MS) write_all(o, i, now);
                }
            }
            p->due = due, p->owed = owed;
        }
        if (now >= FROM * 1000 * MS && now % (50 * MS) == 0) {
            uint32_t least = UINT32_MAX, most = 0;
            for (int i = 0; i < o->players; i++) {
                const uint32_t t = pcs[i].s.next;
                if (t < least) least = t;
                if (t > most) most = t;
            }
            apart += most - least, samples++;
            if ((int)(most - least) > got->most_apart) got->most_apart = (int)(most - least);
        }
    }
    got->low = got->low5 = 1e9, got->spacing_least = INT64_MAX, got->apart = (double)apart / samples;
    for (int i = 0; i < o->players; i++) {
        Pc *p = &pcs[i];
        int all = 0;
        for (int s = FROM; s < SECONDS; s++) {
            all += p->per[s];
            if (p->per[s] < got->low) got->low = p->per[s];
            if (p->per[s] > got->high) got->high = p->per[s];
            if (s + 5 > SECONDS) continue;
            const double five = (p->per[s] + p->per[s + 1] + p->per[s + 2] + p->per[s + 3] + p->per[s + 4]) / 5.0;
            if (five < got->low5) got->low5 = five;
            if (five > got->high5) got->high5 = five;
        }
        got->slowed += p->slowed / 1e6;
        got->rate[i] = (double)all / (SECONDS - FROM);
        got->made += p->owed.made / 1e6, got->paid += p->owed.paid / 1e6, got->dropped += p->owed.dropped / 1e6;
        got->gobacks += p->gobacks, got->again += p->again, got->known_next += p->known_next;
        if (p->spacing_least < got->spacing_least) got->spacing_least = p->spacing_least;
    }
    return 0;
}
/* the clock's rules on their own */
static int rules(void) {
    const char *name = "rules";
    rng = 7;
    for (int k = 0; k < 100000; k++) {   /* nothing owed and no go back: exactly the clock as it was */
        const int64_t now = 1000 * MS, later = draw() % (2 * MS), before = now - 4 * WHOLE + (int64_t)(draw() % (7u * WHOLE));
        int64_t was = before + WHOLE + later;
        if (was < now - WHOLE || was > now + 2 * WHOLE) was = now;
        due = before, memset(&owed, 0, sizeof owed);
        due_step(now, later, 0, 1);
        CHECK(due == was && !owed.cut && !owed.debt && !owed.made);
    }
    memset(&owed, 0, sizeof owed);
    due = 1000 * MS, owe(1030 * MS, 30 * MS);
    CHECK(due == 1030 * MS && owed.debt == 30 * MS);                    /* all of it, though more than a tick */
    due = 2000 * MS, owe(2030 * MS, 10 * MS);
    CHECK(due == 2010 * MS && owed.debt == 40 * MS);                    /* no more than going back took */
    due = 3000 * MS, owe(2999 * MS, 30 * MS);
    CHECK(due == 3000 * MS && owed.debt == 40 * MS);                    /* in time after all: nothing */
    due = 4000 * MS, owe(4200 * MS, 200 * MS);
    CHECK(owed.debt == DEBT_MOST_TICKS * (int64_t)WHOLE && due == 4200 * MS && owed.dropped > 139 * MS);
    memset(&owed, 0, sizeof owed), due = 5000 * MS, owe(5400 * MS, 400 * MS);
    CHECK(!owed.debt && due == 5000 * MS);                              /* a pause of the PC, not a go back */
    memset(&owed, 0, sizeof owed), owed.debt = 30 * MS, due = 6000 * MS;
    due_step(5990 * MS, 0, 0, 1);
    const int64_t pay = (int64_t)WHOLE * CATCH_UP_PERCENT / 100;
    CHECK(due == 6000 * MS + WHOLE - pay && owed.cut == pay && owed.debt == 30 * MS - pay && owed.paid == pay);
    due = 7000 * MS, due_step(6990 * MS, 0, 30 * MS, 0);                /* a load, a film, a spell without copies */
    CHECK(due == 7000 * MS + WHOLE && !owed.cut && !owed.debt);
    owed.debt = 30 * MS, due = 8000 * MS, due_step(9000 * MS, 0, 0, 1); /* a long wait for another player: nothing to catch up */
    CHECK(due == 9000 * MS && !owed.debt);
    /* how fast it is paid, by what is owed: under half a tick 5%, under a tick and a half 10%, above that 15% */
    static const struct { int64_t debt; int percent; } tiers[] = {
        {WHOLE / 2 - 1, 5}, {WHOLE / 2, 10}, {WHOLE * 3LL / 2 - 1, 10}, {WHOLE * 3LL / 2, 15}, {6LL * WHOLE, 15}, {WHOLE / 100, 5}};
    for (unsigned i = 0; i < sizeof tiers / sizeof *tiers; i++) {
        const int64_t most = (int64_t)WHOLE * tiers[i].percent / 100, want = tiers[i].debt < most ? tiers[i].debt : most;
        memset(&owed, 0, sizeof owed), owed.debt = tiers[i].debt, due = 10000 * MS;
        due_step(9999 * MS, 0, 0, 1);
        CHECK(owed.cut == want && owed.debt == tiers[i].debt - want && due == 10000 * MS + WHOLE - want);
    }
    /* a go back of 2 to 30 ms every 0.4 s, for five minutes: 60 ticks a second, never more than 15% sooner, all of it paid */
    memset(&owed, 0, sizeof owed);
    int64_t now = 0, most_owed = 0;
    due = 0;
    const int ticks = 5 * 60 * 60;
    for (int k = 0; k < ticks; k++) {
        if (now < due) now = due;
        now += 8 * MS;
        int64_t gone = 0;
        if (k % 24 == 0 && k < ticks - 600) gone = 2 * MS + draw() % (28 * MS), now = due + gone;
        due_step(now, 0, gone, 1);
        CHECK(owed.cut <= (int64_t)WHOLE * 15 / 100);
        if (owed.debt > most_owed) most_owed = owed.debt;
    }
    CHECK(owed.made > 2000 * MS && !owed.debt && !owed.dropped && owed.paid == owed.made);
    CHECK(due == (int64_t)ticks * WHOLE && most_owed < 3LL * WHOLE);
    return 0;
}
static void say(const char *what, const Run *o, const Got *g) {
    printf("%-22s %s: ticks/s", what, o->catch_up ? "catching up" : "as it was  ");
    for (int i = 0; i < o->players; i++) printf(" %.2f", g->rate[i]);
    printf("; a second %.0f..%.0f, five seconds %.1f..%.1f; slowed for running first %.0f ms; apart %.2f mean %d most; %d go backs %d ticks again (%d with the next tick's inputs in hand); owed %.0f paid %.0f dropped %.0f ms; least between ticks %.1f ms\n",
           g->low, g->high, g->low5, g->high5, g->slowed, g->apart, g->most_apart, g->gobacks, g->again, g->known_next, g->made, g->paid, g->dropped, g->spacing_least / 1e6);
}
int main(void) {
    if (rules()) return 1;
    static const struct { const char *what; Run run; } all[] = {
        {"2 PCs, 8 and 8 ms", {2, 0, 25, 0, {8 * MS, 8 * MS}, {0, 3 * MS}}},
        {"2 PCs, 6 and 9.4 ms", {2, 0, 25, 0, {6 * MS, 9400000}, {0, 3 * MS}}},
        {"4 PCs, 5 to 9.4 ms", {4, 0, 60, 0, {5 * MS, 7 * MS, 8 * MS, 9400000}, {0, 3 * MS, 7 * MS, 11 * MS}}},
        {"one 100 ms behind", {2, 0, 25, 0, {8 * MS, 9400000}, {0, 100 * MS}}},
        {"a pause of 500 ms", {2, 0, 0, 1, {8 * MS, 8 * MS}, {0, 3 * MS}}},
    };
    for (unsigned k = 0; k < sizeof all / sizeof *all; k++) {
        const char *name = all[k].what;
        Run was = all[k].run, now = all[k].run;
        now.catch_up = 1;
        Got a, b;
        if (simulate(&was, &a) || simulate(&now, &b)) return 1;
        say(name, &was, &a), say(name, &now, &b);
        if (now.pause) {   /* nothing is owed for a pause or the wait for it: tick for tick as it was */
            CHECK(!b.made && !b.paid && b.spacing_least == a.spacing_least && b.slowed == a.slowed && b.apart == a.apart);
            continue;
        }
        for (int i = 0; i < now.players; i++) CHECK(b.rate[i] > 59.6 && b.rate[i] < 60.2 && b.rate[i] > a.rate[i] + 0.5);
        CHECK(b.most_apart <= a.most_apart + 1 && b.apart <= a.apart + 0.25);   /* level */
        /* no swinging: go backs come in bunches, so a second may be a few short and the next ones over, five never far off */
        CHECK(b.low >= 54 && b.high <= 66 && b.low5 >= 58.5 && b.high5 <= 61.5);
        CHECK(b.spacing_least > WHOLE - (int64_t)WHOLE * CATCH_UP_PERCENT / 100 - 300000);   /* never faster than it may be */
    }
    puts("ok");
    return 0;
}
'''


# what drops a PC to no copies, with the frame's own calls around it (hos_wonder_coop_frame)
STRAIN = r'''
#include "host/wonder_coop_sync.c"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
enum { WHOLE = 1000000000 / 60, MS = 1000000 };
static uint32_t tick, newest;
static int run_again, early, hos_rewind_on = 1;
static volatile int part;
static int64_t clock_ns;
static int64_t hos_now_ns(void) { return clock_ns; }
#define hos_log(...) (void)0
static uint32_t spell_until;
static int64_t replay_cost = 4000000, back_cost = 2500000;
static int calm = 100, delay_done = 1;
static int wcn_on(void) { return 1; }
static int wcn_guesses(void) { return 3; }
static void wcn_redo(int r) { (void)r; }
static int wcn_delay_spent(void) { return delay_done; }
static int loading(void) { return 0; }   /* (loads: test_wonder_coop_tired.py) */
@STRAIN@
#define CHECK(x) do { if (!(x)) { printf("line %d: %s (early %d)\\n", __LINE__, #x, early); return 1; } } while (0)
static int tired;
static uint32_t reruns(void) { return agains; }
static void begin(int on) {
    early = on, tick = newest = 0, work = copied = 0, own = 1, tired = 0, lap_at = clock_ns, memset(&strain, 0, sizeof strain);
}
static void took(int ms, int what) { clock_ns += (int64_t)ms * MS, lap(what); }
static void one(int frame, int keep) {   /* Rollback input judges after the copy, using a separate earlier sample for Auto. */
    tick++, run_again = tick <= newest, own = tick > strain.judged;
    if (tick > newest) newest = tick;
    took(frame, run_again ? LAP_AGAIN : LAP_TICK);
    if (early && own) judge_cost();
    if (!early && tick == newest) tired = judge(tired, 1);
    took(keep, LAP_KEEP);
    if (early && own) {
        copied = (int64_t)keep * MS;
        tired = judge(tired, 1);
        if (strain.resume) tired = rested(strain.resume);
    }
}
/* `ticks` ticks, every `every`th followed by going back `n` of them: how many were new when it dropped out, 0: never */
static int plays(int ticks, int frame, int keep, int every, int n) {
    for (int t = 1; t <= ticks; t++) {
        one(frame, keep);
        if (tired) return t;
        if (every && t % every == 0) {
            took(3, LAP_REWIND);
            tick -= (uint32_t)n;
            for (int k = 0; k < n; k++) one(9, 3);
            if (tired) return t;
        }
        took(5, LAP_WAIT);
    }
    return 0;
}
/* A session as hos_wonder_coop_frame has it: a PC tired makes no copies and nobody's guess is run again here. Every `every`th
   tick is followed by going back `n` of them, `again` ms each. `slow_in_ten` of ten ticks take `frame` ms, the others 4 */
typedef struct { int spells, first, ticks_tired; } Ran;
static Ran session(int ticks, int frame, int keep, int slow_in_ten, int every, int n, int again, int until) {
    Ran r = {0};
    begin(1), spell_until = 0, span_ns = replay_ns = window_ns = 0, span_ticks = window_tick = 0;
    for (int t = 1; t <= ticks; t++) {
        const int64_t began = clock_ns;
        const int was = tired, bad = !until || t <= until;
        one(bad && t % 10 < slow_in_ten ? frame : 4, tired ? 0 : bad ? keep : 1);
        if (tired && !was) {
            r.spells++, r.first = r.first ? r.first : t;
        }
        r.ticks_tired += tired;
        if (!tired && bad && every && t % every == 0 && tick > (uint32_t)n) {
            took(2, LAP_REWIND);
            span_ns = clock_ns, span_ticks = (uint32_t)n, tick -= (uint32_t)n;
            for (int k = 0; k < n; k++) one(again, 1);
        }
        replay_done(clock_ns);
        if (clock_ns - began < WHOLE) clock_ns = began + WHOLE;
        lap(LAP_WAIT);
    }
    return r;
}
int main(void) {
    begin(1);
    CHECK(plays(1200, 18, 1, 0, 0) == 0);           /* too slow without its copy too: going without gains nothing */
    begin(1);
    CHECK(plays(600, 10, 8, 0, 0) == SPELL);        /* the copy is what puts it over */
    begin(1);
    CHECK(plays(600, 9, 3, 5, 4) == 0 && strain.ticks == 600 % SPELL && !strain.slow);   /* going back is not the tick's time */
    begin(1);
    CHECK(plays(600, 10, 8, 5, 4) == SPELL);
    begin(0);                                       /* early off: as before, what is run again counts and is judged again */
    CHECK(plays(20, 9, 3, 5, 4) == 0 && strain.ticks == 24 && strain.slow == 4);

    Ran r = session(20000, 10, 8, 10, 0, 0, 0, 1000);   /* too slow for a while, then a tick takes less */
    CHECK(r.spells == 1 && !tired && r.ticks_tired < 1000 + 2 * EASED);
    r = session(30000, 10, 8, 10, 0, 0, 0, 0);          /* for good: once, and it stays so */
    CHECK(r.spells == 1 && tired && r.ticks_tired > 30000 - 2 * SPELL);
    r = session(20000, 10, 8, 7, 0, 0, 0, 0);           /* at the boundary: under three quarters, never */
    CHECK(!r.spells);
    r = session(20000, 10, 8, 8, 0, 0, 0, 0);           /* and over: once */
    CHECK(r.spells == 1);

    delay_done = 0;                                     /* Auto with delay still to give: that goes first */
    r = session(3000, 6, 1, 10, 1, 3, 6, 0);
    CHECK(!r.spells);
    delay_done = 1;                                     /* the delay at its most: go backs over half the time do it */
    r = session(20000, 6, 1, 10, 1, 3, 14, 0);
    CHECK(r.spells == 1 && r.first > 2 * 60 && r.first < 20 * 60);
    r = session(3000, 6, 1, 10, 6, 1, 6, 0);            /* a go back now and then is no reason */
    CHECK(!r.spells);
    puts("ok");
    return 0;
}
'''

# The go back in the clock: the real wait_until, back_to, replay_done and owe, on a made-up clock. A go back takes 2.5 ms, a tick
# run again 7
GO_BACK = r'''
#include "host/wonder_coop_sync.c"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
enum { WHOLE = 1000000000 / 60, MS = 1000000, BACK = 2500000, AGAIN = 7000000 };
static int64_t due, clock_ns, back_takes = BACK;
static int64_t hos_now_ns(void) { return clock_ns; }
static void hos_sleep_ns(int64_t ns) { clock_ns += ns > 0 ? ns : 100000; }
#define hos_log(...) (void)0
@CLOCK@
static uint32_t tick, newest, sure, wrong_is = WC_NEVER, backs, agains, longest;
static uint64_t total_backs;
static int early = 1, missed, ahead, over;
static volatile int part;
static float shown_part;
static FILE *trace;
static WcCost cost = {.told = 1};
static int64_t wrong_at;
static uint32_t look(void) { return clock_ns >= wrong_at ? wrong_is : WC_NEVER; }
static int wcn_on(void) { return 1; }
static void wcn_leave(void) {}
static void ends(void) {}
static void hos_audio_coop_back(uint32_t t) { (void)t; }
int rx_option(int id, int otherwise) { (void)id; return otherwise; }
static int hos_rewind_back(uint32_t t) { (void)t; clock_ns += back_takes; return 1; }
enum { LAP_REWIND };
#define lap(x) (void)0
@WAIT@
@STRAIN@
@DONE@
@BACK@
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
/* a picture's wait: a guess for the last `n` ticks proves wrong `before` ahead of the next tick */
static int correction(int n, int64_t before) {
    tick = newest += 10, sure = newest - (uint32_t)n, due_for = newest, shifted = 0, corrected = 0, spell_until = 0;
    due = clock_ns + 40 * MS, wrong_at = due - before, wrong_is = newest - (uint32_t)n + 1;
    if (!wait_until(due)) return 0;
    if (!back_to(wrong_is)) return 0;
    for (int k = 0; k < n; k++) ran_again(), clock_ns += AGAIN;
    tick = newest, wrong_is = WC_NEVER;
    return 1;
}
static int64_t done(void) {   /* the end of the newest tick run again, as hos_wonder_coop_frame has it */
    const int64_t now = hos_now_ns(), gone = span_ns ? now - span_ns : 0;
    owe(now, gone), replay_done(now);
    return gone;
}
int main(void) {
    clock_ns = 1000 * MS;
    for (int k = 0; k < 40; k++) { CHECK(correction(2, 35 * MS)); done(); }
    CHECK(llabs(replay_cost - AGAIN) < 100000 && llabs(back_cost - BACK) < 100000);
    owed.debt = owed.made = 0;   /* (the first were reckoned with 4 ms a tick) */
    for (int n = 1; n <= 3; n++) {   /* time enough: done by when the next tick is due */
        CHECK(correction(n, 35 * MS));
        CHECK(clock_ns <= due && clock_ns > due - 2 * MS);
        done();
        CHECK(!owed.made);
    }
    for (int n = 1; n <= 3; n++) {   /* too late for that: all the lost time is owed */
        owed.debt = owed.made = 0;
        CHECK(correction(n, 1 * MS));
        const int64_t late = clock_ns - due, was = due;
        CHECK(late > 0);
        CHECK(done() == BACK + (int64_t)n * AGAIN);
        CHECK(owed.made == late && due == was + late);
    }
    /* two go backs in one catch-up: each one's own time counts once, and the ticks' cost is not theirs */
    for (int k = 0; k < 40; k++) {
        owed.debt = owed.made = 0;
        CHECK(correction(2, 1 * MS));
        tick = newest, wrong_is = newest;
        CHECK(back_to(wrong_is));
        ran_again(), clock_ns += AGAIN, tick = newest, wrong_is = WC_NEVER;
        CHECK(done() == 2 * BACK + 3 * AGAIN);
    }
    CHECK(llabs(replay_cost - AGAIN) < 100000);
    /* a go back cut short by another, after one tick of three: what ran is what counts, one and then two */
    for (int k = 0; k < 40; k++) {
        owed.debt = owed.made = 0;
        tick = newest += 10, sure = newest - 3, due_for = newest, shifted = 0;
        CHECK(back_to(newest - 2));
        ran_again(), clock_ns += AGAIN, tick = newest - 2;
        CHECK(back_to(newest - 1));
        for (int i = 0; i < 2; i++) ran_again(), clock_ns += AGAIN;
        tick = newest;
        CHECK(span_ticks == 3);
        CHECK(done() == 2 * BACK + 3 * AGAIN);
    }
    CHECK(llabs(replay_cost - AGAIN) < 100000);
    /* none ran (the session ended): nothing to reckon with */
    CHECK(back_to(newest));
    done();
    CHECK(!span_ns && llabs(replay_cost - AGAIN) < 100000);
    back_takes = 1 * MS;
    for (int k = 0; k < 40; k++) { CHECK(correction(2, 35 * MS)); done(); }
    CHECK(llabs(back_cost - MS) < 100000);
    CHECK(total_backs == backs && backs && agains && longest == 3 && !shifted + shifted);
    return 0;
}
'''


class CoopClockTests(unittest.TestCase):
    def test_the_go_back_is_in_the_clock(self):
        between = lambda a, b: COOP[COOP.index(a):COOP.index(b)]
        code = GO_BACK.replace("@CLOCK@", between("/* Going back takes more than a tick has to spare", "/* end of the clock"))
        code = code.replace("@WAIT@", between("static int corrected;", "static float next_picture("))
        code = code.replace("@STRAIN@", between("static struct {\n    uint32_t judged;", "static int loading(void);"))
        code = code.replace("@DONE@", between("static uint32_t due_for;", "static void laps(void)"))
        code = code.replace("@BACK@", between("static int back_to(uint32_t wrong) {", "static int again(void)"))
        with tempfile.TemporaryDirectory() as tmp:
            source, program = Path(tmp) / "back.c", Path(tmp) / ("back.exe" if os.name == "nt" else "back")
            source.write_text(code, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-Wno-unused-variable", "-I", str(ROOT), str(source), "-o", str(program)], check=True)
            result = subprocess.run([str(program)], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_going_back_is_not_a_slow_tick(self):
        strain = COOP[COOP.index("enum { LAP_ASIDE"):COOP.index("static void laps(void)")]
        with tempfile.TemporaryDirectory() as tmp:
            source, program = Path(tmp) / "strain.c", Path(tmp) / ("strain.exe" if os.name == "nt" else "strain")
            source.write_text(STRAIN.replace("@STRAIN@", strain), encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-Wno-unused-variable", "-I", str(ROOT), str(source), "-o", str(program)], check=True)
            result = subprocess.run([str(program)], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_time_lost_to_going_back_is_made_up(self):
        self.assertIn(AHEAD, NET, "wonder_coop_net.c's rule for the PC that runs first changed: copy it here")
        clock = COOP[COOP.index("/* Going back takes more than a tick has to spare"):COOP.index("/* end of the clock")]
        code = HARNESS.replace("@CLOCK@", clock).replace("@AHEAD@", AHEAD.replace("hos_vi_frame_later(", "p->later += ("))
        with tempfile.TemporaryDirectory() as tmp:
            source, program = Path(tmp) / "clock.c", Path(tmp) / ("clock.exe" if os.name == "nt" else "clock")
            source.write_text(code, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-O2", "-Wall", "-Werror", "-Wno-unused-function", "-I", str(ROOT), str(source), "-o", str(program)], check=True)
            result = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            print(result.stdout, end="")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cc", default=CC)
    args, rest = parser.parse_known_args()
    CC = args.cc
    unittest.main(argv=[sys.argv[0]] + rest)
