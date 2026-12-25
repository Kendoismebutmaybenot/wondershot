/* (Wonder) The Graphics tab's Fog (nx2/wonder_scene.py). Only what is drawn changes, never the game's own state, so it can be
   switched while playing, also online. Bloom is the renderer's (gpu/vk/vk_draw.cpp kWonderTone). */
#include "hos.h"
#include "../gpu/vk/vk_api.h"

int rx_option(int id, int otherwise);

static int fog = 1;

/* Once a frame, before the game's update (hos_wonder_time_begin): several functions of one frame ask, and must hear the same */
void hos_wonder_scene_begin(void) {
    __atomic_store_n(&fog, rx_option(HOS_OPT_WONDER_FOG, 1) != 0, __ATOMIC_RELAXED);
}

/* after `ldrh w9, [x8, #2]`, how many fogs the view has: none, and the game writes its own "no fog" for each slot */
void hos_wonder_fog_count(Ctx *c) {
    if (!__atomic_load_n(&fog, __ATOMIC_RELAXED)) c->x[9] = 0;
}
