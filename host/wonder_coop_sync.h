/* (Wondershot) Online couch co-op's tick stream. Every PC runs the game's own local co-op on the same ticks; this module makes
   sure each tick has the same controllers on all of them. Each PC labels its player's input with the tick it is for, a few
   ticks ahead, and sends it straight to every other PC; a tick runs once every player's input for it is there, or, for a PC that can go back (`guesses`), at
   once: with what the others pressed last, and again from the first tick that proves wrong. Inputs are sent
   again until acknowledged, so a lost, repeated or reordered datagram changes nothing, and each player's own delay follows its
   connection. The host (slot 0) alone decides that a player is gone, and from which tick, after asking the others what they
   have of that player: nobody can have run a tick with an input the rest never get.
   No game, socket or clock in here: tests/test_wonder_coop_sync.py runs it over a simulated bad network. */
#ifndef WONDER_COOP_SYNC_H
#define WONDER_COOP_SYNC_H
#include <stdint.h>

enum { WC_PLAYERS = 4, WC_VERSION = 2, WC_PACKET_MAX = 1100, WC_HISTORY = 256, WC_DELAY_MIN = 0, WC_DELAY_MAX = 15, WC_GUESSES_MAX = 12, WC_GUESSES = 8 /* a session's */, WC_CHECKS = 16 };
#define WC_NEVER UINT32_MAX
typedef struct WcInput { uint32_t buttons; int16_t stick[4]; } WcInput;
typedef struct WcFrame { WcInput in[WC_PLAYERS]; uint8_t active; } WcFrame;
typedef struct WcCheck { uint32_t tick, sum; } WcCheck;
enum { WC_OK, WC_WAIT };   /* wc_tick: run it; not yet */

typedef struct WcPeer {
    uint32_t have[WC_PLAYERS];  /* what it has of each player: ticks below this */
    uint8_t lacks[WC_PLAYERS];  /* datagrams sent to it since it last got something new of a player it is behind on */
    uint32_t ran;               /* the next tick it runs */
    uint8_t delay;              /* its player's: how far its inputs go beyond that */
    uint8_t frozen;             /* players it takes nothing more from */
    uint8_t spare;              /* the fewest of our inputs it had in hand lately, its guesses counted */
    uint8_t guesses;            /* how many ticks it runs without them (0: its player chose to wait for them) */
    uint8_t heard;
    uint32_t silent;            /* our ticks (or waits) since it was heard */
} WcPeer;
typedef struct WcSync {
    uint32_t session;
    int slot;
    uint8_t members;                /* everyone who started */
    uint32_t next;                  /* the next tick to run here */
    uint32_t sure;                  /* every tick below this ran with what was really pressed */
    uint32_t at;                    /* the tick to run again next (`next`: none) */
    int guesses;                    /* the most ticks run beyond the inputs that are here (0: none) */
    int certain;                    /* the next tick runs only with all of its inputs (wc_certain) */
    uint32_t loads;                 /* the last tick that was so, + 1 */
    int raised;                     /* how much our delay is up for that */
    int late[WC_PLAYERS];           /* the delay they would have needed with no guesses, while there were any */
    WcFrame ran[WC_HISTORY];        /* what each tick was run with */
    WcInput log[WC_PLAYERS][WC_HISTORY];
    uint32_t have[WC_PLAYERS];
    uint32_t drop_at[WC_PLAYERS];   /* gone from this tick on */
    uint8_t frozen;                 /* players being dropped (the host's word) */
    WcPeer peer[WC_PLAYERS];
    WcCheck checks[WC_HISTORY], theirs[WC_PLAYERS][WC_CHECKS];   /* (theirs: until the tick is sure here) */
    int delay;                      /* our player's: ticks between the press and its effect */
    int fixed_delay;                /* nonzero: not adapted */
    uint32_t pressed;               /* presses not in a tick yet */
    uint8_t least[WC_PLAYERS], spare[WC_PLAYERS];   /* the fewest inputs in hand: this second's so far, the last one's */
    uint32_t window, changed;
    uint32_t desync_tick;           /* the first tick whose state differed from desync_slot's (desync_slot -1: none) */
    int desync_slot;
    uint32_t waits;                 /* for the log */
} WcSync;

void wc_start(WcSync *s, uint32_t session, int slot, uint8_t members, uint32_t first_tick, int delay);
/* The local controller now: once before every wc_tick, also while waiting (a press is never lost) */
void wc_input(WcSync *s, const WcInput *in);
/* A PC that guesses: whether the next tick may be a guess. When none may be (the game loads, on every PC at the same tick),
   each of them would wait for the others' inputs tick by tick: those are sent further ahead for as long */
void wc_certain(WcSync *s, int on);
/* From the next tick on that many ticks are guessed. To none only once nothing that ran is a guess any more (wc_certain(s, 2)
   for a tick brings that about: 1 also has every PC wait, for a load): 1 when it is so */
int wc_guess(WcSync *s, int guesses);
int wc_short(const WcSync *s);                         /* a player whose input for the next tick is waited for, -1: none */
int wc_tick(WcSync *s, WcFrame *out);                    /* WC_OK: out is the next tick's, which counts as run */
void wc_check(WcSync *s, uint32_t tick, uint32_t sum);   /* the state after a tick */
void wc_drop(WcSync *s, int slot);                       /* host: this player is gone */
/* A PC that guesses, before each wc_tick: the first tick run with something else than what is known by now (WC_NEVER: none).
   It is run again from there with wc_again's controllers (1: one more tick; 0: up to the present) */
uint32_t wc_wrong(WcSync *s);
int wc_again(WcSync *s, WcFrame *out);
int wc_active(const WcSync *s, int slot);                /* plays the next tick */
unsigned wc_write(WcSync *s, int to, uint8_t *out, unsigned cap);     /* a datagram for that PC (0: none) */
int wc_read(WcSync *s, int from, const uint8_t *data, unsigned size); /* 1: taken; 0: not ours or malformed */
int wc_ahead(const WcSync *s);   /* ticks this PC runs before the others (above 0: run a little slower) */
#endif
