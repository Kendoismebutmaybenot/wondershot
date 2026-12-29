/* Presentation-side staging only. A speculative tick may produce a sound and then lose it on replay.
   Keep its short mix here, not in the device queue, until the input stream confirms that tick.
   The guest mixer and its completion events still run on every execution, including replays. */
#ifndef WONDER_COOP_PCM_H
#define WONDER_COOP_PCM_H
#include <stdint.h>
#include <string.h>
#include "wonder_coop_sync.h"

enum { WC_PCM_SLOTS = WC_GUESSES_MAX + 3, WC_PCM_SAMPLES = 4 * 240, WC_PCM_CHANNELS = 6 };
typedef struct { uint32_t tick; unsigned frames, channels; int complete; int16_t pcm[WC_PCM_SAMPLES * WC_PCM_CHANNELS]; } WcPcmTick;
typedef struct { uint32_t next; WcPcmTick slots[WC_PCM_SLOTS]; } WcPcm;
typedef void (*WcPcmWrite)(const int16_t *, unsigned, unsigned);
static void wc_pcm_begin(WcPcm *s, uint32_t tick) {
    WcPcmTick *p = &s->slots[tick % WC_PCM_SLOTS];
    p->tick = tick; p->complete = 0; p->frames = p->channels = 0;
}
static void wc_pcm_add(WcPcm *s, uint32_t tick, const int16_t *pcm, unsigned frames, unsigned channels) {
    WcPcmTick *p = &s->slots[tick % WC_PCM_SLOTS];
    if (p->tick != tick || p->complete || !channels || channels > WC_PCM_CHANNELS) return;
    if (channels != p->channels) p->frames = 0, p->channels = channels;
    if (frames > WC_PCM_SAMPLES - p->frames) return;
    memcpy(p->pcm + p->frames * channels, pcm, frames * channels * sizeof *pcm);
    p->frames += frames;
}
static void wc_pcm_end(WcPcm *s, uint32_t tick) { s->slots[tick % WC_PCM_SLOTS].complete = 1; }
/* A speculative suffix must not be published just because inputs become final while it is being rerun. */
static void wc_pcm_back(WcPcm *s, uint32_t wrong) {
    for (unsigned i = 0; i < WC_PCM_SLOTS; i++) if (s->slots[i].tick >= wrong) s->slots[i].complete = 0;
}
static void wc_pcm_confirm(WcPcm *s, uint32_t sure, WcPcmWrite write) {
    while (s->next < sure) {
        WcPcmTick *p = &s->slots[s->next % WC_PCM_SLOTS];
        if (!p->complete || p->tick != s->next) return;
        if (p->frames) write(p->pcm, p->frames, p->channels);
        p->complete = 0; s->next++;
    }
}
#endif
