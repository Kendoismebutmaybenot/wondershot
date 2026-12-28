/* (Wondershot) The game put back to how it was between two ticks (host/wonder_rewind.c) */
#ifndef WONDER_REWIND_H
#define WONDER_REWIND_H
#include <stddef.h>
#include <stdint.h>
struct Ctx;
/* (hos.h) hos_rewind_on: the game's memory is followed: from before its first store, or never */
extern uint8_t hos_rewind_marks[];    /* pages the renderer took the mark of: written all the same (rx_backend.c) */
enum { HOS_MARK_SEEN = 2 };           /* (a page's mark, a64_dirty: kept here since it was written, but not by the renderer) */
enum { HOS_MARK_OLDER = 4 };          /* (set beside a mark: the renderer's own, rx_backend.c host_mark_older. A store puts 1) */
void hos_rewind_begin(void);          /* before the game starts */
/* Every one of the game's threads stands still and none holds a lock. keep: this is `tick`; 0: too much is new to follow in
   one go, ask again at the next. back: to a kept one; 0: not possible, nothing changed */
/* (whole: however much it is) */
int hos_rewind_keep(uint32_t tick, int whole);
/* All inputs through tick are confirmed, the guest parked; prime page baseline
   only (no restorable tick, no host snapshot). Never call with guesses outstanding. */
void hos_rewind_prime(uint32_t tick);
int hos_rewind_back(uint32_t tick);
void hos_rewind_pass(uint32_t tick);     /* this tick is not kept: what was set aside for those long before it goes all the same */
void hos_rewind_forget(uint32_t tick);   /* nothing before this one is asked for any more */
void hos_rewind_stats(char *out, unsigned cap);
/* `size` bytes of the host's own at `at` that go with the game's (nn_vi.c: the fractions its counters carry): kept and put back
   too. Before the game starts */
void hos_rewind_host(void *at, size_t size);
/* What the OS layer keeps outside the game's memory (nn_os_sync.c, hos_thread.c) */
void hos_audio_rewind(int at, int places, int back);                 /* (nn_audio.c) */
void hos_fs_rewind(uint32_t tick, uint32_t oldest, int back);        /* (nn_fs.c) */
void hos_nvn_rewind(uint32_t tick, uint32_t oldest, int back);       /* (nvn_native.c) */
void hos_obj_undo_mark(uint32_t tick);
int hos_obj_undo_to(uint32_t tick);
void hos_obj_undo_forget(uint32_t tick);
void hos_threads_keep(uint32_t tick);
int hos_threads_back(uint32_t tick, int stacks);   /* 0: their registers, 1: their stacks */
#endif
