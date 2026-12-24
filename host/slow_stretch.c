/* (Longshot #4460) The slow stretches' watcher (host/slow_stretch.h): once a second, on a thread of its own, the frames
   presented since and the PC's state (host/pc_state.c). In every run: what the presenting thread pays is
   hos_slow_stretch_present, and a second's reading is under half a millisecond of processor time (Windows 11).
   The system's counters are opened once, before play (a fifth of a second), and read only in play. Wondershot: what is
   not play is what host/nn_vi.c can tell (a course or map loading, a pause press, a movie); a building frame is one in
   whose second the renderer made a pipeline. */
#include "slow_stretch.h"
#include "hos.h"
#include <windows.h>

void rx_stats(int64_t *draws, int64_t *skipped, int64_t *pipelines);   /* (host/rx_backend.c) */

/* (written by the presenting thread alone, read by the watcher: relaxed) */
static int presents, others;   /* (all the presents, and those not of play) */
static int cap_now, play_now;
void hos_slow_stretch_present(int cap, int play) {
    __atomic_store_n(&presents, presents + 1, __ATOMIC_RELAXED);
    if (!play) __atomic_store_n(&others, others + 1, __ATOMIC_RELAXED);
    __atomic_store_n(&cap_now, cap, __ATOMIC_RELAXED);
    __atomic_store_n(&play_now, play, __ATOMIC_RELAXED);
}

static DWORD WINAPI watch(void *p) {
    (void)p;
    static SlowStretch state;
    PcReader reader = {0};
    SlowSecond x;
    while (!__atomic_load_n(&presents, __ATOMIC_RELAXED)) Sleep(1000);
    pc_state_read(&reader, &x.pc);   /* (the counters opened, while the title or a load is up) */
    int reading = 0;
    int64_t draws, skipped, built = 0;
    rx_stats(&draws, &skipped, &built);
    int64_t at = hos_now_ns();
    int frames = __atomic_load_n(&presents, __ATOMIC_RELAXED), not_play = __atomic_load_n(&others, __ATOMIC_RELAXED);
    for (;;) {
        Sleep(1000);
        const int64_t now = hos_now_ns();
        const int frames_now = __atomic_load_n(&presents, __ATOMIC_RELAXED), others_now = __atomic_load_n(&others, __ATOMIC_RELAXED);
        x.ns = now - at;
        x.frames = (int)((unsigned)frames_now - (unsigned)frames);
        x.cap = __atomic_load_n(&cap_now, __ATOMIC_RELAXED);
        /* (not play: any present of something else in the second, a second with none of those yet, and the frames before
           the first of play) */
        const int play = __atomic_load_n(&play_now, __ATOMIC_RELAXED) && others_now == not_play;
        if (play) pc_state_read(&reader, &x.pc);
        x.play = play && reading;   /* (back in play: that reading's rates began before; it only starts the next one's) */
        reading = play;
        int64_t built_now = built;
        rx_stats(&draws, &skipped, &built_now);
        x.building = built_now != built;
        built = built_now;
        at = now, frames = frames_now, not_play = others_now;
        char line[1024];
        if (slow_stretch_second(&state, &x, line, sizeof line)) hos_log("%s", line);
    }
    return 0;
}
void hos_slow_stretch_start(void) {
    HANDLE t = CreateThread(NULL, 0, watch, NULL, 0, NULL);
    if (t) CloseHandle(t);
}
