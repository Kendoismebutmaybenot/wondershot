/* (Wondershot) Reading the game's save (game_data.sav) for how far the achievements are: the fields the game stores, found by
   their hashes in the save header. Pure C, no file access and no game: the caller reads game_data.sav into memory. The rules
   are in host/wonder_achievement_save.c; the achievements are host/wonder_achievement_list.h. */
#pragma once
#include <stddef.h>
#include <stdint.h>
#include "wonder_achievements.h"
#ifdef __cplusplus
extern "C" {
#endif

/* an achievement no save field tells about: nothing is known, never "reached" */
#define HOS_ACH_SAVE_SILENT 0xffffffffu

/* what a save file has: how far each achievement is, or HOS_ACH_SAVE_SILENT. 0: not a save this reads (too short, another layout, offsets past its end) */
int hos_ach_save_read(const uint8_t *file, size_t size, uint32_t have[HOS_ACH_COUNT]);

#ifdef __cplusplus
}
#endif
