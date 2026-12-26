#!/usr/bin/env python3
"""Online Campaign's tick stream (host/wonder_coop_sync.c) over random cases, short version.

Any seed can be run from the source below with main as it is (--seed N, --start A --seconds S). Checks a-h: players 2..4, per-pair one-way delays 0..200 ms,
jitter/reordering/repeats/loss bursts/cuts 0.1..5 s, guesses 0 or 8, input delay 0..4 (and Auto when the header
has wc_auto), early input on/off, slow/stopped PCs, loads on the same ticks, tired spells (wc_guess(0) then back),
wc_from when present, a player dropped by the host, and a controller generator with runs, jumps, 1-tick taps,
fast stick turns, trembling sticks and all buttons at once. Each case is one fixed seed, checked for:
(a) final inputs equal on all PCs and the owner's, (b) state sums agree, (c) 1 ms press/release readings kept in
order without loss or doubling, (d) no PC waits for ever after the network is back, (e) replay depth <= guesses
and replayed ticks/s <= 4000, (f) datagrams <= 2500/s and bytes <= 2.5 MB/s, (g) no out-of-bounds/UB,
(h) garbage and malformed datagrams change nothing. The seeds
below finish in a few seconds. 931399: a player who left with inputs still on their way, and the others ran on past what
they can go back. Not among them: a delay that shrinks takes up to that many ticks with it, so a button let go and pressed
again within them is one press (seeds 1507, 4403).
"""
import argparse, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "{cc}"]
CC = os.environ.get("CC", "clang")

BODY = r"""/* Long-running random tester for host/wonder_coop_sync.c, no game/socket/clock in the module.
   Build with -I <snapshot root> and -DFUZZ_EARLY=1 when the header has wc_poll (src), 0 for base-src.
   One case is a fixed seed: fuzz.exe --seed N. Long run: fuzz.exe --start A --seconds S. */
#include "host/wonder_coop_sync.c"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdarg.h>
#include <setjmp.h>
#include <time.h>

#ifndef FUZZ_EARLY
#define FUZZ_EARLY 0
#endif
#ifndef FUZZ_FROM
#define FUZZ_FROM FUZZ_EARLY
#endif
#ifndef FUZZ_AUTO
#define FUZZ_AUTO 0
#endif

enum {
    MAXP = 4, MAXT = 2048, MAXMS = 300000, MAXPKT = 16384, MAXSAMP = 16,
    MAXCUT = 4, MAXSTOP = 4, MAXLOAD = 4, MAXTIRED = 4, MAXBURST = 8,
    MAXDELIV = 16384, DRAIN = 40, GUARD = 40
};
#define TICK_US 16667
#define MS_US 1000
#define WAIT_LIMIT_US 3000000

/* stated bounds for checks e and f (per simulated second, all PCs):
   e: depth <= guesses (checked at each wc_wrong), replayed ticks <= 4000/s (observed max below 1600/s in 5000 cases)
   f: datagrams <= 12000/s and bytes <= 3000000/s (protocol cap for 4 PCs with hints, finals and at most 3 wire copies) */
#define MAX_REPLAY_RATE 4000.0
#define MAX_DGRAM_RATE 2500.0
#define MAX_BYTE_RATE 2500000.0

typedef struct { uint64_t s; } Rng;
static uint64_t rng_next(Rng *r) {
    uint64_t z = (r->s += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}
static uint32_t rng_below(Rng *r, uint32_t n) { return n ? (uint32_t)(rng_next(r) % n) : 0; }
static int rng_pct(Rng *r, int pct) { return pct > 0 && (int)rng_below(r, 100) < pct; }

static int my_same(const WcInput *a, const WcInput *b) {
    return a->buttons == b->buttons && !memcmp(a->stick, b->stick, sizeof a->stick);
}


/* ---- input generator: runs, jumps, 1-tick taps, fast turns, trembling stick, all buttons ---- */
typedef struct {
    Rng rng;
    uint32_t mask, run;
    int64_t btn_end, next_btn, run_end, next_run;
    int64_t next_stick, fast_end, next_fast;
    int16_t tx, ty, rx, ry;
    int tremble;
} Gen;
static Gen gen[MAXP];

static int16_t clip16(int v) { return (int16_t)(v > 32767 ? 32767 : v < -32768 ? -32768 : v); }

static void gen_init(Gen *g, uint64_t seed) {
    memset(g, 0, sizeof *g);
    g->rng.s = seed ^ 0xD1B54A32D192ED03ULL;
    g->next_btn = 40 + rng_below(&g->rng, 180);
    g->next_run = 120 + rng_below(&g->rng, 500);
    g->next_stick = 80 + rng_below(&g->rng, 250);
}

static void gen_stick_event(Gen *g, int64_t ms) {
    const int kind = (int)rng_below(&g->rng, 100);
    if (kind < 18) {                       /* idle centre, hand trembling */
        g->tx = g->ty = 0, g->tremble = 80 + (int)rng_below(&g->rng, 260);
        g->next_stick = ms + 150 + rng_below(&g->rng, 350);
    } else if (kind < 58) {                /* a run: hold a direction, maybe curve */
        static const int16_t dirs[8][2] = {{32767,0},{-32767,0},{0,32767},{0,-32767},
            {23170,23170},{23170,-23170},{-23170,23170},{-23170,-23170}};
        int d = (int)rng_below(&g->rng, 8);
        int scale = 55 + (int)rng_below(&g->rng, 46);
        g->tx = (int16_t)((int)dirs[d][0] * scale / 100);
        g->ty = (int16_t)((int)dirs[d][1] * scale / 100);
        g->tremble = 100 + (int)rng_below(&g->rng, 500);
        g->next_stick = ms + 250 + rng_below(&g->rng, 900);
    } else if (kind < 80) {                /* fast direction changes for a short spell */
        g->fast_end = ms + 120 + rng_below(&g->rng, 320);
        g->next_fast = ms;
        g->next_stick = g->fast_end;
        g->tremble = 120;
    } else {                               /* trembling stick: bigger noise round a point */
        const int amp = 12000 + (int)rng_below(&g->rng, 18000);
        g->tx = clip16(amp / 2), g->ty = clip16(amp / 3);
        g->tremble = 400 + (int)rng_below(&g->rng, 900);
        g->next_stick = ms + 200 + rng_below(&g->rng, 500);
    }
}

static void gen_button_event(Gen *g, int64_t ms) {
    const int kind = (int)rng_below(&g->rng, 100);
    uint32_t m = 0;
    int64_t dur = 16;
    if (kind < 10) {                       /* all buttons at once */
        m = 0xFFFFu;
        dur = 16 + rng_below(&g->rng, 180);
    } else if (kind < 45) {                /* taps: some shorter than a tick */
        static const int durs[] = {1, 1, 2, 4, 8, 16, 16, 16, 17, 33, 50};
        m = 1u << rng_below(&g->rng, 12);
        if (rng_pct(&g->rng, 25)) m |= 1u << rng_below(&g->rng, 12);
        dur = durs[rng_below(&g->rng, (uint32_t)(sizeof durs / sizeof *durs))];
    } else if (kind < 82) {                /* ordinary press, 1 to 3 buttons */
        const int n = 1 + (int)rng_below(&g->rng, 3);
        for (int i = 0; i < n; i++) m |= 1u << rng_below(&g->rng, 12);
        dur = 40 + rng_below(&g->rng, 380);
    } else {                               /* gap */
        m = 0;
        dur = 0;
    }
    g->mask = m;
    g->btn_end = ms + dur;
    g->next_btn = g->btn_end + 40 + rng_below(&g->rng, 210);
}

static WcInput gen_step(Gen *g, int64_t ms) {
    if (ms >= g->next_run) {
        if (g->run) { g->run = 0; g->next_run = ms + 180 + rng_below(&g->rng, 500); }
        else {
            g->run = rng_pct(&g->rng, 55) ? (1u << 1) : 0;
            g->run_end = ms + 250 + rng_below(&g->rng, 900);
            g->next_run = g->run_end + 80 + rng_below(&g->rng, 400);
        }
    }
    if (g->run && ms >= g->run_end) g->run = 0;
    if (ms >= g->btn_end) g->mask = 0;
    if (ms >= g->next_btn) gen_button_event(g, ms);
    if (ms >= g->next_stick) gen_stick_event(g, ms);
    if (g->fast_end && ms < g->fast_end && ms >= g->next_fast) {
        static const int16_t dx[4] = {32767, -32767, 23170, -23170}, dy[4] = {0, 0, 23170, -23170};
        int k = (int)rng_below(&g->rng, 4);
        g->tx = dx[k], g->ty = dy[k];
        g->next_fast = ms + 20 + rng_below(&g->rng, 55);
        g->tremble = 150;
    }
    int sp = 2 * g->tremble + 1;
    int nx = (int)rng_below(&g->rng, (uint32_t)sp) - g->tremble;
    int ny = (int)rng_below(&g->rng, (uint32_t)sp) - g->tremble;
    int rx = (int)rng_below(&g->rng, (uint32_t)sp) - g->tremble;
    int ry = (int)rng_below(&g->rng, (uint32_t)sp) - g->tremble;
    WcInput in = {0};
    in.buttons = g->mask | g->run;
    in.stick[0] = clip16((int)g->tx + nx), in.stick[1] = clip16((int)g->ty + ny);
    in.stick[2] = clip16((int)g->rx + rx), in.stick[3] = clip16((int)g->ry + ry);
    return in;
}

/* ---- case parameters ---- */
typedef struct {
    int delay_ms, jitter_ms, loss_pm, out_drop_pm, reorder_pct, reorder_ms, repeat_pct;
    int nburst;
    int64_t b0[MAXBURST], b1[MAXBURST];
} Link;
typedef struct { int kind, from, to, pair; int64_t start_us, end_us; } Cut;
typedef struct { int p; int64_t start_us, end_us; } Stop;
typedef struct { int start, len; } Win;
typedef struct {
    uint32_t seed;
    int players;
    int early_on, steady_on;
    int auto_mode;
    int first_tick, ticks, target_end;
    int input_delay;
    uint32_t members;
    int guesses0[MAXP];
    Link link[MAXP][MAXP];
    Cut cut[MAXCUT]; int ncut;
    Stop stop[MAXSTOP]; int nstop;
    Win load[MAXLOAD]; int nload;
    Win tired[MAXP][MAXTIRED]; int ntired[MAXP];
    int allow_from;
    int drop_on, drop_p, drop_issued;
    int64_t drop_stop_us, drop_freeze_us, drop_issue_us;
    int64_t deadline_us;
    int64_t last_impair_us;
    int64_t max_period_us;
    int64_t stop_sum_us;
} Case;
static Case C;

typedef struct {
    int alive, dropped;
    int64_t period_us;
    int64_t frame_due_us, poll_due_us, pump_due_us;
    int64_t last_write_us, last_input_us;
    int waiting;
    int64_t wait_start_us, worst_wait_us;
    int hint_changed, hint_sends;
    int64_t hint_sent_at_us;
    uint32_t hint_tick_of;
    int initial_guesses;
    uint32_t replayed, wrongs, deepest;
    uint64_t waits;
} PcRt;
static PcRt rt[MAXP];

static Rng case_rng;
static WcSync pc[MAXP];
static int pc_early(int p) {
#if FUZZ_EARLY
    return pc[p].early;
#else
    (void)p;
    return 0;
#endif
}
#if FUZZ_AUTO
static WcCost costs[MAXP];
static Rng auto_rng;
#else
enum { PKT_CHECKS_COUNT_OFF = 46 };
#endif
#if FUZZ_AUTO
enum { PKT_CHECKS_COUNT_OFF = 47, PKT_INPUT_OFF = 48 };
#else
enum { PKT_INPUT_OFF = 47 };
#endif
static WcSync pc[MAXP];
static WcFrame my_ran[MAXP][MAXT];
static uint32_t state_after[MAXP][MAXT];
static uint32_t ref_state[MAXT];
static WcInput auth[MAXP][MAXT];
static uint32_t auth_have[MAXP];
static uint32_t deliv[MAXP][MAXDELIV];
static int64_t deliv_us[MAXP][MAXDELIV];
static int deliv_n[MAXP];
static WcInput raw[MAXP][MAXMS];
static int64_t gen_paused_ms[MAXP];
static int last_gen_ms;
static int global_frozen, player_frozen[MAXP];
static int64_t global_freeze_ms, player_freeze_ms[MAXP];
static int64_t now_us;
static int64_t case_end_us;

typedef struct { int from, to; uint16_t size; uint8_t data[WC_PACKET_MAX]; } Pkt;
typedef struct { int64_t at; uint64_t seq; int slot; } Node;
static Pkt pool[MAXPKT];
static int free_slot[MAXPKT], free_top;
static Node heap[MAXPKT];
static int hn;
static uint64_t seq_no;
static uint64_t case_wire_dgrams, case_wire_bytes;
static uint64_t pair_delivered[MAXP][MAXP], pair_wire[MAXP][MAXP];
static int64_t pair_last_us[MAXP][MAXP];
static uint64_t total_replayed;
static uint32_t case_max_depth;
static int case_failed, fail_check;
static char fail_msg[512];
static uint32_t cur_seed;
static int verbose_case;
static int continue_mode;
static uint64_t fail_counts[256];
typedef struct { char check; char kind[40]; uint64_t count; uint32_t first_seed; int best_score; char first_msg[180]; } IssueKind;
static IssueKind issues[128];
static int nissues;

static int case_complexity(void) {
    int sc = C.players * 10 + C.ticks / 20;
    sc += C.ncut * 40 + C.nstop * 40 + C.nload * 25 + C.drop_on * 80;
    sc += C.auto_mode * 12 + C.early_on * 4 + C.allow_from * 6;
    for (int p = 0; p < C.players; p++) sc += C.guesses0[p] ? 3 : 0;
    return sc;
}

static void note_issue(char check, const char *kind, const char *msg) {
    fail_counts[(unsigned char)check]++;
    int score = case_complexity();
    for (int i = 0; i < nissues; i++)
        if (issues[i].check == check && !strcmp(issues[i].kind, kind)) {
            issues[i].count++;
            if (score < issues[i].best_score) {
                issues[i].best_score = score;
                issues[i].first_seed = cur_seed;
                snprintf(issues[i].first_msg, sizeof issues[i].first_msg, "%s", msg ? msg : "");
            }
            return;
        }
    if (nissues < 128) {
        IssueKind *k = &issues[nissues++];
        k->check = check;
        snprintf(k->kind, sizeof k->kind, "%s", kind);
        k->count = 1;
        k->best_score = score;
        k->first_seed = cur_seed;
        snprintf(k->first_msg, sizeof k->first_msg, "%s", msg ? msg : "");
    }
}

static void print_issues(void) {
    for (int i = 0; i < nissues; i++)
        printf("  issue %c %-18s count %llu simplest seed %u: %s\n", issues[i].check, issues[i].kind,
               (unsigned long long)issues[i].count, issues[i].first_seed, issues[i].first_msg);
}
static uint64_t samples_n;
typedef struct { int from, to; int early; unsigned size; uint8_t data[WC_PACKET_MAX]; } Sample;
static Sample samples[MAXSAMP];
#if FUZZ_EARLY
static WcSticks steady_st[MAXP];
#endif
static WcSync tmp_sync, before_sync;
static uint8_t exp_bits[32][2048];
static int64_t exp_time[32][2048];
static int exp_n[32];
static int64_t exp_last_us[32];
static int global_max_depth;
static double global_max_replay_rate, global_max_dgram_rate, global_max_byte_rate;
static char prog_name[512];
static uint32_t trace_seed = UINT32_MAX;
static int trace_p = -1;
static int64_t trace_from_us = 0, trace_to_us = INT64_MAX;

#define FAIL(chk, ...) do { fail_at_now((chk), __VA_ARGS__); } while (0)
static jmp_buf fail_jb;
static void dump_pcs(void) {
    if (!verbose_case) return;
    for (int p = 0; p < C.players; p++) {
        int who = wc_short(&pc[p]);
        fprintf(stderr, "pc%d next%u sure%u at%u wait%d waitstart=%lld delay%d guesses%d certain%d short%d have=%u/%u/%u/%u last_write=%lld last_input=%lld due=%lld poll=%lld\n",
                p, pc[p].next, pc[p].sure, pc[p].at, rt[p].waiting, (long long)rt[p].wait_start_us,
                pc[p].delay, pc[p].guesses, pc[p].certain, who,
                pc[p].have[0], pc[p].have[1], pc[p].have[2], pc[p].have[3],
                (long long)rt[p].last_write_us, (long long)rt[p].last_input_us,
                (long long)rt[p].frame_due_us, (long long)rt[p].poll_due_us);
        fprintf(stderr, "  peer.guesses/heard/silent/frozen:");
        for (int q = 0; q < C.players; q++)
            fprintf(stderr, " %d:%d/%d/%u/%d", q, pc[p].peer[q].guesses, pc[p].peer[q].heard, pc[p].peer[q].silent, pc[p].frozen >> q & 1);
        fprintf(stderr, "\n  peer.have:");
        for (int q = 0; q < C.players; q++)
            fprintf(stderr, " (%u,%u,%u,%u)", pc[p].peer[q].have[0], pc[p].peer[q].have[1], pc[p].peer[q].have[2], pc[p].peer[q].have[3]);
        fprintf(stderr, "\n");
    }
    fprintf(stderr, "last_impair=%lld now=%lld ticks=%d target=%d frozen=%d freeze_ms=%lld loads:", (long long)C.last_impair_us, (long long)now_us, C.ticks, C.target_end, global_frozen, (long long)global_freeze_ms);
    for (int i = 0; i < C.nload; i++) fprintf(stderr, " %d+%d", C.load[i].start, C.load[i].len);
    fprintf(stderr, "; stops:");
    for (int i = 0; i < C.nstop; i++) fprintf(stderr, " p%d %lld..%lld", C.stop[i].p, (long long)C.stop[i].start_us, (long long)C.stop[i].end_us);
    fprintf(stderr, "; cuts:");
    for (int i = 0; i < C.ncut; i++) fprintf(stderr, " k%d %d->%d %lld..%lld", C.cut[i].kind, C.cut[i].from, C.cut[i].to, (long long)C.cut[i].start_us, (long long)C.cut[i].end_us);
    fprintf(stderr, "\n");
    for (int a = 0; a < C.players; a++) for (int b = 0; b < C.players; b++) if (a != b) {
        const Link *l = &C.link[a][b];
        fprintf(stderr, "  link %d->%d delay%d jit%d loss%d(out%d) bursts%d rep%d reorder%d/%d wire%llu deliv%llu last%lld",
                a, b, l->delay_ms, l->jitter_ms, l->loss_pm, l->out_drop_pm, l->nburst, l->repeat_pct, l->reorder_pct, l->reorder_ms,
                (unsigned long long)pair_wire[a][b], (unsigned long long)pair_delivered[a][b], (long long)pair_last_us[a][b]);
        for (int i = 0; i < l->nburst; i++) fprintf(stderr, " [%lld..%lld]", (long long)l->b0[i], (long long)l->b1[i]);
        fprintf(stderr, "\n");
    }
    fprintf(stderr, "  samples=%llu heap=%d wire=%llu/%llu\n", (unsigned long long)samples_n, hn, (unsigned long long)case_wire_dgrams, (unsigned long long)case_wire_bytes);
}

static void fail_at_now(int check, const char *fmt, ...) {
    if (case_failed) return;
    case_failed = 1, fail_check = check;
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(fail_msg, sizeof fail_msg, fmt, ap);
    va_end(ap);
    if (verbose_case) fprintf(stderr, "case %u failed check %c: %s\n", cur_seed, check, fail_msg);
    if (check == 'd') dump_pcs();
    longjmp(fail_jb, 1);
}

static int node_less(const Node *a, const Node *b) {
    return a->at < b->at || (a->at == b->at && a->seq < b->seq);
}
static void heap_push(int slot, int64_t at) {
    if (hn >= MAXPKT) { free_slot[free_top++] = slot; return; }
    Node n = {.at = at, .seq = ++seq_no, .slot = slot};
    int i = hn++;
    while (i && node_less(&n, &heap[(i - 1) / 2])) {
        heap[i] = heap[(i - 1) / 2]; i = (i - 1) / 2;
    }
    heap[i] = n;
}
static Node heap_pop(void) {
    Node top = heap[0];
    Node last = heap[--hn];
    if (hn) {
        int i = 0;
        for (;;) {
            int l = 2 * i + 1, r = l + 1, m = -1;
            if (l < hn) m = l;
            if (r < hn && node_less(&heap[r], &heap[l])) m = r;
            if (m < 0 || !node_less(&heap[m], &last)) break;
            heap[i] = heap[m]; i = m;
        }
        heap[i] = last;
    }
    return top;
}
static void heap_clear(void) {
    while (hn) {
        Node n = heap_pop();
        free_slot[free_top++] = n.slot;
    }
}

static int is_cut(int from, int to, int64_t us) {
    for (int i = 0; i < C.ncut; i++) {
        const Cut *c = &C.cut[i];
        if (us < c->start_us || us >= c->end_us) continue;
        if (c->kind == 2) { if (from == c->from || to == c->from) return 1; }
        else if (c->pair) { if ((from == c->from && to == c->to) || (from == c->to && to == c->from)) return 1; }
        else if (from == c->from && to == c->to) return 1;
    }
    return 0;
}
static int in_burst(const Link *l, int64_t us) {
    for (int i = 0; i < l->nburst; i++) if (us >= l->b0[i] && us < l->b1[i]) return 1;
    return 0;
}

static void send_datagram(int from, int to, const uint8_t *data, unsigned n) {
    if (from < 0 || from >= C.players || to < 0 || to >= C.players || from == to || !n || n > WC_PACKET_MAX) return;
    if (samples_n < MAXSAMP && (samples_n < 4 || rng_pct(&case_rng, 6))) {
        Sample *s = &samples[samples_n++];
        s->from = from, s->to = to, s->size = n, s->early = (n > 1 && data[0] == 'W' && data[1] == 'E');
        memcpy(s->data, data, n);
    }
    const Link *l = &C.link[from][to];
    int copies = 1;
    if (rng_pct(&case_rng, l->repeat_pct)) copies++;
    if (rng_pct(&case_rng, l->repeat_pct / 2)) copies++;
    for (int k = 0; k < copies; k++) {
        case_wire_dgrams++;
        pair_wire[from][to]++;
        case_wire_bytes += n;
        if (is_cut(from, to, now_us)) continue;
        if (in_burst(l, now_us)) continue;
        if ((int)rng_below(&case_rng, 1000) < l->out_drop_pm) continue;
        if (free_top <= 0) continue;
        int slot = free_slot[--free_top];
        Pkt *pkt = &pool[slot];
        pkt->from = from, pkt->to = to, pkt->size = (uint16_t)n;
        memcpy(pkt->data, data, n);
        int64_t delay = (int64_t)l->delay_ms * 1000 +
                        (int64_t)rng_below(&case_rng, (uint32_t)l->jitter_ms + 1) * 1000;
        if (l->reorder_pct && rng_pct(&case_rng, l->reorder_pct))
            delay += (int64_t)(1 + rng_below(&case_rng, (uint32_t)l->reorder_ms)) * 1000;
        heap_push(slot, now_us + delay);
    }
}

/* ---- simulated controller input timeline (1 ms samples) ---- */
static int is_stopped_ms(int p, int ms) {
    const int64_t t = (int64_t)ms * 1000;
    for (int i = 0; i < C.nstop; i++)
        if (C.stop[i].p == p && t >= C.stop[i].start_us && t < C.stop[i].end_us) return 1;
    return 0;
}
static int is_stopped_us(int p, int64_t us) {
    for (int i = 0; i < C.nstop; i++)
        if (C.stop[i].p == p && us >= C.stop[i].start_us && us < C.stop[i].end_us) return 1;
    return 0;
}
static int64_t stop_end_at(int p, int64_t us) {
    int64_t end = us;
    for (int i = 0; i < C.nstop; i++)
        if (C.stop[i].p == p && us >= C.stop[i].start_us && us < C.stop[i].end_us && C.stop[i].end_us > end) end = C.stop[i].end_us;
    return end > us ? end : us + 1000;
}

static void advance_to(int64_t us) {
    int64_t ms64 = us / 1000;
    if (ms64 >= MAXMS) FAIL('d', "simulation past MAXMS (%lld ms)", (long long)ms64);
    while (last_gen_ms < ms64) {
        last_gen_ms++;
        for (int p = 0; p < C.players; p++) {
            if (C.drop_on && p == C.drop_p && !player_frozen[p] && (int64_t)last_gen_ms * 1000 >= C.drop_freeze_us) {
                player_frozen[p] = 1, player_freeze_ms[p] = last_gen_ms - 1;
            }
            if (global_frozen || player_frozen[p]) {
                raw[p][last_gen_ms] = raw[p][last_gen_ms - 1];
            } else if (rt[p].waiting || is_stopped_ms(p, last_gen_ms)) {
                raw[p][last_gen_ms] = raw[p][last_gen_ms - 1];
                gen_paused_ms[p]++;
            } else {
                WcInput prevr = raw[p][last_gen_ms - 1];
                raw[p][last_gen_ms] = gen_step(&gen[p], (int64_t)last_gen_ms - gen_paused_ms[p]);
                if (cur_seed == trace_seed && p == trace_p && (int64_t)last_gen_ms * 1000 >= trace_from_us &&
                    (int64_t)last_gen_ms * 1000 <= trace_to_us && prevr.buttons != raw[p][last_gen_ms].buttons)
                    fprintf(stderr, "RAW us=%lld p%d %08x -> %08x wait=%d stopped=%d next=%u delay=%d have=%u\n",
                            (long long)last_gen_ms * 1000, p, prevr.buttons, raw[p][last_gen_ms].buttons, rt[p].waiting,
                            is_stopped_ms(p, last_gen_ms), pc[p].next, pc[p].delay, pc[p].have[p]);
            }
        }
    }
}

static void read_local(int p, int64_t us, WcInput *in) {
    advance_to(us);
    int ms = (int)(us / 1000);
    if (ms < 0) ms = 0;
    if (ms > last_gen_ms) ms = last_gen_ms;
    *in = raw[p][ms];
#if FUZZ_EARLY
    if (C.steady_on && pc[p].early) wc_steady(&steady_st[p], in);
#endif
}

static void snapshot_owner(int p) {
    uint32_t h = pc[p].have[p];
    while (auth_have[p] < h && auth_have[p] < MAXT) {
        uint32_t t = auth_have[p];
        auth[p][t] = pc[p].log[p][t % WC_HISTORY];
        auth_have[p] = t + 1;
    }
}

static uint32_t state_step(uint32_t st, const WcFrame *f) {
    uint32_t h = st * 31u + f->active + 0x9e3779b9u;
    for (int k = 0; k < WC_PLAYERS; k++) {
        const WcInput *in = &f->in[k];
        h = h * 33u + in->buttons;
        for (int i = 0; i < 4; i++) h = h * 33u + (uint16_t)in->stick[i];
    }
    return h;
}
static void send_finals(int p, int64_t us);
static int tick_in_load(uint32_t t);
static void run_tick(int p, uint32_t t, const WcFrame *f) {
    if (t < (uint32_t)C.first_tick || t >= MAXT) FAIL('x', "tick %u out of array on pc %d", t, p);
    uint32_t prev = (t == (uint32_t)C.first_tick) ? 0 : state_after[p][t - 1];
    my_ran[p][t] = *f;
    state_after[p][t] = state_step(prev, f);
    /* In a load the game looks (tick_sure) before the tick's check is given, and the network thread may write a datagram just
       then. Here also now and again outside one, by tick and player so that no case's random numbers move. */
    if (tick_in_load(t) || !((t * 2654435761u ^ (uint32_t)p) >> 7 & 7)) {
        const uint32_t was = pc[p].at;
        (void)wc_wrong(&pc[p]);
        pc[p].at = was;   /* (a wrong guess is left to be found by the caller) */
        send_finals(p, now_us);
    }
    wc_check(&pc[p], t, state_after[p][t]);
}

static int tick_in_load(uint32_t t) {
    for (int i = 0; i < C.nload; i++)
        if ((int)t >= C.load[i].start && (int)t < C.load[i].start + C.load[i].len) return 1;
    return 0;
}
static int tick_tired(int p, uint32_t t) {
    for (int i = 0; i < C.ntired[p]; i++)
        if ((int)t >= C.tired[p][i].start && (int)t < C.tired[p][i].start + C.tired[p][i].len) return 1;
    return 0;
}

static void send_finals(int p, int64_t us) {
    if (!rt[p].alive) return;
    uint8_t out[WC_PACKET_MAX];
    for (int j = 0; j < C.players; j++) {
        if (j == p) continue;
        const unsigned n = wc_write(&pc[p], j, out, sizeof out);
        if (n) send_datagram(p, j, out, n);
    }
    rt[p].last_write_us = us;
}
static void maybe_send_finals(int p, int64_t us, int force) {
    if (!rt[p].alive) return;
    if (!force && us - rt[p].last_write_us < 16000) return;
    send_finals(p, us);
}

static void process_corrections(int p) {
    for (;;) {
        uint32_t wrong = wc_wrong(&pc[p]);
        if (cur_seed == trace_seed && p == trace_p)
            fprintf(stderr, "CORR us=%lld next=%u sure=%u at=%u wrong=%u have=%u/%u/%u/%u drop2=%u\n",
                    (long long)now_us, pc[p].next, pc[p].sure, pc[p].at, wrong,
                    pc[p].have[0], pc[p].have[1], pc[p].have[2], pc[p].have[3], pc[p].drop_at[2]);
        if (wrong == WC_NEVER) break;
        const uint32_t depth = pc[p].next - wrong;
        const uint32_t g = (uint32_t)pc[p].guesses;
        if (depth > g || depth > WC_GUESSES_MAX || g == 0)
            FAIL('e', "pc %d wrong tick %u depth %u guesses %u next %u sure %u at %u have %u/%u/%u/%u drop %u/%u/%u/%u frozen %x certain %d",
                 p, wrong, depth, g, pc[p].next, pc[p].sure, pc[p].at,
                 pc[p].have[0], pc[p].have[1], pc[p].have[2], pc[p].have[3],
                 pc[p].drop_at[0], pc[p].drop_at[1], pc[p].drop_at[2], pc[p].drop_at[3], pc[p].frozen, pc[p].certain);
        if (depth > rt[p].deepest) rt[p].deepest = depth;
        if (depth > case_max_depth) case_max_depth = depth;
        if (depth > (uint32_t)global_max_depth) global_max_depth = (int)depth;
        uint32_t first = wrong;
#if FUZZ_EARLY && FUZZ_FROM
        if (C.allow_from && wrong > (uint32_t)C.first_tick && rng_pct(&case_rng, 35)) {
            uint32_t can = wrong - (uint32_t)C.first_tick;
            if (can > 32) can = 32;
            first = wrong - (1 + rng_below(&case_rng, can));
            wc_from(&pc[p], first);
        }
#endif
        uint32_t expect = first;
        int n = 0;
        WcFrame f;
        while (wc_again(&pc[p], &f)) {
            uint32_t t = pc[p].at - 1;
            if (t != expect) FAIL('e', "pc %d wc_again tick %u expected %u", p, t, expect);
            run_tick(p, t, &f);
            expect++, n++;
            total_replayed++;
            rt[p].replayed++;
            if (n > MAXT) FAIL('e', "pc %d replay runaway", p);
        }
        if (expect != pc[p].next) FAIL('e', "pc %d replay ended %u next %u", p, expect, pc[p].next);
#if FUZZ_AUTO
        if (C.auto_mode) {
            if (n) wc_cost(&costs[p], WC_COST_AGAIN, 1200 + rng_below(&auto_rng, 3000));
            wc_cost(&costs[p], WC_COST_BACK, 1200 + rng_below(&auto_rng, 3500));
        }
#endif
        rt[p].wrongs++;
    }
}

static void poll_event(int p, int64_t us) {
    if (!rt[p].alive) return;
#if FUZZ_EARLY
    if (!pc[p].early) return;
    WcInput in;
    read_local(p, us, &in);
    int r = wc_poll(&pc[p], &in);
    if (!r) return;
    rt[p].hint_changed = 1;
    if (pc[p].have[p] != rt[p].hint_tick_of) rt[p].hint_tick_of = pc[p].have[p], rt[p].hint_sends = 0;
    if (rt[p].hint_changed && rt[p].hint_sends < 4 && us - rt[p].hint_sent_at_us >= 2000) {
        uint8_t out[WC_EARLY_SIZE];
        for (int j = 0; j < C.players; j++) {
            if (j == p) continue;
            const unsigned n = wc_write_early(&pc[p], j, out, sizeof out);
            if (n) send_datagram(p, j, out, n);
        }
        rt[p].hint_changed = 0, rt[p].hint_sends++, rt[p].hint_sent_at_us = us;
    }
#else
    (void)us;
#endif
}

static void pump_event(int p, int64_t us) {
    if (!rt[p].alive) return;
    if (us - rt[p].last_write_us >= 30000) send_finals(p, us);
}

static void cost_tick(int p) {
#if FUZZ_AUTO
    if (C.auto_mode) {
        wc_cost(&costs[p], WC_COST_NEW, 5000 + rng_below(&auto_rng, 4500));
        pc[p].redo = wc_redo(&costs[p]);
    }
#else
    (void)p;
#endif
}

static void frame_event(int p, int64_t us) {
    if (!rt[p].alive) return;
    if (is_stopped_us(p, us)) {
        rt[p].frame_due_us = stop_end_at(p, us);
        return;
    }
    if (rt[p].waiting) {
        if (us - rt[p].last_input_us >= 16667) {
            WcInput in;
            read_local(p, us, &in);
            wc_input(&pc[p], &in);
            if (deliv_n[p] < MAXDELIV) deliv[p][deliv_n[p]] = in.buttons, deliv_us[p][deliv_n[p]] = us, deliv_n[p]++;
            snapshot_owner(p);
            rt[p].last_input_us = us;
            maybe_send_finals(p, us, 0);
        }
        if (wc_short(&pc[p]) >= 0) {
            if (us - rt[p].wait_start_us > rt[p].worst_wait_us) rt[p].worst_wait_us = us - rt[p].wait_start_us;
            int64_t rec = C.last_impair_us;
            int64_t from = rt[p].wait_start_us > rec ? rt[p].wait_start_us : rec;
            if (us > from && us - from > WAIT_LIMIT_US)
                FAIL('d', "pc %d waits %lld us past network recovery at %lld us", p, (long long)(us - from), (long long)us);
            rt[p].frame_due_us = us + 1000;
            return;
        }
        process_corrections(p);
        WcFrame f;
        int got = wc_tick(&pc[p], &f);
        if (got == WC_OK) {
            uint32_t t = pc[p].next - 1;
            run_tick(p, t, &f);
            cost_tick(p);
            rt[p].waiting = 0;
            int64_t next = rt[p].frame_due_us + rt[p].period_us;
            if (next <= us) next = us + rt[p].period_us;
            rt[p].frame_due_us = next;
            rt[p].last_input_us = us;
            maybe_send_finals(p, us, 1);
        } else {
            rt[p].frame_due_us = us + 1000;
        }
        return;
    }
    WcInput in;
    const uint32_t tnext = pc[p].next;
    const int tired_now = tick_tired(p, tnext);
    /* the end of the previous tick: wc_guess, then wc_wrong (look), then this tick */
    if (rt[p].initial_guesses == 8) {
        if (tired_now) { if (pc[p].guesses != 0) wc_guess(&pc[p], 0); }
        else if (pc[p].guesses == 0) wc_guess(&pc[p], 8);
    }
    process_corrections(p);
    read_local(p, us, &in);
    int pending_tired = rt[p].initial_guesses == 8 && ((tired_now && pc[p].guesses != 0) || (!tired_now && pc[p].guesses == 0));
    int certain = tick_in_load(tnext) ? 1 : pending_tired ? 2 : 0;
    wc_certain(&pc[p], certain);
    wc_input(&pc[p], &in);
    if (cur_seed == trace_seed && p == trace_p && us >= trace_from_us && us <= trace_to_us) {
#if FUZZ_EARLY
        fprintf(stderr, "T us=%lld next=%u delay=%d have=%u in=%08x committed=%08x decided=%08x pressed=%08x wait=%d\n",
                (long long)us, pc[p].next, pc[p].delay, pc[p].have[p], in.buttons, pc[p].committed, pc[p].decided,
                pc[p].pressed, rt[p].waiting);
#else
        fprintf(stderr, "T us=%lld next=%u delay=%d have=%u in=%08x pressed=%08x wait=%d\n",
                (long long)us, pc[p].next, pc[p].delay, pc[p].have[p], in.buttons, pc[p].pressed, rt[p].waiting);
#endif
    }
    if (deliv_n[p] < MAXDELIV) deliv[p][deliv_n[p]] = in.buttons, deliv_us[p][deliv_n[p]] = us, deliv_n[p]++;
    snapshot_owner(p);
    rt[p].last_input_us = us;
    process_corrections(p);
    WcFrame f;
    const int got = wc_tick(&pc[p], &f);
    if (got == WC_OK) {
        uint32_t t = pc[p].next - 1;
        run_tick(p, t, &f);
        cost_tick(p);
        int64_t next = rt[p].frame_due_us + rt[p].period_us;
        if (next <= us) next = us + rt[p].period_us;
        rt[p].frame_due_us = next;
        maybe_send_finals(p, us, 1);
    } else {
        rt[p].waiting = 1;
        rt[p].wait_start_us = us;
        rt[p].waits++;
        maybe_send_finals(p, us, 0);
        rt[p].frame_due_us = us + 1000;
    }
}

/* ---- init a case from its seed ---- */
static void link_init(Link *l, Rng *r, int horizon_ms) {
    memset(l, 0, sizeof *l);
    l->delay_ms = (int)rng_below(r, 201);
    l->jitter_ms = (int)rng_below(r, 51);
    l->loss_pm = (int)rng_below(r, 301);
    l->out_drop_pm = l->loss_pm;
    l->reorder_pct = (int)rng_below(r, 16);
    l->reorder_ms = 1 + (int)rng_below(r, 80);
    l->repeat_pct = (int)rng_below(r, 26);
    if (l->loss_pm > 0 && rng_pct(r, 55)) {
        int cov_pm = (int)rng_below(r, (uint32_t)l->loss_pm + 1);
        int n = 1 + (int)rng_below(r, 3);
        int64_t total = (int64_t)cov_pm * horizon_ms / 1000;
        if (total < 10) total = 0;
        if (total > (int64_t)l->loss_pm * horizon_ms / 1000) total = (int64_t)l->loss_pm * horizon_ms / 1000;
        if (total >= 10) {
            if (total < 10 * n) n = (int)(total / 10);
            l->nburst = n;
            int64_t each = total / n;
            int64_t used = 0;
            for (int i = 0; i < n; i++) {
                int64_t len = each + (i == n - 1 ? total - each * n : 0);
                if (len > 400000) len = 400000;
                int64_t latest = horizon_ms - len / 1000 - 100;
                if (latest < 100) latest = 100;
                int64_t st_ms = 100 + (int64_t)rng_below(r, (uint32_t)(latest - 100));
                int64_t st = st_ms * 1000;
                l->b0[i] = st, l->b1[i] = st + len;
                used += len;
                if (l->b1[i] > C.last_impair_us) C.last_impair_us = l->b1[i];
            }
            int64_t actual_pm = used * 1000 / ((int64_t)horizon_ms * 1000 / 1000 ? horizon_ms : 1);
            if (actual_pm > l->loss_pm) actual_pm = l->loss_pm;
            int64_t remain = l->loss_pm - actual_pm;
            if (remain < 0) remain = 0;
            l->out_drop_pm = (int)(remain * 1000 / (1000 - (actual_pm > 1000 ? 1000 : actual_pm)));
        }
    }
}

static void init_case(uint32_t seed) {
    cur_seed = seed;
    case_failed = 0, fail_check = 0, fail_msg[0] = 0;
    memset(&C, 0, sizeof C);
    memset(rt, 0, sizeof rt);
#if FUZZ_EARLY
    memset(steady_st, 0, sizeof steady_st);
#endif
    memset(deliv_n, 0, sizeof deliv_n);
    memset(player_frozen, 0, sizeof player_frozen);
    memset(player_freeze_ms, 0, sizeof player_freeze_ms);
    memset(auth_have, 0, sizeof auth_have);
    memset(gen_paused_ms, 0, sizeof gen_paused_ms);
    memset(samples, 0, sizeof samples);
    memset(pair_delivered, 0, sizeof pair_delivered);
    memset(pair_wire, 0, sizeof pair_wire);
    memset(pair_last_us, 0, sizeof pair_last_us);
    samples_n = 0;
    case_wire_dgrams = case_wire_bytes = 0;
    total_replayed = 0;
    case_max_depth = 0;
    global_frozen = 0, global_freeze_ms = 0;
    last_gen_ms = 0, now_us = 0, case_end_us = 0;
    hn = 0, seq_no = 0;
    case_rng.s = ((uint64_t)seed << 32) ^ (uint64_t)seed ^ 0xA5A5F00D12345678ULL;
    Rng *r = &case_rng;
    C.seed = seed;
    C.players = 2 + (int)rng_below(r, 3);
    C.members = (1u << C.players) - 1;
    C.first_tick = 1;
    C.ticks = 200 + (int)rng_below(r, 161);
    C.target_end = C.first_tick + C.ticks;
    C.input_delay = (int)rng_below(r, 5);
#if FUZZ_AUTO
    C.auto_mode = rng_pct(r, 35) ? 1 : 0;
    auto_rng.s = ((uint64_t)seed << 32) ^ 0xC0FFEE123456789ULL;
    memset(costs, 0, sizeof costs);
    for (int p = 0; p < MAXP; p++) costs[p].told = 1;
#else
    C.auto_mode = 0;
#endif
#if FUZZ_EARLY
    C.early_on = rng_pct(r, 55) ? 1 : 0;
#else
    C.early_on = 0;
#endif
    C.steady_on = (FUZZ_EARLY && C.early_on && rng_pct(r, 75)) ? 1 : 0;
    for (int p = 0; p < C.players; p++) C.guesses0[p] = rng_pct(r, 62) ? 8 : 0;
    C.allow_from = rng_pct(r, 50) ? 1 : 0;
    C.max_period_us = TICK_US;
    int64_t periods[MAXP];
    for (int p = 0; p < C.players; p++) {
        if (rng_pct(r, 35)) periods[p] = (int64_t)TICK_US * (105 + (int)rng_below(r, 96)) / 100;
        else periods[p] = TICK_US;
        if (periods[p] > C.max_period_us) C.max_period_us = periods[p];
    }
    C.nload = (int)rng_below(r, 3);
    for (int i = 0; i < C.nload; i++) {
        int span = C.ticks * 50 / 100;
        C.load[i].start = C.first_tick + C.ticks * 15 / 100 + (int)rng_below(r, (uint32_t)span + 1);
        C.load[i].len = 10 + (int)rng_below(r, 31);
    }
    int tired_on = 0;
    for (int p = 0; p < C.players; p++) {
        C.ntired[p] = 0;
        if (C.guesses0[p] == 8 && rng_pct(r, 50)) {
            int n = 1 + (int)rng_below(r, 2);
            for (int i = 0; i < n; i++) {
                int span = C.ticks * 45 / 100;
                C.tired[p][C.ntired[p]].start = C.first_tick + C.ticks * 15 / 100 + (int)rng_below(r, (uint32_t)span + 1);
                C.tired[p][C.ntired[p]].len = 20 + (int)rng_below(r, 61);
                C.ntired[p]++, tired_on = 1;
            }
        }
    }
    (void)tired_on;
    C.nstop = (int)rng_below(r, 3);
    for (int i = 0; i < C.nstop; i++) {
        C.stop[i].p = (int)rng_below(r, (uint32_t)C.players);
        int maxstart = C.ticks * 16 * 60 / 100;
        if (maxstart < 100) maxstart = 100;
        int st_ms = 200 + (int)rng_below(r, (uint32_t)maxstart);
        int dur_ms = 100 + (int)rng_below(r, 2401);
        C.stop[i].start_us = (int64_t)st_ms * 1000;
        C.stop[i].end_us = C.stop[i].start_us + (int64_t)dur_ms * 1000;
        if (C.stop[i].end_us > C.last_impair_us) C.last_impair_us = C.stop[i].end_us;
        C.stop_sum_us += (int64_t)dur_ms * 1000;
    }
    C.drop_on = rng_pct(r, 35) ? 1 : 0;
    C.drop_p = 1 + (int)rng_below(r, (uint32_t)(C.players - 1));
    if (C.drop_on) {
        int maxstop = C.ticks * 16 * 40 / 100;
        if (maxstop < 500) maxstop = 500;
        int stop_ms = 800 + (int)rng_below(r, (uint32_t)maxstop);
        C.drop_stop_us = (int64_t)stop_ms * 1000;
        C.drop_freeze_us = C.drop_stop_us - 400000;
        if (C.drop_freeze_us < 0) C.drop_freeze_us = 0;
        C.drop_issue_us = C.drop_stop_us + 1000000;
        if (C.drop_issue_us + 1500000 > C.last_impair_us) C.last_impair_us = C.drop_issue_us + 1500000;
    } else {
        C.drop_p = 1;
    }
    int rc = (int)rng_below(r, 100);
    C.ncut = rc < 30 ? 0 : rc < 70 ? 1 : rc < 90 ? 2 : 3;
    if (C.ncut > MAXCUT) C.ncut = MAXCUT;
    for (int i = 0; i < C.ncut; i++) {
        int kind = (int)rng_below(r, 100);
        Cut *c = &C.cut[i];
        if (kind < 15) { c->kind = 2; c->from = c->to = (int)rng_below(r, (uint32_t)C.players); c->pair = 0; }
        else {
            c->from = (int)rng_below(r, (uint32_t)C.players);
            int to = (int)rng_below(r, (uint32_t)(C.players - 1));
            if (to >= c->from) to++;
            c->to = to;
            c->kind = 0, c->pair = (kind < 55) ? 1 : 0;
        }
        int maxstart = C.ticks * 16 * 60 / 100;
        if (maxstart < 1) maxstart = 1;
        int st_ms = (int)rng_below(r, (uint32_t)maxstart);
        int dur_ms = 100 + (int)rng_below(r, 4901);
        c->start_us = (int64_t)st_ms * 1000;
        c->end_us = c->start_us + (int64_t)dur_ms * 1000;
        if (c->end_us > C.last_impair_us) C.last_impair_us = c->end_us;
    }
    int horizon_ms = C.ticks * 17 + 6000;
    if (horizon_ms < 8000) horizon_ms = 8000;
    if (horizon_ms > 30000) horizon_ms = 30000;
    int64_t max_lat_us = 0;
    for (int from = 0; from < MAXP; from++)
        for (int to = 0; to < MAXP; to++) {
            if (from >= C.players || to >= C.players || from == to) continue;
            link_init(&C.link[from][to], r, horizon_ms);
            const Link *l = &C.link[from][to];
            int64_t lat = ((int64_t)l->delay_ms + l->jitter_ms + (l->reorder_pct ? l->reorder_ms : 0)) * 1000;
            if (lat > max_lat_us) max_lat_us = lat;
        }
    int64_t need = (int64_t)C.ticks * (C.max_period_us + max_lat_us + 50000) + C.stop_sum_us + 5000000;
    if (need < C.last_impair_us + C.stop_sum_us + 8000000) need = C.last_impair_us + C.stop_sum_us + 8000000;
    if (need > (int64_t)(MAXMS - 2000) * 1000) need = (int64_t)(MAXMS - 2000) * 1000;
    C.deadline_us = need;
    uint32_t session = (uint32_t)rng_next(r);
    for (int p = 0; p < MAXP; p++) {
        auth_have[p] = (uint32_t)C.first_tick;
        raw[p][0] = (WcInput){0};
        if (p < C.players) gen_init(&gen[p], ((uint64_t)seed << 8) ^ (0x9E3779B97F4A7C15ULL * (uint64_t)(p + 1)));
    }
    for (int p = 0; p < C.players; p++) {
        wc_start(&pc[p], session, p, (uint8_t)C.members, (uint32_t)C.first_tick, C.input_delay);
        pc[p].guesses = C.guesses0[p];
#if FUZZ_EARLY
        pc[p].early = (C.early_on && C.guesses0[p] > 0) ? 1 : 0;
#if FUZZ_AUTO
        if (C.auto_mode) wc_auto(&pc[p]);
        else wc_floor(&pc[p], C.input_delay);
#else
        wc_floor(&pc[p], C.input_delay);
#endif
#endif
        rt[p].alive = 1, rt[p].dropped = 0, rt[p].initial_guesses = C.guesses0[p];
        rt[p].period_us = periods[p];
        rt[p].frame_due_us = (int64_t)rng_below(r, (uint32_t)rt[p].period_us);
        rt[p].poll_due_us = (int64_t)rng_below(r, 1000);
        rt[p].pump_due_us = (int64_t)rng_below(r, 10000);
        rt[p].last_write_us = 0;
        rt[p].last_input_us = -1000000;
    }
}

static void deliver_packet(Node n) {
    Pkt *pk = &pool[n.slot];
    int to = pk->to;
    pair_delivered[pk->from][to]++;
    pair_last_us[pk->from][to] = now_us;
    if (rt[to].alive) {
        wc_read(&pc[to], pk->from, pk->data, pk->size);
        free_slot[free_top++] = n.slot;
        if (pc[to].desync_slot >= 0) FAIL('b', "pc %d desync_slot %d at tick %u", to, pc[to].desync_slot, pc[to].desync_tick);
    } else {
        free_slot[free_top++] = n.slot;
    }
}

static int all_done(void) {
    for (int p = 0; p < C.players; p++) {
        if (!rt[p].alive) continue;
        if (pc[p].next < (uint32_t)(C.target_end + DRAIN)) return 0;
        if (pc[p].sure < (uint32_t)C.target_end) return 0;
    }
    if (C.drop_on) {
        if (pc[0].drop_at[C.drop_p] == WC_NEVER) return 0;
        for (int p = 0; p < C.players; p++) {
            if (!rt[p].alive) continue;
            if (pc[p].drop_at[C.drop_p] != pc[0].drop_at[C.drop_p]) return 0;
        }
    }
    return 1;
}

static void simulate(void) {
    int64_t now = 0;
    for (;;) {
        now_us = now;
        advance_to(now);
        if (C.drop_on && !rt[C.drop_p].dropped && now >= C.drop_stop_us) {
            rt[C.drop_p].dropped = 1, rt[C.drop_p].alive = 0;
        }
        if (!global_frozen) {
            uint32_t mx = 0;
            for (int p = 0; p < C.players; p++)
                if (rt[p].alive && pc[p].next > mx) mx = pc[p].next;
            if (mx + GUARD >= (uint32_t)C.target_end) {
                global_frozen = 1, global_freeze_ms = last_gen_ms;
            }
        }
        if (C.drop_on && !C.drop_issued && now >= C.drop_issue_us) {
            wc_drop(&pc[0], C.drop_p);
            C.drop_issued = 1;
        }
        while (hn && heap[0].at <= now) {
            Node n = heap_pop();
            deliver_packet(n);
        }
        for (int p = 0; p < C.players; p++) {
            if (!rt[p].alive) continue;
#if FUZZ_EARLY
            if (C.early_on && pc[p].early && rt[p].poll_due_us <= now) {
                poll_event(p, now);
                rt[p].poll_due_us += 1000;
                if (rt[p].poll_due_us <= now) rt[p].poll_due_us = now + 1000;
            }
#endif
            if (rt[p].frame_due_us <= now) frame_event(p, now);
            if (rt[p].pump_due_us <= now) {
                pump_event(p, now);
                rt[p].pump_due_us += 10000;
                if (rt[p].pump_due_us <= now) rt[p].pump_due_us = now + 10000;
            }
        }
        if (all_done()) { case_end_us = now; break; }
        int64_t nxt = INT64_MAX;
        if (hn) nxt = heap[0].at;
        for (int p = 0; p < C.players; p++) {
            if (!rt[p].alive) continue;
#if FUZZ_EARLY
            if (C.early_on && pc[p].early && rt[p].poll_due_us < nxt) nxt = rt[p].poll_due_us;
#endif
            if (rt[p].frame_due_us < nxt) nxt = rt[p].frame_due_us;
            if (rt[p].pump_due_us < nxt) nxt = rt[p].pump_due_us;
        }
        if (C.drop_on) {
            if (!rt[C.drop_p].dropped && C.drop_stop_us < nxt) nxt = C.drop_stop_us;
            if (!C.drop_issued && C.drop_issue_us < nxt) nxt = C.drop_issue_us;
        }
        if (nxt <= now) nxt = now + 1;
        if (nxt > C.deadline_us) {
            if (verbose_case) {
                for (int p = 0; p < C.players; p++) {
                    int who = wc_short(&pc[p]);
                    fprintf(stderr, "pc%d next%u sure%u at%u wait%d delay%d guesses%d certain%d short%d last_write=%lld last_input=%lld due=%lld poll=%lld\n", p,
                            pc[p].next, pc[p].sure, pc[p].at, rt[p].waiting, pc[p].delay, pc[p].guesses, pc[p].certain, who,
                            (long long)rt[p].last_write_us, (long long)rt[p].last_input_us, (long long)rt[p].frame_due_us, (long long)rt[p].poll_due_us);
                    fprintf(stderr, "   have %u %u %u %u peer0.have %u %u %u %u peer1.have %u %u %u %u peer2.have %u %u %u %u peer3.have %u %u %u %u\n",
                            pc[p].have[0], pc[p].have[1], pc[p].have[2], pc[p].have[3],
                            pc[p].peer[0].have[0], pc[p].peer[0].have[1], pc[p].peer[0].have[2], pc[p].peer[0].have[3],
                            pc[p].peer[1].have[0], pc[p].peer[1].have[1], pc[p].peer[1].have[2], pc[p].peer[1].have[3],
                            pc[p].peer[2].have[0], pc[p].peer[2].have[1], pc[p].peer[2].have[2], pc[p].peer[2].have[3],
                            pc[p].peer[3].have[0], pc[p].peer[3].have[1], pc[p].peer[3].have[2], pc[p].peer[3].have[3]);
                    fprintf(stderr, "   peer guessed/heard/silent: ");
                    for (int q = 0; q < C.players; q++) fprintf(stderr, "%d:%d/%d/%u ", q, pc[p].peer[q].guesses, pc[p].peer[q].heard, pc[p].peer[q].silent);
                    fprintf(stderr, "\n");
                    /* show exactly why wc_short picks who */
                    if (who >= 0) fprintf(stderr, "   short%d: have=%u next=%u guesses=%d cert=%d\n", who, pc[p].have[who], pc[p].next, pc[p].guesses, pc[p].certain);
                }
                for (int a = 0; a < C.players; a++) for (int b = 0; b < C.players; b++) if (a != b)
                    fprintf(stderr, "link %d->%d delay%d jit%d loss%d(out%d) burst%d rep%d cuts%d\n", a, b, C.link[a][b].delay_ms, C.link[a][b].jitter_ms, C.link[a][b].loss_pm, C.link[a][b].out_drop_pm, C.link[a][b].nburst, C.link[a][b].repeat_pct, C.ncut);
                for (int i = 0; i < C.nload; i++) fprintf(stderr, "load %d len %d\n", C.load[i].start, C.load[i].len);
            }
            FAIL('d', "deadline %lld us at %lld (frozen %d)", (long long)C.deadline_us, (long long)now, global_frozen);
        }
        now = nxt;
    }
}

/* ---- final checks a..h ---- */
static void check_a_b(void) {
    uint32_t drop_at_d = WC_NEVER;
    if (C.drop_on) {
        drop_at_d = pc[0].drop_at[C.drop_p];
        if (drop_at_d == WC_NEVER) FAIL('a', "host never settled drop of %d", C.drop_p);
        for (int p = 0; p < C.players; p++) {
            if (!rt[p].alive) continue;
            if (pc[p].drop_at[C.drop_p] != drop_at_d)
                FAIL('a', "pc %d drop_at %u != host %u", p, pc[p].drop_at[C.drop_p], drop_at_d);
        }
    }
    for (uint32_t t = (uint32_t)C.first_tick; t < (uint32_t)C.target_end; t++) {
        uint32_t exp_active = C.members;
        if (C.drop_on && t >= drop_at_d) exp_active &= ~(1u << C.drop_p);
        for (int p = 0; p < C.players; p++) {
            if (!rt[p].alive) continue;
            const WcFrame *fr = &my_ran[p][t];
            if (fr->active != (uint8_t)exp_active)
                FAIL('a', "tick %u pc %d active %#x expected %#x", t, p, fr->active, exp_active);
            for (int k = 0; k < WC_PLAYERS; k++) {
                if (exp_active >> k & 1) {
                    if (k >= C.players) FAIL('a', "active non-player %d at tick %u", k, t);
                    const WcInput *want = &auth[k][t];
                    if (!my_same(&fr->in[k], want))
                        FAIL('a', "tick %u pc %d player %d (%x %d,%d,%d,%d) != owner (%x %d,%d,%d,%d)", t, p, k,
                             fr->in[k].buttons, fr->in[k].stick[0], fr->in[k].stick[1], fr->in[k].stick[2], fr->in[k].stick[3],
                             want->buttons, want->stick[0], want->stick[1], want->stick[2], want->stick[3]);
                } else {
                    WcInput zero = {0};
                    if (!my_same(&fr->in[k], &zero))
                        FAIL('a', "tick %u pc %d inactive player %d not zero (%x)", t, p, k, fr->in[k].buttons);
                }
            }
        }
        WcFrame ef = {0};
        ef.active = (uint8_t)exp_active;
        for (int k = 0; k < WC_PLAYERS; k++) if (exp_active >> k & 1) ef.in[k] = auth[k][t];
        uint32_t prev = (t == (uint32_t)C.first_tick) ? 0 : ref_state[t - 1];
        ref_state[t] = state_step(prev, &ef);
        for (int p = 0; p < C.players; p++) {
            if (!rt[p].alive) continue;
            if (state_after[p][t] != ref_state[t])
                FAIL('b', "tick %u pc %d state %08x != %08x", t, p, state_after[p][t], ref_state[t]);
        }
    }
    for (int p = 0; p < C.players; p++) {
        if (!rt[p].alive) continue;
        if (pc[p].desync_slot >= 0)
            FAIL('b', "pc %d desync_slot %d tick %u", p, pc[p].desync_slot, pc[p].desync_tick);
#if FUZZ_EARLY && FUZZ_AUTO
        if (C.auto_mode) {
            if (pc[p].floor < 0 || pc[p].floor > WC_AUTO_MOST) FAIL('d', "pc %d auto floor %d out of range", p, pc[p].floor);
            if (pc[p].delay < pc[p].floor) FAIL('d', "pc %d delay %d below auto floor %d", p, pc[p].delay, pc[p].floor);
        } else
#endif
#if FUZZ_EARLY
        if (pc[p].delay < C.input_delay) FAIL('d', "pc %d delay %d below floor %d", p, pc[p].delay, C.input_delay);
#endif
        if (pc[p].delay < 0 || pc[p].delay > WC_DELAY_MAX) FAIL('d', "pc %d delay %d out of range", p, pc[p].delay);
    }
}

static void check_c_player(int k, uint32_t log_end, int prefix_only) {
    memset(exp_n, 0, sizeof exp_n);
    memset(exp_last_us, 0, sizeof exp_last_us);
    uint32_t prev = 0;
    int samples_used = 0;
#if FUZZ_EARLY
    if (pc_early(k)) {
        int64_t endms = player_frozen[k] ? player_freeze_ms[k] : global_freeze_ms;
        if (endms > last_gen_ms) endms = last_gen_ms;
        for (int ms = 0; ms <= (int)endms; ms++) {
            uint32_t cur = raw[k][ms].buttons;
            uint32_t d = cur ^ prev;
            while (d) {
                int b = __builtin_ctz(d);
                d &= d - 1;
                if (exp_n[b] >= (int)(sizeof exp_bits[b])) FAIL('c', "expected transitions overflow p%d", k);
                exp_bits[b][exp_n[b]] = (uint8_t)((cur >> b) & 1);
                exp_time[b][exp_n[b]] = (int64_t)ms * 1000;
                exp_n[b]++;
                exp_last_us[b] = (int64_t)ms * 1000;
            }
            prev = cur;
            samples_used++;
        }
    } else
#endif
    {
        for (int i = 0; i < deliv_n[k]; i++) {
            uint32_t cur = deliv[k][i];
            uint32_t d = cur ^ prev;
            while (d) {
                int b = __builtin_ctz(d);
                d &= d - 1;
                if (exp_n[b] >= (int)(sizeof exp_bits[b])) FAIL('c', "expected transitions overflow p%d", k);
                exp_bits[b][exp_n[b]] = (uint8_t)((cur >> b) & 1);
                exp_time[b][exp_n[b]] = deliv_us[k][i];
                exp_n[b]++;
                exp_last_us[b] = deliv_us[k][i];
            }
            prev = cur;
            samples_used++;
        }
    }
    int idx[32] = {0};
    prev = 0;
    for (uint32_t t = (uint32_t)C.first_tick; t < log_end; t++) {
        uint32_t cur = auth[k][t].buttons;
        uint32_t d = cur ^ prev;
        while (d) {
            int b = __builtin_ctz(d);
            d &= d - 1;
            const uint8_t val = (uint8_t)((cur >> b) & 1);
            if (idx[b] >= exp_n[b])
                FAIL('c', "player %d tick %u button %d extra transition to %d (doubled or unexpected; %d expected)", k, t, b, val, exp_n[b]);
            if (exp_bits[b][idx[b]] != val)
                FAIL('c', "player %d tick %u button %d transition to %d, expected %d (order/wrong)", k, t, b, val, exp_bits[b][idx[b]]);
            idx[b]++;
        }
        prev = cur;
    }
    for (int b = 0; b < 32; b++) {
        /* A tick holds one value: changes of a button between the same two readings (wc_input calls) may cancel in pairs.
           Changes that different readings came after may not. */
        int need = 0, odd = 0, call = 0, last_call = -1;
        for (int i = 0; i < exp_n[b]; i++) {
            while (call < deliv_n[k] && deliv_us[k][call] < exp_time[b][i]) call++;
            if (call != last_call) need += odd, odd = 0, last_call = call;
            odd ^= 1;
        }
        need += odd;
        if (!prefix_only && (idx[b] < need || (exp_n[b] - idx[b]) & 1)) {
            FAIL('c', "player %d button %d lost transition %d of %d (last seen to %d, expected next to %d; early=%d log_end=%u auth_last=%08x prev=%08x src_us=%lld freeze=%lld frozen=%d end=%lld)",
                 k, b, idx[b], exp_n[b], idx[b] ? exp_bits[b][idx[b] - 1] : 0, exp_bits[b][idx[b]], pc_early(k), log_end,
                 auth[k][log_end - 1].buttons, prev, (long long)exp_last_us[b], (long long)global_freeze_ms, global_frozen, (long long)case_end_us);
        }
    }
    (void)samples_used;
}

static int reject_bad(const uint8_t *data, unsigned size, int from, const char *what, int sample_to, unsigned orig_size, char *msg, size_t cap) {
    if (wc_read(&tmp_sync, from, data, size)) {
        snprintf(msg, cap, "mutated real datagram (%s) accepted from %d (sample to %d size %u)", what, from, sample_to, orig_size);
        return 1;
    }
    if (memcmp(&tmp_sync, &before_sync, sizeof tmp_sync)) {
        snprintf(msg, cap, "mutated real datagram (%s) changed state from %d (sample to %d size %u)", what, from, sample_to, orig_size);
        return 1;
    }
    return 0;
}

static void h_result(const char *kind, const char *msg) {
    if (!continue_mode) FAIL('h', "%s", msg);
    note_issue('h', kind, msg);
    tmp_sync = before_sync;
}

static void check_h(void) {
    int refp = 0;
    for (int p = 0; p < C.players; p++) if (rt[p].alive) { refp = p; break; }
    tmp_sync = pc[refp];
    before_sync = tmp_sync;
    uint8_t buf[WC_PACKET_MAX + 16];
    char msg[256];
    for (int i = 0; i < 12; i++) {
        unsigned sz = (unsigned)rng_below(&case_rng, WC_PACKET_MAX + 10);
        for (unsigned j = 0; j < sz; j++) buf[j] = (uint8_t)rng_next(&case_rng);
        int from = (int)rng_below(&case_rng, (uint32_t)C.players + 4) - 2;
        if (wc_read(&tmp_sync, from, buf, sz)) {
            snprintf(msg, sizeof msg, "random garbage accepted size %u from %d", sz, from);
            h_result("garbage", msg);
        }
        if (memcmp(&tmp_sync, &before_sync, sizeof tmp_sync)) {
            snprintf(msg, sizeof msg, "random garbage changed state size %u from %d", sz, from);
            h_result("garbage", msg);
        }
    }
#define TRY_REJECT(data, len, frm, what, sample_to, origsz) do { \
        char _msg[256]; \
        if (reject_bad((data), (unsigned)(len), (frm), (what), (sample_to), (origsz), _msg, sizeof _msg)) { \
            if (!continue_mode) FAIL('h', "%s", _msg); \
            note_issue('h', (what), _msg); \
            tmp_sync = before_sync; \
        } \
    } while (0)
    for (uint64_t si = 0; si < samples_n; si++) {
        const Sample *s = &samples[si];
        if (s->to >= C.players || s->from >= C.players) continue;
        tmp_sync = pc[s->to];
        before_sync = tmp_sync;
        uint8_t m[WC_PACKET_MAX + 2];
        const unsigned n = s->size;
        memcpy(m, s->data, n); m[0] ^= 0xA5; TRY_REJECT(m, n, s->from, "magic0", s->to, n);
        if (n >= 2) { memcpy(m, s->data, n); m[1] ^= 0x5A; TRY_REJECT(m, n, s->from, "magic1", s->to, n); }
        if (n >= 3) { memcpy(m, s->data, n); m[2] = (uint8_t)(WC_VERSION + 1); TRY_REJECT(m, n, s->from, "version", s->to, n); }
        if (n > (unsigned)(s->early ? 3 : 4)) {
            memcpy(m, s->data, n); m[s->early ? 3 : 4] ^= 0x01;
            TRY_REJECT(m, n, s->from, "session", s->to, n);
        }
        if (n > 0) { memcpy(m, s->data, n); TRY_REJECT(m, n - 1, s->from, "truncate1", s->to, n); }
        if (n > 1) { memcpy(m, s->data, n); TRY_REJECT(m, n - 2, s->from, "truncate2", s->to, n); }
        if (n < WC_PACKET_MAX + 1) {
            memcpy(m, s->data, n); m[n] = 0;
            TRY_REJECT(m, n + 1, s->from, "extend1", s->to, n);
        }
        memcpy(m, s->data, n); TRY_REJECT(m, n, s->to, "from self", s->to, n);
        memcpy(m, s->data, n); TRY_REJECT(m, n, -1, "from -1", s->to, n);
        if (C.players < WC_PLAYERS) { memcpy(m, s->data, n); TRY_REJECT(m, n, C.players, "from nonmember", s->to, n); }
        if (s->early && n >= 11) {
            memcpy(m, s->data, n);
            m[7] = 0xFF; m[8] = 0xFF; m[9] = 0xFF; m[10] = 0xFF;
            TRY_REJECT(m, n, s->from, "hint tick far", s->to, n);
        }
        if (!s->early && n > (unsigned)PKT_CHECKS_COUNT_OFF) {
            memcpy(m, s->data, n); m[PKT_CHECKS_COUNT_OFF] = 0xFF; TRY_REJECT(m, n, s->from, "checks count", s->to, n);
            memcpy(m, s->data, n);
            uint32_t too_high = before_sync.have[before_sync.slot] + 1;
            int off = 12 + before_sync.slot * 8;
            if (off + 4 <= (int)n) {
                m[off] = (uint8_t)too_high, m[off + 1] = (uint8_t)(too_high >> 8);
                m[off + 2] = (uint8_t)(too_high >> 16), m[off + 3] = (uint8_t)(too_high >> 24);
                TRY_REJECT(m, n, s->from, "have own too high", s->to, n);
            }
        }
        if (!s->early && C.players >= 3 && s->from != 0 && s->to == 0 && n >= (unsigned)PKT_INPUT_OFF + 1) {
            const unsigned checks = s->data[PKT_CHECKS_COUNT_OFF];
            const unsigned off = PKT_INPUT_OFF + 8u * checks;
            if (off < n) {
                int b = -1;
                for (int k = 0; k < C.players; k++) if (k != s->from && k != s->to) { b = k; break; }
                if (b >= 0) {
                    memcpy(m, s->data, n);
                    m[off] = (uint8_t)b;
                    tmp_sync = pc[s->to];
                    before_sync = tmp_sync;
                    const uint32_t had = before_sync.have[b];
                    int ret = wc_read(&tmp_sync, s->from, m, n);
                    if (tmp_sync.have[b] != had || memcmp(tmp_sync.log[b], before_sync.log[b], sizeof tmp_sync.log[b])) {
                        snprintf(msg, sizeof msg, "forged who=%d from guest %d accepted into player %d's log (ret %d)", b, s->from, b, ret);
                        if (!continue_mode) FAIL('h', "%s", msg);
                        note_issue('h', "forged who", msg);
                        tmp_sync = before_sync;
                    }
                }
            }
        }
    }
#undef TRY_REJECT
}

static void check_rates(void) {
    double sec = (double)case_end_us / 1e6;
    if (sec < 0.001) sec = 0.001;
    double rr = (double)total_replayed / sec;
    double dr = (double)case_wire_dgrams / sec;
    double br = (double)case_wire_bytes / sec;
    if (rr > global_max_replay_rate) global_max_replay_rate = rr;
    if (dr > global_max_dgram_rate) global_max_dgram_rate = dr;
    if (br > global_max_byte_rate) global_max_byte_rate = br;
    if (rr > MAX_REPLAY_RATE) FAIL('e', "replayed ticks %.1f/s > %.1f", rr, MAX_REPLAY_RATE);
    if (dr > MAX_DGRAM_RATE) FAIL('f', "datagrams %.1f/s > %.1f", dr, MAX_DGRAM_RATE);
    if (br > MAX_BYTE_RATE) FAIL('f', "bytes %.1f/s > %.1f", br, MAX_BYTE_RATE);
    if (case_max_depth > WC_GUESSES) FAIL('e', "depth %u > %d", case_max_depth, WC_GUESSES);
}

static int run_final(void (*fn)(void), int *failed_check, char *failed_msg) {
    case_failed = 0, fail_check = 0, fail_msg[0] = 0;
    if (setjmp(fail_jb)) {
        *failed_check = fail_check;
        snprintf(failed_msg, 256, "%.255s", fail_msg);
        case_failed = 0;
        return 1;
    }
    fn();
    return 0;
}

static int c_k, c_prefix;
static uint32_t c_log_end;
static void check_c_one(void) { check_c_player(c_k, c_log_end, c_prefix); }
static void check_a_b_one(void) { check_a_b(); }

static int run_case(uint32_t seed, int verbose) {
    verbose_case = verbose;
    if (setjmp(fail_jb)) {
        heap_clear();
        const char *kind = fail_check == 'b' ? "desync" : fail_check == 'd' ? "wait/deadline" :
                           fail_check == 'e' ? "replay" : fail_check == 'x' ? "internal" : "sim";
        if (!continue_mode) {
            fprintf(stderr, "FAIL seed=%u check=%c %s\n", seed, fail_check ? fail_check : '?', fail_msg);
            fprintf(stderr, "  case: players=%d ticks=%d delay=%d early=%d steady=%d guesses=%d%d%d%d cut=%d stop=%d load=%d drop=%d(%d) allowfrom=%d\n",
                    C.players, C.ticks, C.input_delay, C.early_on, C.steady_on, C.guesses0[0], C.guesses0[1], C.guesses0[2], C.guesses0[3],
                    C.ncut, C.nstop, C.nload, C.drop_on, C.drop_on ? C.drop_p : -1, C.allow_from);
            fprintf(stderr, "  repro: %s --seed %u --verbose\n", prog_name, seed);
            printf("fail case seed %u check %c: %s\n", seed, fail_check ? fail_check : '?', fail_msg);
        } else {
            note_issue((char)fail_check, kind, fail_msg);
        }
        return 1;
    }
    init_case(seed);
    if (verbose) {
        printf("case seed %u players=%d ticks=%d delay=%d auto=%d early=%d steady=%d guesses=%d%d%d%d from=%d cut=%d stop=%d load=%d drop=%d(%d)\n",
               seed, C.players, C.ticks, C.input_delay, C.auto_mode, C.early_on, C.steady_on,
               C.guesses0[0], C.guesses0[1], C.guesses0[2], C.guesses0[3], C.allow_from, C.ncut, C.nstop, C.nload, C.drop_on, C.drop_on ? C.drop_p : -1);
    }
    simulate();
    int any_fail = 0;
    int ch = 0; char msg[256];
    if (run_final(check_a_b_one, &ch, msg)) {
        any_fail = 1;
        if (!continue_mode) {
            if (verbose) fprintf(stderr, "FAIL seed=%u check=%c %s\n", seed, ch, msg);
            fprintf(stderr, "FAIL seed=%u check=%c %s\n", seed, ch, msg);
            printf("fail case seed %u check %c: %s\n", seed, ch, msg);
            heap_clear();
            return 1;
        }
        note_issue((char)ch, "a/b", msg);
    }
    if (run_final(check_rates, &ch, msg)) {
        any_fail = 1;
        if (!continue_mode) {
            fprintf(stderr, "FAIL seed=%u check=%c %s\n", seed, ch, msg);
            printf("fail case seed %u check %c: %s\n", seed, ch, msg);
            heap_clear();
            return 1;
        }
        note_issue((char)ch, "rate", msg);
    }
    if (run_final(check_h, &ch, msg)) {
        any_fail = 1;
        if (!continue_mode) {
            fprintf(stderr, "FAIL seed=%u check=%c %s\n", seed, ch, msg);
            printf("fail case seed %u check %c: %s\n", seed, ch, msg);
            heap_clear();
            return 1;
        }
        note_issue((char)ch, "h-whole", msg);
    }
    uint32_t drop_at_d = C.drop_on ? pc[0].drop_at[C.drop_p] : WC_NEVER;
    for (int k = 0; k < C.players; k++) {
        c_k = k;
        c_log_end = (uint32_t)C.target_end;
        c_prefix = 0;
        if (C.drop_on && k == C.drop_p && drop_at_d != WC_NEVER && drop_at_d < c_log_end) c_log_end = drop_at_d, c_prefix = 1;
        if (run_final(check_c_one, &ch, msg)) {
            any_fail = 1;
            char kind[32];
            snprintf(kind, sizeof kind, "c-early%d", pc_early(k) ? 1 : 0);
            if (!continue_mode) {
                fprintf(stderr, "FAIL seed=%u check=%c %s\n", seed, ch, msg);
                printf("fail case seed %u check %c: %s\n", seed, ch, msg);
                heap_clear();
                return 1;
            }
            note_issue('c', kind, msg);
        }
    }
    if (any_fail) { heap_clear(); return 1; }
    if (verbose) printf("PASS seed %u\n", seed);
    heap_clear();
    return 0;
}

static double wall_seconds(void) { return (double)clock() / CLOCKS_PER_SEC; }

int main(int argc, char **argv) {
    snprintf(prog_name, sizeof prog_name, "%s", argv && argv[0] ? argv[0] : "fuzz");
    free_top = MAXPKT;
    for (int i = 0; i < MAXPKT; i++) free_slot[i] = i;
    uint32_t seed = 0, start = 0, max_cases = 0, passes = 0;
    int have_seed = 0, verbose = 0, stats = 0;
    double seconds = 0;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--seed") && i + 1 < argc) seed = (uint32_t)strtoul(argv[++i], NULL, 0), have_seed = 1;
        else if (!strcmp(argv[i], "--start") && i + 1 < argc) start = (uint32_t)strtoul(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "--seconds") && i + 1 < argc) seconds = atof(argv[++i]);
        else if (!strcmp(argv[i], "--cases") && i + 1 < argc) max_cases = (uint32_t)strtoul(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "--verbose")) verbose = 1;
        else if (!strcmp(argv[i], "--continue")) continue_mode = 1;
        else if (!strcmp(argv[i], "--passes") && i + 1 < argc) passes = (uint32_t)strtoul(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "--stats")) stats = 1;
        else { fprintf(stderr, "usage: %s [--seed N | --start N --seconds S | --cases N] [--verbose] [--stats]\n", argv[0]); return 2; }
    }
    const char *tp = getenv("FUZZ_TRACE_SEED"), *tpc = getenv("FUZZ_TRACE_PC");
    if (tp) trace_seed = (uint32_t)strtoul(tp, NULL, 0);
    if (tpc) trace_p = atoi(tpc);
    if (getenv("FUZZ_TRACE_FROM")) trace_from_us = (int64_t)atoll(getenv("FUZZ_TRACE_FROM"));
    if (getenv("FUZZ_TRACE_TO")) trace_to_us = (int64_t)atoll(getenv("FUZZ_TRACE_TO"));
    if (passes) {
        if (!start) start = 1;
        continue_mode = 1;
        uint32_t got = 0;
        for (uint32_t t = start; got < passes && t < start + 2000000; t++) {
            if (run_case(t, 0) == 0) {
                printf("PASSSEED %u players=%d ticks=%d delay=%d auto=%d early=%d steady=%d guesses=%d%d%d%d from=%d cut=%d stop=%d load=%d drop=%d(%d)\n",
                       t, C.players, C.ticks, C.input_delay, C.auto_mode, C.early_on, C.steady_on,
                       C.guesses0[0], C.guesses0[1], C.guesses0[2], C.guesses0[3], C.allow_from, C.ncut, C.nstop, C.nload, C.drop_on, C.drop_on ? C.drop_p : -1);
                fflush(stdout);
                got++;
            }
        }
        return got == passes ? 0 : 1;
    }
    if (have_seed) {
        int f = run_case(seed, verbose || 1);
        if (stats) printf("stats: max depth %d, max replay %.1f/s, max dgram %.1f/s, max bytes %.1f/s\n", global_max_depth, global_max_replay_rate, global_max_dgram_rate, global_max_byte_rate);
        return f;
    }
    if (!max_cases && seconds <= 0) max_cases = 100;
    double t0 = wall_seconds(), tlast = t0;
    uint32_t s = start;
    uint64_t done = 0;
    while (max_cases ? done < max_cases : (wall_seconds() - t0 < seconds)) {
        int f = run_case(s, verbose);
        if (f && !continue_mode) {
            if (stats) printf("stats: cases %llu seeds %u..%u, max depth %d, max replay %.1f/s, max dgram %.1f/s, max bytes %.1f/s\n",
                              (unsigned long long)done, start, s - 1, global_max_depth, global_max_replay_rate, global_max_dgram_rate, global_max_byte_rate);
            return 1;
        }
        s++, done++;
        double now = wall_seconds();
        if (now - tlast >= 10.0) {
            tlast = now;
            printf("progress: cases %llu, seed next %u, %.0f s elapsed, stats depth %d replay %.1f/s dgram %.0f/s bytes %.0f/s",
                   (unsigned long long)done, s, now - t0, global_max_depth, global_max_replay_rate, global_max_dgram_rate, global_max_byte_rate);
            for (int c = 0; c < 256; c++) if (fail_counts[c]) printf(" %c:%llu", c, (unsigned long long)fail_counts[c]);
            printf("\n");
            fflush(stdout);
        }
    }
    printf("DONE cases %llu seeds %u..%u in %.1f s; max depth %d, max replay %.1f/s, max dgram %.0f/s, max bytes %.0f/s",
           (unsigned long long)done, start, s - 1, wall_seconds() - t0, global_max_depth, global_max_replay_rate, global_max_dgram_rate, global_max_byte_rate);
    for (int c = 0; c < 256; c++) if (fail_counts[c]) printf(" %c:%llu", c, (unsigned long long)fail_counts[c]);
    printf("\n");
    print_issues();
    return 0;
}
"""

SEEDS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 13, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 26, 27, 28, 29, 30, 32, 33, 34, 38, 39, 40, 41, 42, 43, 44, 46, 47, 48, 931399, 1507, 4403, 505732, 519632]

MAIN = r"""
#undef main
int main(void) {
    free_top = MAXPKT;
    for (int i = 0; i < MAXPKT; i++) free_slot[i] = i;
    static const uint32_t seeds[] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 13, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 26, 27, 28, 29, 30, 32, 33, 34, 38, 39, 40, 41, 42, 43, 44, 46, 47, 48, 931399, 1507, 4403, 505732, 519632};
    for (unsigned i = 0; i < sizeof seeds / sizeof *seeds; i++)
        if (run_case(seeds[i], 0)) return 1;
    printf("short fuzz: %u fixed seeds ok\n", (unsigned)(sizeof seeds / sizeof *seeds));
    return 0;
}
"""


def feature_defines():
    h = (ROOT / "host" / "wonder_coop_sync.h").read_text(encoding="utf-8")
    c = (ROOT / "host" / "wonder_coop_sync.c").read_text(encoding="utf-8")
    early = int("wc_poll(" in h and "wc_poll(" in c)
    frm = int("wc_from(" in h or "wc_from(" in c)
    auto = int("wc_auto(" in h and "wc_auto(" in c)
    return f"#define FUZZ_EARLY {early}\n#define FUZZ_FROM {frm}\n#define FUZZ_AUTO {auto}\n"


def build_source():
    return feature_defines() + "#define main fuzz_cli_main\n" + BODY + MAIN


class CoopFuzzShort(unittest.TestCase):
    """A few fixed random cases over the bad network, in seconds."""
    def test_short_random_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "fuzz.c"
            program = Path(tmp) / ("fuzz.exe" if os.name == "nt" else "fuzz")
            source.write_text(build_source(), encoding="utf-8", newline="\n")
            subprocess.run([CC, "-std=gnu11", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                            "-I", str(ROOT), str(source), "-o", str(program)], check=True)
            result = subprocess.run([str(program)], capture_output=True, text=True, timeout=30)
            print(result.stdout, end="")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cc", default=CC)
    args, rest = parser.parse_known_args()
    CC = args.cc
    unittest.main(argv=[sys.argv[0]] + rest)
