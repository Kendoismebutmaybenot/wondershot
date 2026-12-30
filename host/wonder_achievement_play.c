/* (Wondershot, Wonder Switch 2 main ec47e6f8) The achievements' view of the game: the lifted code calls these
   (nx2/oot_patches.py, patch_wonder_achievements), they read the game and note what happened, and the rules
   (host/wonder_achievement_play.h) judge it. Nothing of the game's is written.

   What a tick notes is in one struct that a rewound session puts back (wonder_rewind.c), so a tick run again notes it once.
   With no session the frame's hook judges what was noted; in one, the session says which ticks are sure (wonder_coop.c).

   The game's layout used here: a damage component's actor at +0x10 and health at +0x38, the actor's
   components at +0x210 (count +0x208), PlayerComponent 0x24 (player number +0xc8, character +0xd0), damage reaction 0x2b, the power-up's 0x30 (its mode +0x24, 0 Small). A pending
   hit's cost +0x90, reaction +0x9c, death +0xa0, table +0xa8. The player manager ([[83b22fa0]+0x50]): players +0x1808, a local flag per
   player +0x1088, a death flag per player +0xf68. f_801d30a0(int *out, player, 1) gives the badge on, -1 none. A course's end
   (f_81092990) has its CourseResult at +4 of its argument and fills the result object at +0x48 of the course context, the
   goal pole's top at +0x826. The attraction score object ([[[[[83b2fff8]+0x40]+8]+8]]+0x118]+0x90) acts when its first
   byte is set. */
#include "hos.h"
#include "wonder_achievement_play.h"
#include "wonder_achievement_save.h"
#include "wonder_achievements.h"
#include "wonder_coop.h"
#include "wonder_coop_net.h"
#include "wonder_coop_room.h"
#include "wonder_damage.h"       /* (WONDER_CHEAT_BUILD_ID) */
#include "../gpu/vk/vk_api.h"    /* (HOS_OPT_WONDER_*) */
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern const char *hos_user_dir;
int rx_option(int id, int otherwise);
int hos_wonder_online_now(void);   /* (host/nn_vi.c) */
uint64_t hos_call_guest(Ctx *c, uint64_t fn, uint64_t x0, uint64_t x1, uint64_t x2, uint64_t x3);

#define PLAYERS 12
#define RING 1024u
#define BUMPED 60         /* a player's ticks after a bump in which a power-up gone is the bump's doing */
#define BADGE_AGAIN 128   /* a player's ticks between two looks at their badge */

static struct {   /* what a tick changes (hos_rewind_host) */
    uint32_t head, frames;
    uint64_t coins_of;   /* the course's coin manager, 0 between courses */
    int flags;           /* its course's (ap_flags) */
    int players, players_kept;   /* how many play it, and for how many frames yet that holds (ap_players) */
    uint8_t dead[PLAYERS], badge_wait[PLAYERS], bumped[PLAYERS];
    int16_t mode[PLAYERS], badge[PLAYERS];   /* as last noted, -1 not yet */
    ApEvent ring[RING];
} now;
static SRWLOCK ring_lock = SRWLOCK_INIT;   /* the game's threads note, one reads */
static uint32_t judged;                    /* events read: not rewound, a judged tick is never undone */
static int on;
static volatile LONG opened;               /* the course whose stage was last opened */
static ApRun run;
static ApStreak streak;

void hos_ach_play_rewind_state(void) {
    void hos_rewind_host(void *at, size_t size);
    hos_rewind_host(&now, sizeof now);
}

/* ---- the save -------------------------------------------------------------------------------------------------- */
/* This PC's player's own save, also in an Online Campaign (the host's has the session's progress merged in by then,
   hos_coop_saved; a guest's is as they left it). 1 when read */
static int save_read(uint32_t have[HOS_ACH_COUNT]) {
    static uint8_t file[1 << 19];   /* (about 26 KB) */
    static SRWLOCK one = SRWLOCK_INIT;
    char path[1200];
#ifdef WONDER_WITH_ONLINE   /* (every Wonder build) */
    int hos_fs_own_save(char *out, size_t cap);   /* (nn_fs.c) */
    if (!hos_fs_own_save(path, sizeof path - 16)) return 0;
#else
    return 0;
#endif
    strcat(path, "/game_data.sav");
    AcquireSRWLockExclusive(&one);
    FILE *f = fopen(path, "rb");
    size_t n = f ? fread(file, 1, sizeof file, f) : 0;
    const int whole = f && !ferror(f) && n < sizeof file;
    if (f) fclose(f);
    const int ok = whole && hos_ach_save_read(file, n, have);
    ReleaseSRWLockExclusive(&one);
    for (int i = 0; ok && i < HOS_ACH_COUNT; i++)
        if (have[i] == HOS_ACH_SAVE_SILENT) have[i] = 0;
    return ok;
}

void hos_ach_play_saved(void) {   /* (host/nn_fs.c: the game committed its save) */
    uint32_t have[HOS_ACH_COUNT];
    if (!on || !save_read(have)) return;
    for (int i = 0; i < HOS_ACH_COUNT; i++)
        if (have[i]) hos_ach_progress(i, have[i]);
}

/* ---- casual ---------------------------------------------------------------------------------------------------- */
/* A gameplay cheat of the Cheats tab, or of a mod. Duplicate characters and the colours only look, and
   Yoshi & Nabbit damage makes the game harder, not easier: they do not count. Online the Cheats tab's
   are locked whatever it holds (wonder_damage.c) */
static void casual_look(void) {
    int hos_cheats_on(void);   /* (cheats.c) */
    static const struct { int option; const char *name; } cheats[] = {
        {HOS_OPT_WONDER_LIVES, "99 lives"},
        {HOS_OPT_WONDER_INVINCIBLE, "invincibility"}, {HOS_OPT_WONDER_MOON_JUMP, "moon jump"},
        {HOS_OPT_WONDER_DOUBLE_SPEED, "speed cheat"}};
    if (!hos_wonder_online_now())
        for (unsigned i = 0; i < sizeof cheats / sizeof *cheats; i++)
            if (rx_option(cheats[i].option, 0)) hos_ach_casual(cheats[i].name);
    if (hos_cheats_on()) hos_ach_casual("a mod's cheat");
}

/* ---- start ----------------------------------------------------------------------------------------------------- */
void hos_ach_play_begin(void) {   /* (hos_main.c: the profile is chosen, the mods are read, the game has not run) */
    int hos_control_mem_level(const char *v), hos_mods_change_play(void);
    if (on || strcmp(hos_main_build_id, WONDER_CHEAT_BUILD_ID)) return;
    char version[40] = "dev", note[220];
    FILE *f = fopen("wondershot_version.txt", "r");
    if (f) {
        if (fscanf(f, " version=%39s", version) != 1) strcpy(version, "dev");
        fclose(f);
    }
    const char *dir = getenv("WONDER_PROFILE_DIR");
    if (!hos_ach_start(dir && *dir ? dir : hos_user_dir, version)) return;
    uint32_t have[HOS_ACH_COUNT];
    if (save_read(have)) {
        for (int i = 0; i < HOS_ACH_COUNT; i++)
            if (have[i]) hos_ach_progress_before(i, have[i]);
        hos_ach_save_loaded();
    }
    if (hos_ach_note_get("streak", note, sizeof note)) ap_streak_read(&streak, note);
    if (getenv("HOS_CONTROL") && hos_control_mem_level(getenv("HOS_CONTROL_MEM")) == 2) hos_ach_casual("the control bridge writes memory");
    if (hos_mods_change_play()) hos_ach_casual("a mod that changes the game");
    on = 1;
    casual_look();
}

/* ---- noting ---------------------------------------------------------------------------------------------------- */
static void note(int kind, int player, int counted, uint32_t amount, uint32_t arg) {
    const uint32_t tick = hos_wonder_coop_on() ? hos_wonder_coop_tick() : 0;
    static int full;
    AcquireSRWLockExclusive(&ring_lock);
    if (now.head - judged < RING) {
        now.ring[now.head % RING] = (ApEvent){tick, amount, arg, (uint8_t)kind, (uint8_t)player, (uint8_t)counted};
        now.head++;
    } else if (!full++) hos_log("achievements: too much happened at once: some of it is not counted");
    ReleaseSRWLockExclusive(&ring_lock);
}

static void earned(const ApResult *r) {
    static const struct { int number, index; } in_course[] = {
        {34, ACH_ID_34}, {35, ACH_ID_35}, {36, ACH_ID_36}, {37, ACH_ID_37}, {38, ACH_ID_38},
        {39, ACH_ID_39}, {40, ACH_ID_40}, {46, ACH_ID_46}, {47, ACH_ID_47}, {48, ACH_ID_48}};
    if (r->coins) hos_ach_coins(r->coins);
    if (r->streak) {
        char text[64];
        ap_streak_text(&streak, text, sizeof text);
        hos_ach_note("streak", text);
        hos_ach_streak(ACH_ID_36, (uint32_t)streak.n);
    }
    for (unsigned i = 0; i < sizeof in_course / sizeof *in_course; i++)
        if (r->unlock >> in_course[i].number & 1) hos_ach_unlock(in_course[i].index);
}

/* HOS_ACH_DIAG=1: every event of a course in the log, as it is judged */
static int diag(void) {
    static int said = -1;
    if (said < 0) {
        const char *e = getenv("HOS_ACH_DIAG");
        said = e && *e && strcmp(e, "0") != 0;
    }
    return said;
}
/* what was noted in ticks below `sure` */
static void judge(uint32_t sure) {
    for (;;) {
        ApEvent e;
        AcquireSRWLockExclusive(&ring_lock);
        const int have = judged != now.head && now.ring[judged % RING].tick < sure;
        if (have) e = now.ring[judged % RING], judged++;
        ReleaseSRWLockExclusive(&ring_lock);
        if (!have) return;
        ApResult r = {0, 0, 0};
        if (diag()) {
            static const char *const kinds[] = {"start", "coin", "ten", "hit", "death", "mode", "badge", "reload", "end", "gone"};
            hos_log("achievements: %s player %d%s, %u, %#x (tick %u)", kinds[e.kind], e.player + 1, e.counted ? "" : " (not counted)",
                    e.amount, e.arg, e.tick);
        }
        ap_step(&run, &streak, &e, hos_coop_session(), &r);
        if (r.unlock && diag()) hos_log("achievements: earned %#llx", (unsigned long long)r.unlock);
        earned(&r);
    }
}

void hos_ach_play_confirm(uint32_t sure) {   /* (wonder_coop.c, on the game's main thread: every tick below is as played) */
    if (on) judge(sure);
}

/* ---- reading the game ------------------------------------------------------------------------------------------- */
static uint64_t manager_of(Ctx *c, uint64_t base) {
    const uint64_t holder = recomp_load64(c, base + 0x83b22fa0ULL);
    return holder ? recomp_load64(c, holder + 0x50) : 0;
}
static int players_of(Ctx *c, uint64_t manager) {
    const uint32_t n = manager ? (uint32_t)recomp_load32(c, manager + 0x1808) : 0;
    return n <= PLAYERS ? (int)n : 0;
}
/* One of this PC's whose doings count: in an Online Campaign the player of this PC's slot, in the game's own online play the
   local ones, else every player at this PC */
static int counted(Ctx *c, uint64_t base, uint32_t player) {
    if (player >= PLAYERS) return 0;
    if (hos_coop_session()) return (int)player == (wcn_on() ? wcn_slot() : 0);
    if (!hos_wonder_online_now()) return 1;
    const uint64_t manager = manager_of(c, base);
    return manager && recomp_load32(c, manager + 0x1088 + (uint64_t)player * 4) != 0;
}
static int in_attraction(Ctx *c, uint64_t base) {
    uint64_t at = recomp_load64(c, base + 0x83b2fff8ULL);
    if (at) at = recomp_load64(c, at + 0x40);
    if (at) at = recomp_load64(c, at + 8);
    if (at) at = recomp_load64(c, at + 8);
    if (at) at = recomp_load64(c, at);
    if (at) at = recomp_load64(c, at + 0x118);
    if (at) at = recomp_load64(c, at + 0x90);
    return at && (recomp_load8(c, at) & 1);
}
/* a damage component that is a player's: their number and actor, else -1 */
static int player_of(Ctx *c, uint64_t component, uint64_t *actor_out) {
    const uint64_t actor = component ? recomp_load64(c, component + 0x10) : 0;
    const uint64_t list = actor ? recomp_load64(c, actor + 0x210) : 0;
    if (!list || (uint32_t)recomp_load32(c, actor + 0x208) <= 0x30 || recomp_load64(c, list + 0x2b * 8) != component) return -1;
    const uint64_t player = recomp_load64(c, list + 0x24 * 8);
    if (!player || player == actor || player == component) return -1;
    const uint32_t number = (uint32_t)recomp_load32(c, player + 0xc8);
    *actor_out = actor;
    return number < PLAYERS ? (int)number : -1;
}
static int badge_on(Ctx *c, int player) {   /* asks the game */
    const Ctx keep = *c;
    c->x[31] = (keep.x[31] - 0x100) & ~15ULL;
    const uint64_t out = c->x[31];
    recomp_store32(c, out, (uint32_t)-1);
    hos_call_guest(c, 0x801d30a0ULL, out, (uint64_t)player, 1, 0);
    const int id = (int)recomp_load32(c, out);
    *c = keep;
    return id != -1;
}
static void look_again(void) {   /* every player's power-up and badge are noted anew */
    for (int i = 0; i < PLAYERS; i++) now.mode[i] = now.badge[i] = -1, now.badge_wait[i] = now.bumped[i] = 0;
}
static void deaths_so_far(Ctx *c, uint64_t base) {
    const uint64_t manager = manager_of(c, base);
    for (int i = 0; i < PLAYERS; i++) now.dead[i] = manager ? recomp_load8(c, manager + 0xf68 + 2 * (uint64_t)i) & 1 : 0;
}

/* ---- the hooks -------------------------------------------------------------------------------------------------- */
/* a path the game opens (host/nn_fs.c) */
void hos_ach_play_open(const char *path) {
    if (!on || !path) return;
    const int course = ap_stage(path);
    if (course >= 0) InterlockedExchange(&opened, course);
}

/* the game's frame (f_801db9b0): who died, and, with no session, what has been noted */
void hos_ach_play_frame(Ctx *c, uint64_t base) {
    if (!on) return;
    if (!(now.frames++ & 63)) casual_look();
    if (now.coins_of) {
        const uint64_t manager = manager_of(c, base);
        const int n = players_of(c, manager);
        ap_players(&now.players, &now.players_kept, n);
        for (int i = 0; i < n; i++) {
            const uint8_t dead = recomp_load8(c, manager + 0xf68 + 2 * (uint64_t)i) & 1;
            if (dead && !now.dead[i]) note(APE_DEATH, i, counted(c, base, (uint32_t)i), 0, 0);
            now.dead[i] = dead;
        }
    }
    if (!hos_wonder_coop_on()) judge(UINT32_MAX);
}

/* the course's coin manager's frame (f_802065f0, x0): the first one of a new manager is a course's start */
void hos_ach_play_course(Ctx *c, uint64_t base) {
    if (!on || !c->x[0] || c->x[0] == now.coins_of) return;
    const int course = (int)opened;
    now.coins_of = c->x[0], now.flags = ap_flags(course), now.players = now.players_kept = 0;
    look_again();
    deaths_so_far(c, base);
    casual_look();
    note(APE_START, 0, 0, 0, (uint32_t)course);
}
/* the course context is torn down (f_81092420) */
void hos_ach_play_gone(Ctx *c) {
    (void)c;
    if (!on || !now.coins_of) return;
    now.coins_of = 0, now.flags = 0;
    note(APE_GONE, 0, 0, 0, 0);
}
/* the course starts over (f_810927f0, w1: 1 the whole course) */
void hos_ach_play_reload(Ctx *c, uint64_t base) {
    if (!on || !now.coins_of) return;
    look_again();
    deaths_so_far(c, base);
    note(APE_RELOAD, 0, 0, c->x[1] & 1, 0);
}
/* the course's end (in f_81092990, its result filled: x20 the course context, x19 the argument) */
void hos_ach_play_end(Ctx *c, uint64_t base) {
    if (!on || !now.coins_of) return;
    const uint32_t kind = (uint32_t)recomp_load32(c, c->x[19] + 4);
    const uint64_t result = recomp_load64(c, c->x[20] + 0x48);
    const uint32_t pole = result && kind == 1 ? recomp_load8(c, result + 0x826) & 1 : 0;
    ap_players(&now.players, &now.players_kept, players_of(c, manager_of(c, base)));
    note(APE_END, 0, 0, kind, pole | (uint32_t)now.players << 8);
}
/* yellow coins gained (f_8108b4b0 and f_8108b860's yellow write) */
void hos_ach_play_coin(Ctx *c, uint32_t player, uint32_t amount, uint64_t base) {
    if (!on || !amount || amount > 100 || !counted(c, base, player) || in_attraction(c, base)) return;
    note(APE_COIN, (int)player, 1, amount, 0);
}
/* a coin is taken (f_8108b860: x1 its type, 5 the 10-flower coin; x2 the coin's actor, +8 the player) */
void hos_ach_play_flower(Ctx *c, uint64_t base) {
    if (!on || !now.coins_of || recomp_load32(c, c->x[1]) != 5) return;
    const uint32_t player = (uint32_t)recomp_load32(c, c->x[2] + 8);
    if (counted(c, base, player)) note(APE_TEN, (int)player, 1, 0, (uint32_t)recomp_load64(c, c->x[2]));
}
/* a damage component's tick (f_80434490, x0): a player's power-up, and in a palace their badge */
void hos_ach_play_player(Ctx *c, uint64_t base) {
    if (!on || !now.coins_of) return;
    uint64_t actor = 0;
    const int n = player_of(c, c->x[0], &actor);
    if (n < 0 || !counted(c, base, (uint32_t)n)) return;
    const uint64_t power = recomp_load64(c, recomp_load64(c, actor + 0x210) + 0x30 * 8);
    if (power) {
        const int mode = (int)(recomp_load32(c, power + 0x24) & 0x7f);
        if (now.bumped[n]) {
            now.bumped[n]--;
            if (!mode && now.mode[n] > 0) now.bumped[n] = 0, note(APE_HIT, n, 1, 0, 0);
        }
        if (mode != now.mode[n]) now.mode[n] = (int16_t)mode, note(APE_MODE, n, 1, (uint32_t)mode, 0);
    }
    if (!(now.flags & AP_PALACE)) return;
    if (now.badge_wait[n]) { now.badge_wait[n]--; return; }
    now.badge_wait[n] = BADGE_AGAIN - 1;
    const int badge = badge_on(c, n);
    if (badge != now.badge[n]) now.badge[n] = (int16_t)badge, note(APE_BADGE, n, 1, (uint32_t)badge, 0);
}
/* a hit about to be applied (the two damage sites, x19 the component). One that takes the health left (+0x38) is a death: the
   manager's flag stays up from a player's first one on, also over Restart Course, so it cannot tell of the next */
void hos_ach_play_hit(Ctx *c, uint64_t base) {
    if (!on || !now.coins_of) return;
    const uint64_t component = c->x[19];
    const WdHit hit = {(int16_t)recomp_load16(c, component + 0x90), (int)recomp_load32(c, component + 0x9c),
                       (int)recomp_load32(c, component + 0xa0), (int)recomp_load32(c, component + 0xa8)};
    if (hit.damage <= 0 && hit.reaction <= WD_IGNORE) return;
    uint64_t actor = 0;
    const int n = player_of(c, component, &actor), health = (int16_t)recomp_load16(c, component + 0x38);
    if (n < 0) return;
    const int mine = counted(c, base, (uint32_t)n);
    const uint64_t player = recomp_load64(c, recomp_load64(c, actor + 0x210) + 0x24 * 8);
    if (!mine) ;
    else if (ap_hurts((uint32_t)recomp_load32(c, player + 0xd0), &hit)) note(APE_HIT, n, 1, (uint32_t)hit.damage, (uint32_t)hit.reaction);
    else {
        now.bumped[n] = BUMPED;
        if (diag()) hos_log("achievements: player %d bumped, reaction %d", n + 1, hit.reaction);
    }
    if (health > 0 && hit.damage >= health) note(APE_DEATH, n, mine, 0, (uint32_t)hit.death);
}
