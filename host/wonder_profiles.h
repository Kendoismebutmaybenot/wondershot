/* Local users (issue 85): each has its own name, picture, online identity and saves. One implementation for the game
   (--profile <id>, WONDERSHOT_PROFILE, the Insert menu) and both Builders (<game> --profiles <command>).

   The first user, "default", is the install as it always was: its identity stays in user/online (or WONDER_PROFILE_DIR) and
   its saves in the folder that identity names; nothing is moved. Others live in <user>/profiles/<id>/online with a save id
   of their own, so their saves are <user>/save/<that id>. <user>/profiles.txt lists them and remembers the choice; it does
   not exist until a second user is made. */
#pragma once
#include <stdio.h>

#define HOS_PROFILES_MAX 16

/* The game's start: chooses the user (on a restart the one the game restarting named, else requested (--profile), else
   WONDERSHOT_PROFILE, else the remembered one), remembers an explicit choice, points WONDER_PROFILE_DIR at it and holds its
   lock until the process ends: one game per user. restarted_from is the process a restart came from (HOS_RESTART_OF on
   Windows, this process's own id where a restart is an exec), 0 for none. 0 when the game must not start
   (hos_profiles_error says why) */
int hos_profiles_start(const char *user_dir, const char *requested, unsigned long restarted_from);
/* The game is about to start itself again: it comes back as the same user, or as the one the Insert menu chose, whatever
   --profile its command line still holds */
void hos_profiles_restarting(void);
const char *hos_profiles_error(void);
/* One management command (the words after --profiles). Writes "@@profiles <json>" or "@@error <text>" to out; the exit code */
int hos_profiles_command(const char *user_dir, int argc, char **argv, FILE *out);

/* The Insert menu's, after hos_profiles_start */
enum { HOS_PROFILES_COUNT, HOS_PROFILES_CURRENT, HOS_PROFILES_NAME, HOS_PROFILES_SWITCH, HOS_PROFILES_CREATE,
       HOS_PROFILES_RENAME };
/* COUNT, CURRENT: a number. NAME: index's name into name, 1. SWITCH: index is used from the next start, 1. CREATE: a new
   user, its index. -1 when it cannot */
int hos_profiles_menu(int op, int index, char *name, int cap);
