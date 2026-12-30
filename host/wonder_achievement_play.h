/* (Wondershot) The achievements that are judged in a course (34-40, 46-48): what a run is and when it earns one. Plain C over
   the events host/wonder_achievement_play.c gathers from the game, so tests/test_wonder_achievement_play.py plays whole runs
   with it alone. */
#pragma once
#include <stdint.h>
#include <string.h>
#include "wonder_damage.h"

/* a course of the game by its stage number (Stage/StageParam/CourseNNN_Course); one not listed counts for none */
enum { AP_MAIN = 1,        /* a course of the map: not an arena, race or bonus room */
       AP_PALACE = 2, AP_SPECIAL = 4, AP_POLE = 8,
       AP_TEN = 16,        /* three 10-flower coins and a goal pole */
       AP_COURSE = 32 };   /* listed at all */
static inline int ap_flags(int num) {
    enum { M = AP_MAIN, L = AP_PALACE, S = AP_SPECIAL, P = AP_POLE, T = AP_TEN };
    static const struct { uint16_t num; uint8_t flags; } courses[] = {
        {1,M|P|T}, {2,M|P|T}, {3,M|P|T}, {4,M|P|T}, {5,M|P|T}, {6,M|P|T}, {7,M|P|T}, {8,M|P|T}, {9,M|P|T}, {10,M|P|T}, {12,M|P|T},
        {13,M|P|T}, {14,M|P|T}, {15,M|P|T}, {16,M|P|T}, {17,M|P|T}, {18,M|P|T}, {19,M|P|T}, {20,M|P|T}, {21,M|P|T}, {22,M|P|T},
        {23,M|P|T}, {24,M|P|T}, {25,M|P|T}, {26,M|P|T}, {27,M|P|T}, {30,M|P|T}, {31,M|P|T}, {32,M|P|T}, {33,M|P|T}, {34,M|P|T},
        {35,M|P|T}, {36,M|P|T}, {37,M|P|T}, {38,M|P|T}, {39,M|P|T}, {40,M|P|T}, {41,M|P|T}, {42,M|P|T}, {43,M|P|T}, {44,M|P|T},
        {46,M|P|T}, {47,M|P|T}, {48,M|P|T}, {49,M|P|T}, {50,M|P|T}, {51,M|P|T}, {52,M|P|T}, {53,M|P|T}, {54,M|P|T}, {55,M|P|T},
        {56,M|P|T}, {57,M|P|T}, {58,M|P|T}, {59,M|P|T}, {61,M|P|T}, {62,M|P|T}, {63,M|P|T}, {64,M|P|T}, {100,M}, {101,M}, {102,M},
        {150,M|L}, {151,M|L}, {152,M|L}, {153,M|L}, {200,0}, {201,0}, {202,0}, {250,0}, {251,0}, {252,0}, {253,0}, {254,0}, {255,0},
        {290,M}, {300,M|P|T}, {301,M|P|T}, {302,M|P|T}, {303,M|P|T}, {304,M|P|T}, {305,M|P|T}, {306,M|P|T}, {307,M|P|T}, {308,M|P|T},
        {309,M|P|T}, {310,M|P|T}, {311,M|P|T}, {312,M|P|T}, {313,M|P|T}, {314,M|P|T}, {315,M|P|T}, {316,M|P|T}, {317,M|P|T},
        {318,M|P|T}, {319,M|P|T}, {400,0}, {401,0}, {402,0}, {403,0}, {404,0}, {405,0}, {406,0}, {407,0}, {408,0}, {409,0}, {410,0},
        {411,0}, {412,0}, {413,0}, {414,0}, {415,0}, {416,0}, {417,0}, {418,0}, {850,M|S|P|T}, {851,M|S|P|T}, {852,M|S|P|T},
        {853,M|S|P|T}, {854,M|S|P|T}, {855,M|S|P|T}, {856,M|S|P|T}, {857,M|S|P|T}, {858,M|S|P|T}, {859,M|S|P|T},
    };
    for (unsigned i = 0; i < sizeof courses / sizeof *courses; i++)
        if (courses[i].num == num) return courses[i].flags | AP_COURSE;
    return 0;
}

/* The stage a path the game opens names: its course number, 0 for the world map or the title, -1 anything else. A course's
   StageParam is opened each time it is entered; its StageLoadInfo not always (DefaultCourse's then), the map's own always */
static inline int ap_stage(const char *path) {
    const char *s = strstr(path, "/Stage/Stage");
    if (!s) return -1;
    if (!strncmp(s, "/Stage/StageParam/", 18)) s += 18;
    else if (!strncmp(s, "/Stage/StageLoadInfo/", 21)) s += 21;
    else return -1;
    if (!strncmp(s, "World", 5) || !strncmp(s, "DefaultWorldMap", 15) || !strncmp(s, "Title", 5)) return 0;
    if (strncmp(s, "Course", 6)) return -1;
    int n = 0;
    for (int i = 6; i < 9; i++) {
        if (s[i] < '0' || s[i] > '9') return -1;
        n = n * 10 + s[i] - '0';
    }
    return strncmp(s + 9, "_Course.", 8) ? -1 : n;
}

/* A reaction is not always damage: bumps come here too, with a cost of 0. Damage costs health, or a power-up: then the cost is
   0 and the reaction says so. Yoshi and Nabbit lose neither, their knockback is what a hit is to them */
static inline int ap_hurts(uint32_t character, const WdHit *hit) { return hit->damage > 0 || wd_qualifies(wd_character(character), hit); }

enum { APE_START,    /* arg: the course */
       APE_COIN,     /* amount: yellow coins */
       APE_TEN,      /* arg: the 10-flower coin's actor */
       APE_HIT,      /* amount: its cost, arg: its reaction (only for the log) */
       APE_DEATH,    /* any player's; counted: one of this PC's */
       APE_MODE,     /* amount: the power-up, 0 Small */
       APE_BADGE,    /* amount: 1 a badge is on */
       APE_RELOAD,   /* amount: 1 the whole course again, 0 from a checkpoint */
       APE_END,      /* amount: the game's CourseResult (1 Clear, else none); arg: pole top | players << 8 */
       APE_GONE };
typedef struct { uint32_t tick, amount, arg; uint8_t kind, player, counted; } ApEvent;

/* How many play the course: the most of the last AP_PLAYERS_KEEP frames. The game signs its players off as a course is left,
   up to a second before its end is told; one who left the game earlier is gone from the number too */
#define AP_PLAYERS_KEEP 600
static inline void ap_players(int *players, int *kept, int n) {
    if (n >= *players) *players = n, *kept = AP_PLAYERS_KEEP;
    else if (*kept > 0) --*kept;
    else if (n) *players = n, *kept = AP_PLAYERS_KEEP;
}

#define AP_STREAK 5
typedef struct { uint16_t course[AP_STREAK]; int n; } ApStreak;
typedef struct {
    int course, active, players, nten;
    uint32_t ten[3];
    uint8_t damaged, died, anyone_died, small_seen, big, coin, badge_seen, badge;
} ApRun;
typedef struct {
    uint64_t unlock;   /* bit n: the achievement numbered n */
    uint32_t coins;    /* picked up */
    int streak;        /* the streak changed */
} ApResult;

static inline void ap_fresh(ApRun *r, int course) {
    memset(r, 0, sizeof *r);
    r->course = course, r->active = (ap_flags(course) & AP_COURSE) != 0;
}
static inline void ap_break(ApStreak *s, ApResult *out) {
    if (s->n) s->n = 0, out->streak = 1;
}
static inline void ap_clear(ApRun *r, ApStreak *s, int session, int pole_top, int players, ApResult *out) {
    const int f = ap_flags(r->course), clean = !r->damaged && !r->died;
    #define AP_EARN(id, when) if (when) out->unlock |= 1ull << (id)
    AP_EARN(34, (f & AP_PALACE) && clean);
    AP_EARN(35, (f & AP_SPECIAL) && clean);
    if (f & AP_MAIN) {
        if (!clean) ap_break(s, out);
        else {
            int had = 0;
            for (int i = 0; i < s->n; i++) had |= s->course[i] == r->course;
            if (!had && s->n < AP_STREAK) s->course[s->n++] = (uint16_t)r->course, out->streak = 1;
            AP_EARN(36, s->n >= AP_STREAK);
        }
    }
    AP_EARN(37, (f & AP_TEN) && r->nten >= 3 && pole_top);
    AP_EARN(38, (f & AP_MAIN) && r->small_seen && !r->big && !r->died);
    AP_EARN(39, (f & AP_POLE) && !r->coin);
    AP_EARN(40, (f & AP_PALACE) && r->badge_seen && !r->badge);
    AP_EARN(46, players >= 2);
    AP_EARN(47, players >= 2 && !r->anyone_died);
    AP_EARN(48, session);
    #undef AP_EARN
}
/* one event, in the order the game had them; session: an Online Campaign, where only events that are sure arrive here */
static inline void ap_step(ApRun *r, ApStreak *s, const ApEvent *e, int session, ApResult *out) {
    if (e->kind == APE_COIN && e->counted) out->coins += e->amount;
    if (e->kind == APE_START) {
        if (!r->active || r->course != (int)e->arg) ap_fresh(r, (int)e->arg);
        return;
    }
    if (e->kind == APE_RELOAD) {
        if (e->amount) ap_fresh(r, r->course);
        else {   /* the checkpoint keeps the run: nobody was left, so a life went */
            r->nten = 0, r->died = r->anyone_died = 1;
            if (r->active && (ap_flags(r->course) & AP_MAIN)) ap_break(s, out);
        }
        return;
    }
    if (!r->active) return;
    switch (e->kind) {
    case APE_COIN: if (e->counted) r->coin = 1; break;
    case APE_TEN: {
        int had = 0;
        for (int i = 0; i < r->nten; i++) had |= r->ten[i] == e->arg;
        if (e->counted && !had && r->nten < 3) r->ten[r->nten++] = e->arg;
        break;
    }
    case APE_HIT:   /* (the streak goes with the hit: Exit or Restart after it does not save it) */
        if (e->counted) {
            r->damaged = 1;
            if (ap_flags(r->course) & AP_MAIN) ap_break(s, out);
        }
        break;
    case APE_DEATH:
        r->anyone_died = 1;
        if (e->counted) {
            r->died = 1;
            if (ap_flags(r->course) & AP_MAIN) ap_break(s, out);
        }
        break;
    case APE_MODE:
        if (e->counted) { if (e->amount) r->big = 1; else r->small_seen = 1; }
        break;
    case APE_BADGE:
        if (e->counted) { r->badge_seen = 1; if (e->amount) r->badge = 1; }
        break;
    case APE_END:
        r->active = 0;
        if (e->amount == 1) ap_clear(r, s, session, e->arg & 1, (int)(e->arg >> 8), out);
        break;
    case APE_GONE: r->active = 0; break;
    }
}

/* the streak as the note that keeps it (hos_ach_note): its courses, spaces between */
static inline void ap_streak_text(const ApStreak *s, char *out, size_t cap) {
    size_t at = 0;
    if (cap) out[0] = 0;
    for (int i = 0; i < s->n && at + 5 < cap; i++) {
        const unsigned n = s->course[i];
        if (i) out[at++] = ' ';
        out[at++] = (char)('0' + n / 100 % 10), out[at++] = (char)('0' + n / 10 % 10), out[at++] = (char)('0' + n % 10);
        out[at] = 0;
    }
}
static inline void ap_streak_read(ApStreak *s, const char *text) {
    s->n = 0;
    while (*text && s->n < AP_STREAK) {
        int n = 0;
        while (*text >= '0' && *text <= '9' && n < 1000) n = n * 10 + *text++ - '0';
        if (ap_flags(n) & AP_MAIN) s->course[s->n++] = (uint16_t)n;
        while (*text && (*text < '0' || *text > '9')) text++;
    }
}
