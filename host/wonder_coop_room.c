/* (Wondershot) Online couch co-op's rooms. https://github.com/Kendoismebutmaybenot/wondershot/issues/58

   A lobby is a room of the online service (host/wonder_online/transport.cpp), of a kind of its own: Local Wireless never shows
   it, nor this one Local Wireless' rooms. Its code is the room's admission (the service keeps only a salted hash). A private code's
   first letter is public, to find the room by; the other four (194,481 ways) are only ever tried against the service, which takes
   6 wrong ones a minute for a room, whoever sends them.

   Start: the host gives each guest, over that guest's own encrypted channel, a key for the session, a token that says who it is,
   and a copy of the host's save. Every PC then starts the game again and the same moment of it is everyone's first tick. They meet
   in a second room that only the key opens. A session's file is deleted as it is read, so the start after it is a plain one. */
#include "hos.h"
#include "wonder_coop_net.h"
#include "wonder_coop_room.h"
#include "wonder_coop_save.h"
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#ifdef _WIN32
#include <bcrypt.h>
#else
#include <sys/random.h>
#endif

extern const char *hos_user_dir;
static int over_says;   /* (COOP_SAYS_*: what the last session ended with, for the lobby) */
static struct {
    int on, slot, players;
    uint8_t key[16], meet[16], token[COOP_SEATS][16];   /* (a guest has only its own token) */
    uint64_t own;                                       /* host: what its save held as the session began */
    int delay;                                          /* the room's input delay, ticks */
} session;
static char session_save[1100];

static void to_hex(const uint8_t *b, int n, char *out) { for (int i = 0; i < n; i++) sprintf(out + 2 * i, "%02x", b[i]); }
static int from_hex(const char *s, uint8_t *b, int n) {
    for (int i = 0; i < n; i++) {
        unsigned v;
        if (sscanf(s + 2 * i, "%2x", &v) != 1) return 0;
        b[i] = (uint8_t)v;
    }
    return 1;
}
static void coop_path(char *out, size_t cap, const char *name) { snprintf(out, cap, "%s/coop/%s", hos_user_dir ? hos_user_dir : "user", name); }

/* Standard or Rollback input, this PC's own choice: <user>/coop/rollback.txt is there for Rollback. The others need not choose
   the same (wonder_coop_sync.c) */
static volatile int waits_known = -1;
static int waits_here(void) {
    if (waits_known < 0) {
        char path[1100];
        coop_path(path, sizeof path, "rollback.txt");
        FILE *f = fopen(path, "r");
        waits_known = f == NULL;
        if (f) fclose(f);
    }
    return waits_known;
}
static void waits_set(int on) {
    char path[1100];
    snprintf(path, sizeof path, "%s/coop", hos_user_dir ? hos_user_dir : "user");
    CreateDirectoryA(path, NULL);
    coop_path(path, sizeof path, "rollback.txt");
    FILE *f = on ? NULL : fopen(path, "w");
    if (f) fputs("Online Campaign goes on before the other players' controls are here (Rollback)\n", f), fclose(f);
    else if (on) remove(path);
    else hos_log("wonder-coop: the input choice could not be kept");
    waits_known = on;
}

/* The input delay of rooms this PC hosts: Auto (WC_DELAY_AUTO: each PC sets its own player's, wc_auto) or 0 to WC_FLOOR_MAX
   ticks for all: <user>/coop/delay.txt, `auto` or a digit. A guest takes the host's. Auto until the player chooses */
enum { DELAY_USUAL = WC_DELAY_AUTO };
_Static_assert((int)COOP_DELAY_AUTO == (int)WC_DELAY_AUTO, "the room and the stream name Auto alike");
static int delay_valid(int v) { return v == WC_DELAY_AUTO || (v >= 0 && v <= WC_FLOOR_MAX); }
static volatile int delay_known = -1;
static int delay_here(void) {
    if (delay_known < 0) {
        char path[1100];
        coop_path(path, sizeof path, "delay.txt");
        FILE *f = fopen(path, "r");
        int v = DELAY_USUAL;
        if (f && (fscanf(f, "%d", &v) != 1 || v < 0 || v > WC_FLOOR_MAX)) v = DELAY_USUAL;   /* (`auto` is no number either) */
        if (f) fclose(f);
        delay_known = v;
    }
    return delay_known;
}
static void delay_set(int v) {
    char path[1100];
    snprintf(path, sizeof path, "%s/coop", hos_user_dir ? hos_user_dir : "user");
    CreateDirectoryA(path, NULL);
    coop_path(path, sizeof path, "delay.txt");
    FILE *f = fopen(path, "w");
    if (f) fprintf(f, v == WC_DELAY_AUTO ? "auto\n" : "%d\n", v), fclose(f);
    else hos_log("wonder-coop: the input delay could not be kept");
    delay_known = v;
}

/* <user>/coop/start.txt, written as the lobby starts a session. Read once, before the game's first thread */
static void session_look(void) {
    static volatile int looked;
    static SRWLOCK once = SRWLOCK_INIT;
    if (__atomic_load_n(&looked, __ATOMIC_ACQUIRE)) return;
    AcquireSRWLockExclusive(&once);
    if (!looked) {
        char path[1100], line[200], hex[80];
        coop_path(path, sizeof path, "start.txt");
        FILE *f = fopen(path, "r");
        long long when = 0;
        int have = 0, n;
        while (f && fgets(line, sizeof line, f)) {
            if (sscanf(line, "when %lld", &when) == 1) have |= 1;
            else if (sscanf(line, "player %d of %d", &session.slot, &session.players) == 2) have |= 2;
            else if (sscanf(line, "key %32[0-9a-f]", hex) == 1 && strlen(hex) == 32 && from_hex(hex, session.key, 16)) have |= 4;
            else if (sscanf(line, "meet %32[0-9a-f]", hex) == 1 && strlen(hex) == 32 && from_hex(hex, session.meet, 16)) have |= 8;
            else if (sscanf(line, "delay %d", &n) == 1) session.delay = delay_valid(n) ? n : 0;
            else if (sscanf(line, "token %d %32[0-9a-f]", &n, hex) == 2 && n >= 0 && n < COOP_SEATS && strlen(hex) == 32) from_hex(hex, session.token[n], 16);
        }
        if (f) fclose(f), remove(path);
        const long long age = (long long)time(NULL) - when;
        if (have == 15 && age >= -5 && age < 180 && session.players >= 2 && session.players <= COOP_SEATS && session.slot >= 0 && session.slot < session.players) {
            coop_path(session_save, sizeof session_save, "session/save");
            session.on = wcs_sum(session_save) != 0;
            if (!session.on) over_says = COOP_SAYS_NO_SAVE;
        }
        coop_path(path, sizeof path, "ended.txt");
        f = fopen(path, "r");
        if (f) {
            if (fscanf(f, "%d", &n) == 1 && n > 0 && n < COOP_SAYS_N) over_says = n;
            fclose(f), remove(path);
        }
        __atomic_store_n(&looked, 1, __ATOMIC_RELEASE);
    }
    ReleaseSRWLockExclusive(&once);
}
int hos_coop_session(void) { session_look(); return session.on; }
uint64_t hos_coop_seed(void) {
    uint64_t v = 0;
    if (hos_coop_session()) memcpy(&v, session.meet, 6);
    return v;
}
/* Never another folder while a session is on: with the session's own gone the game finds no save, not a player's */
const char *hos_coop_save_dir(void) { return hos_coop_session() ? "coop\\session\\save" : NULL; }

void rx_close_asked(void);
void hos_relaunch_ask(void);
void hos_window_closed_exit(void);
static void start_again(void) {
    rx_close_asked();
    hos_relaunch_ask();
    hos_window_closed_exit();
}

#ifdef WONDER_WITH_ONLINE
#include "wonder_online/online_ui.h"
#include "wonder_looks.h"
void hos_wonder_online_room(int active);
static int random_bytes(void *out, unsigned n) {
#ifdef _WIN32
    return BCryptGenRandom(NULL, out, n, BCRYPT_USE_SYSTEM_PREFERRED_RNG) >= 0;
#else
    return getrandom(out, n, 0) == (ssize_t)n;
#endif
}

/* ---- rooms: the service's NetworkInfo, as nn_wonder_ldn.c fills it */
enum { INFO = 0x480, HOST_NODE = 0x68, AD_AT = 0x26a, PORT_LOBBY = 0xc0e0, PORT_TICKS = 0xc0e1, PORT_MEET = 0xc0e2,
       KIND_PUBLIC = 1, KIND_PRIVATE = 2, KIND_SESSION = 3, PROTOCOL = 3 };
static const uint8_t COOP_ID[8] = {'W', 'S', 'C', 'O', 'O', 'P', 0, 1};
static void secret(uint8_t out[68], const void *data, unsigned n) {   /* (a SecurityConfig: what the service admits by) */
    memset(out, 0, 68);
    out[0] = 0xc0, out[2] = (uint8_t)n, memcpy(out + 4, data, n);
}
static int open_room(const void *password, unsigned n, const uint8_t id[16], int kind, const char *code, int seats) {
    static uint8_t info[INFO];
    uint8_t security[68];
    secret(security, password, n);
    if (!wonder_online_prepare_host(security, (unsigned)seats)) return 0;
    const uint32_t actor = wonder_online_identity();
    memset(info, 0, sizeof info);
    memcpy(info, COOP_ID, 8), memcpy(info + 0x10, id, 16);
    info[0x20] = 2, memcpy(info + 0x21, &actor, 4);
    info[0x26] = 8, memcpy(info + 0x27, "WonderPC", 8);
    info[0x48] = 6, info[0x4a] = 3, info[0x4b] = 2, info[0x60] = security[0];
    info[0x66] = (uint8_t)seats, info[0x67] = 1;
    uint8_t *node = info + HOST_NODE;
    node[0] = 1, node[1] = 0x72, node[2] = 0xfe, node[3] = 0xa9;
    memcpy(node + 4, info + 0x20, 6), node[11] = 1;
    if (kind != KIND_SESSION) wonder_profile_name((char *)node + 12, 33);
    node[0x2e] = PROTOCOL;
    uint8_t *ad = info + AD_AT;
    ad[0] = 16, ad[2] = (uint8_t)kind, ad[3] = PROTOCOL;
    if (kind == KIND_PUBLIC) memcpy(ad + 4, code, COOP_CODE);
    if (kind == KIND_PRIVATE) ad[4] = (uint8_t)code[0];
    if (wonder_online_publish_info(info, NULL, 0, NULL, 0)) return 1;
    wonder_online_disconnect();
    return 0;
}
typedef struct { uint8_t id[16]; int kind, players, seats; char code[COOP_CODE + 1], name[33]; } Found;
static int find_rooms(Found *out, int cap) {
    static uint8_t all[32][INFO];
    const int n = wonder_online_scan(all, 32);
    int k = 0;
    for (int i = 0; i < n && k < cap; i++) {
        const uint8_t *r = all[i], *ad = r + AD_AT;
        if (memcmp(r, COOP_ID, 8) || ad[0] < 16 || ad[2] < KIND_PUBLIC || ad[2] > KIND_SESSION) continue;
        Found *f = &out[k++];
        memset(f, 0, sizeof *f);
        memcpy(f->id, r + 0x10, 16);
        f->kind = ad[2], f->players = r[0x67], f->seats = r[0x66];
        memcpy(f->code, ad + 4, COOP_CODE);
        for (int c = 0; c < COOP_CODE; c++) if (f->code[c] && !strchr(COOP_LETTERS, f->code[c])) f->code[0] = 0;
        for (int c = 0; c < 32; c++) f->name[c] = r[HOST_NODE + 12 + c] >= 32 && r[HOST_NODE + 12 + c] < 127 ? (char)r[HOST_NODE + 12 + c] : 0;
        f->name[27] = 0;   /* (the room list keeps this much of a name) */
    }
    return n < 0 ? -1 : k;
}
static int enter_room(const uint8_t id[16], const void *password, unsigned n) {   /* the node, or minus a COOP_SAYS_* */
    static const int says[] = {COOP_SAYS_CLOSED, COOP_SAYS_NOT_FOUND, COOP_SAYS_FULL, COOP_SAYS_OTHER_VERSION, COOP_SAYS_OTHER_VERSION, COOP_SAYS_CLOSED};
    uint8_t security[68];
    int refusal = 1;
    secret(security, password, n);
    const int node = wonder_online_prepare_join(COOP_ID, id, security, PROTOCOL, &refusal);
    return node > 0 ? node : -says[refusal >= 0 && refusal < 6 ? refusal : 1];
}

/* ---- the lobby. One thread does all of it; the menus ask and look */
enum { MSG_HELLO = 1, MSG_ROSTER, MSG_BEGIN, MSG_WANT, MSG_CHUNK, MSG_READY, MSG_GO, MSG_HERE, MSG_MAP, MSG_BYE };
enum { CHUNK = 900, HEAD = 4, STAMP = 40 };
static SRWLOCK lock = SRWLOCK_INIT;
static WonderCoopView view;
static struct { int action, number; char text[32]; } asked;
static Found found[32];
static int nfound;
static struct { int64_t heard; char name[33], stamp[STAMP + 1]; int ready; uint8_t token[16]; } guest[8];
static char my_stamp[STAMP + 1];
static uint8_t blob[WCS_BLOB_MAX];
static unsigned blob_size;
static uint8_t got_chunk[WCS_BLOB_MAX / CHUNK + 1];
static int seats_of[COOP_SEATS];   /* (the node on each seat as the session starts) */
static int begun;                  /* guest: a BEGIN was taken */
static uint32_t begin_sum;
static int begin_slot, begin_players;
static int begin_delay;   /* the input delay the session starts with */
static int room_delay;    /* a guest: the host's, from its roster */
static uint8_t begin_token[16];
static int64_t start_at;
static uint32_t mine;               /* (who this PC is in the lobby's room; another number is Local Wireless' room, which took its place) */
static volatile int ask_connection, make_way;   /* (how to connect is asked; Local Wireless wants the connection) */

static uint32_t sum32(const uint8_t *b, unsigned n) { uint32_t h = 2166136261u; for (unsigned i = 0; i < n; i++) h = (h ^ b[i]) * 16777619u; return h; }
static void put32(uint8_t *p, uint32_t v) { for (int i = 0; i < 4; i++) p[i] = (uint8_t)(v >> (8 * i)); }
static uint32_t get32(const uint8_t *p) { return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }
static void tell(int node, int kind, const void *data, unsigned n) {
    uint8_t m[HEAD + 1200] = {'L', 'C', PROTOCOL, (uint8_t)kind};
    if (n > sizeof m - HEAD) return;
    if (n) memcpy(m + HEAD, data, n);
    wonder_online_send(node, PORT_LOBBY, PORT_LOBBY, m, HEAD + n);
}
/* What must be the same on every PC for the same presses to give the same game: the game, Wondershot, and the mods */
static void stamp_make(void) {
    int hos_mods_count(void);
    uint64_t hos_mods_stamp(void);
    char version[40] = "dev";
    FILE *f = fopen("wondershot_version.txt", "r");
    if (f) {
        if (fscanf(f, "%39s", version) != 1) strcpy(version, "dev");
        fclose(f);
    }
    char all[300];
    snprintf(all, sizeof all, "%s %s %d %llx", hos_main_build_id, version, WC_VERSION, (unsigned long long)hos_mods_stamp());
    uint64_t h = 14695981039346656037ULL;
    for (const char *s = all; *s; s++) h = (h ^ (uint8_t)*s) * 1099511628211ULL;
    snprintf(my_stamp, sizeof my_stamp, "%016llx", (unsigned long long)h);
}
static void say(int phase, int says) {
    AcquireSRWLockExclusive(&lock);
    if (phase >= 0) view.phase = phase;
    if (says >= 0) view.says = says;
    ReleaseSRWLockExclusive(&lock);
}
static void leave(int says) {
    const uint32_t now = wonder_online_identity();
    if (!now || now == mine) {   /* (never a room of Local Wireless' own) */
        if (view.phase >= COOP_LOBBY) wonder_online_disconnect();
        hos_wonder_online_room(0);
    }
    mine = 0;
    memset(guest, 0, sizeof guest), begun = 0, start_at = 0;
    AcquireSRWLockExclusive(&lock);
    view.phase = COOP_IDLE, view.is_host = view.players = view.can_start = 0, view.code[0] = 0;
    memset(view.player, 0, sizeof view.player);
    if (says >= 0) view.says = says;
    ReleaseSRWLockExclusive(&lock);
}
static void clean_name(char *out, const uint8_t *in) {
    int n = 0;
    for (; n < 32 && in[n] >= 32 && in[n] < 127; n++) out[n] = (char)in[n];
    out[n] = 0;
    if (!n) strcpy(out, "Player");
}
static void host_room(int is_public) {
    enum { LETTERS = sizeof COOP_LETTERS - 1 };
    char code[COOP_CODE + 1] = {0};
    uint8_t r[COOP_CODE], id[16];
    say(COOP_BUSY, COOP_SAYS_NOTHING);
    hos_wonder_online_room(1);
    if (!random_bytes(r, sizeof r) || !random_bytes(id, sizeof id)) { leave(COOP_SAYS_NO_SERVICE); return; }
    for (int i = 0; i < COOP_CODE; i++) {
        while (r[i] >= 256 / LETTERS * LETTERS)   /* (every letter as likely) */
            if (!random_bytes(&r[i], 1)) { leave(COOP_SAYS_NO_SERVICE); return; }
        code[i] = COOP_LETTERS[r[i] % LETTERS];
    }
    if (!open_room(code, COOP_CODE, id, is_public ? KIND_PUBLIC : KIND_PRIVATE, code, COOP_SEATS)) { leave(COOP_SAYS_NO_SERVICE); return; }
    mine = wonder_online_identity();
    AcquireSRWLockExclusive(&lock);
    view.phase = COOP_LOBBY, view.is_host = 1, view.is_public = is_public, view.me = 0, view.players = 1;
    memcpy(view.code, code, sizeof code);
    wonder_profile_name(view.player[0].name, 33);
    view.player[0].here = view.player[0].same_version = 1;
    ReleaseSRWLockExclusive(&lock);
}
static void joined(int node, const char *code) {
    if (node < 0) { leave(-node); return; }
    mine = wonder_online_identity();
    AcquireSRWLockExclusive(&lock);
    view.phase = COOP_LOBBY, view.is_host = 0, view.is_public = 0, view.me = node, view.players = 0;
    snprintf(view.code, sizeof view.code, "%s", code);
    ReleaseSRWLockExclusive(&lock);
    guest[0].heard = hos_now_ns(), room_delay = 0;
}
static void join_code(const char *text) {
    char code[COOP_CODE + 1] = {0};
    int n = 0;
    for (const char *s = text; *s; s++) {
        char c = *s >= 'a' && *s <= 'z' ? (char)(*s - 32) : *s;
        if (c == ' ' || c == '-') continue;
        if (n == COOP_CODE || c < 'A' || c > 'Z') { say(-1, COOP_SAYS_BAD_CODE); return; }
        code[n++] = c;
    }
    if (n != COOP_CODE) { say(-1, COOP_SAYS_BAD_CODE); return; }
    say(COOP_BUSY, COOP_SAYS_NOTHING);
    hos_wonder_online_room(1);
    Found all[32];
    const int count = find_rooms(all, 32);
    int node = count < 0 ? -COOP_SAYS_NO_SERVICE : -COOP_SAYS_NOT_FOUND, tries = 0;
    for (int i = 0; i < count && (node == -COOP_SAYS_NOT_FOUND || node == -COOP_SAYS_CLOSED) && tries < 8; i++) {
        const int whole = all[i].kind == KIND_PUBLIC;
        if (all[i].kind == KIND_SESSION || memcmp(all[i].code, code, whole ? COOP_CODE : 1)) continue;
        node = enter_room(all[i].id, code, COOP_CODE), tries++;
    }
    joined(node == -COOP_SAYS_NOT_FOUND ? -COOP_SAYS_NO_SUCH_CODE : node, code);
}
static void refresh(void) {
    say(COOP_BUSY, COOP_SAYS_NOTHING);
    Found all[32];
    const int n = find_rooms(all, 32);
    AcquireSRWLockExclusive(&lock);
    nfound = view.listed = 0;
    for (int i = 0; i < n && nfound < COOP_LISTED; i++) {
        if (all[i].kind != KIND_PUBLIC || !all[i].code[0]) continue;
        view.room[nfound].players = (uint8_t)all[i].players, view.room[nfound].seats = (uint8_t)all[i].seats;
        snprintf(view.room[nfound].name, 33, "%s", all[i].name[0] ? all[i].name : "Player");
        found[nfound++] = all[i];
    }
    view.listed = nfound, view.phase = COOP_IDLE, view.says = n < 0 ? COOP_SAYS_NO_SERVICE : nfound ? COOP_SAYS_NOTHING : COOP_SAYS_NOT_FOUND;
    ReleaseSRWLockExclusive(&lock);
}

/* The save the session begins from, and its file. own: the host's save as it is now */
static int session_write(int slot, int players, const uint8_t key[16], const uint8_t meet[16]) {
    char dir[1100], path[1100], hex[40];
    coop_path(dir, sizeof dir, "session/save");
    if (!wcs_unpack(dir, blob, blob_size)) return 0;
    coop_path(path, sizeof path, "start.txt");
    FILE *f = fopen(path, "w");
    if (!f) return 0;
    fprintf(f, "when %lld\nplayer %d of %d\ndelay %d\n", (long long)time(NULL), slot, players, begin_delay);
    to_hex(key, 16, hex), fprintf(f, "key %s\n", hex);
    to_hex(meet, 16, hex), fprintf(f, "meet %s\n", hex);
    for (int i = 0; i < COOP_SEATS; i++) {
        if (slot && i != slot) continue;
        to_hex(slot ? begin_token : guest[seats_of[i] & 7].token, 16, hex), fprintf(f, "token %d %s\n", i, hex);
    }
    return !fclose(f);
}
int hos_fs_own_save(char *out, size_t cap);   /* (nn_fs.c) this PC's player's save folder */
static uint8_t new_key[16], new_meet[16];
static void host_start(void) {
    char own[1100];
    if (!hos_fs_own_save(own, sizeof own) || !(blob_size = wcs_pack(own, blob, sizeof blob)) || !random_bytes(new_key, 16) || !random_bytes(new_meet, 16)) {
        say(-1, COOP_SAYS_NO_SAVE);
        return;
    }
    int n = 0;
    memset(seats_of, 0, sizeof seats_of);
    n = 1;
    for (int node = 1; node < 8 && n < COOP_SEATS; node++) {
        if (!guest[node].heard || strcmp(guest[node].stamp, my_stamp)) continue;
        if (!random_bytes(guest[node].token, 16)) return;
        guest[node].ready = 0, seats_of[n++] = node;
    }
    if (n < 2) return;
    begin_players = n, start_at = hos_now_ns(), begin_sum = sum32(blob, blob_size), begin_delay = delay_here();
    say(COOP_STARTING, COOP_SAYS_NOTHING);
}
static void host_step(int64_t now) {
    static int64_t sent;
    AcquireSRWLockExclusive(&lock);
    int n = 1, able = 0;
    for (int node = 1; node < 8; node++) {
        if (guest[node].heard && now - guest[node].heard > 8000000000LL) memset(&guest[node], 0, sizeof guest[node]);
        if (!guest[node].heard || n >= COOP_SEATS) continue;
        memcpy(view.player[n].name, guest[node].name, 33);
        view.player[n].here = 1, view.player[n].same_version = !strcmp(guest[node].stamp, my_stamp);
        able += view.player[n++].same_version;
    }
    for (int i = n; i < COOP_SEATS; i++) memset(&view.player[i], 0, sizeof view.player[i]);
    view.players = n, view.can_start = able > 0;
    ReleaseSRWLockExclusive(&lock);
    if (now - sent > 400000000LL) {
        uint8_t m[2 + COOP_SEATS * 34] = {0};
        sent = now, m[0] = (uint8_t)n, m[1] = (uint8_t)(view.phase == COOP_STARTING ? begin_delay : delay_here());
        for (int i = 0; i < n; i++) m[2 + i * 34] = (uint8_t)(1 + view.player[i].same_version), memcpy(m + 3 + i * 34, view.player[i].name, 33);
        tell(0xff, MSG_ROSTER, m, sizeof m);
    }
    if (view.phase != COOP_STARTING) return;
    static int64_t told;
    int ready = 1;
    for (int i = 1; i < begin_players; i++) ready &= guest[seats_of[i]].heard && guest[seats_of[i]].ready;
    if (!ready) {
        if (now - start_at > 30000000000LL) { start_at = 0; say(COOP_LOBBY, COOP_SAYS_NOT_ALL); tell(0xff, MSG_GO, "\0", 1); return; }
        if (now - told > 200000000LL) {
            told = now;
            for (int i = 1; i < begin_players; i++) {
                uint8_t m[60];
                memcpy(m, new_key, 16), memcpy(m + 16, new_meet, 16), memcpy(m + 32, guest[seats_of[i]].token, 16);
                put32(m + 48, blob_size), put32(m + 52, begin_sum), m[56] = (uint8_t)i, m[57] = (uint8_t)begin_players, m[58] = (uint8_t)begin_delay;
                if (!guest[seats_of[i]].ready) tell(seats_of[i], MSG_BEGIN, m, 59);
            }
        }
        return;
    }
    if (!session_write(0, begin_players, new_key, new_meet)) { say(COOP_LOBBY, COOP_SAYS_NO_SAVE); start_at = 0; tell(0xff, MSG_GO, "\0", 1); return; }
    for (int i = 0; i < 10; i++) tell(0xff, MSG_GO, "\1", 1), Sleep(50);
    hos_log("wonder-coop: starting a session of %d players", begin_players);
    wonder_online_disconnect();
    start_again();
}
static void guest_step(int64_t now) {
    static int64_t sent, wanted;
    if (now - guest[0].heard > 15000000000LL) { leave(COOP_SAYS_HOST_GONE); return; }
    if (now - sent > 400000000LL) {
        uint8_t m[33 + STAMP] = {0};
        sent = now;
        wonder_profile_name((char *)m, 33), memcpy(m + 33, my_stamp, strlen(my_stamp));
        tell(0, MSG_HELLO, m, sizeof m);
    }
    if (!begun || now - wanted < 60000000LL) return;
    wanted = now;
    unsigned missing = 0;
    for (unsigned i = 0; i * CHUNK < blob_size; i++) {
        uint8_t m[4];
        if (got_chunk[i]) continue;
        put32(m, i);
        if (missing++ < 24) tell(0, MSG_WANT, m, 4);
    }
    if (missing) return;
    if (begun == 1) {
        if (sum32(blob, blob_size) != begin_sum) { memset(got_chunk, 0, sizeof got_chunk); return; }
        if (!session_write(begin_slot, begin_players, new_key, new_meet)) { leave(COOP_SAYS_NO_SAVE); return; }
        begun = 2;
    }
    tell(0, MSG_READY, NULL, 0);
}
static void forget_start(void) {   /* (a session that was called off: the next start of the game is a plain one) */
    char path[1100];
    coop_path(path, sizeof path, "start.txt");
    remove(path);
}
static void take(int from, const uint8_t *m, unsigned n, int64_t now) {
    if (n < HEAD || m[0] != 'L' || m[1] != 'C' || m[2] != PROTOCOL || from < 0 || from >= 8) return;
    const int kind = m[3];
    m += HEAD, n -= HEAD;
    if (view.is_host) {
        if (kind == MSG_HELLO && n >= 33 + STAMP) {
            guest[from].heard = now;
            clean_name(guest[from].name, m), memcpy(guest[from].stamp, m + 33, STAMP);
        } else if (kind == MSG_WANT && n >= 4 && view.phase == COOP_STARTING) {
            int seated = 0;
            for (int i = 1; i < begin_players; i++) seated |= seats_of[i] == from;
            const uint32_t i = get32(m);
            if (!seated || i >= blob_size / CHUNK + 1 || i * CHUNK >= blob_size) return;
            uint8_t out[4 + CHUNK];
            const unsigned k = blob_size - i * CHUNK < CHUNK ? blob_size - i * CHUNK : CHUNK;
            put32(out, i), memcpy(out + 4, blob + i * CHUNK, k);
            tell(from, MSG_CHUNK, out, 4 + k);
        } else if (kind == MSG_READY) guest[from].ready = 1;
        return;
    }
    if (from) return;   /* (a guest hears the host alone) */
    guest[0].heard = now;
    if (kind == MSG_ROSTER && n >= 2 + COOP_SEATS * 34) {
        AcquireSRWLockExclusive(&lock);
        view.players = m[0] > COOP_SEATS ? COOP_SEATS : m[0];
        room_delay = delay_valid(m[1]) ? m[1] : WC_FLOOR_MAX;
        for (int i = 0; i < COOP_SEATS; i++) {
            const uint8_t *p = m + 2 + i * 34;
            view.player[i].here = p[0] != 0, view.player[i].same_version = p[0] == 2;
            clean_name(view.player[i].name, p + 1);
        }
        ReleaseSRWLockExclusive(&lock);
    } else if (kind == MSG_BEGIN && n >= 59 && !begun) {
        const uint32_t size = get32(m + 48);
        if (!size || size > sizeof blob || m[56] < 1 || m[57] > COOP_SEATS || m[56] >= m[57] || !delay_valid(m[58])) return;
        memcpy(new_key, m, 16), memcpy(new_meet, m + 16, 16), memcpy(begin_token, m + 32, 16);
        blob_size = size, begin_sum = get32(m + 52), begin_slot = m[56], begin_players = m[57], begin_delay = m[58];
        memset(got_chunk, 0, sizeof got_chunk), begun = 1;
        say(COOP_STARTING, COOP_SAYS_NOTHING);
    } else if (kind == MSG_CHUNK && begun == 1 && n > 4) {
        const uint32_t i = get32(m);
        if (i >= sizeof got_chunk || i * CHUNK >= blob_size) return;
        const unsigned k = blob_size - i * CHUNK < CHUNK ? blob_size - i * CHUNK : CHUNK;
        if (n - 4 != k) return;
        memcpy(blob + i * CHUNK, m + 4, k), got_chunk[i] = 1;
    } else if (kind == MSG_GO && n >= 1) {
        if (!m[0]) { if (begun) begun = 0, forget_start(), say(COOP_LOBBY, COOP_SAYS_NOT_ALL); return; }
        if (begun != 2) return;
        hos_log("wonder-coop: starting a session as player %d of %d", begin_slot + 1, begin_players);
        wonder_online_disconnect();
        start_again();
    }
}
static DWORD WINAPI lobby(LPVOID arg) {
    (void)arg;
    stamp_make();
    for (;;) {
        AcquireSRWLockExclusive(&lock);
        const int action = asked.action, number = asked.number;
        char text[32];
        memcpy(text, asked.text, sizeof text), asked.action = 0;
        ReleaseSRWLockExclusive(&lock);
        if (make_way) {
            if (view.phase >= COOP_LOBBY) forget_start(), leave(COOP_SAYS_NOTHING);
            make_way = 0;
        }
        const int idle = view.phase == COOP_IDLE;
        if (action == COOP_UI_RELAY || action == COOP_UI_DIRECT) {
            if (idle) wonder_profile_set_privacy(action == COOP_UI_RELAY), ask_connection = 0;
        } else if (action == COOP_UI_CONNECTION) ask_connection = idle;
        else if (action == COOP_UI_INPUT) waits_set(!waits_here());
        else if (action == COOP_UI_DELAY) { if (idle || (view.is_host && view.phase == COOP_LOBBY)) delay_set(delay_here() == WC_DELAY_AUTO ? 0 : delay_here() < WC_FLOOR_MAX ? delay_here() + 1 : WC_DELAY_AUTO); }
        else if (action == COOP_UI_LEAVE) { forget_start(); leave(COOP_SAYS_NOTHING); }
        else if (action == COOP_UI_START && view.is_host && view.phase == COOP_LOBBY) host_start();
        else if (action && idle && !wonder_profile_enabled() && !wonder_profile_set_enabled(1)) say(-1, COOP_SAYS_OFF);
        else if (action == COOP_UI_HOST && idle) host_room(number);
        else if (action == COOP_UI_JOIN && idle) join_code(text);
        else if (action == COOP_UI_REFRESH && idle) refresh();
        else if (action == COOP_UI_JOIN_LISTED && idle && number >= 0 && number < nfound) {
            say(COOP_BUSY, COOP_SAYS_NOTHING);
            hos_wonder_online_room(1);
            joined(enter_room(found[number].id, found[number].code, COOP_CODE), found[number].code);
        }
        if (view.phase >= COOP_LOBBY) {
            const int64_t now = hos_now_ns();
            uint8_t m[HEAD + 1200];
            int from, n;
            uint16_t port;
            while (view.phase >= COOP_LOBBY && (n = wonder_online_receive(m, sizeof m, PORT_LOBBY, 0xff, &from, &port)) >= 0) take(from, m, (unsigned)n, now);
            const uint32_t who = wonder_online_identity();
            if (who && who != mine && view.phase >= COOP_LOBBY) { forget_start(); leave(COOP_SAYS_NOTHING); }
            else if (wonder_online_node() < 0 && view.phase >= COOP_LOBBY) { forget_start(); leave(view.is_host ? COOP_SAYS_NO_SERVICE : COOP_SAYS_HOST_GONE); }
            else if (view.phase >= COOP_LOBBY) { if (view.is_host) host_step(now); else guest_step(now); }
        }
        Sleep(view.phase >= COOP_LOBBY ? 10 : 50);
    }
}

/* Local Wireless is about to use the connection (nn_wonder_ldn.c), and there is one: an open lobby is left first. Left to find out
   by itself it said the service was gone, and closed the other's room */
void hos_coop_make_way(void) {
    if (session.on || view.phase == COOP_IDLE) return;
    hos_log("wonder-coop: the lobby is left for Local Wireless");
    make_way = 1;
    for (int i = 0; i < 500 && make_way; i++) Sleep(10);
}

/* ---- a session's start: everyone in the room the key opens, who is who by the tokens */
static int node_of[COOP_SEATS], seat_of_node[8];
static void ticks_send(int to, const void *data, unsigned size) { wonder_online_send(node_of[to], PORT_TICKS, PORT_TICKS, data, size); }
static int ticks_receive(void *data, unsigned cap, int *from) {
    uint16_t port;
    int node;
    const int n = wonder_online_receive(data, cap, PORT_TICKS, 0xff, &node, &port);
    if (n >= 0) *from = node >= 0 && node < 8 ? seat_of_node[node] : -1;
    return n;
}
static int said_bye;   /* (nodes) */
static int ticks_here(int player) {   /* (a player who quits says so; the service is the slower one to tell) */
    uint8_t m[64];
    int from, n;
    uint16_t port;
    for (int k = 0; k < 8 && (n = wonder_online_receive(m, sizeof m, PORT_MEET, 0xff, &from, &port)) >= 0; k++)
        if (n == HEAD && m[0] == 'L' && m[1] == 'C' && m[2] == PROTOCOL && m[3] == MSG_BYE && from >= 0 && from < 8) said_bye |= 1 << from;
    const int node = node_of[player];
    return node < 0 || (!(said_bye >> node & 1) && wonder_online_member_mask() >> node & 1);
}
static void meet_tell(int node, int kind, const void *data, unsigned n) {
    uint8_t m[HEAD + COOP_SEATS * (1 + WL_BYTES)] = {'L', 'C', PROTOCOL, (uint8_t)kind};
    if (n > sizeof m - HEAD) return;
    if (n) memcpy(m + HEAD, data, n);
    wonder_online_send(node, PORT_MEET, PORT_MEET, m, HEAD + n);
}
static int meet(void) {
    const int64_t limit = hos_now_ns() + 120000000000LL;
    int64_t tried = 0, told = 0;
    int in = 0, have = 1, mapped = 0;
    WonderLook look[COOP_SEATS];   /* (every player's skins and colours, there before the game loads any) */
    for (int s = 0; s < COOP_SEATS; s++) wl_plain(&look[s]);
    hos_looks_mine(&look[session.slot]);
    memset(node_of, -1, sizeof node_of), memset(seat_of_node, -1, sizeof seat_of_node);
    node_of[0] = 0, seat_of_node[0] = 0;
    hos_wonder_online_room(1);
    while (hos_now_ns() < limit) {
        const int64_t now = hos_now_ns();
        if (!in && now - tried > 2000000000LL) {
            tried = now;
            in = !session.slot ? open_room(session.key, 16, session.meet, KIND_SESSION, "", session.players) : enter_room(session.meet, session.key, 16) > 0;
        }
        uint8_t m[HEAD + COOP_SEATS * (1 + WL_BYTES)];
        int from, n;
        uint16_t port;
        while (in && (n = wonder_online_receive(m, sizeof m, PORT_MEET, 0xff, &from, &port)) >= 0) {
            if (n < HEAD || m[0] != 'L' || m[1] != 'C' || m[2] != PROTOCOL || from < 0 || from >= 8) continue;
            if (!session.slot && m[3] == MSG_HERE && n == HEAD + 16 + WL_BYTES)
                for (int s = 1; s < session.players; s++)
                    if (node_of[s] < 0 && !memcmp(m + HEAD, session.token[s], 16)) node_of[s] = from, seat_of_node[from] = s, have++, wl_read(&look[s], m + HEAD + 16);
            if (session.slot && !from && m[3] == MSG_MAP && n == HEAD + COOP_SEATS * (1 + WL_BYTES))
                for (int s = 0; s < session.players; s++)
                    if (m[HEAD + s] < 8) node_of[s] = m[HEAD + s], seat_of_node[m[HEAD + s]] = s, wl_read(&look[s], m + HEAD + COOP_SEATS + s * WL_BYTES), mapped = 1;
        }
        if (in && now - told > 100000000LL) {
            told = now;
            if (session.slot) {
                uint8_t here[16 + WL_BYTES];
                memcpy(here, session.token[session.slot], 16), wl_write(&look[session.slot], here + 16);
                meet_tell(0, MSG_HERE, here, sizeof here);
            }
            else if (have == session.players) {
                uint8_t map[COOP_SEATS * (1 + WL_BYTES)];
                for (int s = 0; s < COOP_SEATS; s++) map[s] = (uint8_t)node_of[s], wl_write(&look[s], map + COOP_SEATS + s * WL_BYTES);
                meet_tell(0xff, MSG_MAP, map, sizeof map);
                static int times;
                mapped = ++times >= 20;   /* (one of these gets through) */
            }
        }
        if (mapped) { hos_looks_session(look, session.players); return 1; }
        Sleep(5);
    }
    return 0;
}
void hos_coop_bye(void) {
    if (!wcn_on()) return;
    for (int i = 0; i < 4; i++) meet_tell(0xff, MSG_BYE, NULL, 0), Sleep(15);
}
void hos_coop_session_begin(void) {
    static const WcLink link = {ticks_send, ticks_receive, ticks_here};
    char own[1100];
    if (!session.slot) session.own = hos_fs_own_save(own, sizeof own) ? wcs_sum(own) : 0;
    if (!meet()) { hos_log("wonder-coop: the others did not come"); hos_coop_over(COOP_SAYS_NOT_ALL); return; }
    uint32_t id;
    memcpy(&id, session.meet, 4);
    AcquireSRWLockExclusive(&lock);
    view.phase = COOP_SESSION;
    ReleaseSRWLockExclusive(&lock);
    const int guesses = hos_rewind_on && !waits_here() ? WC_GUESSES : 0;
    hos_log("wonder-coop: %s input", guesses ? "rollback" : "standard");
    wcn_start(&link, id, session.slot, (uint8_t)((1u << session.players) - 1), guesses ? 0 : 3, guesses);
    wcn_floor(session.delay);
}
void hos_coop_saved(void) {
    if (!hos_coop_session() || session.slot) return;   /* (a guest's own save is never written) */
    static char before[1100];
    char own[1100], name[60];
    const char *why = "";
    if (!before[0]) snprintf(name, sizeof name, "before-%lld", (long long)time(NULL)), coop_path(before, sizeof before, name);
    static int said;
    if (!hos_fs_own_save(own, sizeof own) || !wcs_give_back(session_save, own, before, &session.own, &why)) {
        if (said++ < 5) hos_log("wonder-coop: the session's progress was not put in this PC's save: %s", why);
    } else if (!said++) hos_log("wonder-coop: the session's progress is in this PC's save (as it was before: %s)", before);
}
#else
void hos_coop_session_begin(void) {}
void hos_coop_saved(void) {}
void hos_coop_bye(void) {}
void hos_coop_make_way(void) {}
#endif

static DWORD WINAPI over(LPVOID arg) { (void)arg; start_again(); return 0; }
void hos_coop_over(int why) {   /* (the game's thread stays here: nothing more of the session is played) */
    char path[1100];
    coop_path(path, sizeof path, "ended.txt");
    FILE *f = fopen(path, "w");
    if (f) fprintf(f, "%d\n", why), fclose(f);
#ifdef WONDER_WITH_ONLINE
    wonder_online_disconnect();
#endif
    HANDLE t = CreateThread(NULL, 0, over, NULL, 0, NULL);
    if (t) CloseHandle(t);
    for (;;) Sleep(1000);
}

#ifdef _WIN32
__declspec(dllexport)
#else
__attribute__((visibility("default")))
#endif
int wonder_coop_ui(int action, void *data, unsigned size) {
#ifdef WONDER_WITH_ONLINE
    static int started;
    session_look();
    AcquireSRWLockExclusive(&lock);
    if (!started && !session.on) {
        started = 1, view.says = over_says;
        HANDLE t = CreateThread(NULL, 0, lobby, NULL, 0, NULL);
        if (t) CloseHandle(t);
    }
    int ok = 0;
    if (action == COOP_UI_VIEW && size == sizeof view)
        view.choosing = view.phase == COOP_IDLE && (ask_connection || !wonder_profile_chosen()), view.direct = !wonder_profile_privacy(), view.waits = waits_here(), view.delay = view.phase >= COOP_LOBBY && !view.is_host ? room_delay : delay_here(), memcpy(data, &view, sizeof view), ok = 1;
    else if (action > COOP_UI_VIEW && action < COOP_UI_N && !session.on) {
        asked.action = action, asked.number = data && size == sizeof(int) ? *(const int *)data : 0, asked.text[0] = 0;
        if (action == COOP_UI_JOIN && data) snprintf(asked.text, sizeof asked.text, "%.*s", (int)(size < 31 ? size : 31), (const char *)data);
        ok = 1;
    }
    ReleaseSRWLockExclusive(&lock);
    return ok;
#else
    (void)action, (void)data, (void)size;
    return 0;
#endif
}
/* Online Campaign was chosen in the game's menu: how to connect is asked each time, and what was said last time is gone, but for
   how a session ended, which is said once */
void hos_coop_opened(void) {
#ifdef WONDER_WITH_ONLINE
    WonderCoopView now;
    wonder_coop_ui(COOP_UI_VIEW, &now, sizeof now);   /* (the lobby's thread is there, and knows how the last session ended) */
    AcquireSRWLockExclusive(&lock);
    if (view.phase == COOP_IDLE) {
        ask_connection = 1;
        if (view.says != over_says) view.says = COOP_SAYS_NOTHING;
        over_says = COOP_SAYS_NOTHING;
    }
    ReleaseSRWLockExclusive(&lock);
#endif
}
