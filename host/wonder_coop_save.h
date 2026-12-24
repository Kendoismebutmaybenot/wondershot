/* (Wondershot) The saves of an online co-op session. Everyone plays on a copy of the host's save in a folder of the session's
   own (<user>/coop/session/save); no other PC's save is opened, read or written. The host's own save takes the session's
   progress each time the game saves, after a copy of it as it was is kept in <user>/coop/before-<time>.
   No game in here: tests/test_wonder_coop_save.py */
#ifndef WONDER_COOP_SAVE_H
#define WONDER_COOP_SAVE_H
#include <stdint.h>
enum { WCS_BLOB_MAX = 1 << 20, WCS_FILES = 16 };
/* A save folder's files as one block of bytes: its size, 0 with none or too much */
unsigned wcs_pack(const char *dir, uint8_t *out, unsigned cap);
/* The block's files into dir, emptied of saves first. 0: malformed, or a file could not be written (dir is then left empty) */
int wcs_unpack(const char *dir, const uint8_t *blob, unsigned size);
uint64_t wcs_sum(const char *dir);   /* what a save folder holds, 0 none */
/* The session's progress into the host's own save. known: the sum of the save the session began from or last wrote; a save that
   something else has changed since is left alone. 1: written; 0: not, *why says it */
int wcs_give_back(const char *session, const char *own, const char *before, uint64_t *known, const char **why);
int wcs_folders(const char *path);   /* the folder and those above it made: 1 it is there */
#endif
