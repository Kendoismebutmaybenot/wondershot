/* (Wondershot) Online couch co-op's tick stream: see wonder_coop_sync.h */
#include "wonder_coop_sync.h"
#include <string.h>

enum { CHECKS = 4, SECOND = 60, INPUT_SIZE = 12,
       RELAY = 4,        /* another player's inputs are passed on to a PC that lacks them after this many datagrams */
       SHORTER = 600 };  /* the delay shrinks after this many ticks with inputs to spare */
#define AT(a, i) ((a)[(i) % WC_HISTORY])

static void put(uint8_t **p, uint32_t v, int n) { for (int i = 0; i < n; i++) *(*p)++ = (uint8_t)(v >> (8 * i)); }
typedef struct { const uint8_t *p, *end; int bad; } In;
static uint32_t get(In *in, int n) {
    uint32_t v = 0;
    if (in->end - in->p < n) { in->bad = 1; in->p = in->end; return 0; }
    for (int i = 0; i < n; i++) v |= (uint32_t)*in->p++ << (8 * i);
    return v;
}
static int same(const WcInput *a, const WcInput *b) {
    return a->buttons == b->buttons && !memcmp(a->stick, b->stick, sizeof a->stick);
}
static int member(const WcSync *s, int p) { return p >= 0 && p < WC_PLAYERS && (s->members >> p & 1); }
int wc_active(const WcSync *s, int p) { return member(s, p) && s->next < s->drop_at[p]; }

void wc_start(WcSync *s, uint32_t session, int slot, uint8_t members, uint32_t first, int delay) {
    memset(s, 0, sizeof *s);
    s->session = session, s->slot = slot, s->members = members & ((1u << WC_PLAYERS) - 1), s->next = s->sure = s->at = first, s->desync_slot = -1;
    s->delay = delay < WC_DELAY_MIN ? WC_DELAY_MIN : delay > WC_DELAY_MAX ? WC_DELAY_MAX : delay;
    for (int i = 0; i < WC_PLAYERS; i++) {
        s->have[i] = s->peer[i].ran = first, s->drop_at[i] = WC_NEVER, s->least[i] = s->spare[i] = s->peer[i].spare = 255;
        for (int k = 0; k < WC_PLAYERS; k++) s->peer[i].have[k] = first;
    }
    for (int i = 0; i < WC_HISTORY; i++) s->checks[i].tick = WC_NEVER;
    for (int i = 0; i < WC_PLAYERS; i++) for (int k = 0; k < WC_CHECKS; k++) s->theirs[i][k].tick = WC_NEVER;
}

void wc_floor(WcSync *s, int floor) {
    s->floor = floor < 0 ? 0 : floor > WC_FLOOR_MAX ? WC_FLOOR_MAX : floor;
    if (s->delay < s->floor) s->delay = s->floor;
}
void wc_auto(WcSync *s) {
    s->automatic = 1, s->redo = 1;
    wc_floor(s, 1);
}

void wc_cost(WcCost *c, int what, uint32_t us) { c->us[what][c->n[what]++ % WC_COSTS] = us; }
/* the one `tenths` of the newest are under */
static uint32_t under(const WcCost *c, int what, int tenths) {
    uint32_t v[WC_COSTS];
    const int n = c->n[what] < WC_COSTS ? (int)c->n[what] : WC_COSTS;
    for (int i = 0; i < n; i++) {
        int k = i;
        for (; k && v[k - 1] > c->us[what][i]; k--) v[k] = v[k - 1];
        v[k] = c->us[what][i];
    }
    return n ? v[(n - 1) * tenths / 10] : 0;
}
/* nine in ten: a mean would leave half the corrections too late */
static uint32_t most_of(const WcCost *c, int what) { return under(c, what, 9); }
enum { COST_SAMPLES = 16, COST_DOWN = 3 * 60, COST_UP = 10 * 60 };
/* (half, not nine in ten: a hitch of a few ticks holds those up for as long as they are kept, and this gives up on guesses) */
int wc_fits(const WcCost *c) {
    if (c->n[WC_COST_NEW] < WC_COSTS || c->n[WC_COST_AGAIN] < COST_SAMPLES || c->n[WC_COST_BACK] < COST_SAMPLES) return 1;
    return (uint64_t)under(c, WC_COST_NEW, 5) + under(c, WC_COST_BACK, 5) + under(c, WC_COST_AGAIN, 5) <= (c->goal ? c->goal : WC_AUTO_MS * 1000);
}
int wc_redo(WcCost *c) {
    int now = 1;   /* (before there is enough to go by) */
    if (c->n[WC_COST_NEW] >= WC_COSTS && c->n[WC_COST_AGAIN] >= COST_SAMPLES && c->n[WC_COST_BACK] >= COST_SAMPLES) {
        const int64_t left = (int64_t)(c->goal ? c->goal : WC_AUTO_MS * 1000) - most_of(c, WC_COST_NEW) - most_of(c, WC_COST_BACK);
        const uint32_t each = most_of(c, WC_COST_AGAIN);
        const int64_t fit = left > 0 && each ? left / each : 0;
        now = fit > WC_GUESSES ? WC_GUESSES : (int)fit;
    } else if (!c->n[WC_COST_BACK]) c->told = 1;
    c->down = now < c->told ? c->down + 1 : 0;
    c->up = now > c->told ? c->up + 1 : 0;
    if (c->down >= COST_DOWN) c->told = now, c->down = 0;
    else if (c->up >= COST_UP) c->told++, c->up = 0;
    return c->told;
}

/* The ticks this PC runs before that one: what is left in hand of the delay it was sent with, more of ours there than of its
   here, and we run first */
/* A PC that does not guess, for one that does: it runs as far behind us as our inputs take to get there, and that is its
   player's choice. No delay of ours is for it, and we slow down for it only when it lags further than it has to (its player's
   presses would be late here) */
static int plain(const WcSync *s, int i) { return s->guesses && !s->peer[i].guesses && s->peer[i].heard; }
static int before(const WcSync *s, int i) {
    if (s->peer[i].spare == 255 || s->spare[i] == 255) return 0;
    if (plain(s, i)) return s->peer[i].spare - s->delay - 3;
    return ((int)s->peer[i].spare - s->peer[i].guesses - s->delay - ((int)s->spare[i] - s->guesses - (int)s->peer[i].delay)) / 2;
}
/* Auto's floor. A guessing PC told the fewest of our inputs it had in hand lately, its guesses counted: with our delay and the
   clocks' offset taken out, that is how deep it would have to go for our inputs at no delay. What it cannot run again beside
   a new tick is the delay it needs of us. Up after a couple of seconds of that (longer than one late datagram shows), down
   only after ten with less wanted, a step at a time, and time between for the numbers to be of the new delay */
enum { AUTO_SETTLE = 3 * SECOND, AUTO_UP = 2 * SECOND + 10, AUTO_DOWN = 10 * SECOND };
static void auto_floor(WcSync *s) {
    if (s->loads && s->next - s->loads < 2 * SECOND) s->moved = s->next;   /* (a load: its waits are not the connection's) */
    if (s->next - s->moved < AUTO_SETTLE) { s->want_up = s->want_down = 0; return; }
    int want = 0, seen = 0, depth = 0, redo = 0;
    for (int i = 0; i < WC_PLAYERS; i++) {
        const WcPeer *p = &s->peer[i];
        if (i == s->slot || !wc_active(s, i) || !p->guesses || p->spare == 255) continue;
        const int deep = (int)p->guesses - p->spare + 1 + s->delay + before(s, i);   /* (none in hand: that tick is guessed) */
        if (!seen || deep - p->redo > want) want = deep - p->redo, depth = deep, redo = p->redo;
        seen = 1;
    }
    if (!seen) { s->want_up = s->want_down = 0; return; }
    want = want < 0 ? 0 : want > WC_AUTO_MOST ? WC_AUTO_MOST : want;
    s->want_up = want > s->floor ? s->want_up + 1 : 0;
    s->want_down = want < s->floor ? s->want_down + 1 : 0;
    const int step = s->want_up >= AUTO_UP ? 1 : s->want_down >= AUTO_DOWN ? -1 : 0;
    if (!step) return;
    if (step < 0 && s->delay == s->floor) s->delay--;
    s->floor += step;
    if (s->delay < s->floor) s->delay = s->floor;
    s->depth = depth, s->depth_redo = redo, s->moved = s->changed = s->next, s->want_up = s->want_down = 0;
}
/* A spell without guesses (ours or another PC's) has the delay up for as long, and it came down only a step in ten seconds:
   when all guess again it goes back to the floor at once (if that is too little, it grows again as ever) */
static void after_spell(WcSync *s) {
    int all = s->guesses != 0;
    for (int i = 0; i < WC_PLAYERS; i++) {
        if (i == s->slot || !wc_active(s, i)) continue;
        if (!s->peer[i].heard) return;   /* (the session's start is no spell) */
        if (!s->peer[i].guesses) all = 0;
    }
    if (!all) s->unguessed = 1;
    else if (s->unguessed) {
        s->unguessed = 0, s->raised = 0, s->hasty = s->next + 10 * SECOND;   /* (the clocks come together again first) */
        if (s->delay > s->floor) s->delay = s->floor, s->changed = s->next;
    }
}
/* Our delay: longer when some PC ran short of our inputs, shorter after a while with some to spare everywhere. One that runs
   first is short of them whatever the delay: it is for that PC to slow down (wc_ahead), not for ours to lag */
static void adapt(WcSync *s) {
    int guessing = s->guesses;
    for (int i = 0; i < WC_PLAYERS; i++) if (i != s->slot && wc_active(s, i) && s->peer[i].guesses > guessing) guessing = s->peer[i].guesses;
    if (guessing && !s->fixed_delay) {   /* (while the game loads, all of them wait for what is really pressed) */
        const int loads = (s->loads && s->next - s->loads < SECOND / 2) || s->certain == WC_CERTAIN_SCENE;
        if (loads && (!s->raised || s->next - s->changed > 2 * SECOND)) {
            int more = 0;
            for (int i = 0; i < WC_PLAYERS; i++)
                if (i != s->slot && wc_active(s, i) && s->peer[i].spare != 255 && s->peer[i].guesses + 2 - s->peer[i].spare > more) more = s->peer[i].guesses + 2 - s->peer[i].spare;
            if (more > WC_DELAY_MAX - s->delay) more = WC_DELAY_MAX - s->delay;
            if (more > 0) s->delay += more, s->raised += more, s->changed = s->next;
        }
        if (loads) {
            /* A long confirmed scene is not a single loading spike. Once every peer has
               a stable reserve of actual inputs for several seconds, gradually take back
               the temporary delay without changing anyone's input history. */
            if (s->certain == WC_CERTAIN_SCENE && s->raised && s->delay > s->floor &&
                s->next - s->changed >= 3 * SECOND) {
                int spare = 255;
                for (int i = 0; i < WC_PLAYERS; i++) if (i != s->slot && wc_active(s, i)) {
                    if (s->peer[i].spare == 255) { spare = -1; break; }
                    const int available = (int)s->peer[i].spare - s->peer[i].guesses;
                    if (available < spare) spare = available;
                }
                if (spare >= 4 && spare < 255)
                    s->delay--, s->raised--, s->changed = s->next;
            }
            return;
        }
        if (s->raised) {
            int keep = s->delay - s->raised > s->floor ? s->delay - s->raised : s->floor;
            /* A Standard sender that just left a confirmed scene still feeds
               rollback peers. Its real measured reserve should not disappear
               at once, making their first corrections as deep as the link.
               Use the same offset and replay-budget calculation as Auto, then
               let normal adaptation remove any spare delay during gameplay.
               Rollback senders keep their existing immediate return. */
            if (s->automatic && !s->guesses) {
                for (int i = 0; i < WC_PLAYERS; i++) {
                    const WcPeer *p = &s->peer[i];
                    if (i == s->slot || !wc_active(s, i) || !p->guesses || p->spare == 255) continue;
                    const int need = (int)p->guesses - p->spare + 1 + s->delay + before(s, i) - p->redo;
                    if (need > keep) keep = need;
                }
            }
            s->delay = keep < s->delay ? keep : s->delay;
            s->raised = 0, s->changed = s->next;
        }
    }
    if (guessing) {
        for (int i = 0; i < WC_PLAYERS; i++) if (s->peer[i].guesses && s->peer[i].spare != 255) s->late[i] = s->delay + s->peer[i].guesses + 2 - s->peer[i].spare;
    } else if (!s->fixed_delay) {   /* (all of them stopped guessing: with no delay each would wait for each. As much as they lacked before) */
        int more = 0;
        for (int i = 0; i < WC_PLAYERS; i++) {
            if (i != s->slot && wc_active(s, i) && s->late[i] - s->delay > more) more = s->late[i] - s->delay;
            s->late[i] = 0;
        }
        if (more > WC_DELAY_MAX - s->delay) more = WC_DELAY_MAX - s->delay;
        if (more > 0) s->delay += more, s->raised += more, s->changed = s->next;
    }
    if (s->fixed_delay || s->next - s->changed < SECOND) return;
    int least = 255;
    for (int i = 0; i < WC_PLAYERS; i++)
        if (i != s->slot && wc_active(s, i) && !plain(s, i) && s->peer[i].spare < least) least = !s->peer[i].spare && s->guesses == s->peer[i].guesses && before(s, i) < -1 ? 1 : s->peer[i].spare;
    if (least == 0 && s->delay < WC_DELAY_MAX) s->delay++, s->changed = s->next;
    else if (least == 255 && s->guesses && s->delay > s->floor) s->delay--, s->changed = s->next;   /* (nobody it is for) */
    else if (least >= 3 && least < 255 && s->delay > s->floor && s->next - s->changed >= (least >= 5 || s->next < s->hasty ? SHORTER / 5 : SHORTER)) s->delay--, s->changed = s->next;
}

/* The game's thresholds for the left stick (read from its code): the angle's eight ways (edges at 22.5 + 45k degrees) and, in
   one mode, rounded to 15 degrees, so 24 slices with the axes and diagonals in the middle of one; the length (cut to 1) at 0.25,
   0.3, 0.45, 0.5 and 0.9; |x| past 0.65 and 0.7, |y| past 0.65, y below -0.7 and from -0.3 down */
uint32_t wc_stick_class(int x, int y) {
    const int64_t xx = (int64_t)x * x, yy = (int64_t)y * y, far = xx + yy, full = 32767LL * 32767;
    if (far * 16 < full) return 0;
    const int64_t cut = far > full ? far : full;   /* (the square of what x and y are divided by) */
    const int ax = x < 0 ? -x : x, ay = y < 0 ? -y : y;
    /* edges passed, from the x axis to the y axis (no reading in whole numbers is on one: their tangents are not fractions) */
    static const double tangent[3] = {0.13165249758739586, 0.41421356237309503, 0.76732698797896040};   /* 7.5, 22.5, 37.5 */
    int passed = 0;
    for (int i = 0; i < 3; i++) passed += (ay > ax * tangent[i]) + (ax < ay * tangent[i]);
    const int half = x < 0 ? 12 - passed : passed;
    const uint32_t slice = (uint32_t)(y < 0 ? 24 - half : half) % 24;
    const uint32_t band = (uint32_t)(1 + (far * 100 >= 9 * full) + (far * 400 >= 81 * full) + (far * 4 >= full) + (far * 100 >= 81 * full));
    const uint32_t past = (uint32_t)(400 * xx > 169 * cut) | (uint32_t)(400 * xx > 196 * cut) << 1 | (uint32_t)(400 * yy > 169 * cut) << 2 |
                          (uint32_t)(y < 0 && 400 * yy > 196 * cut) << 3 | (uint32_t)(y < 0 && 400 * yy >= 36 * cut) << 4;
    return slice | band << 5 | past << 8;
}
/* (the left stick only: the player's input never reads the right one, which the mouse or the gyro may drive) */
void wc_steady(WcSticks *s, WcInput *in) {
    const int x = in->stick[0], y = in->stick[1], dx = x - s->held[0], dy = y - s->held[1];
    if (!dx && !dy) return;
    const uint32_t class = wc_stick_class(x, y);
    const int far = 100 * (dx < 0 ? -dx : dx) > WC_STICK_NEAR * 32767 || 100 * (dy < 0 ? -dy : dy) > WC_STICK_NEAR * 32767;
    const int edge = class != wc_stick_class(s->held[0], s->held[1]);
    if (!class) {   /* the centre is one value */
        if (s->held[0] || s->held[1]) s->taken++;
        else s->kept++;
        s->held[0] = s->held[1] = 0;
    } else if (far || edge) {
        s->held[0] = (int16_t)x, s->held[1] = (int16_t)y;
        s->taken++, s->edges += !far;
    } else {
        s->kept++;
    }
    in->stick[0] = s->held[0], in->stick[1] = s->held[1];
}

/* A stick as far as a hint is worth sending: centred, half or full, and which of eight ways */
static uint32_t stick_zone(int x, int y) {
    const int64_t far = (int64_t)x * x + (int64_t)y * y;
    if (far < 8000LL * 8000) return 0;
    const int ax = x < 0 ? -x : x, ay = y < 0 ? -y : y;
    const int h = ax * 5 > ay * 2 ? x > 0 ? 1 : 2 : 0, v = ay * 5 > ax * 2 ? y > 0 ? 1 : 2 : 0;
    return (far < 24000LL * 24000 ? 1u : 2u) << 4 | (uint32_t)(h << 2 | v);
}
int wc_poll(WcSync *s, const WcInput *now) {
    s->live = *now;
    s->decided |= now->buttons ^ s->committed;
    const uint32_t next = s->committed ^ s->decided;
    const uint32_t zone = stick_zone(now->stick[0], now->stick[1]) << 8 | stick_zone(now->stick[2], now->stick[3]);
    if (next == s->told[0] && now->buttons == s->told[1] && zone == s->told_zone) return 0;
    s->told[0] = next, s->told[1] = now->buttons, s->told_zone = zone;
    return 1;
}
/* This reading says nothing the last one committed did not: no button pressed or let go since, no stick moved further than a hint
   would be sent for */
static int nothing_new(const WcSync *s, const WcInput *in) {
    const WcInput *last = &AT(s->log[s->slot], s->have[s->slot] - 1);
    const uint32_t since = s->early ? s->decided : s->pressed & ~last->buttons;
    return !since && in->buttons == last->buttons && stick_zone(in->stick[0], in->stick[1]) == stick_zone(last->stick[0], last->stick[1])
           && stick_zone(in->stick[2], in->stick[3]) == stick_zone(last->stick[2], last->stick[3])
           && wc_stick_class(in->stick[0], in->stick[1]) == wc_stick_class(last->stick[0], last->stick[1])
           && wc_stick_class(in->stick[2], in->stick[3]) == wc_stick_class(last->stick[2], last->stick[3]);
}
void wc_input(WcSync *s, const WcInput *in) {
    if (s->early) wc_poll(s, in);
    if (!s->fixed_delay) after_spell(s);
    if (s->automatic && !s->fixed_delay) auto_floor(s);
    adapt(s);
    if (!s->early) s->pressed |= in->buttons;
    /* A shorter delay means a tick whose reading is not committed. It is left out one at a time, and only where the reading says
       nothing new, or a release and a press made while the old ones ran out would be one press. Until then as long as before */
    if (s->delay >= s->held) s->held = s->delay;
    else if (s->have[s->slot] <= s->next + (uint32_t)s->held && nothing_new(s, in)) s->held--, s->pressed = 0;
    int first = 1;
    for (uint32_t *have = &s->have[s->slot]; *have < s->next + (uint32_t)s->held + 1; ++*have) {
        WcInput v = *in;
        if (!s->early) {   /* (only a button the last tick did not have: one held through a wait must not hide its own release) */
            v.buttons |= s->pressed & ~AT(s->log[s->slot], *have - 1).buttons, s->pressed = 0;
        } else {
            if (first) v.buttons = s->committed ^ s->decided, first = 0;   /* (the others, if the delay grew: as it is now) */
            s->committed = v.buttons, s->decided = in->buttons ^ v.buttons;   /* (what changed since is for the one after) */
        }
        AT(s->log[s->slot], *have) = v;
    }
}
unsigned wc_write_early(WcSync *s, int to, uint8_t *out, unsigned cap) {
    if (!s->early || cap < WC_EARLY_SIZE || to == s->slot || !member(s, to) || (s->frozen >> to & 1)) return 0;
    uint8_t *p = out;
    put(&p, 'W', 1), put(&p, 'E', 1), put(&p, WC_VERSION, 1), put(&p, s->session, 4), put(&p, s->have[s->slot], 4), put(&p, ++s->seq, 2);
    put(&p, s->committed ^ s->decided, 4), put(&p, s->live.buttons, 4);
    for (int i = 0; i < 4; i++) put(&p, (uint16_t)s->live.stick[i], 2);
    return (unsigned)(p - out);
}
/* (from that player itself: the datagram names nobody else) */
static int read_early(WcSync *s, int from, const uint8_t *data, unsigned size) {
    In in = {data + 2, data + size, 0};
    if (!s->early || size != WC_EARLY_SIZE || get(&in, 1) != WC_VERSION || get(&in, 4) != s->session) return 0;
    WcHint h = {.valid = 1};
    h.tick = get(&in, 4), h.seq = (uint16_t)get(&in, 2), h.buttons = get(&in, 4), h.held = get(&in, 4);
    for (int i = 0; i < 4; i++) h.stick[i] = (int16_t)get(&in, 2);
    if (in.bad || h.tick < s->have[from] || h.tick - s->have[from] >= WC_HISTORY / 2) return 0;
    const WcHint *had = &s->hint[from];
    if (had->valid && (h.tick < had->tick || (h.tick == had->tick && (int16_t)(h.seq - had->seq) <= 0))) return 0;
    s->hint[from] = h;
    return 1;
}

uint32_t wc_wrong(WcSync *s);
static int in_hand(const WcSync *s, int i) { return (int)(s->have[i] - s->next) + (i == s->slot ? 0 : s->guesses); }
static int lacks(const WcSync *s, int i) { return in_hand(s, i) <= (s->certain && i != s->slot ? s->guesses : 0); }
void wc_certain(WcSync *s, int on) {
    /* Standard already waits for actual inputs, but its rollback peers also
       need a temporary delay in confirmed scenes. Keep the scene reason on
       every peer; lacks() still permits no guesses when guesses is zero. */
    s->certain = s->guesses || on == WC_CERTAIN_SCENE ? on : WC_CERTAIN_NONE;
    if (on == WC_CERTAIN_LOAD) s->loads = s->next;   /* wc_input/adapt run on this tick, before wc_tick increments next */
}
int wc_guess(WcSync *s, int guesses) {
    if (guesses == s->guesses) return 1;
    const uint32_t at = s->at;
    if (wc_wrong(s) != WC_NEVER) { s->at = at; return 0; }   /* (left for the caller's own wc_wrong to find: it tells of each once) */
    if (!guesses && s->sure != s->next) return 0;
    s->guesses = guesses, s->certain = 0, s->window = 0, s->changed = s->next;
    for (int i = 0; i < WC_PLAYERS; i++) s->least[i] = s->spare[i] = 255;   /* (counted with the guesses there were) */
    return 1;
}
/* One who left counts until all it sent is here: the ticks before its last were guessed, and running on without a bound would
   put them further back than there are copies */
static int counts(const WcSync *s, int i) { return wc_active(s, i) || (member(s, i) && s->have[i] < s->drop_at[i]); }
int wc_short(const WcSync *s) {
    for (int i = 0; i < WC_PLAYERS; i++)
        if (counts(s, i) && lacks(s, i)) return i;
    return -1;
}
/* A tick's controllers as far as they are known: 1 when all of them are, else some are held as they were last */
static int frame_of(const WcSync *s, uint32_t tick, WcFrame *out) {
    int known = 1;
    memset(out, 0, sizeof *out);
    for (int i = 0; i < WC_PLAYERS; i++) {
        if (!member(s, i) || tick >= s->drop_at[i]) continue;
        out->active |= (uint8_t)(1u << i);
        if (tick < s->have[i]) out->in[i] = AT(s->log[i], tick);
        else {
            known = 0;
            if (s->have[i]) out->in[i] = AT(s->log[i], s->have[i] - 1);
            /* (a hint still counts for what is held once its own tick is final, or a short press is corrected twice; that
               tick's final sticks are newer than the hint's) */
            const WcHint *h = &s->hint[i];
            if (i != s->slot && h->valid && h->tick + 1 >= s->have[i] && tick >= h->tick) {
                out->in[i].buttons = tick == h->tick ? h->buttons : h->held;
                if (h->tick >= s->have[i]) memcpy(out->in[i].stick, h->stick, sizeof h->stick);
            }
        }
    }
    return known;
}
static int frame_same(const WcFrame *a, const WcFrame *b) {
    if (a->active != b->active) return 0;
    for (int i = 0; i < WC_PLAYERS; i++) if (!same(&a->in[i], &b->in[i])) return 0;
    return 1;
}
static void compare(WcSync *s, int slot, uint32_t tick, uint32_t sum) {
    const WcCheck *mine = &AT(s->checks, tick);
    if (tick >= s->sure) s->theirs[slot][tick % WC_CHECKS] = (WcCheck){tick, sum};   /* (looked at once the tick is sure here) */
    else if (mine->tick == tick && mine->sum != sum && (s->desync_slot < 0 || tick < s->desync_tick)) {
        s->desync_tick = tick; s->desync_slot = slot;
        s->desync_local = mine->sum; s->desync_remote = sum;
    }
}
uint32_t wc_wrong(WcSync *s) {
    int sure = 1;
    for (uint32_t t = s->sure; t < s->at; t++) {
        WcFrame now;
        sure &= frame_of(s, t, &now);
        if (!frame_same(&now, &AT(s->ran, t))) return s->at = t;
        if (!sure) continue;
        s->sure = t + 1;
        for (int i = 0; i < WC_PLAYERS; i++)
            if (s->theirs[i][t % WC_CHECKS].tick == t) compare(s, i, t, s->theirs[i][t % WC_CHECKS].sum);
    }
    return WC_NEVER;
}
int wc_again(WcSync *s, WcFrame *out) {
    if (s->at == s->next) return 0;
    frame_of(s, s->at, out);
    AT(s->ran, s->at) = *out;
    AT(s->checks, s->at).tick = WC_NEVER;   /* (its check from a run with a wrong guess: not to be compared or sent once it is sure) */
    s->at++;
    return 1;
}
int wc_preview(const WcSync *s, WcFrame *out) {
    frame_of(s, s->next, out);
    if (s->early && (out->active >> s->slot & 1) && s->have[s->slot] == s->next) {
        out->in[s->slot] = s->live;
        out->in[s->slot].buttons = s->committed ^ s->decided;
    }
    return !frame_same(out, &AT(s->ran, s->next - 1));
}
int wc_tick(WcSync *s, WcFrame *out) {
    int short_of = 0;
    for (int i = 0; i < WC_PLAYERS; i++) {
        if (counts(s, i)) short_of |= lacks(s, i);
        if (!wc_active(s, i)) continue;
        const int hand = in_hand(s, i);
        if (hand < s->least[i]) s->least[i] = hand < 0 ? 0 : (uint8_t)hand;
        s->peer[i].silent++;
    }
    if (++s->window % SECOND == 0) for (int i = 0; i < WC_PLAYERS; i++) s->spare[i] = s->least[i], s->least[i] = 255;
    if (short_of) { s->waits++; return WC_WAIT; }
    s->next++;
    wc_again(s, out);
    if (!s->guesses) wc_wrong(s);   /* (all of it is known: sure) */
    return WC_OK;
}

void wc_check(WcSync *s, uint32_t tick, uint32_t sum) {
    AT(s->checks, tick) = (WcCheck){tick, sum};
    if (tick >= s->sure) return;
    for (int i = 0; i < WC_PLAYERS; i++)
        if (s->theirs[i][tick % WC_CHECKS].tick == tick) compare(s, i, tick, s->theirs[i][tick % WC_CHECKS].sum);
}

/* A drop is settled once every PC that stays has stopped taking that player's inputs and the host has all that any of them has:
   the player's last tick is the last input anyone got */
static void settle(WcSync *s) {
    if (s->slot) return;
    for (int p = 1; p < WC_PLAYERS; p++) {
        if (!(s->frozen >> p & 1) || s->drop_at[p] != WC_NEVER) continue;
        uint32_t last = s->have[p];
        int all = 1;
        for (int q = 1; q < WC_PLAYERS; q++) {
            if (q == p || !member(s, q) || (s->frozen >> q & 1)) continue;
            all &= s->peer[q].frozen >> p & 1;
            if (s->peer[q].have[p] > last) last = s->peer[q].have[p];
        }
        if (all && s->have[p] == last) s->drop_at[p] = last;
    }
}
void wc_drop(WcSync *s, int slot) {
    if (s->slot || slot < 1 || !member(s, slot)) return;
    s->frozen |= (uint8_t)(1u << slot);
    settle(s);
}

int wc_ahead(const WcSync *s) {
    int most = 0, n = 0;
    for (int i = 0; i < WC_PLAYERS; i++) {
        if (i == s->slot || !wc_active(s, i)) continue;
        const int d = before(s, i);
        if (!n++ || d > most) most = d;
    }
    return most;
}

unsigned wc_write(WcSync *s, int to, uint8_t *out, unsigned cap) {
    if (cap < WC_PACKET_MAX || to == s->slot || !member(s, to) || (s->frozen >> to & 1)) return 0;
    uint8_t *p = out;
    WcPeer *peer = &s->peer[to];
    put(&p, 'W', 1), put(&p, 'C', 1), put(&p, WC_VERSION, 1), put(&p, s->frozen, 1), put(&p, s->session, 4), put(&p, s->next, 4);
    for (int i = 0; i < WC_PLAYERS; i++) put(&p, s->have[i], 4), put(&p, s->drop_at[i], 4);
    put(&p, s->spare[to] < s->least[to] ? s->spare[to] : s->least[to], 1), put(&p, (uint32_t)s->guesses, 1), put(&p, (uint32_t)s->redo, 1);
    uint8_t *count = p++;
    *count = 0;
    for (uint32_t t = s->sure > CHECKS ? s->sure - CHECKS : 0; t < s->sure; t++)
        if (AT(s->checks, t).tick == t) put(&p, t, 4), put(&p, AT(s->checks, t).sum, 4), ++*count;
    for (int k = 0; k < WC_PLAYERS; k++) {
        const int who = (s->slot + k) % WC_PLAYERS;   /* (our own first) */
        if (who == to || !member(s, who)) continue;
        uint32_t t = peer->have[who];
        if (t >= s->have[who]) { peer->lacks[who] = 0; continue; }
        if (s->have[who] - t > WC_HISTORY) continue;
        if (who != s->slot && peer->lacks[who] < RELAY) { peer->lacks[who]++; continue; }
        if (p + 6 + 1 + INPUT_SIZE > out + WC_PACKET_MAX) break;
        put(&p, (uint32_t)who, 1), put(&p, t, 4);
        uint8_t *n = p++;
        *n = 0;
        WcInput before = {0};
        for (; t < s->have[who] && *n < 255 && p + 1 + INPUT_SIZE <= out + WC_PACKET_MAX; t++, ++*n) {
            const WcInput *in = &AT(s->log[who], t);
            const int full = !same(in, &before);
            put(&p, (uint32_t)full, 1);
            if (full) {
                put(&p, in->buttons, 4);
                for (int i = 0; i < 4; i++) put(&p, (uint16_t)in->stick[i], 2);
            }
            before = *in;
        }
    }
    return (unsigned)(p - out);
}

int wc_read(WcSync *s, int from, const uint8_t *data, unsigned size) {
    In in = {data, data + size, 0};
    if (from == s->slot || !member(s, from) || (s->frozen >> from & 1) || size > WC_PACKET_MAX) return 0;
    if (size > 2 && data[0] == 'W' && data[1] == 'E') return read_early(s, from, data, size);
    if (get(&in, 1) != 'W' || get(&in, 1) != 'C' || get(&in, 1) != WC_VERSION) return 0;
    WcPeer v = s->peer[from];
    uint32_t drop[WC_PLAYERS];
    v.frozen = (uint8_t)get(&in, 1);
    if (get(&in, 4) != s->session) return 0;
    v.ran = get(&in, 4);
    for (int i = 0; i < WC_PLAYERS; i++) v.have[i] = get(&in, 4), drop[i] = get(&in, 4);
    v.spare = (uint8_t)get(&in, 1), v.guesses = (uint8_t)get(&in, 1), v.redo = (uint8_t)get(&in, 1);
    const uint32_t checks = get(&in, 1);
    WcCheck check[CHECKS];
    if (in.bad || checks > CHECKS || v.guesses > WC_GUESSES_MAX || v.redo > WC_GUESSES || v.have[s->slot] > s->have[s->slot]) return 0;
    for (uint32_t i = 0; i < checks; i++) check[i].tick = get(&in, 4), check[i].sum = get(&in, 4);
    if (in.bad) return 0;
    /* (the inputs are checked to the end before any is taken: nothing comes from a malformed datagram) */
    for (int take = 0; take < 2; take++) {
        In at = in;
        while (at.p < at.end) {
            const uint32_t who = get(&at, 1), first = get(&at, 4), n = get(&at, 1);
            if (at.bad || !member(s, (int)who) || (int)who == s->slot) return 0;
            /* (another player's inputs only from the host, and to the host only of a player it does not hear: no guest can
               play as another) */
            const int take_it = (int)who == from || !from || (!s->slot && ((s->frozen >> who & 1) || s->peer[who].silent > SECOND / 2));
            WcInput got = {0};
            for (uint32_t k = 0; k < n; k++) {
                const uint32_t full = get(&at, 1);
                if (full > 1) return 0;
                if (full) {
                    got.buttons = get(&at, 4);
                    for (int i = 0; i < 4; i++) got.stick[i] = (int16_t)get(&at, 2);
                }
                if (at.bad) return 0;
                if (take && take_it && first + k == s->have[who] && s->have[who] < s->drop_at[who] && (int)(s->have[who] - s->next) < WC_HISTORY / 2)
                    AT(s->log[who], s->have[who]) = got, s->have[who]++;
            }
        }
    }
    for (int i = 0; i < WC_PLAYERS; i++) if (v.have[i] < s->peer[from].have[i]) v.have[i] = s->peer[from].have[i];   /* (an older datagram) */
    v.delay = v.have[from] > v.ran ? (uint8_t)(v.have[from] - v.ran - 1 > WC_DELAY_MAX ? WC_DELAY_MAX : v.have[from] - v.ran - 1) : 0;
    if (v.ran < s->peer[from].ran) v.ran = s->peer[from].ran, v.spare = s->peer[from].spare, v.guesses = s->peer[from].guesses, v.redo = s->peer[from].redo, v.delay = s->peer[from].delay;
    v.frozen |= s->peer[from].frozen;
    v.silent = 0, v.heard = 1;
    s->peer[from] = v;
    if (from == 0) {   /* (the host's word on who is gone) */
        s->frozen |= v.frozen & (uint8_t)~(1u << s->slot);
        for (int i = 1; i < WC_PLAYERS; i++)
            if (i != s->slot && drop[i] != WC_NEVER && s->drop_at[i] == WC_NEVER && drop[i] >= s->sure) s->drop_at[i] = drop[i];
    }
    for (uint32_t i = 0; i < checks; i++) compare(s, from, check[i].tick, check[i].sum);
    settle(s);
    return 1;
}
