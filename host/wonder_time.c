/* (Wonder) The frame's game time, latched where the game makes its step (nx2/wonder_time.py, after 0x801db9f0) so every thread of
   that update reads the same. See wonder_time.h. */
#include "hos.h"
#include "wonder_time.h"
#include "../gpu/vk/compat/longshot_env.h"   /* (env_on_or) */
#include <string.h>

extern volatile uint32_t hos_frame_seconds_bits;
void hos_rewind_host(void *at, size_t size);

static WonderTime now = {.ticks = 1, .ratio = 1.0f};

/* s0: the step the game goes by, in 60 Hz frames. Without the host's frame time (Per frame at a cap of 60) the game keeps its own
   count of updates, as on the console. HOS_WONDER_TIME=0: everywhere, for comparisons. */
void hos_wonder_scene_begin(void);   /* (wonder_scene.c) */

void hos_wonder_time_begin(Ctx *c) {
    hos_wonder_scene_begin();
    static int on = -1;
    if (on < 0) on = env_on_or("HOS_WONDER_TIME", 1);
    float step = 1.0f;
    if (on && __atomic_load_n(&hos_frame_seconds_bits, __ATOMIC_RELAXED)) memcpy(&step, c->vreg[0], 4);
    wonder_time_advance(&now, step);
}
float hos_wonder_ratio(void) { return now.ratio; }
uint32_t hos_wonder_ticks(void) { return now.ticks; }
float hos_wonder_phase(void) { return (float)now.phase; }
uint64_t hos_wonder_tick_total(void) { return now.total; }

/* (hos_main.c) a co-op picture between two ticks is undone, and its part of a frame with it */
void hos_wonder_time_rewind_state(void) { hos_rewind_host(&now, sizeof now); }
