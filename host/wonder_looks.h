/* (Wondershot) The skins and colours each player chose, shown on every PC while playing online (host/wonder_looks.c). Colours only:
   nothing of the game changes. Both kinds of online play have a character's look from whoever plays it; two players of one
   character on one screen share one look, this PC's player's first. The rules are here, apart from the game and the network, so
   tests/test_wonder_looks.py runs them. */
#ifndef WONDER_LOOKS_H
#define WONDER_LOOKS_H
#include <stdint.h>
#include <string.h>
#include "wonder_second.h"

/* Mario to Rosalina's skins (their number); their Custom skins' two colours; Blue and Yellow Toad's spots; the Yoshis' bodies
   (0xRRGGBB, -1 the game's own). HOS_OPT_WONDER_SHOWN_LOOK's order (gpu/vk/vk_api.h) */
enum { WL_SKINS = 5, WL_PARTS = 2, WL_CUSTOM = WL_SKINS, WL_SPOTS = WL_CUSTOM + WL_SKINS * WL_PARTS, WL_YOSHI = WL_SPOTS + 2,
       WL_VALUES = WL_YOSHI + 4, WL_BYTES = WL_SKINS + 4 * (WL_VALUES - WL_SKINS), WL_WHO = 11, WL_PEERS = 8 };
typedef struct { int32_t v[WL_VALUES]; } WonderLook;
static const uint8_t WL_SKIN_MAX[WL_SKINS] = {6, 6, 6, 8, 8};   /* (outfit_colour.h kSkins) */

static inline void wl_plain(WonderLook *l) { for (int i = 0; i < WL_VALUES; i++) l->v[i] = i < WL_SKINS ? 0 : -1; }
static inline int32_t wl_value(int i, int32_t v) {   /* what another PC sent is never more than a choice of the menu's */
    if (i < WL_SKINS) return v >= 0 && v <= WL_SKIN_MAX[i] ? v : 0;
    return v >= 0 && v <= 0xffffff ? v : -1;
}
static inline void wl_write(const WonderLook *l, uint8_t out[WL_BYTES]) {
    for (int i = 0; i < WL_SKINS; i++) out[i] = (uint8_t)l->v[i];
    for (int i = WL_SKINS; i < WL_VALUES; i++) {
        const uint32_t v = (uint32_t)l->v[i];
        for (int k = 0; k < 4; k++) out[WL_SKINS + 4 * (i - WL_SKINS) + k] = (uint8_t)(v >> (8 * k));
    }
}
static inline void wl_read(WonderLook *l, const uint8_t in[WL_BYTES]) {
    for (int i = 0; i < WL_VALUES; i++) {
        const uint8_t *p = in + WL_SKINS + 4 * (i - WL_SKINS);
        l->v[i] = wl_value(i, i < WL_SKINS ? in[i] : (int32_t)(p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24));
    }
}
/* One character's part of a look (who: HOS_OPT_WONDER_LOOK_COLOUR's order) */
static inline void wl_take(WonderLook *to, const WonderLook *from, int who) {
    if (who < 0 || who >= WL_WHO) return;
    if (who < WL_SKINS) {
        to->v[who] = from->v[who];
        for (int k = 0; k < WL_PARTS; k++) to->v[WL_CUSTOM + who * WL_PARTS + k] = from->v[WL_CUSTOM + who * WL_PARTS + k];
    } else to->v[WL_SPOTS + who - WL_SKINS] = from->v[WL_SPOTS + who - WL_SKINS];
}
static inline int wl_own(const WonderLook *l, int who) { return who < WL_SKINS ? l->v[who] > 0 : l->v[WL_SPOTS + who - WL_SKINS] >= 0; }
/* What is shown: of n players in their order, looks[i] what player i chose and character[i] who they play (WS_NOBODY not known).
   A character nobody plays has the look of the first player who gave it one */
static inline void wl_shown(WonderLook *out, const WonderLook *looks, const uint32_t *character, int n) {
    wl_plain(out);
    for (int who = 0; who < WL_WHO; who++) {
        int from = -1;
        for (int i = 0; i < n && from < 0; i++) if (character[i] != WS_NOBODY && ws_look_of(character[i]) == who) from = i;
        for (int i = 0; i < n && from < 0; i++) if (wl_own(&looks[i], who)) from = i;
        if (from >= 0) wl_take(out, &looks[from], who);
    }
}

/* ---- a room's PCs tell each other: a small datagram, again until it is known to have come. A Wondershot from before this has
   nothing at its port and never answers: it is sent a few and no more */
enum { WL_PACKET = 12 + WL_BYTES, WL_VERSION = 1, WL_TRIES = 6 };
typedef struct {
    WonderLook mine;
    uint32_t mine_character, serial;      /* (serial: counts mine's changes, from 1) */
    struct { WonderLook look; uint32_t character, serial, acked; int here, heard, owes, tries; } peer[WL_PEERS];
} WonderLooks;
static inline void wl_start(WonderLooks *s) { memset(s, 0, sizeof *s), wl_plain(&s->mine), s->mine_character = WS_NOBODY, s->serial = 1; }
static inline void wl_mine(WonderLooks *s, const WonderLook *l, uint32_t character) {
    if (!memcmp(&s->mine, l, sizeof *l) && s->mine_character == character) return;
    s->mine = *l, s->mine_character = character, s->serial++;
    for (int i = 0; i < WL_PEERS; i++) s->peer[i].tries = 0;
}
static inline void wl_peers(WonderLooks *s, unsigned mask) {   /* the PCs there now: one that left is forgotten. 1 in `mask` a node */
    for (int i = 0; i < WL_PEERS; i++)
        if ((int)(mask >> i & 1) != s->peer[i].here) memset(&s->peer[i], 0, sizeof s->peer[i]), s->peer[i].here = mask >> i & 1;
}
static inline unsigned wl_send(WonderLooks *s, int to, uint8_t out[WL_PACKET]) {   /* called twice a second a node; 0: nothing to say */
    if (to < 0 || to >= WL_PEERS || !s->peer[to].here) return 0;
    const int news = s->peer[to].acked != s->serial;
    if (!s->peer[to].owes && (!news || (!s->peer[to].heard && s->peer[to].tries >= WL_TRIES))) return 0;
    s->peer[to].owes = 0, s->peer[to].tries++;
    out[0] = 'L', out[1] = 'K', out[2] = WL_VERSION, out[3] = (uint8_t)((s->mine_character > 12 ? 127 : s->mine_character) | (news ? 0x80 : 0));   /* (high bit: answer) */
    for (int k = 0; k < 4; k++) out[4 + k] = (uint8_t)(s->serial >> (8 * k)), out[8 + k] = (uint8_t)(s->peer[to].serial >> (8 * k));
    wl_write(&s->mine, out + 12);
    return WL_PACKET;
}
static inline int wl_receive(WonderLooks *s, int from, const uint8_t *in, unsigned n) {   /* 1: something to show changed */
    if (from < 0 || from >= WL_PEERS || !s->peer[from].here || n != WL_PACKET || in[0] != 'L' || in[1] != 'K' || in[2] != WL_VERSION) return 0;
    const uint32_t serial = in[4] | (uint32_t)in[5] << 8 | (uint32_t)in[6] << 16 | (uint32_t)in[7] << 24;
    s->peer[from].heard = 1;
    s->peer[from].acked = in[8] | (uint32_t)in[9] << 8 | (uint32_t)in[10] << 16 | (uint32_t)in[11] << 24;
    s->peer[from].owes |= in[3] >> 7;
    if ((int32_t)(serial - s->peer[from].serial) <= 0) return 0;   /* (known, or an older one, late) */
    s->peer[from].serial = serial;
    s->peer[from].character = (in[3] & 127) <= 12 ? in[3] & 127u : WS_NOBODY;
    wl_read(&s->peer[from].look, in + 12);
    return 1;
}
static inline void wl_room(const WonderLooks *s, WonderLook *out) {   /* what this PC shows: its own player's first */
    WonderLook looks[1 + WL_PEERS];
    uint32_t character[1 + WL_PEERS];
    int n = 1;
    looks[0] = s->mine, character[0] = s->mine_character;
    for (int i = 0; i < WL_PEERS; i++) if (s->peer[i].heard) looks[n] = s->peer[i].look, character[n++] = s->peer[i].character;
    wl_shown(out, looks, character, n);
}

/* ---- host/wonder_looks.c */
void hos_looks_online(int active);             /* a room is opened or left (nn_vi.c) */
void hos_looks_mine(WonderLook *out);          /* what this PC's player chose */
void hos_looks_session(const WonderLook looks[4], int players);   /* a co-op session's, by seat, before its first tick */
void hos_looks_plays(uint32_t number, uint32_t character, int here);   /* player `number` has this character; here: this PC's (wonder_second.c) */
#endif
