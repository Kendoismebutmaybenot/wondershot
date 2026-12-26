/* (Wondershot) Online couch co-op's rooms: the lobby, and the session it starts (host/wonder_coop_room.c) */
#ifndef WONDER_COOP_ROOM_H
#define WONDER_COOP_ROOM_H
#include <stdint.h>
enum { COOP_UI_VIEW, COOP_UI_HOST, COOP_UI_JOIN, COOP_UI_REFRESH, COOP_UI_JOIN_LISTED, COOP_UI_START, COOP_UI_LEAVE, COOP_UI_RELAY, COOP_UI_DIRECT, COOP_UI_CONNECTION, COOP_UI_INPUT, COOP_UI_DELAY, COOP_UI_N };
enum { COOP_IDLE, COOP_BUSY, COOP_LOBBY, COOP_STARTING, COOP_SESSION };
enum { COOP_SAYS_NOTHING, COOP_SAYS_NO_SERVICE, COOP_SAYS_NOT_FOUND, COOP_SAYS_FULL, COOP_SAYS_OTHER_VERSION, COOP_SAYS_CLOSED, COOP_SAYS_NO_SAVE,
       COOP_SAYS_OFF, COOP_SAYS_HOST_GONE, COOP_SAYS_DROPPED, COOP_SAYS_OUT_OF_STEP, COOP_SAYS_NOT_ALL, COOP_SAYS_BAD_CODE, COOP_SAYS_NO_SUCH_CODE, COOP_SAYS_N };
enum { COOP_SEATS = 4, COOP_LISTED = 8, COOP_CODE = 5, COOP_DELAY_AUTO = 255 /* (WC_DELAY_AUTO) */ };
#define COOP_LETTERS "BCDFGHJKLMNPQRSTVWXYZ"   /* (a room code's: no vowels, so no words, and none taken for a digit) */
typedef struct WonderCoopView {
    int phase, says, is_host, is_public, me, players, can_start;
    int choosing, direct;   /* how to connect is asked (each time Online Campaign is opened, or again); direct: the connection chosen */
    int waits;              /* this PC runs a tick only once every player's controls are there, rather than guess and go back */
    int delay;              /* the room's input delay in ticks, or COOP_DELAY_AUTO: the host's choice; to a guest, as the host says */
    char code[COOP_CODE + 1];
    struct { char name[33]; uint8_t here, same_version; } player[COOP_SEATS];
    int listed;
    struct { char name[33]; uint8_t players, seats; } room[COOP_LISTED];
} WonderCoopView;
/* (exported for the menus, any thread) VIEW: data a WonderCoopView; HOST: an int, 1 public; JOIN: the code's text; JOIN_LISTED:
   an int. 1: taken */
int wonder_coop_ui(int action, void *data, unsigned size);

int hos_coop_session(void);        /* this process is a session's (known from its first moment) */
uint64_t hos_coop_seed(void);
void hos_coop_session_begin(void); /* the game's first frame: meet the others */
const char *hos_coop_save_dir(void);  /* the session's save folder, under the user folder; NULL without a session */
void hos_coop_saved(void);         /* the game has saved */
void hos_coop_bye(void);           /* the game is closed: the others go on without waiting */
void hos_coop_opened(void);        /* chosen in the game's menu: how to connect is asked */
void hos_coop_make_way(void);      /* Local Wireless is about to use the connection: an open lobby is left */
void hos_coop_over(int why);       /* the session is over: back to the game as it was */
#endif
