/* (Wondershot) Online couch co-op's session: the tick stream (wonder_coop_sync.h) over a room's channels, and who is in it */
#ifndef WONDER_COOP_NET_H
#define WONDER_COOP_NET_H
#include "wonder_coop_sync.h"
typedef struct WcLink {   /* how datagrams travel: any thread */
    void (*send)(int to, const void *data, unsigned size);
    int (*receive)(void *data, unsigned cap, int *from);   /* the size, -1: none waits */
    int (*here)(int player);   /* whether the room still has that player (NULL: not known) */
} WcLink;
enum { WCN_OFF, WCN_STARTING, WCN_PLAYING, WCN_WAITING, WCN_OVER };
enum { WCN_ENDED_LEFT = 1, WCN_ENDED_HOST_GONE, WCN_ENDED_DROPPED, WCN_ENDED_DESYNC };
/* guesses: how many ticks this PC runs before the others' inputs for them are there (0: none) */
void wcn_start(const WcLink *link, uint32_t session, int slot, uint8_t members, int delay, int guesses);
int wcn_on(void);
int wcn_slot(void);   /* this PC's player, from 0 */
/* The next tick's controllers, waited for (the game's thread). `certain`: not guessed. 0: the session is over, 1: there they
   are, 2: a tick was run with a wrong guess, see wcn_look */
int wcn_frame(void (*local)(WcInput *in), WcFrame *out, int certain);
/* What came in meanwhile: the first tick that was run with a wrong guess, WC_NEVER: none. *sure: all below ran with what was
   pressed (`waits`: the game waits for that). The ticks from there on once more: wcn_again, 0: up to the present */
uint32_t wcn_look(uint32_t *sure, int waits);
int wcn_again(WcFrame *out);
void wcn_check(uint32_t tick, uint32_t sum);
void wcn_leave(void);
int wcn_state(int *reason, int *waits_for);   /* (any thread: for what the screen says) */
int wcn_guesses(void);
int wcn_guess(int guesses);   /* so many from now on: 1 when it is so (wc_guess) */
/* HOS_COOP_GUESS=<n>[:1]: alone, the others' presses from a script and known n ticks late (always: every tick run again) */
void wcn_lab_alone(int players, int guesses, int always, void (*frame)(WcFrame *f, uint32_t tick));
int wcn_lab(const char *spec, int guesses);                /* HOS_COOP_NET: UDP on this PC, with losses and delays of its own */
#endif
