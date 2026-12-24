/* (Wondershot) The players' skins and colours while playing online: see wonder_looks.h. In a co-op session they come with its
   start and stay, so what the game loads is the same everywhere; in a Local Wireless room a thread of its own sends and takes
   them, through the room's own encrypted channels. */
#include "hos.h"
#include "wonder_coop.h"
#include "wonder_coop_room.h"
#include "wonder_looks.h"
#include "../gpu/vk/vk_api.h"
#include <windows.h>

int rx_option(int id, int otherwise);
void rx_option_set(int id, int value);

static SRWLOCK lock = SRWLOCK_INIT;
static WonderLooks room;
static WonderLook seat[4];
static int seats, online;
static uint32_t playing[4] = {WS_NOBODY, WS_NOBODY, WS_NOBODY, WS_NOBODY};   /* (by the game's player number) */
static int is_here[WS_PLAYERS];
static uint32_t of_number[WS_PLAYERS];

void hos_looks_mine(WonderLook *out) {
    wl_plain(out);
    for (int i = 0; i < WL_VALUES; i++) out->v[i] = wl_value(i, rx_option(HOS_OPT_WONDER_SHOWN_LOOK + i, i < WL_SKINS ? 0 : -1));
}
static void show(const WonderLook *l) {   /* (locked) */
    static WonderLook last;
    static int any;
    if (any && !memcmp(&last, l, sizeof last)) return;
    last = *l, any = 1;
    for (int i = 0; i < WL_VALUES; i++) rx_option_set(HOS_OPT_WONDER_SHOWN_LOOK + i, l->v[i]);
}
static void show_session(void) {
    WonderLook l;
    wl_shown(&l, seat, playing, seats);
    show(&l);
}
void hos_looks_session(const WonderLook looks[4], int players) {
    AcquireSRWLockExclusive(&lock);
    memcpy(seat, looks, sizeof seat), seats = players;
    show_session();
    rx_option_set(HOS_OPT_WONDER_LOOKS_SHARED, 2);
    ReleaseSRWLockExclusive(&lock);
}
void hos_looks_plays(uint32_t number, uint32_t character, int here) {
    if (number >= WS_PLAYERS || character > 12u) return;
    AcquireSRWLockExclusive(&lock);
    of_number[number] = character + 1, is_here[number] = here;
    if (seats && number < 4 && playing[number] != character) playing[number] = character, show_session();
    ReleaseSRWLockExclusive(&lock);
}
#ifdef WONDER_WITH_ONLINE
#include "wonder_online/online_ui.h"
enum { PORT_LOOKS = 0xc0e3 };
static DWORD WINAPI tell(LPVOID arg) {
    (void)arg;
    int shown = 0;
    for (;;) {
        Sleep(shown ? 250 : 500);
        const int in = __atomic_load_n(&online, __ATOMIC_ACQUIRE) && wonder_online_node() >= 0;
        if (!in) {
            if (shown) rx_option_set(HOS_OPT_WONDER_LOOKS_SHARED, 0), shown = 0;
            continue;
        }
        WonderLook mine, l;
        hos_looks_mine(&mine);
        uint8_t m[WL_PACKET + 1];
        int from, n;
        uint16_t port;
        AcquireSRWLockExclusive(&lock);
        uint32_t character = WS_NOBODY;
        for (int i = 0; i < WS_PLAYERS && character == WS_NOBODY; i++) if (is_here[i] && of_number[i]) character = of_number[i] - 1;
        if (!shown) wl_start(&room);
        wl_mine(&room, &mine, character);
        wl_peers(&room, wonder_online_open_mask());
        for (int k = 0; k < 64 && (n = wonder_online_receive(m, sizeof m, PORT_LOOKS, 0xff, &from, &port)) >= 0; k++)
            if (wl_receive(&room, from, m, (unsigned)n)) hos_log("wonder-looks: node %d's skins and colours came", from);
        for (int i = 0; i < WL_PEERS; i++) if ((n = (int)wl_send(&room, i, m)) > 0) wonder_online_send(i, PORT_LOOKS, PORT_LOOKS, m, (unsigned)n);
        wl_room(&room, &l);
        show(&l);
        ReleaseSRWLockExclusive(&lock);
        if (!shown) rx_option_set(HOS_OPT_WONDER_LOOKS_SHARED, 1), shown = 1;
    }
}
#endif
/* (a session has its looks from its start: no thread) */
void hos_looks_online(int active) {
#ifdef WONDER_WITH_ONLINE
    static LONG started;
    if (active && !hos_coop_session() && !InterlockedExchange(&started, 1)) {
        HANDLE t = CreateThread(NULL, 0, tell, NULL, 0, NULL);
        if (t) CloseHandle(t);
    }
    __atomic_store_n(&online, active, __ATOMIC_RELEASE);
#else
    (void)active;
#endif
}
