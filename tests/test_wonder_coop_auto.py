"""Online couch co-op's Auto input delay (host/wonder_coop_sync.c wc_auto, wc_redo): each PC moves its own player's delay to the
least at which the others' go backs for it fit a frame. The real code over a simulated network; no game code."""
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

SIM = r"""
#include "host/wonder_coop_sync.c"
#include <stdio.h>
#include <stdlib.h>
#define MS 1000000LL
#define CHECK(x) do { if (!(x)) { printf("line %d: %s (%s)\n", __LINE__, #x, name); return 1; } } while (0)
enum { STEP = 500000, NET = 8192, LOG = 9000, SECOND_NS = 1000000000, WAIT_NS = 16666667 };
static struct { int64_t at; int from, to; unsigned size; uint8_t data[WC_PACKET_MAX]; } net[NET];
static WcSync pc[WC_PLAYERS];
static uint32_t ran[WC_PLAYERS][LOG];
static struct { int64_t due, began, counted, sent; int waiting; } at[WC_PLAYERS];
static uint32_t rng;
static uint32_t draw(void) { rng ^= rng << 13, rng ^= rng >> 17, rng ^= rng << 5; return rng; }
typedef struct {
    int players, redo[4], ping[4], jitter, loss, secs;
    unsigned standard; int scenes; /* optional confirmed-menu/course transitions */
    int then, ping_then;   /* from `then` s on player 2's ping is ping_then */
} Net;
typedef struct { int delay[4], changes[4], gobacks, deeper, most[4], entry_replay; double rate, first_scene, second_scene, enters_again; } Got;
static int one_way(const Net *o, int a, int b, int64_t now) {   /* a pair's: the mean of the two PCs' */
    const int pa = o->then && a == 1 && now >= (int64_t)o->then * SECOND_NS ? o->ping_then : o->ping[a];
    const int pb = o->then && b == 1 && now >= (int64_t)o->then * SECOND_NS ? o->ping_then : o->ping[b];
    return (pa + pb) / 2;
}
static void send_all(const Net *o, int i, int64_t now) {
    for (int to = 0; to < o->players; to++) if (to != i) {
        if ((int)(draw() % 100) < o->loss) continue;
        int n = 0;
        while (n < NET && net[n].size) n++;
        if (n == NET) exit(9);
        net[n].size = wc_write(&pc[i], to, net[n].data, sizeof net[n].data);
        net[n].at = now + one_way(o, i, to, now) * MS + (o->jitter ? draw() % (unsigned)(o->jitter * MS) : 0), net[n].from = i, net[n].to = to;
    }
    at[i].sent = now;
}
/* the go backs and changes are counted in the last 60 s */
static int run(const char *name, Net o, Got *g) {
    memset(net, 0, sizeof net), memset(at, 0, sizeof at), memset(g, 0, sizeof *g), memset(ran, 0, sizeof ran), rng = 4321;
    for (int i = 0; i < o.players; i++) {
        wc_start(&pc[i], 5, i, (uint8_t)((1 << o.players) - 1), 1, 0);
        pc[i].guesses = (o.standard >> i & 1) ? 0 : WC_GUESSES, wc_auto(&pc[i]), pc[i].redo = o.redo[i];
        at[i].due = i * 3 * MS;
    }
    const int64_t end = (int64_t)o.secs * SECOND_NS, counted = end - 60LL * SECOND_NS;
    long ticks = 0;
    for (int64_t now = 0; now < end; now += STEP) {
        for (int n = 0; n < NET; n++) if (net[n].size && net[n].at <= now) wc_read(&pc[net[n].to], net[n].from, net[n].data, net[n].size), net[n].size = 0;
        for (int i = 0; i < o.players; i++) {
            WcSync *s = &pc[i];
            WcFrame f;
            const WcInput in = {.buttons = (uint32_t)(s->have[i] / (20 + 3 * i) & 1) << i};
            uint32_t wrong = wc_wrong(s);
            if (wrong != WC_NEVER) {
                const int deep = (int)(s->next - wrong);
                if (now >= counted) g->gobacks++, g->deeper += deep > o.redo[i];
                if (o.scenes && ((s->next >= 601 && s->next <= 900) ||
                                  (s->next >= 2401 && s->next <= 2700)))
                    g->entry_replay += deep;
                while (wc_again(s, &f)) ran[i][s->at - 1] = f.in[0].buttons | f.in[1].buttons | f.in[2].buttons | f.in[3].buttons;
            }
            if (!at[i].waiting) {
                if (now < at[i].due) { if (now - at[i].sent >= 16 * MS) send_all(&o, i, now); continue; }
                at[i].began = at[i].counted = now, at[i].waiting = 1;
                const int was = s->floor;
                if (o.scenes) {
                    const int scene = s->next < 600 || (s->next >= 1800 && s->next < 2400);
                    wc_certain(s, s->next < 30 ? WC_CERTAIN_LOAD : scene ? WC_CERTAIN_SCENE : WC_CERTAIN_NONE);
                    if (!i && s->next == 600) g->first_scene = now / 1e9;
                    if (!i && s->next == 1800) g->second_scene = now / 1e9;
                    if (!i && s->next == 2400) g->enters_again = now / 1e9;
                }
                wc_input(s, &in), send_all(&o, i, now);
                if (s->floor != was && now >= counted) g->changes[i]++;
                if (s->floor > g->most[i]) g->most[i] = s->floor;
                CHECK(s->floor >= 0 && s->floor <= WC_AUTO_MOST && s->delay >= s->floor);
            }
            if (wc_short(s) >= 0) {
                if (now - at[i].counted >= WAIT_NS) {
                    WcFrame none;
                    at[i].counted = now, wc_input(s, &in);
                    if (wc_short(s) >= 0) wc_tick(s, &none);
                    send_all(&o, i, now);
                }
                CHECK(now - at[i].began < SECOND_NS);
                continue;
            }
            if (wc_tick(s, &f) != WC_OK) continue;
            CHECK(s->next - 1 < LOG);
            if (o.scenes && (s->next <= 600 || (s->next > 1800 && s->next <= 2400)))
                for (int j = 0; j < o.players; j++) CHECK(s->have[j] >= s->next);
            ran[i][s->next - 1] = f.in[0].buttons | f.in[1].buttons | f.in[2].buttons | f.in[3].buttons;
            at[i].waiting = 0;
            if (now >= counted && !i) ticks++;
            const int ahead = wc_ahead(s);
            at[i].due += WAIT_NS + (ahead > 4 ? 1000000 : ahead > 0 ? ahead * 250000 : 0);
            if (at[i].due < now - WAIT_NS) at[i].due = now;
        }
    }
    for (int i = 0; i < o.players; i++) {
        g->delay[i] = pc[i].floor;
        if (o.scenes) CHECK(!pc[i].raised);
        const uint32_t sure = pc[i].sure < pc[0].sure ? pc[i].sure : pc[0].sure;
        CHECK(sure > (uint32_t)o.secs * 55);
        for (uint32_t t = 1; t < sure; t++) CHECK(ran[0][t] == ran[i][t]);
    }
    g->rate = ticks / 60.0;
    return 0;
}
static void say(const char *name, const Net *o, const Got *g) {
    printf("%s | delay", name);
    for (int i = 0; i < o->players; i++) printf(" %d", g->delay[i]);
    printf(" | changes in 60 s");
    for (int i = 0; i < o->players; i++) printf(" %d", g->changes[i]);
    printf(" | go backs %d, deeper than redo %d | %.1f ticks/s\n", g->gobacks, g->deeper, g->rate);
}
/* a press of one tick in the very tick Auto moves the delay, up and down, with and without the early latch: none lost or
   doubled. The move is auto_floor's own, made due by what the other PC is made to have told */
static int presses(int early) {
    const char *name = early ? "presses, early" : "presses";
    WcSync *a = &pc[0], *b = &pc[1];
    WcFrame f;
    int made = 0, seen = 0, ups = 0, downs = 0, held = 0;
    wc_start(a, 6, 0, 3, 1, 0), wc_start(b, 6, 1, 3, 1, 0);
    a->guesses = b->guesses = WC_GUESSES, a->early = b->early = early, wc_auto(a), wc_auto(b);
    uint32_t counted = 1;
    for (int k = 0; k < 6000; k++) {
        for (int i = 0; i < 2; i++) {   /* (a datagram a step, at once) */
            uint8_t out[WC_PACKET_MAX];
            const unsigned n = wc_write(&pc[i], !i, out, sizeof out);
            if (n) wc_read(&pc[!i], i, out, n);
        }
        WcInput in = {0};
        const int was = a->floor;
        const int move = k > 300 && k % 97 == 0, up = a->floor < WC_AUTO_MOST && (a->floor == 0 || (k / 97 / 4) % 2 == 0);
        if (move) {
            a->moved = 0, a->loads = 0;
            a->want_up = up ? AUTO_UP - 1 : 0, a->want_down = up ? 0 : AUTO_DOWN - 1;
            a->peer[1].spare = up ? 0 : 40, a->peer[1].guesses = WC_GUESSES, a->peer[1].redo = 0;
        }
        const int press = k < 5900 && (move || (k % 97) == 40 || (k % 97) == 43);
        in.buttons = press ? 1 : 0;
        made += press;
        wc_input(a, &in);
        if (a->floor > was) ups++;
        if (a->floor < was) downs++;
        CHECK(!move || a->floor != was);
        WcInput none = {0};
        wc_input(b, &none);
        for (int i = 0; i < 2; i++) {
            wc_wrong(&pc[i]);
            while (wc_again(&pc[i], &f)) {}
            wc_tick(&pc[i], &f);
        }
        for (wc_wrong(b); counted < b->sure; counted++) {
            const int on = AT(b->ran, counted).in[0].buttons != 0;
            seen += on && !held, held = on;
        }
    }
    CHECK(ups > 10 && downs > 10);
    printf("%s: %d made, %d seen, %d ups %d downs\n", name, made, seen, ups, downs);
    CHECK(seen == made);
    return 0;
}
static int redo_of(void) {
    const char *name = "redo";
    WcCost c = {.told = 1, .goal = 15167};   /* (the rules that hold it still, at a goal they are easy to reckon at) */
    CHECK(wc_redo(&c) == 1);                                            /* nothing measured */
    for (int k = 0; k < 2000; k++) {   /* a tick 6 ms, a go back 2.5, a tick again 3: (15.2 - 8.5) / 3 */
        wc_cost(&c, WC_COST_NEW, 6000);
        if (k % 4 == 0) wc_cost(&c, WC_COST_BACK, 2500), wc_cost(&c, WC_COST_AGAIN, 3000);
        wc_redo(&c);
    }
    CHECK(c.told == 2);
    for (int k = 0; k < 3000; k++) {   /* at the boundary, one in twenty slow: it does not flap */
        wc_cost(&c, WC_COST_NEW, k % 20 ? 6000 : 9000), wc_cost(&c, WC_COST_BACK, 2500), wc_cost(&c, WC_COST_AGAIN, k % 2 ? 3300 : 3400);
        CHECK(wc_redo(&c) == 2 || wc_redo(&c) == 1);
    }
    int changes = 0, was = c.told;
    for (int k = 0; k < 6000; k++) {
        wc_cost(&c, WC_COST_NEW, (k / 100) % 2 ? 6000 : 8200), wc_cost(&c, WC_COST_BACK, 2500), wc_cost(&c, WC_COST_AGAIN, 3300);
        const int now = wc_redo(&c);
        changes += now != was, was = now;
    }
    CHECK(changes <= 1);
    for (int k = 0; k < 400; k++) wc_cost(&c, WC_COST_NEW, 14000), wc_cost(&c, WC_COST_BACK, 2500), wc_cost(&c, WC_COST_AGAIN, 8000), wc_redo(&c);
    CHECK(c.told == 0);                                                 /* a slow spell: down within seconds */
    for (int k = 0; k < 500; k++) wc_cost(&c, WC_COST_NEW, 3000), wc_cost(&c, WC_COST_BACK, 1000), wc_cost(&c, WC_COST_AGAIN, 1000), wc_redo(&c);
    CHECK(c.told <= 1);                                                 /* and back up slowly */
    /* the goal as it is, WC_AUTO_MS: a new tick of 8 ms, and a go back and a tick again of these */
    static const struct { uint32_t again, back; int redo; } costs[] = {{8500, 2500, 1}, {7000, 1000, 2}, {6000, 1000, 2}};
    for (int i = 0; i < 3; i++) {
        c = (WcCost){.told = 1};
        for (int k = 0; k < 2000; k++) wc_cost(&c, WC_COST_NEW, 8000), wc_cost(&c, WC_COST_BACK, costs[i].back), wc_cost(&c, WC_COST_AGAIN, costs[i].again), wc_redo(&c);
        CHECK(c.told == costs[i].redo);
    }
    return 0;
}
int main(void) {
    if (redo_of() || presses(0) || presses(1)) return 1;
    static const int pings[] = {10, 20, 40, 60, 100};
    int worst_changes = 0;
    for (int players = 2; players <= 4; players++)
        for (int rough = 0; rough < 2; rough++)
            for (int redo = 0; redo <= 3; redo++)
                for (int p = 0; p < 5; p++) {
                    Net o = {.players = players, .redo = {redo, redo, redo, redo}, .ping = {pings[p], pings[p], pings[p], pings[p]}, .jitter = rough ? 5 : 0, .loss = rough, .secs = 100};
                    Got g;
                    char name[80];
                    snprintf(name, sizeof name, "%d players redo %d %3d ms %s", players, redo, pings[p], rough ? "jitter+loss" : "clean      ");
                    if (run(name, o, &g)) return 1;
                    say(name, &o, &g);
                    for (int i = 0; i < players; i++) if (g.changes[i] > worst_changes) worst_changes = g.changes[i];
                }
    static const struct { const char *name; Net o; } special[] = {
        {"unlike pings 10 40 100", {.players = 3, .redo = {1, 1, 1}, .ping = {10, 40, 100}, .jitter = 3, .loss = 1, .secs = 100}},
        {"unlike pings 20 20 60 100", {.players = 4, .redo = {1, 1, 1, 1}, .ping = {20, 20, 60, 100}, .jitter = 3, .loss = 1, .secs = 100}},
        {"ping 20 to 100 at 30 s", {.players = 2, .redo = {1, 1}, .ping = {20, 20}, .then = 30, .ping_then = 180, .secs = 100}},
        {"ping 100 to 20 at 30 s", {.players = 2, .redo = {1, 1}, .ping = {100, 100}, .then = 30, .ping_then = -60, .secs = 100}},
        {"one slow PC (redo 0 and 3)", {.players = 2, .redo = {0, 3}, .ping = {40, 40}, .jitter = 3, .loss = 1, .secs = 100}},
        {"one slow of four", {.players = 4, .redo = {3, 0, 3, 3}, .ping = {60, 60, 60, 60}, .jitter = 3, .loss = 1, .secs = 100}},
    };
    for (unsigned k = 0; k < sizeof special / sizeof *special; k++) {
        Got g;
        if (run(special[k].name, special[k].o, &g)) return 1;
        say(special[k].name, &special[k].o, &g);
        for (int i = 0; i < special[k].o.players; i++) if (g.changes[i] > worst_changes) worst_changes = g.changes[i];
    }
    printf("most changes in 60 s: %d\n", worst_changes);
    return 0;
}
"""


SCENES = r'''
/* AUTO's loading reserve is measured, not blindly kept or abandoned.
   Explicit input-delay floors, all-Standard rooms and rollback senders
   keep their existing behavior. */
static int reserve(void) {
    const char *name = "Standard sender leaves confirmed scene";
    for (int mode = 0; mode < 5; ++mode) {
        WcSync *s = &pc[0];
        wc_start(s, 7, 0, 3, 1200, 8);
        wc_auto(s); s->floor = 3; s->raised = 6; s->changed = 1100;
        s->peer[1].heard = 1; s->peer[1].guesses = 8;
        s->peer[1].spare = 10; s->peer[1].delay = 10; s->peer[1].redo = 1;
        s->spare[1] = 1;
        if (mode == 1) s->automatic = 0;
        if (mode == 2) s->guesses = 8;
        if (mode == 3) s->peer[1].spare = 255;
        if (mode == 4) s->fixed_delay = 1;
        adapt(s);
        CHECK(s->delay == (mode == 0 ? 7 : mode == 4 ? 8 : 3));
        CHECK(s->raised == (mode == 4 ? 6 : 0));
    }
    return 0;
}
/* In a mixed room even the Standard peer has to send far enough ahead when
   the Rollback peer temporarily stops predicting in menus. The network below
   averages 150 ms RTT, with 40 ms one-way jitter spread and 5% loss. */
int main(void) {
    if (reserve()) return 1;
    const Net cases[] = {
        {.players=2,.redo={1,1},.ping={55,55},.jitter=40,.loss=5,.secs=75,.standard=2,.scenes=1},
        {.players=2,.redo={1,1},.ping={55,55},.jitter=40,.loss=5,.secs=75,.standard=1,.scenes=1},
        {.players=4,.redo={1,1,1,1},.ping={55,55,55,55},.jitter=40,.loss=5,.secs=75,.standard=10,.scenes=1},
        {.players=2,.redo={1,1},.ping={55,55},.jitter=40,.loss=5,.secs=75,.standard=0,.scenes=1},
        {.players=2,.redo={1,1},.ping={55,55},.jitter=40,.loss=5,.secs=75,.standard=3,.scenes=1},
    };
    for (int i=0;i<5;i++) {
        char name[32]; snprintf(name,sizeof name,"confirmed scene case %d",i);
        Got g;
        if (run(name,cases[i],&g)) return 1;
        say(name,&cases[i],&g);
        CHECK(g.rate >= 59.7);
        /* Each menu has 600 ticks; allow the actual start handshake, not a
           sustained wait caused by Standard forgetting the shared scene. */
        CHECK(g.first_scene > 9.9 && g.first_scene < (i==4 ? 13.5 : 11.2));
        CHECK(g.enters_again - g.second_scene >= 9.8 &&
              g.enters_again - g.second_scene < 10.25);
        /* The two 300-tick course-entry windows used to cost 138, 152
           and 440 replayed ticks in mixed rooms. Require the improved
           bound without changing all-Rollback or all-Standard behavior. */
        const int max_entry_replay[] = {110, 100, 250, 117, 0};
        printf("entry replay %d\n",g.entry_replay);
        CHECK(g.entry_replay <= max_entry_replay[i]);
    }
    return 0;
}
'''


class Auto(unittest.TestCase):
    def test_confirmed_scenes_in_mixed_and_single_mode_rooms(self):
        # This smaller queue suffices for the specified 2-4 peers and link.
        # Reuse the same real input transport, replay, and checksum simulator.
        sim = SIM[:SIM.index("int main(void) {")].replace("NET = 8192", "NET = 1024")
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder, "scenes.c"), Path(folder, "scenes" + (".exe" if os.name == "nt" else ""))
            source.write_text(sim + SCENES, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-O2", "-Wall", "-Werror", "-Wno-unused-function", "-I", str(ROOT), str(source), "-o", str(program)], check=True)
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_each_pc_finds_its_delay(self):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder, "auto.c"), Path(folder, "auto" + (".exe" if os.name == "nt" else ""))
            source.write_text(SIM, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-O2", "-Wall", "-Werror", "-Wno-unused-function", "-I", str(ROOT), str(source), "-o", str(program)], check=True)
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=600)
            if os.environ.get("AUTO_TABLE"):
                print(done.stdout)
            self.assertEqual(done.returncode, 0, done.stdout[-2000:] + done.stderr)


if __name__ == "__main__":
    if "--cc" in sys.argv:
        at = sys.argv.index("--cc")
        CC = sys.argv[at + 1]
        del sys.argv[at:at + 2]
    unittest.main()
