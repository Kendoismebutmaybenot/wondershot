/* (Wondershot) Achievements: what is unlocked, how far the others are, and the coins picked up so far, for the local user who
   plays (host/wonder_profiles.h), in <profile>/achievements.txt. The list is wonder_achievement_list.h. The one layer under the
   menus, the notice shown when one is unlocked, and RecompLauncher (third_party/recomp-achievements).

   The game's threads only change a few numbers under a lock: files and the launcher's connection are a thread's of our own.
   Everything here is safe before hos_ach_start and after hos_ach_stop: nothing happens. */
#pragma once
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif

enum {
#define ACH(id, event, title, description, category, points, type, bonus, secret, target, icon) ACH_ID_##id,
#include "wonder_achievement_list.h"
    HOS_ACH_COUNT
};   /* (an achievement's place in the list, by its id: ACH_ID_1 is 0) */
enum {
#define ACH_CAT(id, title, icon) ACH_##id,
#include "wonder_achievement_list.h"
    HOS_ACH_CATEGORIES
};

/* How one was unlocked. BEFORE: a save had it already when it was first looked at. CASUAL: with a cheat, a gameplay mod or a
   debug tool in use. Both count in the menus as any other */
enum { HOS_ACH_LOCKED, HOS_ACH_LIVE, HOS_ACH_BEFORE, HOS_ACH_CASUAL };

typedef struct {
    int index;             /* in: which (0 .. HOS_ACH_COUNT - 1) */
    int how;               /* HOS_ACH_* */
    int64_t when;          /* seconds since 1970, 0 when locked */
    uint32_t have, want;   /* its progress, never past want */
} HosAchItem;
typedef struct {
    int unlocked, count;   /* all of them, bonus ones too */
    int points, points_all;   /* of the unlocked ones, and of the whole list */
    int percent;           /* of those that are no bonus, 100 only with all of them */
    uint64_t coins;        /* picked up so far */
} HosAchTotals;

/* dir: the user's folder (a trailing separator or none). version: Wondershot's, for the launcher. Reads the file, starts the
   thread. 0 when it cannot (nothing is counted then; the game goes on) */
int hos_ach_start(const char *dir, const char *version);
void hos_ach_stop(void);          /* what is not yet written is, and the launcher told. Safe more than once */

/* From the game. An index out of range is ignored; one unlocked already stays as it is, but LIVE replaces BEFORE and CASUAL for
   the launcher, which keeps the better one itself */
void hos_ach_unlock(int index);                  /* earned now */
void hos_ach_unlock_before(int index);           /* a save had it */
void hos_ach_progress(int index, uint32_t have); /* a count as the save has it: the highest is kept; at its target it is unlocked, once (told again, it stays as it was earned) */
void hos_ach_progress_before(int index, uint32_t have);
void hos_ach_streak(int index, uint32_t have);   /* a count that can go back (the same, not kept at its highest) */
void hos_ach_coins(uint32_t n);                  /* n coins picked up: the four coin achievements follow */
/* A few words of the game's own kept in the same file: key one word (a-z, 0-9, _), text at most 200 printable characters */
void hos_ach_note(const char *key, const char *text);
int hos_ach_note_get(const char *key, char *out, size_t cap);   /* 0 when there is none */
void hos_ach_save_loaded(void);                  /* a save was read (rl_ach_save_loaded) */
void hos_ach_casual(const char *reason);         /* from now on, until the game closes, unlocks are CASUAL. Each reason is told once */

/* For the menus and the notice (any thread) */
int hos_ach_item(HosAchItem *item);              /* 0 with an index out of range */
void hos_ach_totals(HosAchTotals *out);
int hos_ach_notice_next(void);                   /* the next one just unlocked (LIVE or CASUAL) to show, -1 none. None while the launcher shows its own */
int hos_ach_notices(int set);                    /* the notice on (1) or off (0); set -1 asks only. Kept in the user's file */

/* The renderer's way to the above (gpu/vk, another module: found by name in the game's own) */
enum { HOS_ACH_UI_ITEM, HOS_ACH_UI_TOTALS, HOS_ACH_UI_NOTICE_NEXT, HOS_ACH_UI_NOTICES };
#ifdef _WIN32
__declspec(dllexport)
#else
__attribute__((visibility("default")))
#endif
int wonder_ach_ui(int action, void *data, unsigned size);   /* ITEM: HosAchItem. TOTALS: HosAchTotals. NOTICES: int in and out (see hos_ach_notices) */
#ifdef __cplusplus
}
#endif
