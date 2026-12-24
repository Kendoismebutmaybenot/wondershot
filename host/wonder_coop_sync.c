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
/* Our delay: longer when some PC ran short of our inputs, shorter after a while with some to spare everywhere. One that runs
   first is short of them whatever the delay: it is for that PC to slow down (wc_ahead), not for ours to lag */
static void adapt(WcSync *s) {
    int guessing = s->guesses;
    for (int i = 0; i < WC_PLAYERS; i++) if (i != s->slot && wc_active(s, i) && s->peer[i].guesses > guessing) guessing = s->peer[i].guesses;
    if (guessing && !s->fixed_delay) {   /* (while the game loads, all of them wait for what is really pressed) */
        const int loads = s->loads && s->next - s->loads < SECOND / 2;
        if (loads && (!s->raised || s->next - s->changed > 2 * SECOND)) {
            int more = 0;
            for (int i = 0; i < WC_PLAYERS; i++)
                if (i != s->slot && wc_active(s, i) && s->peer[i].spare != 255 && s->peer[i].guesses + 2 - s->peer[i].spare > more) more = s->peer[i].guesses + 2 - s->peer[i].spare;
            if (more > WC_DELAY_MAX - s->delay) more = WC_DELAY_MAX - s->delay;
            if (more > 0) s->delay += more, s->raised += more, s->changed = s->next;
        }
        if (loads) return;
        if (s->raised) s->delay = s->delay > s->raised ? s->delay - s->raised : 0, s->raised = 0, s->changed = s->next;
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
    else if (least == 255 && s->guesses && s->delay) s->delay--, s->changed = s->next;   /* (nobody it is for) */
    else if (least >= 3 && least < 255 && s->delay > WC_DELAY_MIN && s->next - s->changed >= (least >= 5 ? SHORTER / 5 : SHORTER)) s->delay--, s->changed = s->next;
}

void wc_input(WcSync *s, const WcInput *in) {
    adapt(s);
    s->pressed |= in->buttons;
    for (uint32_t *have = &s->have[s->slot]; *have < s->next + (uint32_t)s->delay + 1; ++*have) {
        WcInput v = *in;
        v.buttons |= s->pressed, s->pressed = 0;
        AT(s->log[s->slot], *have) = v;
    }
}

uint32_t wc_wrong(WcSync *s);
static int in_hand(const WcSync *s, int i) { return (int)(s->have[i] - s->next) + (i == s->slot ? 0 : s->guesses); }
static int lacks(const WcSync *s, int i) { return in_hand(s, i) <= (s->certain && i != s->slot ? s->guesses : 0); }
void wc_certain(WcSync *s, int on) {
    s->certain = on && s->guesses;
    if (on == 1) s->loads = s->next + 1;
}
int wc_guess(WcSync *s, int guesses) {
    if (guesses == s->guesses) return 1;
    if (wc_wrong(s) != WC_NEVER || (!guesses && s->sure != s->next)) return 0;
    s->guesses = guesses, s->certain = 0, s->window = 0, s->changed = s->next;
    for (int i = 0; i < WC_PLAYERS; i++) s->least[i] = s->spare[i] = 255;   /* (counted with the guesses there were) */
    return 1;
}
int wc_short(const WcSync *s) {
    for (int i = 0; i < WC_PLAYERS; i++)
        if (wc_active(s, i) && lacks(s, i)) return i;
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
    else if (mine->tick == tick && mine->sum != sum && (s->desync_slot < 0 || tick < s->desync_tick)) s->desync_tick = tick, s->desync_slot = slot;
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
    s->at++;
    return 1;
}
int wc_tick(WcSync *s, WcFrame *out) {
    int short_of = 0;
    for (int i = 0; i < WC_PLAYERS; i++) {
        if (!wc_active(s, i)) continue;
        const int hand = in_hand(s, i);
        if (hand < s->least[i]) s->least[i] = hand < 0 ? 0 : (uint8_t)hand;
        s->peer[i].silent++;
        short_of |= lacks(s, i);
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
    put(&p, s->spare[to] < s->least[to] ? s->spare[to] : s->least[to], 1), put(&p, (uint32_t)s->guesses, 1);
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
    if (get(&in, 1) != 'W' || get(&in, 1) != 'C' || get(&in, 1) != WC_VERSION) return 0;
    WcPeer v = s->peer[from];
    uint32_t drop[WC_PLAYERS];
    v.frozen = (uint8_t)get(&in, 1);
    if (get(&in, 4) != s->session) return 0;
    v.ran = get(&in, 4);
    for (int i = 0; i < WC_PLAYERS; i++) v.have[i] = get(&in, 4), drop[i] = get(&in, 4);
    v.spare = (uint8_t)get(&in, 1), v.guesses = (uint8_t)get(&in, 1);
    const uint32_t checks = get(&in, 1);
    WcCheck check[CHECKS];
    if (in.bad || checks > CHECKS || v.guesses > WC_GUESSES_MAX || v.have[s->slot] > s->have[s->slot]) return 0;
    for (uint32_t i = 0; i < checks; i++) check[i].tick = get(&in, 4), check[i].sum = get(&in, 4);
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
    if (v.ran < s->peer[from].ran) v.ran = s->peer[from].ran, v.spare = s->peer[from].spare, v.guesses = s->peer[from].guesses, v.delay = s->peer[from].delay;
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
