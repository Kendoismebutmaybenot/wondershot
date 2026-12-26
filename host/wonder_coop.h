/* (Wondershot) Online couch co-op: the game's side (host/wonder_coop.c) */
#ifndef WONDER_COOP_H
#define WONDER_COOP_H
#include <stdint.h>
int hos_wonder_coop_on(void);        /* a session holds the game's ticks: one whole 1/60 s a frame */
int hos_wonder_coop_rate(void);      /* pictures a second */
uint32_t hos_wonder_coop_step(void);   /* the frame's step, seconds: a float's bits */
int hos_wonder_coop_whole(void);    /* the frame being made is a tick, no picture between two */
int64_t hos_wonder_coop_shows_ago(void);   /* how long ago the time was that the picture being presented shows, -1 no session */
int hos_wonder_coop_unseen(void);   /* ... a tick that falls between two pictures: made, not shown */
int hos_wonder_coop_players(void);
uint32_t hos_wonder_coop_tick(void);
int hos_wonder_coop_pressed(int button);   /* the last to press it was this PC's player (1 with no session) */
int hos_wonder_coop_has(uint32_t id);   /* player `id` plays */
int hos_wonder_coop_pad(uint32_t id, int back, uint64_t *number, uint64_t *buttons, int32_t stick[4]);
int hos_wonder_coop_clock(uint64_t caller, uint64_t *value);
int hos_wonder_coop_loaded(void);    /* this tick began with every load done (the lifted f_8014a760) */
int hos_wonder_coop_try_waits(struct HosThread *owner);
void hos_wonder_coop_lent(const char *why);   /* a turn was lent to the held threads (hos_thread.c) */
void hos_wonder_coop_note(const char *what, const char *text);   /* a line in HOS_COOP_TRACE's file */
#endif
