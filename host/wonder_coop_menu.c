/* (Wondershot) The game's own menus in an online session (nx2/oot_patches.py hooks): "Select How to Play" opens on Local
   Multiplayer with its other choices off (Game Rooms and GameShare need a console's own wireless, and GameShare stops the game),
   and "Select Number of Players" opens on the session's players. The same on every PC: a tick's own state decides it. */
#include "hos.h"
#include "wonder_coop.h"

uint64_t hos_call_guest(Ctx *c, uint64_t fn, uint64_t a0, uint64_t a1, uint64_t a2, uint64_t a3);   /* (hos_hostcall.c) */

enum { BUTTONS = 4, BUTTON_COUNT = 0x2a8, BUTTON_LIST = 0x2b0, CHOICE = 0x68c, FROM_TITLE = 0x698 };
static uint64_t off[BUTTONS];           /* the choices held off as their screen opens (the game's own thread) */
static uint32_t off_at;                 /* the tick it opened on: a later button may be at the same address */

static void hold_off(Ctx *c, uint64_t screen, unsigned keep) {   /* (keep: a bit a choice) */
    if (!hos_guest_range(screen + BUTTON_COUNT, 16)) return;
    const uint32_t n = G32(screen + BUTTON_COUNT);
    const uint64_t list = G64(screen + BUTTON_LIST);
    off_at = hos_wonder_coop_tick();
    for (uint32_t i = 0; i < BUTTONS; i++) {
        off[i] = 0;
        if (i >= n || keep >> i & 1 || !hos_guest_range(list + 8 * i, 8)) continue;
        const uint64_t entry = G64(list + 8 * i);
        if (hos_guest_range(entry, 8) && hos_guest_range(G64(entry) + 0x18, 8)) off[i] = hos_call_guest(c, G64(G64(entry) + 0x18), entry, 0, 0, 0);
    }
    c->x[0] = screen;
}

/* f_809ba6c0(screen): "Select How to Play" opens. Single Player, Local Multiplayer, Game Rooms, GameShare */
void hos_wonder_coop_how(Ctx *c) {
    if (!hos_wonder_coop_on()) return;
    const uint64_t screen = c->x[0];
    if (!hos_guest_range(screen + CHOICE, 4)) return;
    G32(screen + CHOICE) = 2;   /* (the last result: Local Multiplayer) */
    hold_off(c, screen, 1u << 1);
    for (int i = 0; i < BUTTONS; i++) if (off[i]) hos_call_guest(c, 0x803da6b0ULL, off[i], 0, 0, 0);
    c->x[0] = screen;
}

/* f_809ba940(screen): "Select Number of Players" opens. From the title: the session's players and nothing else. Changed later:
   no more than they are */
void hos_wonder_coop_count(Ctx *c) {
    if (!hos_wonder_coop_on()) return;
    const uint64_t screen = c->x[0];
    if (!hos_guest_range(screen + CHOICE, 16)) return;
    unsigned n = 2;
    for (unsigned i = 2; i < BUTTONS; i++) if (hos_wonder_coop_has(i)) n = i + 1;
    const int title = G32(screen + FROM_TITLE) == 2;
    if (title) G32(screen + CHOICE) = n;
    hold_off(c, screen, title ? 1u << (n - 1) : (1u << n) - 1);
}

/* f_803da6b0(button, on): 1 for a choice held off, whatever its screen asks for as it opens */
int hos_wonder_coop_off(uint64_t button) {
    if (!button || !hos_wonder_coop_on() || off_at != hos_wonder_coop_tick()) return 0;
    for (int i = 0; i < BUTTONS; i++) if (off[i] == button) return 1;
    return 0;
}
