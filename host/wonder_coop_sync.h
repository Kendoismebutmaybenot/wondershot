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

enum { WC_PLAYERS = 4, WC_VERSION = 3, WC_PACKET_MAX = 1100, WC_HISTORY = 256, WC_DELAY_MIN = 0, WC_DELAY_MAX = 15, WC_GUESSES_MAX = 12, WC_GUESSES = 8 /* a session's */, WC_FLOOR_MAX = 4, WC_CHECKS = 16, WC_EARLY_SIZE = 29, WC_DELAY_AUTO = 255, WC_AUTO_MOST = 3 /* (Standard starts there) */, WC_AUTO_MS = 25 /* (a correction and its new tick in this: nine of ten) */ };
#define WC_NEVER UINT32_MAX
typedef struct WcInput { uint32_t buttons; int16_t stick[4]; } WcInput;
typedef struct WcFrame { WcInput in[WC_PLAYERS]; uint8_t active; } WcFrame;
typedef struct WcCheck { uint32_t tick, sum; } WcCheck;
enum { WC_OK, WC_WAIT };   /* wc_tick: run it; not yet */

/* A real stick trembles, and each unit of it was a wrong guess on the other PCs. This PC's player's own left stick, before it
   gets its tick: the value held so far is given again while the game could not tell the two apart, else the new one as it is */
typedef struct WcSticks {
    int16_t held[2];
    uint32_t kept, taken, edges;   /* readings of a stick that differed: held on to, taken; taken only for a class's edge */
} WcSticks;
enum { WC_STICK_NEAR = 8 };       /* hundredths of full: further than this in x or y is always taken */
uint32_t wc_stick_class(int x, int y);        /* all that the game's thresholds tell apart; 0: the centre */
void wc_steady(WcSticks *s, WcInput *in);

/* What a player pressed, told before the tick's input is final. It only changes what is guessed for that player: what a
   tick finally runs with is the inputs in `log`, so a lost, late or repeated hint can never make two PCs differ */
typedef struct WcHint {
    uint32_t tick, buttons, held;   /* for that tick; held: for the ticks after it */
    uint16_t seq;                   /* newer hints for the same tick (wraps) */
    uint8_t valid;
    int16_t stick[4];
} WcHint;

typedef struct WcPeer {
    uint32_t have[WC_PLAYERS];  /* what it has of each player: ticks below this */
    uint8_t lacks[WC_PLAYERS];  /* datagrams sent to it since it last got something new of a player it is behind on */
    uint32_t ran;               /* the next tick it runs */
    uint8_t delay;              /* its player's: how far its inputs go beyond that */
    uint8_t frozen;             /* players it takes nothing more from */
    uint8_t spare;              /* the fewest of our inputs it had in hand lately, its guesses counted */
    uint8_t guesses;            /* how many ticks it runs without them (0: its player chose to wait for them) */
    uint8_t heard;
    uint8_t redo;               /* how many ticks it can run again beside a new one, within WC_AUTO_MS */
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
    int certain;                    /* WC_CERTAIN_*: the next tick runs only with all its inputs */
    uint32_t loads;                 /* the last tick that was so (first production tick is 1) */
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
    int floor;                      /* the delay is never under this: the room's setting (wc_floor) */
    int held;                       /* the delay in force: `delay`, or still more while this player's controls change (wc_input) */
    int automatic;                  /* `floor` is our own, moved as we play (wc_auto) */
    int redo;                       /* what we tell the others (wc_redo) */
    int want_up, want_down;         /* ticks in a row that more, or less, was wanted */
    uint32_t moved;                 /* the tick `floor` was last moved, or a load seen */
    int depth, depth_redo;          /* what the last wish for a delay came from, for the log */
    uint8_t unguessed;              /* somebody ran without guesses, us counted */
    uint32_t hasty;                 /* up to this tick the delay comes down soon: a spell has just ended */
    uint32_t pressed;               /* presses not in a tick yet */
    /* (early) the latch: per button, the first change after the last tick's input decides it for the next one, and is final
       for it. After the idea of Vanilla Deluxe's core/net/latch.h (MIT) */
    int early;                      /* wc_poll's readings are latched and hints are told and taken */
    uint32_t committed;             /* the buttons of our last tick's input */
    uint32_t decided;               /* those that differ from it in the next one */
    WcInput live;                   /* the newest reading */
    uint32_t told[2];               /* what wc_poll last said changed: the next tick's buttons, those held after it */
    uint32_t told_zone;
    uint16_t seq;
    WcHint hint[WC_PLAYERS];
    uint8_t least[WC_PLAYERS], spare[WC_PLAYERS];   /* the fewest inputs in hand: this second's so far, the last one's */
    uint32_t window, changed;
    uint32_t desync_tick;           /* the first tick whose state differed from desync_slot's (desync_slot -1: none) */
    int desync_slot;
    uint32_t desync_local, desync_remote;  /* checksums at the first confirmed mismatch; diagnostics only */
    uint32_t waits;                 /* for the log */
} WcSync;

void wc_start(WcSync *s, uint32_t session, int slot, uint8_t members, uint32_t first_tick, int delay);
/* The room's input delay, 0 to WC_FLOOR_MAX ticks, after wc_start and before the first input: every PC the same */
void wc_floor(WcSync *s, int floor);
/* The room's Auto, in wc_floor's place: each PC's floor is its own, moved as it plays to the least delay at which the others'
   go backs for its player fit in WC_AUTO_MS (their `redo`). It is only about its own inputs: nothing to agree on */
void wc_auto(WcSync *s);
/* A PC's `redo`: what it measured, smoothed and held back so that it does not flap. All in microseconds */
enum { WC_COSTS = 64 };
typedef struct WcCost {
    uint32_t us[3][WC_COSTS], n[3];   /* a new tick, a tick run again, a go back: the newest of each */
    int told, up, down;
    uint32_t goal;   /* us; 0: WC_AUTO_MS (the lab: HOS_COOP_AUTO_MS) */
} WcCost;
enum { WC_COST_NEW, WC_COST_AGAIN, WC_COST_BACK };
void wc_cost(WcCost *c, int what, uint32_t us);
int wc_redo(WcCost *c);           /* once a tick (none while loading or in a film) */
int wc_fits(const WcCost *c);     /* 0: half the time a new tick and one run again do not fit in WC_AUTO_MS */
/* The local controller now: once before every wc_tick, also while waiting (a press is never lost) */
void wc_input(WcSync *s, const WcInput *in);
/* `early`: a reading at any moment. 1 when what the next tick gets, or what is held after it, changed in a way worth telling
   the others at once: any button, a stick's direction or how far it is pushed */
int wc_poll(WcSync *s, const WcInput *now);
unsigned wc_write_early(WcSync *s, int to, uint8_t *out, unsigned cap);   /* that hint as a datagram (0: none) */
/* What the next tick would run with by now, hints and our own latch counted. 1 when the last tick ran with something else */
int wc_preview(const WcSync *s, WcFrame *out);
/* A PC that guesses: whether the next tick may be a guess. Ordinary menu/scene ticks must be
   confirmed too, but the real link can be measured there as opposed to a slow load or movie. */
enum { WC_CERTAIN_NONE, WC_CERTAIN_LOAD, WC_CERTAIN_TIRED, WC_CERTAIN_SCENE };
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
