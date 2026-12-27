/* nn::vi for MKW (TOTKPort's nn_vi.c is bound to its renderer and TOTK's frame pacing): the default display, one
   layer, and the display's vsync event, signaled at 60 Hz by a host thread. HDR and VRR are reported unsupported,
   so the game takes its SDR path. Frames are paced at the native NVN layer's window acquire (the end of this file). */
#include "hos.h"
int rx_option(int id, int otherwise);
#include "wonder_rewind.h"
#include "wonder_coop.h"
#include "slow_stretch.h"   /* (a slow stretch's line in the log: each present counted) */
#include "../gpu/vk/vk_api.h"   /* (HOS_OPT_HDR_*, HOS_OPT_CAMERA_SPEED: the Insert menu's HDR and Camera speed, answered by the renderer) */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifndef LONGSHOT_ENV_H   /* (env_on: the switches' one rule) */
#include "../gpu/vk/compat/longshot_env.h"
#endif

void hos_system_event_init(uint64_t key, int autoclear);   /* nn_os_sync.c */
void hos_system_event_signal(uint64_t key);

static uint64_t display, layer;
static uint64_t vsync_events[8];
static volatile LONG nvsync;
static HANDLE vsync_thread;

static int fps_max(void);   /* (below: HOS_FPS_MAX) */
extern volatile uint32_t hos_frame_seconds_bits;   /* (realtime_step publishes the frame step here) */
/* (longshot) The ticker's wait. hos_sleep_ns under a millisecond yields in a loop until the time (hos_thread.c), so an
   uncapped ticker (1 ms period) spun a core. This waits on a thread-local high-resolution waitable timer instead, as
   sleep_ns does for the game's own sleeps; the timer cannot be made: hos_sleep_ns. HOS_VSYNC_YIELD=1: hos_sleep_ns
   always, as before */
static void vsync_wait_ns(int64_t ns) {
    static _Thread_local HANDLE timer;
    static _Thread_local int tried;
    if (!tried) {
        tried = 1;
        timer = CreateWaitableTimerExW(NULL, NULL, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS);
        if (!timer) hos_log("vi: the vsync ticker has no high-resolution timer: it waits by yielding");
    }
    if (timer) {
        LARGE_INTEGER due;
        due.QuadPart = -(ns / 100 > 0 ? ns / 100 : 1);   /* relative, 100 ns units */
        if (SetWaitableTimerEx(timer, &due, 0, NULL, NULL, NULL, 0)) {
            WaitForSingleObject(timer, INFINITE);
            return;
        }
    }
    hos_sleep_ns(ns);
}
static void vsync_sleep(int64_t ns) {
    static int yield = -1;   /* (read once: only the ticker calls this) */
    if (yield < 0) yield = env_on("HOS_VSYNC_YIELD");
    if (yield) hos_sleep_ns(ns);
    else vsync_wait_ns(ns);
}
/* (Wonder) Local Wireless in use (set by hos_wonder_online_room below). Pia's background jobs tick on the vsync event, on the
   console always 60 a second. While a room is open the event stays at 60 Hz whatever the frame cap: the frames and their
   pacing still follow the cap. (Players reported less input delay from the others above 60 fps with it; not measured.) */
static volatile int wonder_online_hold;
static DWORD WINAPI vsync_main(void *p) {
    (void)p;
    int64_t next = hos_now_ns() + 1000000000LL / fps_max();
    int ticking = 0;
    for (;;) {
        int rate = fps_max();   /* (each tick: the menu's cap changes in play) */
        if (wonder_online_hold && rate > 60) rate = 60;
        if (rate != ticking) {
            ticking = rate;
            hos_log("vi: the vsync event ticks at %d Hz%s", rate, wonder_online_hold && fps_max() > 60 ? " (a Local Wireless room: Pia's clock)" : "");
        }
        const int64_t period = 1000000000LL / rate;
        const int64_t now = hos_now_ns();
        if (next > now) vsync_sleep(next - now);
        next += period;
        if (next < hos_now_ns()) next = hos_now_ns() + period;   /* (fell behind: no burst of vsyncs) */
        for (LONG i = 0; i < nvsync; i++) hos_system_event_signal(vsync_events[i]);
    }
    return 0;
}

/* nn::vi::Initialize() */
HLE(_ZN2nn2vi10InitializeEv) {}

/* nn::vi::OpenDefaultDisplay(nn::vi::Display**) -> Result */
HLE(_ZN2nn2vi18OpenDefaultDisplayEPPNS0_7DisplayE) {
    if (!display) display = hos_sys_alloc(0x100, 16);
    G64(ARG(0)) = display;
    RET(0);
}

/* nn::vi::CreateLayer(nn::vi::Layer**, nn::vi::Display*) -> Result */
HLE(_ZN2nn2vi11CreateLayerEPPNS0_5LayerEPNS0_7DisplayE) {
    if (!layer) layer = hos_sys_alloc(0x100, 16);
    G64(ARG(0)) = layer;
    RET(0);
}

/* nn::vi::GetDisplayVsyncEvent(nn::os::SystemEventType*, nn::vi::Display*) -> Result */
HLE(_ZN2nn2vi20GetDisplayVsyncEventEPNS_2os15SystemEventTypeEPNS0_7DisplayE) {
    hos_system_event_init(ARG(0), 1);
    {   /* (longshot) under a lock: two threads checked the count at once and wrote past the table */
        static SRWLOCK vsync_lock = SRWLOCK_INIT;
        AcquireSRWLockExclusive(&vsync_lock);
        if (nvsync < (LONG)(sizeof vsync_events / sizeof vsync_events[0])) {
            vsync_events[nvsync] = ARG(0);
            InterlockedIncrement(&nvsync);
        }
        ReleaseSRWLockExclusive(&vsync_lock);
    }
    if (!vsync_thread) vsync_thread = CreateThread(NULL, 0, vsync_main, NULL, 0, NULL);
    RET(0);
}

/* nn::vi::QueryDisplayHdrStatus(bool* on, HdrOutputFormat*, unsigned short* max nits, Display const*) -> Result */
/* (longshot) the Insert menu's HDR set to Native on an HDR10 swapchain: an HDR10 display (format 1, which makes the game present PQ
   codes in 10 bits) of the menu's peak; otherwise SDR, as a desktop window is */
HLE(_ZN2nn2vi21QueryDisplayHdrStatusEPbPNS0_15HdrOutputFormatEPtPKNS0_7DisplayE) {
    const int native = rx_option(HOS_OPT_HDR_NATIVE, 0);
    *(uint8_t *)GP(ARG(0)) = (uint8_t)native;
    if (ARG(1)) G32(ARG(1)) = native ? 1 : 0;
    if (ARG(2)) *(uint16_t *)GP(ARG(2)) = native ? (uint16_t)rx_option(HOS_OPT_HDR_PEAK, 1000) : 0;
    static int logged = -1;
    if (logged != native) logged = native, hos_log("vi: QueryDisplayHdrStatus -> %s", native ? "HDR10 (the game's native HDR)" : "SDR");
    RET(0);
}
/* nn::vi::QueryDisplayHdrPaperWhite(unsigned short*, Display const*) -> Result */
HLE(_ZN2nn2vi25QueryDisplayHdrPaperWhiteEPtPKNS0_7DisplayE) {
    *(uint16_t *)GP(ARG(0)) = rx_option(HOS_OPT_HDR_NATIVE, 0) ? (uint16_t)rx_option(HOS_OPT_HDR_WHITE, 203) : 203;
    RET(0);
}
/* nn::vi::QueryDisplayVrrSupported(bool*, Display const*) -> Result */
HLE(_ZN2nn2vi24QueryDisplayVrrSupportedEPbPKNS0_7DisplayE) {
    *(uint8_t *)GP(ARG(0)) = 0;
    RET(0);
}
HLE(_ZN2nn2vi23SetDisplayVrrCapabilityEPNS0_7DisplayEb) { RET(0); }
HLE(_ZN2nn2vi28SetLayerExtendedSwapIntervalEPNS0_5LayerEii) { RET(0); }
HLE(_ZN2nn2vi30ClearLayerExtendedSwapIntervalEPNS0_5LayerE) { RET(0); }

/* nn::vi::GetNativeWindow(void**, nn::vi::Layer*) -> Result: a window object (NVN builds its window on it; the
   native NVN layer only keeps the pointer) */
HLE(_ZN2nn2vi15GetNativeWindowEPPvPNS0_5LayerE) {
    static uint64_t window;
    if (!window) window = hos_sys_alloc(0x100, 16);
    G64(ARG(0)) = window;
    hos_log("vi: GetNativeWindow -> %#llx", (unsigned long long)window);
    RET(0);
}

/* ---- frame pacing for the native NVN layer's window (nvn_native.c) ----
   The game acquires a window texture before each frame and presents it after; on the console the acquire blocks
   while every texture waits for the display. Here the acquire waits for the frame's display time: the present
   interval's vsyncs (1: 60 fps, 2: 30) after the last present, so the game runs at the display's rate.
   HOS_NO_PACING=1: as fast as it can. */
static volatile int present_interval = 1;
/* (longshot) The frame rate cap past the console's 60, the Insert menu's Game frame rate cap (frame_rate_cap=): the display pacing's
   interval, the game's own limiter (+0xfc) and the vsync event go up to it, and the game's time step is the frames' own time
   (realtime_step), so the game is not sped up. Uncapped is a cap of 1000 (FPS_UNCAPPED), the pacing's 1 ms: the frames
   come as fast as the PC makes them (a display that waits for its refresh, V-Sync On, still holds them to its rate).
   The row applies in play: fps_refresh reads it (HOS_OPT_FPS_CAP) at each present, and realtime_step gives the game back its
   own limiter and step when the cap comes down. HOS_FPS_MAX=30 or <61-1000> goes over the row for a run, with any number (a 75 or
   100 Hz screen) where the row has steps. Unset or 60: 60, as on the console */
int hos_ini_option(const char *key, int otherwise);   /* (nn_applet.c) */
enum { FPS_UNCAPPED = 1000, FPS_MOVIE = 240 };   /* (FPS_MOVIE: the pacing while a movie plays, issue #73, below) */
/* (longshot, issue #73: the wall time of the movie player's last update, ns, 0 before the first: stamped at the top of
   hos_movie_frames (the lift calls it once per update of a movie player, f_83b7c710) and watched by fps_refresh at each
   present. Fresh means a movie is playing: the player takes at most one picture per update, and at the console's 60 the
   updates follow a 60 fps loop that lands short of the movie's 59.95 pictures a second, so pictures get skipped: on a
   Deck OLED 48.3 acquisitions/s at cap 60 skipped 1,055-1,156 of the intro's 5,947, and 54/s at cap 240 skips 526-585
   (later movies 4-86 of 1,800), game clock 0.998-1.005, picture and sound within 34 ms. A movie that stops updates for
   over MOVIE_STALE_NS is over: fps_refresh comes back to the game's cap, so play keeps the 60 the game asked for) */
static volatile uint64_t movie_seen_at;
static const int64_t MOVIE_STALE_NS = 250000000LL;   /* (a quarter second: three 60 fps frames of grace) */
static volatile int fps_now;   /* (the cap this present runs at, 0 before the first: fps_refresh) */
static int fps_of(int want) { return want == 30 ? 30 : want > 60 ? (want > FPS_UNCAPPED ? FPS_UNCAPPED : want) : 60; }
static void fps_refresh(void) {
    /* (the Insert menu's Frame rate cap, frame_rate_cap=: 0 the console's 60, then 90, 120, 144, 165, 240, 6 Uncapped; a saved -1,
       the old 30 FPS cap, and any value this build does not know is 60. The options file's until the renderer answers, HOS_FPS_MAX over both) */
    static const int caps[] = {60, 90, 120, 144, 165, 240, FPS_UNCAPPED};
    enum { CAPS = sizeof caps / sizeof caps[0] };
    static int env, start, read, movie_pace;
    if (!read) {
        read = 1;
        const char *e = getenv("HOS_FPS_MAX");
        env = e ? fps_of(atoi(e)) : 0;
        start = hos_ini_option("frame_rate_cap", 0);
        movie_pace = env_on_or("HOS_MOVIE_PACE", 1);   /* (0: the movie pacing off) */
    }
    const int i = env ? 0 : rx_option(HOS_OPT_FPS_CAP, start);
    const int row = env ? env : fps_of(caps[i >= 0 && i < CAPS ? i : 0]);
    int v = row;
    /* (issue #73: while a movie's player is updating, pace at FPS_MOVIE even at the console's cap: its pictures come one
       per update and the updates follow the frame loop, so a 60 fps loop undersupplies a 59.95-picture-second movie.
       Raised at each present and lowered a quarter second after the movie's last update: a game not playing a movie
       keeps exactly the cap it asked for, and one decision per present keeps the cap steady through the present (the
       limiter's raise and restore below read fps_max() more than once). A cap the row or HOS_FPS_MAX set above 60 is
       left alone - the player asked for its own pacing. Measured on a Deck OLED at cap 240: intro skips 1,055 -> 567
       of 5,947, the title's looped movies 4-86 of 1,800, game clock 0.998-1.005; middle caps measured worse than both
       ends (cap 73 skipped 1,216, later movies 465/275), so jump straight to 240 rather than nudge past 60) */
    if (movie_pace && row == 60) {
        const uint64_t seen = __atomic_load_n(&movie_seen_at, __ATOMIC_RELAXED);
        if (seen && hos_now_ns() - (int64_t)seen < MOVIE_STALE_NS) v = FPS_MOVIE;
    }
    const int was = fps_now;
    if (v == was) return;
    fps_now = v;
    if (v == FPS_MOVIE && row == 60) hos_log("vi: a movie is playing: the frame rate goes to %d for it (HOS_MOVIE_PACE=0 leaves it)", FPS_MOVIE);
    else if (was == FPS_MOVIE && row == 60) hos_log("vi: the movie is over: back to the game's frame rate cap 60");
    else if (v == FPS_UNCAPPED) hos_log("vi: frame rate uncapped: pacing, the game's limiter and its time step follow the frames");
    else if (v != 60) hos_log("vi: frame rate cap %d: pacing, the game's limiter and its time step follow it", v);
    else if (was) hos_log("vi: frame rate cap 60: the game's own limiter and step");
}
/* Wonder #56: uncapped save loads can spawn a player before the map's
   floor catches them. Use console timing only around the world-map stage
   and static-body load; never change the chosen cap or normal gameplay. */
static volatile int64_t wonder_map_spawn_at, wonder_world_audio_at;
static int64_t wonder_exit_guard_until;
static int wonder_exit_native_hold(void) {
    const int64_t until = __atomic_load_n(&wonder_exit_guard_until, __ATOMIC_ACQUIRE);
    return fps_now > 240 && until && hos_now_ns() < until;
}
static int wonder_map_spawn_hold(void) {
    const int64_t at = __atomic_load_n(&wonder_map_spawn_at, __ATOMIC_RELAXED);
    return at && hos_now_ns() - at < 1500000000LL;
}
static int wonder_numbered_world(const char *s, const char *suffix) {
    return !strncmp(s, "World", 5) && s[5] == '0' &&
           s[6] >= '0' && s[6] <= '9' && s[7] >= '0' && s[7] <= '9' &&
           !strcmp(s + 8, suffix);
}
static void wonder_map_spawn_open(const char *p) {
    static const char stage[] = "/Stage/StageLoadInfo/";
    static const char body[] = "/Phive/StaticCompoundBody/";
    static const char stage_suffix[] = ".game__stage__StageLoadInfo.bgyml";
    const char *s = strstr(p, stage);
    const char *b = strstr(p, body);
    if (s) {
        s += sizeof(stage) - 1;
        if (strcmp(s, "DefaultWorldMap.game__stage__StageLoadInfo.bgyml") &&
            strcmp(s, "WorldEnding.game__stage__StageLoadInfo.bgyml") &&
            !wonder_numbered_world(s, stage_suffix)) return;
    } else if (b) {
        b += sizeof(body) - 1;
        if (strcmp(b, "WorldEnding.Nin_Ounce_NVN2.bphsc.zs") &&
            !wonder_numbered_world(b, ".Nin_Ounce_NVN2.bphsc.zs")) return;
    } else return;
    int64_t exit_deadline = __atomic_load_n(&wonder_exit_guard_until, __ATOMIC_ACQUIRE);
    __atomic_store_n(&wonder_map_spawn_at, hos_now_ns(), __ATOMIC_RELEASE);
    /* Hand off to the existing map-spawn guard before retiring the exit
       guard. Never add the watchdog's 4.5 seconds to a playable map. */
    if (exit_deadline) __atomic_compare_exchange_n(&wonder_exit_guard_until, &exit_deadline, 0,
                                                   0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED);
    if (fps_now > 240) hos_log("vi: Wonder world-map spawn: console timing while the map loads (%s)", p);
}

/* At an uncapped course entry the same collision worker faulted twice
   with an uninitialized input pointer; at 180 the course opened. Hold
   native timing through the initial resource burst instead of skipping
   that collision call. Once quiet, only a new scene can re-arm the hold. */
/* The course's music starts after its actors are ready. Keep a time
   limit for courses/restarts with cached or different music. */
enum { WONDER_COURSE_LOAD_IDLE_MS = 12000, WONDER_COURSE_LOAD_MAX_MS = 30000,
       WONDER_COURSE_LOAD_READY_MS = 3500 };
static volatile int wonder_course_load_ready;
static volatile int64_t wonder_course_load_begin, wonder_course_load_until;

/* Course startup evidence is generation-tagged across the filesystem,
   collision worker, event-input gate and presentation threads. Jobs which started in
   another scene cannot satisfy this one. No guest pointers cross threads. */
enum { LOAD_WORKER = 1, LOAD_PREWARM = 2, LOAD_INPUT = 4, LOAD_WATCH = 8, LOAD_FLAGS = 15 };
static uint64_t wonder_load_observation;
static int64_t wonder_known_course;
static void wonder_load_new_epoch(void) {
    uint64_t old = __atomic_load_n(&wonder_load_observation, __ATOMIC_RELAXED);
    while (!__atomic_compare_exchange_n(&wonder_load_observation, &old,
            (old & ~(uint64_t)LOAD_FLAGS) + LOAD_FLAGS + 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) {}
    __atomic_store_n(&wonder_known_course, 0, __ATOMIC_RELEASE);
}
uint64_t hos_wonder_load_watch(void) {
    const uint64_t s = __atomic_load_n(&wonder_load_observation, __ATOMIC_ACQUIRE);
    return (s & LOAD_WATCH) ? s & ~(uint64_t)LOAD_FLAGS : 0;
}
void hos_wonder_load_observe(uint64_t epoch, unsigned bit, int yes) {
    uint64_t s = __atomic_load_n(&wonder_load_observation, __ATOMIC_RELAXED);
    while ((s & LOAD_WATCH) && (s & ~(uint64_t)LOAD_FLAGS) == epoch) {
        /* Input observed before the first completed collision job
           is not evidence about the initialized scene. */
        if (bit != LOAD_WORKER && !(s & LOAD_WORKER)) return;
        const uint64_t next = yes ? s | bit : s & ~(uint64_t)bit;
        if (next == s || __atomic_compare_exchange_n(&wonder_load_observation, &s, next, 0,
                                                      __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) return;
    }
}
static void wonder_load_arm(int64_t scene) {
    /* Disable the faster handoff for stock A/B captures. The trace can
       witness the same eligibility even when pacing is not changed. */
    if (!scene || (!env_on_or("HOS_WONDER_READY_HANDOFF", 1) && !env_on("HOS_WONDER_LOAD_TRACE"))) return;
    uint64_t s = __atomic_load_n(&wonder_load_observation, __ATOMIC_ACQUIRE);
    if (s & (LOAD_WATCH | LOAD_PREWARM)) return;   /* repeated music opens cannot re-arm this course */
    __atomic_store_n(&wonder_known_course, scene, __ATOMIC_RELEASE);
    __atomic_compare_exchange_n(&wonder_load_observation, &s, s | LOAD_WATCH, 0,
                                __ATOMIC_RELEASE, __ATOMIC_RELAXED);
}

static int wonder_course_has_suffix(const char *s, const char *suffix) {
    const size_t n = strlen(s), m = strlen(suffix);
    return n > m && !strcmp(s + n - m, suffix);
}
static int wonder_course_load_hold(void) {
    const int64_t until = __atomic_load_n(&wonder_course_load_until, __ATOMIC_RELAXED);
    return until && hos_now_ns() < until;
}
static void wonder_course_load_open(const char *p) {
    static const char stage[] = "/Stage/StageLoadInfo/";
    static const char bank[] = "/BancMapUnit/";
    const char *name = strstr(p, stage);
    int start = 0;
    if (name) {
        name += sizeof(stage) - 1;
        wonder_load_new_epoch();
        if (!strncmp(name, "Title.", 6) || !strcmp(name, "DefaultWorldMap.game__stage__StageLoadInfo.bgyml") ||
            !strncmp(name, "World", 5)) {
            __atomic_store_n(&wonder_course_load_until, 0, __ATOMIC_RELAXED);
            return;
        }
        start = !strcmp(name, "DefaultCourse.game__stage__StageLoadInfo.bgyml") ||
                wonder_course_has_suffix(name, "_Course.game__stage__StageLoadInfo.bgyml");
    } else if ((name = strstr(p, bank))) {
        name += sizeof(bank) - 1;
        start = wonder_course_has_suffix(name, "_Course.bcett.byml.zs");
    }
    if (fps_now <= 240) return;
    const int64_t idle = (int64_t)WONDER_COURSE_LOAD_IDLE_MS * 1000000;
    const int64_t now = hos_now_ns();
    int64_t until = __atomic_load_n(&wonder_course_load_until, __ATOMIC_RELAXED);
    if (start && now >= until) {
        wonder_load_new_epoch();
        __atomic_store_n(&wonder_course_load_ready, 0, __ATOMIC_RELAXED);
        __atomic_store_n(&wonder_course_load_begin, now, __ATOMIC_RELAXED);
        __atomic_store_n(&wonder_course_load_until, now + idle, __ATOMIC_RELAXED);
        hos_log("vi: Wonder course load: console timing during initial asset loads (%s)", p);
    } else if (now < until && strstr(p, "/Sound/Resource/Stream/BGM_Course_")) {
        const int64_t next = now + (int64_t)WONDER_COURSE_LOAD_READY_MS * 1000000;
        __atomic_store_n(&wonder_course_load_ready, 1, __ATOMIC_RELAXED);
        wonder_load_arm(__atomic_load_n(&wonder_course_load_begin, __ATOMIC_RELAXED));
        if (next < until)
            __atomic_compare_exchange_n(&wonder_course_load_until, &until, next, 0,
                                        __ATOMIC_RELAXED, __ATOMIC_RELAXED);
    } else if (now < until && !__atomic_load_n(&wonder_course_load_ready, __ATOMIC_RELAXED) &&
               (start || strstr(p, "/Pack/Actor/") || strstr(p, "/Model/") || strstr(p, "/Phive/"))) {
        const int64_t begin = __atomic_load_n(&wonder_course_load_begin, __ATOMIC_RELAXED);
        const int64_t ceiling = begin + (int64_t)WONDER_COURSE_LOAD_MAX_MS * 1000000;
        const int64_t next = now + idle < ceiling ? now + idle : ceiling;
        if (next > until)
            __atomic_compare_exchange_n(&wonder_course_load_until, &until, next, 0,
                                        __ATOMIC_RELAXED, __ATOMIC_RELAXED);
    }
}

static volatile int64_t wonder_load_recover_until;
static volatile int wonder_load_recover_fps = 180;

static int wonder_course_warm_fps(void) {
    /* Diagnostic override for matching runs; the selected menu cap still
       wins if it is lower. The known-safe fallback retains 180 FPS. */
    const char *value = getenv("HOS_WONDER_LOAD_SETTLE_FPS");
    char *end;
    const long fps = value ? strtol(value, &end, 10) : 0;
    return fps >= 180 && fps <= 600 && !*end ? (int)fps : 360;
}
/* This changes the visible 60-Hz phase, never the stock release deadline.
   A new generation clears PREWARM before it can affect any later course. */
static int wonder_course_prewarm(void) {
    return (__atomic_load_n(&wonder_load_observation, __ATOMIC_ACQUIRE) & LOAD_FLAGS) == LOAD_PREWARM &&
           wonder_course_load_hold() && !wonder_map_spawn_hold();
}
static int wonder_load_native_hold(void) {
    return fps_now > 240 && (wonder_map_spawn_hold() || wonder_course_load_hold());
}
static int door_gateway_in_course;
/* (online co-op's previews, wonder_coop.c) the scene last opened is a course */
int hos_wonder_course_scene(void) { return __atomic_load_n(&door_gateway_in_course, __ATOMIC_RELAXED); }
void hos_wonder_rotation_reset(void);   /* (below: issue #55 AssistantRotation sound latch) */
void hos_wonder_scene_open(const char *p) {
    if (!p) return;
    if (strstr(p, "/Stage/StageLoadInfo/")) hos_wonder_rotation_reset();
    const char *scene = strstr(p, "/Stage/StageLoadInfo/");
    if (scene) {
        scene += sizeof("/Stage/StageLoadInfo/") - 1;
        if (wonder_course_has_suffix(scene, "_Course.game__stage__StageLoadInfo.bgyml") && !strncmp(scene, "Course", 6))
            __atomic_store_n(&door_gateway_in_course, 1, __ATOMIC_RELAXED);
        else if (!strncmp(scene, "World", 5) || !strncmp(scene, "Title.", 6) ||
                 !strcmp(scene, "DefaultWorldMap.game__stage__StageLoadInfo.bgyml"))
            __atomic_store_n(&door_gateway_in_course, 0, __ATOMIC_RELAXED);
    } else {
        const char *bank = strstr(p, "/BancMapUnit/Course");
        if (bank && wonder_course_has_suffix(bank, "_Course.bcett.byml.zs"))
            __atomic_store_n(&door_gateway_in_course, 1, __ATOMIC_RELAXED);
    }

    wonder_map_spawn_open(p);
    wonder_course_load_open(p);
    if (strstr(p, "/Sound/Resource/Stream/BGM_World_")) {
        __atomic_store_n(&wonder_world_audio_at, hos_now_ns(), __ATOMIC_RELAXED);
        return;
    }
    const char *s = strstr(p, "/Stage/StageLoadInfo/");
    if (!s) return;
    s += 21;
    {   /* (Wonder HDR: the Title stage's menus stay SDR, vk_api.h HOS_OPT_WONDER_MENU) */
        void rx_option_set(int id, int value);
        static int title = -1;
        const int now = !strncmp(s, "Title", 5);
        if (now != title) title = now, rx_option_set(HOS_OPT_WONDER_MENU, now);
    }
}
/* (Wonder) While a scripted event performs (the lifted f_800f65c0 calls this each frame, nx2/oot_patches.py), the world map's
   load-release timing waits for the event to be quiet: wonder_transition_render_ready() uses this timestamp as its map ready
   signal and its quarter-second hold-off, but the selected frame cap is never changed by event activity. */
static volatile int64_t wonder_event_at;
/* NextGoTo request classification from entry/exit gateway arguments, not the script name alone. */
static uint64_t wonder_door_request;

void hos_wonder_note_gateway(uint64_t info) {
    if (info < 0x80000000ULL || !hos_mem_region(info, 0x30)) {
        __atomic_store_n(&wonder_door_request, 0, __ATOMIC_RELAXED);
        return;
    }
    const uint32_t enter = recomp_load32(NULL, info + 0x28);
    const uint32_t leave = recomp_load32(NULL, info + 0x2c);
    const int allow = enter == 6 && leave == 6 &&
        __atomic_load_n(&door_gateway_in_course, __ATOMIC_RELAXED);
    __atomic_store_n(&wonder_door_request, allow ? (uint64_t)hos_now_ns() : 0, __ATOMIC_RELAXED);
}

void hos_wonder_event_tick(void) {
    /* Switch 2 Wonder's named-event lookup (f_80130a60): the event manager's active flow and its name.
       The player model-change flow handles the short transformation pause on power-up gain or loss. */
    const uint64_t manager = recomp_load64(NULL, 0x83bb96d0ULL);
    const uint64_t flow = manager ? recomp_load64(NULL, manager + 0x60) : 0;
    const uint64_t name = flow ? recomp_load64(NULL, flow + 8) : 0;
    if (name && !strcmp(GP(name), "PlayerChangeModelGamePause")) return;
    if (name && fps_now > 60 &&
        __atomic_load_n(&door_gateway_in_course, __ATOMIC_RELAXED) && !strcmp(GP(name), "NextGoTo")) {
        const uint64_t now = (uint64_t)hos_now_ns();
        const uint64_t begin = __atomic_load_n(&wonder_door_request, __ATOMIC_RELAXED);
        if (begin && now >= begin && now - begin < 4000000000ULL) {
            static uint64_t last;
            if (__atomic_exchange_n(&last, begin, __ATOMIC_RELAXED) != begin)
                hos_log("vi: NextGoTo door pair: not counted as a scripted event");
            return;
        }
    }


    __atomic_store_n(&wonder_event_at, hos_now_ns(), __ATOMIC_RELAXED);
}
/* (Wonder) Local Wireless in use (a Bellabel Park room, from the room task's socket setup or nn::ldn::Initialize to
   Finalize: host/nn_wonder_ldn.c): holds the vsync event at 60 Hz (vsync_main above), locks and clears the offline
   cheats before any networking starts, and keeps their options file cleared. The frame rate stays the player's otherwise. */
void hos_wonder_online_room(int active) {
    active = active != 0;
    if (active == wonder_online_hold) return;
    wonder_online_hold = active;
    void rx_option_set(int id, int value);
    void hos_wonder_cheats_clear(void);
    if (active) hos_wonder_cheats_clear();   /* (only this host's cheat tracking: no game/player state) */
    rx_option_set(HOS_OPT_WONDER_ONLINE, active);   /* (both menus lock; nonzero clears and persists options off) */
    void hos_looks_online(int active);
    hos_looks_online(active);   /* (wonder_looks.c) */
    hos_log("vi: Local Wireless %s", active ? "in use" : "stopped");
}
int hos_wonder_online_now(void) { return wonder_online_hold; }
/* (Wonder) A course's pause screen snapshots the world into its blur chain as the transition opens. Above 60 fps the
   host's fractional game step (realtime_step) lets the transition frame come before the world is drawn, so the copy reads
   an emptied target and the right side of the pause screen is flat blue. Hold the console's 60 Hz timing and a whole 1/60 s
   step from the new PLUS/MINUS press (npad_states), including the press frame itself, until 400 ms after the first present
   that sees it, so the transition runs whole frames; the chosen cap returns then. */
static volatile int64_t wonder_pause_at;
static volatile int wonder_pause_armed;
void hos_wonder_pause_press(void) {
    __atomic_store_n(&wonder_pause_at, hos_now_ns(), __ATOMIC_RELAXED);
    __atomic_store_n(&wonder_pause_armed, 1, __ATOMIC_RELAXED);
    if (fps_now > 60) {
        const float secs = 1.0f / 60.0f;   /* (the press frame may read the step before the next present's realtime_step) */
        uint32_t bits;
        memcpy(&bits, &secs, sizeof bits);
        __atomic_store_n(&hos_frame_seconds_bits, bits, __ATOMIC_RELAXED);
        hos_log("vi: Wonder pause press: frame cap held at 60 (its blur snapshot)");
    }
}
static int wonder_pause_hold(void) {
    if (__atomic_load_n(&wonder_pause_armed, __ATOMIC_RELAXED)) return 1;
    const int64_t at = __atomic_load_n(&wonder_pause_at, __ATOMIC_RELAXED);
    return at && hos_now_ns() - at < 400000000LL;
}
/* A positive, named native pause-result write is before the teardown
   collision worker. The generic BeginLeaveStage signal is already too late.
   Do not guard when the menu opens, Cancel, Continue, Retry, or a door. */
void hos_wonder_pause_exit(Ctx *c, uint64_t node) {
    if (fps_now <= 240 || !env_on_or("HOS_WONDER_EXIT_HANDOFF", 1) ||
        !__atomic_load_n(&door_gateway_in_course, __ATOMIC_ACQUIRE) ||
        !hos_mem_region(node, 0x50)) return;
    const int64_t pause = __atomic_load_n(&wonder_pause_at, __ATOMIC_ACQUIRE);
    const int64_t course = __atomic_load_n(&wonder_course_load_begin, __ATOMIC_ACQUIRE);
    if (!pause || !course || pause < course) return;
    /* The regular Pause sequence's setter is native element 4. The
       analogous Attraction sequence uses element 11; leave it alone. */
    if ((uint16_t)recomp_load32(c, node + 0x1c) != 4) return;
    const uint64_t key_ref = recomp_load64(c, node + 0x48);
    if (!hos_mem_region(key_ref, sizeof(uint64_t))) return;
    const uint64_t key = recomp_load64(c, key_ref);
    static const char exit_key[] = "IsSelectExit";
    if (!hos_mem_region(key, sizeof exit_key) || memcmp(GP(key), exit_key, sizeof exit_key)) return;
    const int64_t now = hos_now_ns();
    const float sec = 1.0f / 60.0f;
    uint32_t bits;
    memcpy(&bits, &sec, sizeof bits);
    __atomic_store_n(&wonder_exit_guard_until, now + 4500000000LL, __ATOMIC_RELEASE);
    __atomic_store_n(&hos_frame_seconds_bits, bits, __ATOMIC_RELAXED);
    if (env_on("HOS_WONDER_LOAD_TRACE"))
        hos_log("vi: Wonder confirmed Exit Course: native timing until map handoff, now_ns=%lld", (long long)now);
}
static int fps_max(void) {
    if (!fps_now) fps_refresh();
    if (hos_wonder_coop_on()) return hos_wonder_coop_rate() ? hos_wonder_coop_rate() : FPS_UNCAPPED;   /* (wonder_coop.c: a tick, and pictures between two) */
    if (wonder_exit_native_hold()) return 60;
    if (fps_now > 60 && wonder_pause_hold()) return 60;
    if (wonder_load_native_hold()) {
        if (!wonder_course_prewarm()) return 60;
        const int configured = wonder_course_warm_fps();
        const int safe_rate = configured < 360 ? configured : 360;
        return safe_rate < fps_now ? safe_rate : fps_now;
    }
    const int64_t until = __atomic_load_n(&wonder_load_recover_until, __ATOMIC_RELAXED);
    if (fps_now > 240 && until && hos_now_ns() < until) {
        const int rate = __atomic_load_n(&wonder_load_recover_fps, __ATOMIC_RELAXED);
        return rate < fps_now ? rate : fps_now;
    }
    return fps_now;
}
/* the rate the frame being made steps by, for the hooks on the game's own code: in a session a whole tick is one of 60, on
   every PC, whatever it shows between two */
static int fps_step(void) { return hos_wonder_coop_on() && hos_wonder_coop_whole() ? 60 : fps_max(); }
int hos_vi_wanted(void) { fps_max(); return fps_now; }
static int64_t next_frame_at, window_start, frames_in_window;
/* (Wondershot, wonder_coop_net.c; any thread) a session's ticks from the next on, this much later: only wonder_coop.c, which paces
   them, may take it */
static int64_t frames_later;
void hos_vi_frame_later(int64_t ns) { __atomic_fetch_add(&frames_later, ns, __ATOMIC_RELAXED); }
int64_t hos_vi_frames_later(void) { return __atomic_exchange_n(&frames_later, 0, __ATOMIC_RELAXED); }   /* (wonder_coop.c: it paces its ticks itself) */
static volatile LONG64 presents;
int hos_vi_native_interval(Ctx *c, int requested) {
    (void)c;
    /* (longshot) OoT's frame-rate controller asks for 2, 3 or 4 vsyncs a frame whenever one runs long (480 changes a minute
       in Kokiri): paced to them, frames snapped to 33, 50 and 67 ms, the stutter, and the frame rate sat far under what the
       PC managed. With game time following the clock (the Insert menu's Real time, realtime_step), a frame is shown as soon
       as it is ready, 60 at most; the game still reads back its own interval. HOS_GAME_INTERVAL=1, or Game speed Per frame:
       paced to the game's interval, as before */
    static int game_interval = -1;
    if (game_interval < 0) game_interval = env_on("HOS_GAME_INTERVAL");
        const int clamped = requested < 1 ? 1 : requested > 4 ? 4 : requested;
    /* (longshot) HOS_FPS_MAX=30 has its own display period; interval 2 would pace it to 15.
       It also keeps real time even when the saved Game speed is Per frame. */
    fps_refresh();
    present_interval = fps_max() == 30 ? 1 : game_interval || !rx_option(0, 1) ? clamped : 1;
    return requested;
}
/* (longshot) The window's textures as the console's display queue has them: each present is shown at its display
   time, the later of its present and one interval after the frame shown before it, and a texture is free again once
   the frame presented after it is shown. The acquire of a frame waits for its texture: with `active` textures, the
   texture of the frame `active` back, freed when the frame after that one is shown. With three (OoT) a frame slower
   than the display waits for nothing and a fast one is held to the display's rate, two frames queued at most;
   the acquire waited for one interval after the last present before (two textures' behaviour), which held every
   frame over 16.7 ms to the next vsync step (gameplay at 27 ms frames, 5 ms of them in this sleep). HOS_VI_DOUBLE=1:
   that behaviour */
static int64_t shown_at[16];
static volatile LONG64 shown_count;
void hos_vi_native_acquire(int active) {
    static int no_pacing = -1, double_buffered = -1;
    if (no_pacing < 0) no_pacing = env_on("HOS_NO_PACING");
    if (double_buffered < 0) double_buffered = env_on("HOS_VI_DOUBLE");
    if (no_pacing || !next_frame_at || hos_wonder_coop_on()) return;   /* (a session paces its ticks before the controllers are read) */
    int64_t until = next_frame_at;
    if (!double_buffered && active >= 2) {
        const int64_t n = shown_count, frame = n - active + 1;   /* (the frame whose showing frees this texture) */
        until = frame >= 0 && frame < n ? shown_at[frame & 15] : 0;
    }
    const int64_t now = hos_now_ns();
    if (until > now) {
        extern volatile int64_t hos_acquire_slept_ns;   /* (host/hos_thread.c: the FPS counter's Breakdown, its pacing) */
        extern volatile int hos_fps_timing;
        hos_sleep_ns(until - now);
        if (hos_fps_timing) InterlockedAdd64(&hos_acquire_slept_ns, hos_now_ns() - now);
    }
}
/* (mkw-recomp) MKW's frame pacer (0x806bcbb0, x19 when it sets the interval: nvn_native.c): its measured frame time
   (+0x128, ticks), its running excess (+0x218) and interval (+0x214), logged with the frame rate */
volatile uint64_t hos_mkw_pacer;
/* HOS_SCAN_DT=<file prefix> (diagnostic): writes every float in guest memory between ~0.015 and ~0.04, with its
   address, four times 300 presents apart: the game's frame step is either one exact 1/60 or follows the frames */
static void scan_dt(long long presents) {
    static long long first; static const char *prefix; static int scans, read_env;
    if (!read_env) read_env = 1, prefix = getenv("HOS_SCAN_DT");
    if (!prefix) return;
    if (!first) {   /* (once <prefix>go exists) */
        if (presents % 60) return;
        char go[512];
        snprintf(go, sizeof go, "%sgo", prefix);
        FILE *g = fopen(go, "r");
        if (!g) return;
        fclose(g);
        first = presents;
    }
    if (presents < first + scans * 300 || scans >= 4) return;
    char name[512];
    snprintf(name, sizeof name, "%s%d.txt", prefix, scans++);
    FILE *f = fopen(name, "w");
    if (!f) return;
    size_t hits = 0;
    for (uint64_t a = 0x80000000ULL; a < 0x2000000000ULL && hits < 4000000;) {
        MEMORY_BASIC_INFORMATION m;
        if (!VirtualQuery(GP(a), &m, sizeof m)) break;
        const uint64_t size = m.RegionSize;
        if (m.State == MEM_COMMIT && (m.Protect & PAGE_READWRITE)) {
            const uint32_t *w = (const uint32_t *)m.BaseAddress;
            for (size_t i = 0; i < size / 4; i++)
                if (w[i] >= 0x3c800000 && w[i] <= 0x3d230000) {
                    fprintf(f, "%llx %08x\n", (unsigned long long)((uint8_t *)&w[i] - (uint8_t *)GP(0)), w[i]);
                    if (++hits >= 4000000) break;
                }
        }
        a = (uint64_t)((uint8_t *)m.BaseAddress - (uint8_t *)GP(0)) + size;
    }
    fclose(f);
    hos_log("vi: scan %s: %zu floats", name, hits);
}
/* (longshot) Game time follows the clock. The engine steps every frame by ratio = 60 / <the graphics module's nominal fps,
   an int at +0x2c8> (main+0x6e6cc4, f_83b6e300 makes seconds = ratio / 60 and the rest), so at 50 fps the game ran at 83%
   speed: walking the same 8 s at 52 and 33 fps went as far as those rates. Each present writes the rate of the last 5
   display intervals there, the rounding error carried to the next frame so that no time is lost; a step is at most
   1/15 s, as TotK Recomp's frame_rate.c (slower frames slow the game down, as on the console), at least 1/60 s (the game's
   own limit holds it at 60). HOS_REALTIME_STEP=0: the shipping whole steps. */
extern volatile uint64_t hos_gfx_module;
volatile int hos_fixed_resolution = 0;   /* (the lifted code reads these: nx2/oot_patches.py) */
volatile uint32_t hos_fixed_scale_bits = 0x3f800000;   /* (HOS_RES_SCALE: the fixed path's scale) */
volatile int hos_dynres_runs = 0;   /* (the dynamic path's frames: it fills fields the 3D reads, +8 +16 +168) */
volatile float hos_text_scale = 1.0f;   /* (the letters' clock of a text pane, f_80b1e140: nx2/oot_patches.py) */
/* The Insert menu's Text speed (0 Normal, 1 2x, 2 4x, 3 Instant), HOS_TEXT_SPEED=<0..3> over it: what the time of a letter
   animation's step is multiplied by. Instant: the page at once, as the game's own skip on A */
static float text_scale(const char *env, int menu) {
    const int v = env && *env ? atoi(env) : menu;
    return v == 1 ? 2.0f : v == 2 ? 4.0f : v >= 3 ? 1e6f : 1.0f;
}
volatile float hos_camera_scale = 1.0f;   /* (the right stick's camera turn speeds, f_80643f10 and three more: nx2/oot_patches.py) */
/* The Insert menu's Camera speed, in percent of the game's own turn speed (50 to 400; anything else, as without the Vulkan
   renderer's menu: the game's): what the turn speeds are multiplied by. Even the fastest of the game's own camera speeds turned
   slowly for players; it still picks the speed this multiplies */
static float camera_scale(int percent) {
    return (percent >= 50 && percent <= 400 ? percent : 100) / 100.0f;
}
volatile int hos_scene_rgba16f = 0;   /* (the scene buffer RGBA16F, not R11G11B10F, f_80672260: nx2/oot_patches.py; HDR set to
                                         Native with the PsychoV35 tone mapper: the temporal upscalers take only
                                         R11G11B10F, so Vanilla keeps it) */
volatile uint64_t hos_step_probe = 0;   /* (f_80706be0's object, set by the lifted code when the frame-time hook is in this build; its
                                            +0xd58 is the game clock in 1/60 s: nx2/oot_patches.py) */
volatile uint32_t hos_frame_seconds_bits = 0;   /* (the frame's seconds as a float's bits for that hook, 0: the game's own step) */

/* A seed leaving a pipe disables Target until the Land animation finishes. At short frame steps it can lose
   ground contact first and switch back to falling. Keep a successful contact for that actor until Target returns.
   After devall96's SuperWonders fix (PR #38), with the Switch 2 actor and AI node layouts. */
static SRWLOCK wonder_seed_lock = SRWLOCK_INIT;
static volatile uint64_t wonder_seed_actor;
static int64_t wonder_seed_started;
static int wonder_seed_landed;

static uint64_t wonder_node_actor(Ctx *c, uint64_t node) {
    const uint64_t ai = recomp_load64(c, node + 8);
    return ai ? recomp_load64(c, ai + 8) : 0;
}

static const char *wonder_actor_name(Ctx *c, uint64_t actor) {
    const uint64_t name = actor ? recomp_load64(c, actor + 0x138) : 0;
    return name ? GP(name) : "";
}

static int wonder_seed_name(const char *name) {
    return !strcmp(name, "ItemWonderFinishWonderSead") || !strcmp(name, "ItemOriFinishWonderSead");
}

static int wonder_seed_trace(void) {
    static int enabled = -1;
    int trace = __atomic_load_n(&enabled, __ATOMIC_RELAXED);
    if (trace < 0) {
        trace = env_on("HOS_WONDER_SEED_TRACE");
        __atomic_store_n(&enabled, trace, __ATOMIC_RELAXED);
    }
    return trace;
}

void hos_wonder_seed_target(Ctx *c, uint64_t node, int enabled) {
    /* The lift identifies the sensor callbacks. Check their actor and body name directly. */
    const uint64_t name = recomp_load64(c, node + 0x40) & ~3ULL;
    const uint64_t target = name ? recomp_load64(c, name) : 0;
    const char *body = target ? GP(target) : "";
    const uint64_t actor = wonder_node_actor(c, node);
    const int trace = wonder_seed_trace();
    const int pickup = !strcmp(body, "Target");

    if (trace || (!enabled && pickup && actor)) {
        const char *name = wonder_actor_name(c, actor);
        const int is_seed = wonder_seed_name(name);
        if (trace) {
            static unsigned other_calls;
            if (is_seed || (__atomic_load_n(&other_calls, __ATOMIC_RELAXED) < 32 &&
                            __atomic_fetch_add(&other_calls, 1, __ATOMIC_RELAXED) < 32))
                hos_log("vi: Wonder seed trace: sensor %s, body %.32s, actor %.40s (%#llx)",
                        enabled ? "restore" : "enter", body, name, (unsigned long long)actor);
        }
        if (!enabled && !is_seed) return;
    }
    if (!pickup || !actor) return;
    if (!enabled) hos_log("vi: Wonder Seed Target off");

    AcquireSRWLockExclusive(&wonder_seed_lock);
    if (!enabled) {
        wonder_seed_started = hos_now_ns();
        wonder_seed_landed = 0;
        __atomic_store_n(&wonder_seed_actor, actor, __ATOMIC_RELAXED);
    } else if (wonder_seed_actor == actor) {
        __atomic_store_n(&wonder_seed_actor, 0, __ATOMIC_RELAXED);
        hos_log("vi: Wonder Seed Target on");
    }
    ReleaseSRWLockExclusive(&wonder_seed_lock);
}

void hos_wonder_seed_contact(Ctx *c, uint64_t node) {
    const int trace = wonder_seed_trace();
    const uint64_t tracked = __atomic_load_n(&wonder_seed_actor, __ATOMIC_RELAXED);
    if (!tracked && !trace) return;
    const uint64_t actor = wonder_node_actor(c, node);
    if (trace) {
        const char *name = wonder_actor_name(c, actor);
        static unsigned samples;
        if (__atomic_load_n(&samples, __ATOMIC_RELAXED) < 32 &&
            __atomic_fetch_add(&samples, 1, __ATOMIC_RELAXED) < 32)
            hos_log("vi: Wonder seed trace: contact callback, actor %.40s (%#llx)",
                    name, (unsigned long long)actor);
        if (wonder_seed_name(name)) {
            static _Thread_local uint64_t last_actor;
            static _Thread_local int last_contact;
            const uint64_t result = recomp_load64(c, node + 0x30) & ~3ULL;
            const int contact = result ? (int)recomp_load8(c, result) : -1;
            if (actor != last_actor || contact != last_contact) {
                hos_log("vi: Wonder seed trace: seed contact %d, tracking %d (%#llx)",
                        contact, actor == tracked, (unsigned long long)actor);
                last_actor = actor;
                last_contact = contact;
            }
        }
    }
    if (!tracked) return;
    AcquireSRWLockExclusive(&wonder_seed_lock);
    if (wonder_seed_actor && hos_now_ns() - wonder_seed_started >= 3000000000LL) {
        if (trace) hos_log("vi: Wonder seed trace: tracking expired (landed %d)", wonder_seed_landed != 0);
        __atomic_store_n(&wonder_seed_actor, 0, __ATOMIC_RELAXED);
    }

    if (actor && actor == wonder_seed_actor) {
        const uint64_t result = recomp_load64(c, node + 0x30) & ~3ULL;
        if (result) {
            const uint32_t bits = __atomic_load_n(&hos_frame_seconds_bits, __ATOMIC_RELAXED);
            float seconds;
            memcpy(&seconds, &bits, sizeof(seconds));
            if (recomp_load8(c, result)) {
                if (!wonder_seed_landed) wonder_seed_landed = 1;
            } else if (wonder_seed_landed && seconds > 0 && seconds < 1.0f / 60.0f) {
                recomp_store8(c, result, 1);
                if (wonder_seed_landed == 1) {
                    wonder_seed_landed = 2;
                    hos_log("vi: Wonder Seed kept ground contact");
                }
            }
        }
    }
    ReleaseSRWLockExclusive(&wonder_seed_lock);
}
/* EnemyTossinGroup. Keep phase outside the guest object. The native constructor,
   history reset and teardown all discard it, including reuse at the same address. */
typedef struct WonderTrail {
    struct WonderTrail *next;
    uint64_t component;
    double phase;
} WonderTrail;
static WonderTrail *wonder_trails;
static SRWLOCK wonder_trail_lock = SRWLOCK_INIT;

void hos_wonder_trail_reset(uint64_t component) {
    AcquireSRWLockExclusive(&wonder_trail_lock);
    WonderTrail **link = &wonder_trails;
    while (*link && (*link)->component != component) link = &(*link)->next;
    if (*link) {
        WonderTrail *old = *link;
        *link = old->next;
        free(old);
    }
    ReleaseSRWLockExclusive(&wonder_trail_lock);
}

/* Called only after the native inactive/paused exits. Leave the original
   conversion, wrap flag, sample write and all other uses of step intact. */
uint32_t hos_wonder_trail_tick(uint64_t component, uint32_t bits) {
    float step;
    memcpy(&step, &bits, sizeof step);
    if (!(step > 0 && step < 1)) {
        if (step >= 1) hos_wonder_trail_reset(component);
        return 0;
    }
    AcquireSRWLockExclusive(&wonder_trail_lock);
    WonderTrail *trail = wonder_trails;
    while (trail && trail->component != component) trail = trail->next;
    if (!trail) {
        trail = calloc(1, sizeof *trail);
        if (trail) {
            trail->component = component;
            trail->next = wonder_trails;
            wonder_trails = trail;
        }
    }
    uint32_t tick = 0;
    if (trail) {
        trail->phase += step;
        /* Allow for the float representation of 60/137 at tick boundaries. */
        tick = trail->phase >= 1.0 - 1e-5;
        trail->phase -= tick;
    }
    ReleaseSRWLockExclusive(&wonder_trail_lock);
    return tick;
}

/* Switch 2 Wonder's vertical course camera updates in units of 60 Hz frames. */
static float wonder_camera_load_float(Ctx *c, uint64_t at) {
    uint32_t bits = recomp_load32(c, at);
    float value;
    memcpy(&value, &bits, sizeof value);
    return value;
}

/* CourseCameraScroll::update_: Switch 1's tested correction, mapped to Switch 2.
   The vertical target is already proportional to step; applying step again makes the camera too slow.
   Apply it in both directions, including the descent after a Wonder effect has ended. */
uint64_t hos_wonder_camera_scroll_owner(Ctx *c, uint64_t node) {
    if(fps_step()<=60) return 0;
    const uint64_t actor=wonder_node_actor(c,node);
    const uint64_t impl=actor?recomp_load64(c,actor+0x1f0):0;
    const uint64_t comps=impl?recomp_load64(c,impl+0x210):0;
    if(!comps || recomp_load32(c,impl+0x208)<=0x4b) return 0;
    return recomp_load64(c,comps+0x258);
}

static float wonder_camera_scroll_delta(float delta, float ratio) {
    const float scale=0.5f / -expm1f(-0.6931471805599453f*ratio);
    return fminf(fmaxf(delta*scale,-0.75f*ratio),0.75f*ratio);
}

void hos_wonder_camera_scroll_after(Ctx *c, uint64_t node, uint32_t speed_bits) {
    const float ratio=wonder_camera_load_float(c,node+0x104);
    if(!(ratio>0.01f && ratio<0.99f)) return;
    float before_speed;
    memcpy(&before_speed,&speed_bits,4);
    const float speed=wonder_camera_load_float(c,node+0xf4);
    const float delta=speed-before_speed;
    if(fabsf(delta)>1e-6f) {
        const float k=-expm1f(-0.2876820724517809f*ratio);
        const float target=(before_speed+delta/k)/ratio;
        const float fixed=before_speed+fminf(fmaxf(k*(target-before_speed),-0.1f),0.1f);
        uint32_t bits;memcpy(&bits,&fixed,4);recomp_store32_sp(c,node+0xf4,bits);
    }
}

/* 8043e240 passes this vector to 8043fe70 (pcam+28), then reloads it
   for the target (+34), view update and both controller outputs (+328,
   +330). Correct once before publication so every consumer gets the same Y. */
void hos_wonder_camera_position(Ctx *c, uint64_t node, uint64_t pcam, uint64_t position) {
    if (fps_step() <= 60) return;
    const float ratio = wonder_camera_load_float(c, node + 0x104);
    if (!(ratio > 0.01f && ratio < 0.99f)) return;
    const float overshoot = wonder_camera_load_float(c, node + 0xac);
    const float cap = 1.5f * ratio;
    if (!(fabsf(overshoot) >= cap - 1e-3f)) return;
    const float before = wonder_camera_load_float(c, pcam + 0x2c);
    const float step = wonder_camera_load_float(c, position + 4) - before;
    const float native = cap * -expm1f(-0.6931471805599453f * ratio);
    if (!(step * overshoot > 0 && fabsf(step) >= 0.5f * native &&
          fabsf(step) <= native + 1e-3f)) return;
    const float fixed = before + wonder_camera_scroll_delta(step, ratio);
    uint32_t bits;
    memcpy(&bits, &fixed, sizeof bits);
    recomp_store32_sp(c, position + 4, bits);
}

/* Switch 1's keep-jump workaround, with the Switch 2 player layout. Keep history per node/owner.
   The wrapper runs before the original update and samples its flag after the original returns. */
static SRWLOCK wonder_float_lock = SRWLOCK_INIT;
static struct { uint64_t node, impl, used; unsigned active; } wonder_float_players[64];
static uint64_t wonder_float_serial;

static uint64_t wonder_float_value(Ctx *c, uint64_t bb, uint64_t key_at, int flag) {
    const uint32_t key = recomp_load32(c, key_at);
    if (!bb || key >= recomp_load32(c, bb + (flag ? 0x198 : 0xa8))) return 0;
    const uint64_t values = recomp_load64(c, bb + (flag ? 0x1a0 : 0xb0));
    return values ? values + (flag ? key : 4ULL * key) : 0;
}

void hos_wonder_float_gravity(Ctx *c, uint64_t node, int after) {
    if (!node) return;
    const uint64_t link = recomp_load64(c, node + 8);
    const uint64_t actor = link ? recomp_load64(c, link + 8) : 0;
    const uint64_t impl = actor ? recomp_load64(c, actor + 0x1f0) : 0;
    const uint64_t bb = actor ? recomp_load64(c, actor + 0x1f8) : 0;
    const uint64_t components = impl ? recomp_load64(c, impl + 0x210) : 0;
    const uint64_t pc = components && recomp_load32(c, impl + 0x208) > 0x24
            ? recomp_load64(c, components + 0x120) : 0;
    if (!pc || !bb) return;
    const uint64_t flag = wonder_float_value(c, bb, pc + 0x31c, 1);
    if (!flag) return;
    AcquireSRWLockExclusive(&wonder_float_lock);
    unsigned slot = 0, oldest = 0;
    while (slot < 64 && (wonder_float_players[slot].node != node || wonder_float_players[slot].impl != impl)) {
        if (wonder_float_players[slot].used < wonder_float_players[oldest].used) oldest = slot;
        slot++;
    }
    if (slot == 64) {
        slot = oldest;
        wonder_float_players[slot].node = node;
        wonder_float_players[slot].impl = impl;
        wonder_float_players[slot].active = 0;
    }
    wonder_float_players[slot].used = ++wonder_float_serial;
    const unsigned was_active = wonder_float_players[slot].active;
    if (after) wonder_float_players[slot].active = (recomp_load8(c, flag) & 1u) != 0;
    ReleaseSRWLockExclusive(&wonder_float_lock);
    if (after || !was_active || !(recomp_load8(c, node + 0x18) & 2u)) return;

    const uint32_t bits = __atomic_load_n(&hos_frame_seconds_bits, __ATOMIC_RELAXED);
    float seconds;
    memcpy(&seconds, &bits, sizeof seconds);
    const float ratio = seconds * 60.0f;
    if (!(ratio > 0.01f && ratio < 0.99f)) return;
    const uint64_t keep = wonder_float_value(c, bb, pc + 0x2ac, 1);
    const uint64_t area = wonder_float_value(c, bb, pc + 0x320, 1);
    const uint64_t mode = wonder_float_value(c, bb, pc + 0x380, 0);
    const uint64_t gravity = wonder_float_value(c, bb, node + 0x64, 0);
    if (!keep || !area || !mode || !gravity || !(recomp_load8(c, keep) & 1u) ||
        !(recomp_load8(c, area) & 1u) || recomp_load32(c, mode) != 1 || recomp_load32(c, gravity) != 6) return;
    const float velocity = wonder_camera_load_float(c, impl + 0x32c);
    if (!(velocity > 0.0f && velocity < 39.1f)) return;
    const float corrected = 39.1f;
    uint32_t corrected_bits;
    memcpy(&corrected_bits, &corrected, sizeof corrected_bits);
    recomp_store32_sp(c, impl + 0x32c, corrected_bits);
    recomp_store8_sp(c, flag, 1);
    static unsigned logged;
    if (__atomic_fetch_add(&logged, 1, __ATOMIC_RELAXED) < 12)
        hos_log("wonder: Switch 1 float bypass restored speed %.3f -> 39.1 (step %.3f)", velocity, ratio);
}

volatile uint64_t hos_wonder_step_probe = 0;    /* (Wonder: its frame function's x19, set by the lifted step hook: nx2/oot_patches.py) */
/* A movie's frame count while the frames' time is given (a Frame rate cap above 60): how many 60ths of a second this update of
   that movie player is worth, the rest carried to its next one, so the count the cutscene's cues are placed by keeps the clock
   as the movie's picture does (otherwise the narration runs ahead above 60 fps). 1, the game's own step, otherwise, and with
   HOS_FPS_MOVIE=0 (for comparisons). Called by the lifted f_83b7c710 (nx2/oot_patches.py).
   The step is more than 1 when a frame takes longer than a 60th (up to 4, realtime_step's longest), and the count then passes
   values over. The timeline does not need each one: it fires the events whose time lies between its last frame and the new one,
   walking a list sorted by time (f_8124cfc0, which the in-engine timelines run with a rate times the time step). Measured at 36
   fps under a cap of 120, steps of 1 and 2 all the way: every narration line and the rumble as at 60. A step held at 1 would
   lose that time instead, and the cues would come late, as they do at a cap of 60 under 60 fps. */
uint32_t hos_movie_frames(uint64_t player) {
    enum { PLACES = 16 };
    /* (longshot, issue #73: a movie player just updated - fps_refresh watches this and paces the movie, above. First
       thing, before the frame time is read: at the console's cap the bits are 0 and the return below is the movie's
       normal path - it still needs the pacing) */
    __atomic_store_n(&movie_seen_at, (uint64_t)hos_now_ns(), __ATOMIC_RELAXED);
    const uint32_t bits = __atomic_load_n(&hos_frame_seconds_bits, __ATOMIC_RELAXED);   /* (realtime_step writes it at each present) */
    if (!bits) return 1;
    static SRWLOCK lock = SRWLOCK_INIT;
    static int timed = -1;   /* (these four under the lock) */
    static struct { uint64_t player, used; double part; } carry[PLACES];
    static uint64_t calls;
    static unsigned made;
    float secs;
    uint32_t n = 1;
    memcpy(&secs, &bits, 4);
    AcquireSRWLockExclusive(&lock);
    if (timed < 0) timed = env_on_or("HOS_FPS_MOVIE", 1);
    if (timed) {
        int i = 0;
        while (i < PLACES && carry[i].player != player) i++;
        if (i == PLACES) {
            /* (a player not seen yet takes the place used longest ago, so a movie that plays keeps its own while others come
               and go: its count is exact while no more than PLACES players, itself among them, update in turn. It starts at a part
               of a 60th drawn from a hash of how many places were made: with that many players at once every update is a first
               one, and each count then still grows by the frames' time on average, whatever the number of players, instead of
               standing still. A sequence with a fixed step, the golden ratio's multiples, stood still for one player in 233) */
            uint32_t x = made++;
            x ^= x >> 16, x *= 0x85ebca6bu, x ^= x >> 13, x *= 0xc2b2ae35u, x ^= x >> 16;   /* (MurmurHash3's last step) */
            i = 0;
            for (int k = 1; k < PLACES; k++)
                if (carry[k].used < carry[i].used) i = k;
            carry[i].player = player, carry[i].part = x / 4294967296.0;
        }
        carry[i].used = ++calls;
        carry[i].part += (double)secs * 60.0;
        n = (uint32_t)carry[i].part;
        carry[i].part -= n;
    }
    ReleaseSRWLockExclusive(&lock);
    return n;
}
/* (longshot) Whether the carries below keep the fractions of the game's step per counter: while the frames' own time is the step
   (a cap other than 60), and at a cap of 60 while the rate the game was given (+0x2c8, realtime_step's) makes a step 60 / rate
   that is not a whole frame (HOS_FRAME_CARRY, on). 46 fps steps 1.30, and the game's cuts counted 46 whole frames a second, not
   60: the time of day, the water's ripples, the floor web and the Scarecrow's Song ran at 77 %. A rate of 60, 30, 20 or 15 (steps
   1, 2, 3, 4), Per frame's 60, and a cap above 60 without the frames' time (HOS_FPS_STEP=0) are cut as the game cuts them, as
   before. The rate is read where the game reads it, so the decision follows the step the game makes from it */
static int carry_fractions(void) {
    if (__atomic_load_n(&hos_frame_seconds_bits, __ATOMIC_RELAXED) != 0) return 1;
    static int on = -1;   /* (read by the game's threads) */
    int v = __atomic_load_n(&on, __ATOMIC_RELAXED);
    if (v < 0) v = env_on_or("HOS_FRAME_CARRY", 1), __atomic_store_n(&on, v, __ATOMIC_RELAXED);
    const uint64_t mod = hos_gfx_module;
    if (!v || !mod || fps_now != 60) return 0;
    const int rate = __atomic_load_n((const int *)GP(mod + 0x2c8), __ATOMIC_RELAXED);
    return rate >= 15 && rate <= 60 && 60 % rate != 0;
}
/* (nx2/oot_patches.py patch_wonder_native_timer) f_800fd8c0's fallback when f_800fdb60 returns 0 above 60 fps. */
#include "wonder_fallback_timer.h"
static WonderFallbackCarry wonder_fallback_state;
static SRWLOCK wonder_fallback_lock = SRWLOCK_INIT;
uint32_t hos_wonder_native_timer_fallback(uint64_t timer) {
    const uint64_t time_obj = recomp_load64(NULL, 0x83bb9a00ULL);
    const uint32_t step_bits = time_obj ? recomp_load32(NULL, time_obj + 0x10) : 0;
    const int carry = fps_now > 60;
    double clock_fraction = 0;
    if (carry) {
        const uint64_t root = recomp_load64(NULL, 0x83b30200ULL);
        const uint64_t q = root ? recomp_load64(NULL, root + 0x48) : 0;
        if (q) {
            const uint32_t slot = recomp_load32(NULL, timer + 8);
            const uint64_t at = q + (uint64_t)(slot > 5 ? 0 : slot) * 16;
            const uint64_t bits = recomp_load64(NULL, at);
            double now;
            memcpy(&now, &bits, sizeof now);
            const uint32_t start = recomp_load32(NULL, at + 8);
            const uint32_t last = recomp_load32(NULL, timer);
            const double elapsed = now - (double)start;
            if (elapsed > (double)last) clock_fraction = elapsed;
        }
    }
    AcquireSRWLockExclusive(&wonder_fallback_lock);
    const uint32_t out = wonder_fallback_amount(&wonder_fallback_state, timer, step_bits, clock_fraction, carry);
    ReleaseSRWLockExclusive(&wonder_fallback_lock);
    return out;
}
/* (nx2/oot_patches.py patch_whole_frames) the whole frames a game counter at `at` takes for an amount of the frame step (its
   float's bits): with the frames' own time as the step, their fractions carried per counter; else cut as the game cuts it */
#include "frame_whole.h"
static FrameWhole frame_whole_state;
static SRWLOCK frame_whole_lock = SRWLOCK_INIT;   /* (the game's update threads) */
/* (HOS_FPS_LOG, every 3000 calls: the whole frames the counters took against the step they were handed, 1.000 while their
   fractions are kept, under 1 while they are cut: (int)(2 * 1.30) / 2.6 = 0.77 for the time of day at 46 fps. Under the lock) */
static void whole_seen(uint32_t amount_bits, uint32_t times, uint32_t whole, int carry) {
    static int log_on = -1;
    static double asked;
    static uint64_t given, calls;
    if (log_on < 0) log_on = env_on("HOS_FPS_LOG");
    float amount;
    memcpy(&amount, &amount_bits, 4);
    if (!log_on || !(amount > 0.0f) || amount >= 2147483648.0f) return;
    asked += (double)amount * times, given += whole;
    if (++calls % 3000) return;
    hos_log("vi: whole-frame counters took %llu whole frames for %.1f of the step (%.3f), fractions %s", (unsigned long long)given,
            asked, given / asked, carry ? "kept" : "cut");
    asked = 0, given = 0;
}
/* These three Wonder actions need integer ticks for their original guest
   counters. Their clocks advance at the game's rate, with no global change
   to the meaning of either FCVTAS or FCVTZS. Keep stock at 60 Hz and below. */
#include "wonder_actor_ticks.h"
static WonderActorTicks wonder_actor_state;
static SRWLOCK wonder_actor_ticks_lock = SRWLOCK_INIT;

void hos_wonder_actor_ticks_reset(uint64_t node, uint32_t kind) {
    AcquireSRWLockExclusive(&wonder_actor_ticks_lock);
    wonder_actor_ticks_reset(&wonder_actor_state, node, kind);
    ReleaseSRWLockExclusive(&wonder_actor_ticks_lock);
}

uint32_t hos_wonder_actor_ticks(uint64_t node, uint32_t kind, uint32_t bits, uint32_t stock) {
    float step;
    memcpy(&step, &bits, sizeof step);
    const int timed = fps_step() > 60
                      && __atomic_load_n(&hos_frame_seconds_bits, __ATOMIC_RELAXED) != 0;
    AcquireSRWLockExclusive(&wonder_actor_ticks_lock);
    uint32_t whole = wonder_actor_ticks(&wonder_actor_state, node, kind, step, stock, timed);
    ReleaseSRWLockExclusive(&wonder_actor_ticks_lock);
    return whole;
}


uint32_t hos_frame_whole(uint64_t at, uint32_t amount_bits) {
    AcquireSRWLockExclusive(&frame_whole_lock);
    const int carry = carry_fractions();
    const uint32_t whole = frame_whole(&frame_whole_state, at, amount_bits, carry);
    whole_seen(amount_bits, 1, whole, carry);
    ReleaseSRWLockExclusive(&frame_whole_lock);
    return whole;
}
/* (the same for a counter that runs `times` substeps a frame: the whole substeps, so a frame above 60 fps runs some of them
   instead of all or none) */
uint32_t hos_frame_whole_times(uint64_t at, uint32_t amount_bits, uint32_t times) {
    AcquireSRWLockExclusive(&frame_whole_lock);
    const int carry = carry_fractions();
    const uint32_t whole = frame_whole_times(&frame_whole_state, at, amount_bits, times, carry);
    whole_seen(amount_bits, times, whole, carry);
    ReleaseSRWLockExclusive(&frame_whole_lock);
    return whole;
}
/* (Wonder #42, nx2/oot_patches.py patch_wonder_pendulum) QueryAssistantPendulum (f_817f35f0) truncates the course clock's
   nonnegative double d0 (f_80047c80's result) to whole frames, applies its integer start/stop offset and modulo, then
   converts the integer back to the float s11. Above 60 fps the course clock (+0x30) accumulates fractional 60 Hz steps
   (0.5 at 120), so every pendulum placement holds a pose and then jumps a whole frame. Restore the truncated fraction
   of d0 to s11 for all placements; a cap of 60 fps or below keeps the game's own whole-frame conversion.
   The IsekiPendulumShaft graph (and the other pendulum graphs) also rewrites StartFrame to GetCourseTotalFrame every
   frame in some states, cancelling the advancing whole clock while StopFrame stays fixed. Adding d0's fraction there
   would sawtooth the phase and toggle AngularVelocity, sound and bound Shoomps. Track the per-node integer remainder:
   when the whole clock advances but the graph's remainder does not change, the phase is deliberately re-anchored/frozen,
   so keep the stock phase for that call. Natural wraps and active phase changes keep the fraction. */
static __thread struct { double frac; int32_t whole; int saved; } wonder_pendulum_state;
typedef struct { uint64_t key; int32_t whole; uint32_t remainder; uint32_t used; int valid; int frozen; } WonderPendulumSlot;
static WonderPendulumSlot wonder_pendulum_slots[64];
static SRWLOCK wonder_pendulum_lock = SRWLOCK_INIT;
static uint32_t wonder_pendulum_calls;
void hos_wonder_pendulum_note(uint64_t d0_bits, uint32_t whole_bits) {
    double d0;
    memcpy(&d0, &d0_bits, sizeof d0);
    const int valid = d0 >= 0.0 && d0 < 2147483648.0;
    wonder_pendulum_state.saved = valid;
    wonder_pendulum_state.whole = (int32_t)whole_bits;
    wonder_pendulum_state.frac = valid ? d0 - (double)(int32_t)whole_bits : 0.0;
}
void hos_wonder_pendulum_restore(Ctx *c, uint64_t key, uint32_t remainder) {
    const int saved = wonder_pendulum_state.saved;
    const int32_t whole = wonder_pendulum_state.whole;
    double frac = wonder_pendulum_state.frac;
    wonder_pendulum_state.saved = 0;
    wonder_pendulum_state.frac = 0.0;
    if (!saved) return;
    AcquireSRWLockExclusive(&wonder_pendulum_lock);
    int i = 0;
    while (i < 64 && !(wonder_pendulum_slots[i].valid && wonder_pendulum_slots[i].key == key)) i++;
    if (i == 64) {
        i = 0;
        for (int k = 0; k < 64; k++) {
            if (!wonder_pendulum_slots[k].valid) { i = k; break; }
            if (wonder_pendulum_slots[k].used < wonder_pendulum_slots[i].used) i = k;
        }
        wonder_pendulum_slots[i].key = key;
        wonder_pendulum_slots[i].whole = whole;
        wonder_pendulum_slots[i].remainder = remainder;
        wonder_pendulum_slots[i].frozen = 0;
        wonder_pendulum_slots[i].valid = 1;
    } else {
        const int32_t dw = whole - wonder_pendulum_slots[i].whole;
        if (dw > 0 && dw <= 1024)
            wonder_pendulum_slots[i].frozen = (remainder == wonder_pendulum_slots[i].remainder);
        else if (dw != 0 || remainder != wonder_pendulum_slots[i].remainder)
            wonder_pendulum_slots[i].frozen = 0;
        wonder_pendulum_slots[i].whole = whole;
        wonder_pendulum_slots[i].remainder = remainder;
    }
    const int frozen = wonder_pendulum_slots[i].frozen;
    wonder_pendulum_slots[i].used = ++wonder_pendulum_calls;
    ReleaseSRWLockExclusive(&wonder_pendulum_lock);
    if (fps_step() <= 60) return;
    if (frozen) frac = 0.0;
    uint32_t bits = (uint32_t)c->vreg[11][0];
    float value;
    memcpy(&value, &bits, sizeof value);
    value = (float)((double)value + frac);
    memcpy(&bits, &value, sizeof bits);
    c->vreg[11][0] = bits;
}
/* (Wonder #55, nx2/oot_patches.py patch_wonder_rotation_sound) AssistantRotation.root compares PresentAngle with
   OldAngle every update. PresentAngle is a 60 Hz integer phase from GetCourseTotalFrame, so above 60 fps held render
   frames repeat it: the Roll node enters (f_814e9a70, CallRotateTagRollEnvSound) on every whole frame and leaves
   (f_814e9ac0, releasing node +0x20's 16-byte handle pair through f_804c1ac0) on the held frame, and Stop
   (f_814e9c60) fires every held frame. At 60 fps and below the Roll node enters once per turn and leaves once at its
   end, so stock Roll/OnLeave/Stop calls run unchanged. Above 60 fps one turn's live handle pair is kept across held
   frames: a repeated Roll OnEnter is folded into the live turn (the stock copy is prefilled from the node's own
   +0x20/+0x28 and its status flags still update), Roll OnLeave suppresses the stock release while the clock is
   readable, and a Stop request is held as one pending latch keyed by the 60 Hz whole frame; any Roll cancels it. The
   frame driver f_801fc770 arms on the first whole frame past the Stop's stamp (so that frame's actors can still Roll
   and cancel it) and flushes once on a later frame without a Roll: it copies the cached pair to a reserved live-stack
   scratch, releases it once through f_804c1ac0(-1), then calls the Stop wrapper f_8128f1e0 once on a fresh copy of the
   live frame Ctx. A rewound clock releases the cached pair once without a Stop in the new phase; an invalid clock, a
   reset or <=60 fps clears the latch instead of replaying it. The helper reads the clock only while a Stop is pending
   or a Roll OnLeave checks readability; no handler Ctx, SP or node pointer is saved or replayed. */
typedef struct {
    int pending;
    int armed;
    int32_t whole;
    int active;
    int handle_valid;
    uint64_t handles[2];
} WonderRotationLatch;
static WonderRotationLatch wonder_rotation_latch;
static SRWLOCK wonder_rotation_lock = SRWLOCK_INIT;
static volatile int wonder_rotation_live;   /* fast path: any latch field may be non-idle */
static uint64_t wr_load64(uint64_t a) { uint64_t v; memcpy(&v, GP(a), sizeof v); return v; }
static int wr_readable(uint64_t a, uint64_t n) {
    return a && a <= UINT64_MAX - n && hos_mem_region(a, n);
}
static int wonder_rotation_whole(int32_t *out) {
    if (!wr_readable(0x83b30200ULL, 8)) return 0;
    uint64_t p = wr_load64(0x83b30200ULL);
    if (!p || p > UINT64_MAX - 0x48 || !wr_readable(p + 72, 8)) return 0;
    uint64_t q = wr_load64(p + 72);
    if (!q || q > UINT64_MAX - 0x3c || !wr_readable(q + 48, 12)) return 0;
    double now;
    memcpy(&now, GP(q + 48), sizeof now);
    uint32_t base;
    memcpy(&base, GP(q + 56), sizeof base);
    double age = now - (double)base;
    if (!(age > 0.0)) age = 0.0;
    if (!(age < 2147483647.0)) age = 2147483647.0;
    *out = (int32_t)age;
    return 1;
}
static void wonder_rotation_clear_locked(void) {
    wonder_rotation_latch.pending = 0;
    wonder_rotation_latch.armed = 0;
    wonder_rotation_latch.whole = 0;
    wonder_rotation_latch.active = 0;
    wonder_rotation_latch.handle_valid = 0;
    wonder_rotation_latch.handles[0] = 0;
    wonder_rotation_latch.handles[1] = 0;
    __atomic_store_n(&wonder_rotation_live, 0, __ATOMIC_RELEASE);
}
static void wonder_rotation_live_locked(void) {
    const int live = wonder_rotation_latch.pending || wonder_rotation_latch.armed ||
                     wonder_rotation_latch.active || wonder_rotation_latch.handle_valid;
    __atomic_store_n(&wonder_rotation_live, live, __ATOMIC_RELEASE);
}
void hos_wonder_rotation_reset(void) {
    AcquireSRWLockExclusive(&wonder_rotation_lock);
    wonder_rotation_clear_locked();
    ReleaseSRWLockExclusive(&wonder_rotation_lock);
}
int hos_wonder_rotation_roll(Ctx *c) {
    if (!c) return 1;
    AcquireSRWLockExclusive(&wonder_rotation_lock);
    const int duplicate = wonder_rotation_latch.active && wonder_rotation_latch.handle_valid;
    wonder_rotation_latch.pending = 0;
    wonder_rotation_latch.armed = 0;
    wonder_rotation_live_locked();
    ReleaseSRWLockExclusive(&wonder_rotation_lock);
    if (!duplicate) return 1;
    const uint64_t node = c->x[19], out = c->x[8];
    if (node > UINT64_MAX - 0x30 || !wr_readable(node + 0x20, 16) || !wr_readable(out, 16)) return 1;
    uint64_t h0, h1;
    memcpy(&h0, GP(node + 0x20), 8);
    memcpy(&h1, GP(node + 0x28), 8);
    unsigned char bytes[16];
    memcpy(bytes, &h0, 8);
    memcpy(bytes + 8, &h1, 8);
    hos_guest_copy(out, bytes, sizeof bytes);
    return 0;
}
void hos_wonder_rotation_roll_result(uint64_t at) {
    uint64_t h0 = 0, h1 = 0;
    const int ok = wr_readable(at, 16);
    if (ok) {
        memcpy(&h0, GP(at), 8);
        memcpy(&h1, GP(at + 8), 8);
    }
    AcquireSRWLockExclusive(&wonder_rotation_lock);
    wonder_rotation_latch.pending = 0;
    wonder_rotation_latch.armed = 0;
    wonder_rotation_latch.active = 1;
    wonder_rotation_latch.handle_valid = ok;
    wonder_rotation_latch.handles[0] = h0;
    wonder_rotation_latch.handles[1] = h1;
    wonder_rotation_live_locked();
    ReleaseSRWLockExclusive(&wonder_rotation_lock);
}
int hos_wonder_rotation_roll_leave(void) {
    if (!__atomic_load_n(&wonder_rotation_live, __ATOMIC_ACQUIRE)) return 1;
    const int fps = fps_step();
    int32_t whole = 0;
    const int clock_ok = fps > 60 && wonder_rotation_whole(&whole);
    int allow = 1;
    AcquireSRWLockExclusive(&wonder_rotation_lock);
    if (wonder_rotation_latch.active && wonder_rotation_latch.handle_valid && fps > 60 && clock_ok) {
        allow = 0;
    } else {
        wonder_rotation_clear_locked();
    }
    ReleaseSRWLockExclusive(&wonder_rotation_lock);
    return allow;
}
int hos_wonder_rotation_stop(void) {
    if (fps_step() <= 60) {
        AcquireSRWLockExclusive(&wonder_rotation_lock);
        wonder_rotation_clear_locked();
        ReleaseSRWLockExclusive(&wonder_rotation_lock);
        return 1;
    }
    int32_t whole = 0;
    const int ok = wonder_rotation_whole(&whole);
    AcquireSRWLockExclusive(&wonder_rotation_lock);
    if (!ok) {
        wonder_rotation_clear_locked();
        ReleaseSRWLockExclusive(&wonder_rotation_lock);
        return 1;   /* (no live clock chain: keep the stock immediate stop rather than lose it) */
    }
    if (!wonder_rotation_latch.pending) {
        wonder_rotation_latch.whole = whole;
        wonder_rotation_latch.pending = 1;
        wonder_rotation_latch.armed = 0;
    }
    wonder_rotation_live_locked();
    ReleaseSRWLockExclusive(&wonder_rotation_lock);
    return 0;
}
int hos_wonder_rotation_tick(Ctx *live, Ctx *call) {
    if (!__atomic_load_n(&wonder_rotation_live, __ATOMIC_ACQUIRE)) return 0;
    int do_stop = 0, do_release = 0;
    uint64_t h0 = 0, h1 = 0;
    AcquireSRWLockExclusive(&wonder_rotation_lock);
    if (!wonder_rotation_latch.pending) {
        if (!wonder_rotation_latch.active && !wonder_rotation_latch.handle_valid)
            __atomic_store_n(&wonder_rotation_live, 0, __ATOMIC_RELEASE);
        ReleaseSRWLockExclusive(&wonder_rotation_lock);
        return 0;
    }
    int32_t whole = 0;
    const int ok = wonder_rotation_whole(&whole);
    if (!ok) {
        wonder_rotation_clear_locked();
    } else if (whole < wonder_rotation_latch.whole) {
        if (wonder_rotation_latch.handle_valid) {
            do_release = 1;
            h0 = wonder_rotation_latch.handles[0];
            h1 = wonder_rotation_latch.handles[1];
        }
        wonder_rotation_clear_locked();
    } else if (whole > wonder_rotation_latch.whole) {
        if (wonder_rotation_latch.armed) {
            do_stop = 1;
            do_release = wonder_rotation_latch.handle_valid;
            h0 = wonder_rotation_latch.handles[0];
            h1 = wonder_rotation_latch.handles[1];
            wonder_rotation_clear_locked();
        } else {
            wonder_rotation_latch.armed = 1;
            wonder_rotation_live_locked();
        }
    }
    ReleaseSRWLockExclusive(&wonder_rotation_lock);
    if (!do_stop && !do_release) return 0;
    if (!live || !call) return 0;
    const uint64_t live_sp = live->x[31];
    if (live_sp < 0x500) return 0;
    const uint64_t sp = (live_sp - 0x100) & ~15ULL;
    if (sp < 0x400 || !hos_mem_region(sp - 0x400, 0x500)) return 0;
    *call = *live;
    call->x[31] = sp;
    call->x[8] = sp + 0x80;
    if (do_release) {
        unsigned char bytes[16];
        memcpy(bytes, &h0, 8);
        memcpy(bytes + 8, &h1, 8);
        hos_guest_copy(sp + 0x60, bytes, sizeof bytes);
    }
    return (do_stop ? 1 : 0) | (do_release ? 2 : 0);
}
/* (Wonder, nx2/oot_patches.py patch_exb_step_cast) the logic graphs' expressions count frames with CastToInt(StepRate()): above
   60 fps the step (0.25 at 240) is cut to 0 and the counter never moves (Roy's Showdown, #37). StepRate tells which float it
   wrote and for which expression (begin: its address and context, end: its bits), per thread; the cast of that same float
   hands out its whole frames with the fractions kept per counter (the context and the address), in a table of its own so the
   graphs and the game's other counters do not evict each other. For casts after arithmetic see exb_counter below.
   Return -1 to use the game's conversion. */
static FrameWhole exb_whole_state;
static __thread struct { uint64_t out, ctx, pc; uint32_t bits, base_bits; int ready; } exb_step;
void hos_exb_step_begin(uint64_t out, uint64_t ctx, uint64_t pc) {
    exb_step.pc = pc;
    exb_step.out = out, exb_step.ctx = ctx, exb_step.ready = 0;
}
void hos_exb_step_end(uint32_t bits) {
    exb_step.bits = bits, exb_step.ready = 1;
    exb_step.base_bits = 0;
    /* Only the beat expressions have a preceding float in this scratch area.
       In particular a direct StepRate cast can start at offset zero. */
    if (exb_step.pc >= 16 && exb_step.out >= 4) {
        const uint8_t *call = GP(exb_step.pc);
        if (call[0] == 0x1b && call[1] == 5 && call[2] == 4 && !call[3] &&
            !memcmp(call - 8, "\x07\x05\x02\x03\0\0", 6))
            memcpy(&exb_step.base_bits, GP(exb_step.out - 4), 4);
    }
}
/* BGM-synced animations: CastFloatToInt(beatRatio * K + C * StepRate()).
   The two operands before StepRate copy the source input into GMem[dest] and
   multiply it by K; GMem[src] holds the returned step (optionally scaled by
   the constant C first). At 60 FPS C*1 is the frame offset the graph expects;
   above 60 FPS replace the fractional term with that whole-frame offset so the
   integer frame matches the 60 FPS sequence instead of shifting behind it. */
static int exb_beat_cast(uint64_t start, uint64_t pc, uint64_t at, uint32_t step_bits, uint32_t result_bits,
                         uint32_t base_bits, uint32_t *out) {
    const uint64_t spacing = pc - start;
    if ((spacing != 16 && spacing != 24) || start < 16 || pc < 8) return 0;
    const uint8_t *op = GP(pc - 8), *call = GP(start), *pre2 = GP(start - 16), *pre1 = GP(start - 8);
    const unsigned dest = op[4] | op[5] << 8, src = op[6] | op[7] << 8;
    if (op[0] != 5 || op[1] != 5 || op[2] != 2 || op[3] != 2 || src != dest + 4) return 0;
    if ((unsigned)(op[10] | op[11] << 8) != dest) return 0;
    if (exb_step.out < at || exb_step.out - at != (uint64_t)(src - dest)) return 0;
    if (call[0] != 0x1b || call[1] != 5 || (unsigned)(call[2] | call[3] << 8) != src) return 0;
    if (pre2[0] != 2 || pre2[1] != 5 || pre2[2] != 2 || pre2[3] != 6 ||
        (unsigned)(pre2[4] | pre2[5] << 8) != dest) return 0;
    if (pre1[0] != 7 || pre1[1] != 5 || pre1[2] != 2 || pre1[3] != 3 ||
        (unsigned)(pre1[4] | pre1[5] << 8) != dest) return 0;
    if (spacing == 24) {
        const uint8_t *mul = GP(start + 8);
        if (mul[0] != 7 || mul[1] != 5 || mul[2] != 2 || mul[3] != 3 ||
            (unsigned)(mul[4] | mul[5] << 8) != src) return 0;
    }
    float step, result, base, term;
    memcpy(&step, &step_bits, 4), memcpy(&result, &result_bits, 4);
    memcpy(&base, &base_bits, 4), memcpy(&term, GP(exb_step.out), 4);
    if (!(step > 0.0f && step < 1.0f && base >= 0.0f && base < 16777216.0f &&
          term >= 0.0f && term < 16777216.0f && result >= 0.0f && result < 16777216.0f)) return 0;
    if (result != base + term) return 0;
    const float scale = term / step;
    if (dest != 0 || scale != (spacing == 24 ? 2.0f : 1.0f)) return 0;
    const float want = base + scale;
    if (!(want >= 0.0f && want < 2147483648.0f)) return 0;
    *out = (uint32_t)(int32_t)want;
    return 1;
}
/* Jugemu Cloud's IsRideJugemuCloudPlayer.InTimer:
   CastToInt(literal * StepRate()) (int literal -> CastToFloat -> multiply by the
   returned step -> CastToInt). Treat the input as a delta and carry
   the fractional part per expression so its total stays literal per 60 Hz. */
static int exb_product_cast(uint64_t start, uint64_t pc, uint64_t at, uint32_t step_bits, uint32_t result_bits,
                            uint32_t *out) {
    if (pc != start + 16 || start < 16 || pc < 8) return 0;
    const uint8_t *op = GP(pc - 8), *call = GP(start), *pre1 = GP(start - 8), *pre2 = GP(start - 16);
    const unsigned dest = op[4] | op[5] << 8, src = op[6] | op[7] << 8;
    if (op[0] != 7 || op[1] != 5 || op[2] != 2 || op[3] != 2 || src != dest + 4) return 0;
    if ((unsigned)(op[10] | op[11] << 8) != dest) return 0;
    if (exb_step.out < at || exb_step.out - at != (uint64_t)(src - dest)) return 0;
    if (call[0] != 0x1b || call[1] != 5 || (unsigned)(call[2] | call[3] << 8) != src) return 0;
    if (pre1[0] != 0x1b || pre1[1] != 5 || (unsigned)(pre1[2] | pre1[3] << 8) != dest) return 0;
    if (pre2[0] != 2 || pre2[1] != 3 || pre2[2] != 2 || pre2[3] != 0 ||
        (unsigned)(pre2[4] | pre2[5] << 8) != dest) return 0;
    const unsigned literal = pre2[6] | pre2[7] << 8;
    if (literal != 5 || dest != 0) return 0;
    float step, result;
    memcpy(&step, &step_bits, 4), memcpy(&result, &result_bits, 4);
    if (!(step > 0.0f && step < 1.0f && result > 0.0f && result < 16777216.0f)) return 0;
    if (result != (float)literal * step) return 0;
    *out = result_bits;
    return 1;
}
/* EXB's CFN dispatcher (8004bef0) keeps the current eight-byte instruction in x23.
   Match CastToInt(counter +/- StepRate()) only for the integer feedback expressions.
   Unlike a direct cast, truncation freezes additions and charges a whole tick for
   every fractional subtraction. Keep separate phases even for expressions sharing
   a graph's GMem scratch (e.g. Baby Bob-omb's hug, attachment and bomb counters). */
static int64_t exb_counter(uint64_t at, uint32_t bits, uint64_t pc) {
    const uint64_t start = exb_step.pc;
    if (!start) return -1;
    uint32_t amount = 0;
    if (exb_beat_cast(start, pc, at, exb_step.bits, bits, exb_step.base_bits, &amount)) {
        if (!carry_fractions()) return -1;
        exb_step.ready = 0;
        return (int64_t)amount;
    }
    if (exb_product_cast(start, pc, at, exb_step.bits, bits, &amount)) {
        if (!carry_fractions()) return -1;
        exb_step.ready = 0;
        static FrameWhole products;
        uint64_t board;
        memcpy(&board, GP(exb_step.ctx + 0x18), sizeof board);
        const uint64_t key = (board ? board : at) * 0x9e3779b97f4a7c15ULL ^ pc;
        AcquireSRWLockExclusive(&frame_whole_lock);
        const uint32_t whole = frame_whole(&products, key, amount, 1);
        ReleaseSRWLockExclusive(&frame_whole_lock);
        return (int64_t)whole;
    }
    const int scaled = pc == start + 24;
    if ((!scaled && pc != start + 16) || at + (scaled ? 8 : 4) != exb_step.out) return -1;
    float step, result;
    memcpy(&step, &exb_step.bits, 4);
    memcpy(&result, &bits, 4);
    if (!(step > 0 && step < 1 && result > -1 && result < 16777216)) return -1;
    const uint8_t *op = GP(pc - 8);
    const uint8_t *call = GP(start);
    const unsigned dest = op[4] | op[5] << 8;
    const unsigned src = op[6] | op[7] << 8;
    /* ADD/SUB float GMem[dest], GMem[dest+4], followed by CastToInt in place. */
    if ((op[0] != 5 && op[0] != 6) || op[1] != 5 || op[2] != 2 || op[3] != 2 ||
        src != dest + 4 || (unsigned)(op[10] | op[11] << 8) != dest) return -1;
    if (scaled) {
        /* Flap Jet acceleration multiplies the step by a literal one first. */
        if (op[0] != 6 || dest != 8 || memcmp(call + 8, "\x07\x05\x02\x02\x0c\0\x10\0", 8) ||
            memcmp(call - 16, "\x02\x03\x02\0\x0c\0\x01\0", 8)) return -1;
    } else if (memcmp(call - 16, "\x1b\x03", 2) && memcmp(call - 8, "\x02\x05\x02\x02", 4)) {
        /* Blackboard getter or local float copy. Excludes Wiggler's absolute course timestamp. */
        return -1;
    }
    const int down = op[0] == 6;
    const float delta = down ? -step : step;
    if (result < delta) return -1;   /* only nonnegative counters */
    const uint32_t input = (uint32_t)(result - delta + 0.5f);
    if ((float)input + delta != result || !carry_fractions()) return -1;
    exb_step.ready = 0;
    static FrameWhole counters;
    static uint32_t expected[FRAME_WHOLE_SLOTS];
    /* Context +0x18 holds the graph's blackboard, unlike the temporary context itself. */
    uint64_t board;
    memcpy(&board, GP(exb_step.ctx + 0x18), sizeof board);
    const uint64_t key = (board ? board : at) * 0x9e3779b97f4a7c15ULL ^ pc;
    AcquireSRWLockExclusive(&frame_whole_lock);
    /* A fresh timer load (another ring, for example) discards the previous fraction. */
    for (int i = 0; i < FRAME_WHOLE_SLOTS; i++) {
        if (counters.at[i] != key) continue;
        if (expected[i] != input) counters.rem[i] = 0;
        break;
    }
    const uint32_t ticks = frame_whole(&counters, key, exb_step.bits, 1);
    const uint32_t next = down ? input - ticks : input + ticks;
    for (int i = 0; i < FRAME_WHOLE_SLOTS; i++) {
        if (counters.at[i] != key) continue;
        expected[i] = next;
        break;
    }
    ReleaseSRWLockExclusive(&frame_whole_lock);
    return next;
}
int64_t hos_exb_step_int(uint64_t at, uint32_t bits, uint64_t pc) {
    if (!exb_step.ready) return -1;
    if (at != exb_step.out || bits != exb_step.bits) return exb_counter(at, bits, pc);
    exb_step.ready = 0;
    float step;
    memcpy(&step, &bits, 4);
    if (!(step > 0.0f && step < 1.0f)) return -1;   /* (stopped, or whole frames or more: the game's cut is right) */
    AcquireSRWLockExclusive(&frame_whole_lock);
    const int carry = carry_fractions();
    const uint32_t whole = carry ? frame_whole(&exb_whole_state, exb_step.ctx * 0x9e3779b97f4a7c15ULL ^ at, bits, 1) : 0;
    if (carry) whole_seen(bits, 1, whole, carry);
    ReleaseSRWLockExclusive(&frame_whole_lock);
    return carry ? (int64_t)whole : -1;
}
/* (nx2/oot_patches.py patch_wonder_fade_alpha) Fade controllers (f_801ff070, f_801ff230 and f_813a1930) keep a
   float countdown at +0x44 and alpha rate at +0x3c. At 60 FPS the
   countdown is integral, so (int)timer and timer are identical. Above 60 FPS
   the integer snapshots lose the fraction every update and, because the state
   field at +0x38/+56 stores floor(timer), stop the fade before its endpoint.
   Keep the integer field as the remaining whole frames (ceil) and compute the
   alpha from the fractional timer clamped at zero so the fade completes. */
uint32_t hos_wonder_fade_frames(uint32_t timer_bits) {
    float timer;
    memcpy(&timer, &timer_bits, 4);
    if (!(timer > 0.0f)) return 0;
    if (timer >= 2147483647.0f) return 2147483647;
    return (uint32_t)(fps_now > 60 ? ceilf(timer) : timer);
}
uint32_t hos_wonder_fade_value(uint32_t timer_bits) {
    float timer;
    memcpy(&timer, &timer_bits, sizeof timer);
    if (!(timer > 0.0f)) return 0;
    if (fps_now <= 60) {
        timer = truncf(timer);
        memcpy(&timer_bits, &timer, sizeof timer);
    }
    return timer_bits;
}
/* (nx2/oot_patches.py patch_loop_steps, patch_loop_pose) the step of an animation entry's clock, and the time a skeleton is drawn at,
   for a loop of one frame or less while the frames' own time is the step: whole frames, and the loop's start (host/loop_step.h,
   the frozen Zoras would twitch above a 60 cap), and at a cap of 60 while the step is not a whole frame (carry_fractions).
   Anything else, and a whole step, as the game has it. */
#include "loop_step.h"
#include "wonder_step_filter.h"
static LoopStep loop_step_state;
static SRWLOCK loop_step_lock = SRWLOCK_INIT;   /* (the game's update threads) */
uint32_t hos_loop_step(uint64_t at, uint32_t step_bits, uint32_t start_bits, uint32_t end_bits) {
    const int timed = carry_fractions();
    if (!timed || !loop_is_pose(start_bits, end_bits)) return step_bits;   /* (most entries: no lock) */
    AcquireSRWLockExclusive(&loop_step_lock);
    const uint32_t whole = loop_step(&loop_step_state, at, step_bits, start_bits, end_bits, timed);
    ReleaseSRWLockExclusive(&loop_step_lock);
    return whole;
}
uint32_t hos_loop_pose(uint32_t time_bits, uint32_t start_bits, uint32_t end_bits) {
    return loop_pose(time_bits, start_bits, end_bits, carry_fractions());
}
volatile uint64_t hos_res_module = 0;   /* (f_831f3200's object, whose +0xe5c is the 3D's scale: nx2/oot_patches.py) */
/* Quantize the time step to the engine's integer nominal rate. Keep debt from a short frame even when the minimum
   step is 1/60: discarding it made alternating short/long frames advance more game time than elapsed wall time.
   Keep at most four nominal frames of debt so unpaced fast presents cannot leave a long recovery. Steps beyond
   1/15 s are still dropped, rather than caught up after a long stall. */
static int realtime_rate(double ratio, int maximum, double *carry) {
    ratio += *carry;
    if (ratio > 4.0) ratio = 4.0;
    const double least = 60.0 / maximum;
    const double bounded = ratio < least ? least : ratio;
    int fps = (int)(60.0 / bounded + 0.5);
    fps = fps < 15 ? 15 : fps > maximum ? maximum : fps;
    *carry = ratio - 60.0 / fps;
    if (*carry < -4.0) *carry = -4.0;
    return fps;
}
/* Opening the music file alone is too early (physics can still be
   initializing). Let the load cap go after the entry event and a short
   run of actual scene renders, instead of waiting out the full safety
   timeout. Keep the conservative fallback for unknown/quiet scenes. */

/* Inspect at presentation only. A cool-down expiry or a picture (including
   a title card) is not a physics/control signal. Unrecognized paths,
   world-map spawns and overlapping native holds keep the stock policy. */
static int wonder_transition_play_ready(int64_t now) {
    static uint64_t seen_epoch;
    static int64_t prev_frame, prev_draws;
    static uint64_t trace_epoch;
    const uint64_t state = __atomic_load_n(&wonder_load_observation, __ATOMIC_ACQUIRE);
    if (!(state & LOAD_WATCH)) return 0;
    const int64_t scene = __atomic_load_n(&wonder_known_course, __ATOMIC_ACQUIRE);
    if (fps_now <= 240 || !scene || scene != __atomic_load_n(&wonder_course_load_begin, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&wonder_map_spawn_at, __ATOMIC_ACQUIRE) >= scene || wonder_map_spawn_hold() ||
        !wonder_course_load_hold() || wonder_exit_native_hold()) {
        uint64_t expected = state;
        __atomic_compare_exchange_n(&wonder_load_observation, &expected, state & ~(uint64_t)LOAD_FLAGS,
                                    0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED);
        return 0;
    }
    const uint64_t epoch = state & ~(uint64_t)LOAD_FLAGS;
    int64_t frame = 0, draws = 0;
    int w = 0, h = 0;
    int rx_control_frame_info(int64_t *, int64_t *, int *, int *);
    if (!rx_control_frame_info(&frame, &draws, &w, &h)) return 0;
    const int picture = seen_epoch == epoch && frame == prev_frame + 1 &&
                        draws >= prev_draws && draws - prev_draws >= 150;
    seen_epoch = epoch;
    prev_frame = frame;
    prev_draws = draws;
    const int64_t event = __atomic_load_n(&wonder_event_at, __ATOMIC_ACQUIRE);
    if (!picture || (state & LOAD_FLAGS) != (LOAD_WATCH | LOAD_WORKER | LOAD_INPUT) ||
        (event && (event > now || now - event <= 33333334)) || wonder_pause_hold()) return 0;

    const int enabled = env_on_or("HOS_WONDER_READY_HANDOFF", 1);
    if (trace_epoch != epoch && env_on("HOS_WONDER_LOAD_TRACE")) {
        trace_epoch = epoch;
        hos_log("vi: Wonder course playable picture: frame=%lld now_ns=%lld action=%s",
                (long long)frame, (long long)now, enabled ? "prewarm" : "observe only");
    }
    if (!enabled) return 0;
    /* Atomic epoch check AND input state at handoff. Leave all legacy timers
       alone: no uncapped physics step is permitted here. */
    uint64_t expected = state;
    return __atomic_compare_exchange_n(&wonder_load_observation, &expected, epoch | LOAD_PREWARM,
                                        0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED);
}

static int wonder_transition_render_ready(int64_t now) {
    static int64_t generation, last_frame, last_draws;
    static int scene_frames;
    static int64_t first_picture;
    const int64_t recover = __atomic_load_n(&wonder_load_recover_until, __ATOMIC_RELAXED);
    if (fps_now <= 240 || (!wonder_load_native_hold() && now >= recover)) {
        generation = last_frame = last_draws = first_picture = 0;
        scene_frames = 0;
        return 0;
    }
    int64_t map_at = __atomic_load_n(&wonder_map_spawn_at, __ATOMIC_RELAXED);
    const int64_t course_at = __atomic_load_n(&wonder_course_load_begin, __ATOMIC_RELAXED);
    int64_t course_until = __atomic_load_n(&wonder_course_load_until, __ATOMIC_RELAXED);
    const int64_t event_at = __atomic_load_n(&wonder_event_at, __ATOMIC_RELAXED);
    const int map = map_at > course_at;
    const int64_t scene = map ? map_at : course_at;
    const int ready_signal = map ? (__atomic_load_n(&wonder_world_audio_at, __ATOMIC_RELAXED) >= map_at || event_at >= map_at)
                                 : __atomic_load_n(&wonder_course_load_ready, __ATOMIC_RELAXED);
    if (!scene || !ready_signal || (event_at && now - event_at < 250000000)) {
        generation = last_frame = last_draws = first_picture = 0;
        scene_frames = 0;
        return 0;
    }
    int64_t frame = 0, draws = 0;
    int width = 0, height = 0;
    int rx_control_frame_info(int64_t *, int64_t *, int *, int *);
    if (!rx_control_frame_info(&frame, &draws, &width, &height)) return 0;
    if (scene != generation || frame < last_frame || draws < last_draws) {
        generation = scene;
        first_picture = now;
        last_frame = frame;
        last_draws = draws;
        scene_frames = 0;
        return 0;
    }
    const int64_t count = frame - last_frame;
    if (!count) return 0;
    /* The loading/title card is a handful of UI passes; the measured
       playable scene draws hundreds. Count distinct renderer presents. */
    scene_frames = count <= 4 && draws - last_draws >= count * 150 ? scene_frames + (int)count : 0;
    last_frame = frame;
    last_draws = draws;
    if (!scene_frames) first_picture = now;
    if (scene_frames < (map ? 12 : 3)) return 0;
    /* Three qualifying frames at 360 must not count as three old 60-Hz
       steps and shorten the full 1.5-second safety margin. */
    if (!map && wonder_course_prewarm() && now - first_picture < 50000000LL) return 0;
    if (map) {
        if (!__atomic_compare_exchange_n(&wonder_map_spawn_at, &map_at, 0, 0,
                                         __ATOMIC_RELAXED, __ATOMIC_RELAXED)) return 0;
    } else {
        if (__atomic_load_n(&wonder_course_load_begin, __ATOMIC_RELAXED) != scene ||
            !__atomic_compare_exchange_n(&wonder_course_load_until, &course_until, 0, 0,
                                         __ATOMIC_RELAXED, __ATOMIC_RELAXED)) return 0;
    }
    /* A rendered course is not proof its physics worker is ready for
       uncapped stepping. Colour-Switch Dungeon still faulted immediately
       when releasing straight to uncapped here. Keep the known-good 180
       cadence briefly, without keeping the visible scene locked at 60. */
    if (map) {
        __atomic_store_n(&wonder_load_recover_until, 0, __ATOMIC_RELAXED);
    } else {
        const int64_t settle = now + 1500000000LL;
        const int rate = wonder_course_warm_fps();
        __atomic_store_n(&wonder_load_recover_fps, rate, __ATOMIC_RELAXED);
        __atomic_store_n(&wonder_load_recover_until, settle, __ATOMIC_RELAXED);
        hos_log("vi: Wonder course warm-up: cap %d, start_ns=%lld, end_ns=%lld",
                rate < fps_now ? rate : fps_now, (long long)now, (long long)settle);
        /* This scene must not repeatedly re-arm on subsequent presents. */
        __atomic_store_n(&wonder_course_load_ready, 0, __ATOMIC_RELAXED);
    }
    hos_log("vi: Wonder %s picture ready: %s after %d rendered frames",
            map ? "world map" : "course", map ? "restored selected cap" : "physics warm-up", scene_frames);
    scene_frames = 0;
    return 1;
}

static void realtime_step(int64_t now, int64_t step_at, int frame_cap) {
    {   /* (longshot #4491) the renderer is told whether a session paces the ticks: its Reflex sleep must not wait then */
        void rx_option_set(int id, int value);
        static int told;
        const int ticks = hos_wonder_coop_on() != 0;
        if (ticks != told) rx_option_set(HOS_OPT_WONDER_SESSION_TICKS, told = ticks);
    }
    /* Keep all load/pause/watchdog checks on wall time. Only the simulation's delta uses the paced display timeline. */
    if (__atomic_exchange_n(&wonder_pause_armed, 0, __ATOMIC_RELAXED))
        __atomic_store_n(&wonder_pause_at, now, __ATOMIC_RELAXED);   /* (its hold starts at the first present after the press) */
    /* (Resolution 100% from the start: the fixed path skipped the dynamic block from the first frame, its fields stayed
       unset and the 3D came out black. The dynamic path runs a few frames first, as when the menu turns it on in game) */
    hos_fixed_resolution = !rx_option(2, 1) && hos_dynres_runs >= 30;
    {
        static const char *env;
        static int looked;
        if (!looked) looked = 1, env = getenv("HOS_TEXT_SPEED");
        hos_text_scale = text_scale(env, rx_option(5, 0));
    }
    hos_camera_scale = camera_scale(rx_option(HOS_OPT_CAMERA_SPEED, 100));
    hos_scene_rgba16f = rx_option(HOS_OPT_HDR_TONEMAP, 0) != 0;
    {   /* (the Insert menu's Resolution: the fixed path's scale in 1/10000, live; HOS_RES_SCALE
           below stays over it) */
        const int scale = rx_option(3, 0);
        if (scale > 0 && !getenv("HOS_RES_SCALE")) {
            const float v = scale / 10000.0f;
            memcpy((void *)&hos_fixed_scale_bits, &v, 4);
        }
    }
    {
        static int read_scale;
        if (!read_scale) {
            read_scale = 1;
            if (getenv("HOS_RES_SCALE")) { float v = (float)atof(getenv("HOS_RES_SCALE")); memcpy((void *)&hos_fixed_scale_bits, &v, 4); }
        }
    }
    {   /* HOS_RES_LOG=1: the 3D's scale every 300 presents. +0xe20: flags (bit 3: 0.75, bit 4: 0.5 in place of the scale),
           +0xe2c bit 3: recompute asked, +0xe50/+0xe54/+0xe58: the sizes the scale is taken against, +0xe5c: the scale */
        static int on = -1;
        static long long n;
        if (on < 0) on = env_on("HOS_RES_LOG");
        const uint64_t m = hos_res_module;
        if (on && m && !(n++ % 300)) {
            float f[4], s;
            memcpy(f, GP(m + 0xe50), sizeof f);
            memcpy(&s, (const void *)&hos_fixed_scale_bits, 4);
            hos_log("vi: res: fixed %d (scale %.3f), +0xe20 %llx, +0xe2c %x, +0xe50 %.0f %.0f %.0f, 3D scale %.3f", hos_fixed_resolution, s,
                    (unsigned long long)*(uint64_t *)GP(m + 0xe20), *(uint32_t *)GP(m + 0xe2c), f[0], f[1], f[2], f[3]);
        }
    }
    if (!hos_gfx_module && hos_wonder_step_probe) {
        /* (Wonder) Its governor asks for a rate of 30 whenever a frame runs past 15.8 ms and then steps 1/30 s a frame; shown at
           the cap that ran the game twice as fast, and any cap above 60 ran it fps / 60 times too fast. With Game speed Real time
           its one step divide (60 / rate) becomes 60 * the frames' own time: filtered (wonder_step_filter.h), snapped to the cap when
           within 6% of it, between 1/240 s (1/cap uncapped) and 1/15 s. After SuperWonders' real-time step (games/wonder). Per
           frame at a cap of 60: the game's own step. */
        static int64_t wlast;
        static WonderStepFilter filter;   /* (reset wherever the frames' times before it say nothing of the next one's) */
        const double dt = (step_at - wlast) / 1e9;
        wlast = step_at;
        /* The governor (f_801dbee0, its object the framework + 0x258: the frame function's x0 + 0x258) picks 1 or 2 vsyncs a
           frame from the main thread's time, between a least ([+0]) and a most ([+4]), and the game steps by that choice past
           the divide above. Real time: the most is 1, so the game never takes itself for a 30 fps game; Per frame: the game's own. */
        int *most = (int *)GP(hos_wonder_step_probe + 0x258 + 4);
        static int saved_most;
        static int was_load_hold;
        if (hos_wonder_coop_on()) {   /* (wonder_coop.c) every frame one whole tick, whatever the PC managed */
            wonder_step_reset(&filter, frame_cap);
            if (*most > 1 && *most <= 4) saved_most = *most, *most = 1;
            __atomic_store_n(&hos_frame_seconds_bits, hos_wonder_coop_step(), __ATOMIC_RELAXED);
            return;
        }
        const int prewarm = wonder_transition_play_ready(now);
        const int pictured = wonder_transition_render_ready(now);
        const int exit_hold = wonder_exit_native_hold();
        const int raw_hold = exit_hold || wonder_load_native_hold();
        const int load_hold = exit_hold || (raw_hold && !wonder_course_prewarm());
        const int expired = was_load_hold && !raw_hold;
        const int release = prewarm || pictured || expired;
        was_load_hold = raw_hold;   /* timeout still takes the unmodified 180 fallback */
        if (expired && !pictured) {
            __atomic_store_n(&wonder_load_recover_fps, 180, __ATOMIC_RELAXED);
            __atomic_store_n(&wonder_load_recover_until, now + 3000000000LL, __ATOMIC_RELAXED);
        }
        if (!load_hold && !rx_option(0, 1) && frame_cap == 60) {
            if (saved_most && *most == 1) *most = saved_most, saved_most = 0;
            __atomic_store_n(&hos_frame_seconds_bits, 0, __ATOMIC_RELAXED);
            return;
        }
        if (*most > 1 && *most <= 4) {
            hos_log("vi: Wonder governor: vsyncs a frame %d..%d -> %d..1 (Real time)", *(int *)GP(hos_wonder_step_probe + 0x258), *most,
                    *(int *)GP(hos_wonder_step_probe + 0x258));
            saved_most = *most, *most = 1;
        }
        /* Keep the governor pinned across the temporary load cap. Letting it
           return to a 30-Hz simulation while presenting at 60 can advance
           two ticks per frame. Keep a whole tick during the guard for
           scene initialization, then discard the paced interval on exit. */
        if (load_hold || release) {
            const float secs = load_hold ? 1.0f / 60.0f : 1.0f / fps_max();
            uint32_t bits;
            memcpy(&bits, &secs, sizeof bits);
            wonder_step_reset(&filter, frame_cap);
            __atomic_store_n(&hos_frame_seconds_bits, bits, __ATOMIC_RELAXED);
            if (release) hos_log("vi: Wonder load timing released: fresh game step, cap %d", fps_max());
            return;
        }
        if (fps_now > 60 && wonder_pause_hold()) {
            const float secs = 1.0f / 60.0f;
            uint32_t bits;
            memcpy(&bits, &secs, sizeof bits);
            wonder_step_reset(&filter, frame_cap);
            __atomic_store_n(&hos_frame_seconds_bits, bits, __ATOMIC_RELAXED);
            return;
        }
        static int fixed = -1;   /* (HOS_WONDER_STEP_FPS: the same steps however fast this PC is, to compare rates) */
        if (fixed < 0) fixed = env_int("HOS_WONDER_STEP_FPS", 0);
        if (fixed >= 30 && fixed <= 1000 && frame_cap != 60) {
            const float secs = 1.0f / (float)fixed;
            uint32_t bits;
            memcpy(&bits, &secs, sizeof bits);
            __atomic_store_n(&hos_frame_seconds_bits, bits, __ATOMIC_RELAXED);
            return;
        }
        if (dt <= 0 || dt > 0.25) { wonder_step_reset(&filter, frame_cap); return; }   /* (a load: the filter starts again, the last step stays) */
        const double target = 1.0 / frame_cap, shortest = 1.0 / (frame_cap > 240 ? frame_cap : 240);
        const double secs = wonder_step_update(&filter, dt, frame_cap, shortest, target);
        const float f = (float)secs;
        uint32_t bits;
        memcpy(&bits, &f, 4);
        __atomic_store_n(&hos_frame_seconds_bits, bits, __ATOMIC_RELAXED);
        static int told;
        if (!told++) hos_log("vi: Wonder real-time step on (cap %d): the game steps by the frames' own time", frame_cap);
        return;
    }
    const uint64_t mod = hos_gfx_module;
    if (!mod) return;
    {   /* (longshot) The frame limiter (f_8042cd20 sleeps to 1 / +0xfc). The engine's adaptive controller writes +0xfc when
           variable refresh is on (+0x231, f_804fc0f0), any rate from 40 up. HOS_FPS_TARGET=<fps>: that rate kept, 0: left alone;
           HOS_FPS_LOG=1: what the game asks for, every 300 presents */
        static int target = -1, log_on = -1;
        static long long n;
        if (target < 0) target = getenv("HOS_FPS_TARGET") ? atoi(getenv("HOS_FPS_TARGET")) : 0, log_on = env_on("HOS_FPS_LOG");
        int *limit = (int *)GP(mod + 0xfc);
        if (log_on && !(n++ % 300))
            hos_log("vi: frame limiter %d, vrr %d %d, nominal %d, controller +0x58.. %d %d %d %d", *limit, *(uint8_t *)GP(mod + 0x231),
                    *(uint8_t *)GP(mod + 0x232), *(int *)GP(mod + 0x2c8), *(int *)GP(mod + 0x270 + 0x58), *(int *)GP(mod + 0x270 + 0x28),
                    *(int *)GP(mod + 0x270 + 0x2c), *(int *)GP(mod + 0x270 + 0x30));
        if (log_on && !((n - 1) % 300) && hos_step_probe) {   /* (game speed: the game clock's 1/60 s units a second of wall time, 60.0 at speed 1) */
            static double clock_before;
            static int64_t at_before;
            double game_clock;
            memcpy(&game_clock, GP(hos_step_probe + 0xd58), 8);
            if (at_before && now > at_before) {
                const double rate = (game_clock - clock_before) * 1e9 / (double)(now - at_before);
                hos_log("vi: game clock %.1f: %.2f a second of wall time (speed %.3f) at %.1f fps; now_ns=%lld", game_clock, rate, rate / 60.0,
                        300e9 / (double)(now - at_before), (long long)now);
            }
            clock_before = game_clock, at_before = now;
        }
        if (target && *limit > 0 && *limit < target) *limit = target;
        /* (longshot) HOS_FPS_MAX=30 lowers the limiter; higher caps raise it. On return to 60, restore the game's value
           from before the override, unless the game has written a new one since. */
        static int raised, game_limit;
        if (frame_cap != 60 && *limit > 0 && (frame_cap == 30 || *limit < frame_cap)) {
            if (*limit != raised) game_limit = *limit;
            *limit = raised = frame_cap;
        } else if (raised && *limit == raised && frame_cap != raised) {
            *limit = frame_cap != 60 ? frame_cap : game_limit;
            raised = frame_cap != 60 ? frame_cap : 0;
        }
    }
    /* (longshot) Per frame advances a 60th of game time per frame. 30 (HOS_FPS_MAX=30) always uses wall time to avoid half
       speed; caps above 60 do too, to avoid running fast. Keep the saved preference for when the cap returns to 60. */
    static int slot_set;   /* (the rate this function last wrote: one over the cap is ours from before it came down) */
    if (!rx_option(0, 1) && frame_cap == 60) {
        int *slot = (int *)GP(mod + 0x2c8);
        __atomic_store_n(&hos_frame_seconds_bits, 0, __ATOMIC_RELAXED);   /* (the cap came down from past 60: the game's own step) */
        if ((*slot >= 15 && *slot <= 60) || (slot_set && *slot == slot_set)) *slot = slot_set = 60;
        return;
    }
    static int64_t last;
    static double samples[5], carry;
    static unsigned count, next;
    static long long steps;
    const double dt = (step_at - last) / 1e9;
    last = step_at;
    if (dt <= 0 || dt > 0.25) { count = next = 0; carry = 0; return; }   /* (a load: the average starts again) */
    /* (HOS_REALTIME_WINDOW=<1-5>: frames averaged for the step; 1: each step the last frame's own time) */
    static int window = -1;
    if (window < 0) {
        window = getenv("HOS_REALTIME_WINDOW") ? atoi(getenv("HOS_REALTIME_WINDOW")) : 5;
        window = window < 1 ? 1 : window > 5 ? 5 : window;
    }
    samples[next++ % window] = dt;
    if (count < (unsigned)window) count++;
    double sum = 0;
    for (unsigned i = 0; i < count; i++) sum += samples[i];
    /* (longshot) A cap above 60: the engine's own rate is 60 / <whole display intervals>, and its controller puts 60 back over a
       higher +0x2c8 before the step is made from it, so every frame still stepped 1/60 s and the game ran fps / 60 times too fast.
       The step is then the frames' own time at the two places the engine makes it (nx2/oot_patches.py, hos_frame_seconds_bits):
       this same average, at most 1/15 s as below and at least 1/240 s (a 1000th uncapped: a shorter frame stepped a 240th ran the
       game fast), and the rate under it stays the engine's, 60 at most.
       HOS_FPS_STEP=0, or a lift without the hook (hos_step_probe unset): the rate up to the cap, as before */
    static int timed_step = -1;
    if (timed_step < 0) timed_step = env_on_or("HOS_FPS_STEP", 1);
    const int timed = frame_cap != 60 && timed_step && hos_step_probe;
    if (timed) {
        const double secs = sum / count, shortest = 1.0 / (frame_cap > 240 ? frame_cap : 240);
        const float f = (float)(secs > 4.0 / 60.0 ? 4.0 / 60.0 : secs < shortest ? shortest : secs);
        uint32_t bits;
        memcpy(&bits, &f, 4);
        __atomic_store_n(&hos_frame_seconds_bits, bits, __ATOMIC_RELAXED);   /* (read by the game's threads) */
    } else {
        __atomic_store_n(&hos_frame_seconds_bits, 0, __ATOMIC_RELAXED);
    }
    const int top = timed ? 60 : frame_cap;
    const double ratio = sum / count * 60.0;
    int *slot = (int *)GP(mod + 0x2c8);
    if (*slot < 15 || (*slot > (frame_cap < 60 ? 60 : frame_cap) && *slot != slot_set)) {
        static int logged;
        if (!logged++) hos_log("vi: the graphics module's frame rate reads %d: no real-time step", *slot);
        return;
    }
    /* The timed hook already supplies the actual frame time. Its nominal rate tracks this frame without debt. */
    double frame_carry = timed ? 0 : carry;
    const int fps = realtime_rate(ratio, top, &frame_carry);
    carry = timed ? 0 : frame_carry;
    *slot = slot_set = fps;
    if (!(steps++ % 3000)) hos_log("vi: real-time step on: ratio %.3f, game's frame rate %d", ratio, fps);
}
/* HOS_PRESENT_TRACE=<csv>: native game present-call returns, not GPU completion or display times.
   Uses the existing frame ID/clock; a forced stop can lose the last second of buffered present records. */
int hos_vi_present_trace_enabled(void) {
    static int enabled = -1;
    if (enabled < 0) {
        const char *path = getenv("HOS_PRESENT_TRACE");
        enabled = path && *path;
    }
    return enabled;
}
/* (the rows not written yet, and whether a second of them is due: a writer thread writes them. The presenting thread holds a
   guest core, and an fflush to a busy disk held it for hundreds of milliseconds, the frame waiting behind it) */
static SRWLOCK present_trace_lock = SRWLOCK_INIT;
static SRWLOCK present_trace_write_lock = SRWLOCK_INIT;   /* (the file's writes in order: the writer's and the end's) */
static CONDITION_VARIABLE present_trace_due_cv = CONDITION_VARIABLE_INIT;
static FILE *present_trace_file;
static char *present_trace_rows;
static size_t present_trace_len, present_trace_cap;
static int present_trace_due, present_trace_looked;

/* The rows so far to the file; end: the file closed too, and later presents left out */
static void present_trace_write(int end) {
    AcquireSRWLockExclusive(&present_trace_write_lock);
    AcquireSRWLockExclusive(&present_trace_lock);
    char *rows = present_trace_rows;
    const size_t n = present_trace_len;
    FILE *f = present_trace_file;
    present_trace_rows = NULL, present_trace_len = present_trace_cap = 0, present_trace_due = 0;
    if (end) present_trace_looked = 1, present_trace_file = NULL;
    ReleaseSRWLockExclusive(&present_trace_lock);
    if (f && n) fwrite(rows, 1, n, f);
    if (f && end) fclose(f);
    else if (f) fflush(f);
    free(rows);
    ReleaseSRWLockExclusive(&present_trace_write_lock);
}
/* The rows still held, at an exit (ExitProcess runs no atexit: those ways out call this). A second call does nothing */
void hos_vi_present_trace_end(void) { present_trace_write(1); }
static void present_trace_at_exit(void) { present_trace_write(1); }
static DWORD WINAPI present_trace_main(void *p) {
    (void)p;
    for (;;) {
        AcquireSRWLockExclusive(&present_trace_lock);
        while (!present_trace_due) SleepConditionVariableSRW(&present_trace_due_cv, &present_trace_lock, INFINITE, 0);
        ReleaseSRWLockExclusive(&present_trace_lock);
        present_trace_write(0);
    }
    return 0;
}
static void present_trace(int64_t frame, int64_t now, const int64_t phases[4]) {
    static int64_t last, flushed;
    static int write_here;   /* (no writer thread: written here, as before) */
    if (!hos_vi_present_trace_enabled()) return;
    int write_now = 0;
    AcquireSRWLockExclusive(&present_trace_lock);
    if (!present_trace_looked) {
        const char *path = getenv("HOS_PRESENT_TRACE");
        present_trace_looked = 1;
        present_trace_file = fopen(path, "w");
        if (!present_trace_file) hos_log("vi: could not open present trace %s", path);
        else {
            fputs("frame,return_ns,interval_ns,present_begin_ns,renderer_begin_ns,renderer_end_ns,vcore_back_ns\n",
                  present_trace_file);
            flushed = now;
            const HANDLE writer = CreateThread(NULL, 0, present_trace_main, NULL, 0, NULL);
            if (writer) CloseHandle(writer);
            else write_here = 1;
            atexit(present_trace_at_exit);
        }
    }
    if (present_trace_file) {
        char row[192];
        const int k = snprintf(row, sizeof row, "%lld,%lld,%lld,%lld,%lld,%lld,%lld\n", (long long)frame, (long long)now,
                               (long long)(frame > 1 ? now - last : 0), (long long)phases[0], (long long)phases[1],
                               (long long)phases[2], (long long)phases[3]);
        if (present_trace_len + (size_t)k > present_trace_cap) {   /* (a stuck writer: the rows wait in memory) */
            const size_t cap = present_trace_cap ? 2 * present_trace_cap : 64 * 1024;
            char *grown = (char *)realloc(present_trace_rows, cap);
            if (grown) present_trace_rows = grown, present_trace_cap = cap;
            else write_now = 1;   /* (no memory: this row is lost, the rows held are written here) */
        }
        if (present_trace_len + (size_t)k <= present_trace_cap)
            memcpy(present_trace_rows + present_trace_len, row, (size_t)k), present_trace_len += (size_t)k;
        last = now;
        if (now - flushed >= 1000000000LL) {
            flushed = now;
            present_trace_due = 1;
            WakeConditionVariable(&present_trace_due_cv);
            write_now |= write_here;
        }
    }
    ReleaseSRWLockExclusive(&present_trace_lock);
    if (write_now) present_trace_write(0);
}
/* The renderer snapshots this on the same thread, before it queues or defers the job.
   A menu change or movie beginning mid-present can only change the budget of the next one. */
static _Thread_local struct ViPresentTiming { int cap, interval; } present_timing;
void hos_vi_native_present_begin(void) {
    fps_refresh();
    present_timing.cap = fps_max(), present_timing.interval = present_interval;
}
int64_t hos_vi_native_present_period_ns(void) {
    if (present_timing.cap <= 0 || present_timing.cap >= FPS_UNCAPPED) return 0;
    return 1000000000LL / present_timing.cap * present_timing.interval;
}
void hos_vi_native_presented(const int64_t phases[4]) {
    static long long scan_n;
    scan_dt(++scan_n);
    {   /* HOS_FRAME_SLEEP_MS (diagnostic): slower frames, for game speed against frame rate */
        static int ms = -1;
        if (ms < 0) ms = getenv("HOS_FRAME_SLEEP_MS") ? atoi(getenv("HOS_FRAME_SLEEP_MS")) : 0;
        if (ms) hos_sleep_ns(ms * 1000000LL);
    }
    const int64_t now = hos_now_ns();
    const int cap = present_timing.cap, interval = present_timing.interval;
    present_timing.cap = present_timing.interval = 0;
    const int64_t period = 1000000000LL / cap * interval;
    const int64_t count = shown_count, last_show = count ? shown_at[(count - 1) & 15] : 0;
    const int64_t shown = last_show + period > now ? last_show + period : now;
    /* Fixed-rate game time follows the frame's place in the host display queue. Uncapped, loading
       and cinematic handoffs retain Wonder's existing wall-time/guard logic. */
    static int step_shown = -1;
    if (step_shown < 0) step_shown = !env_on("HOS_NO_PACING") && env_on_or("HOS_STEP_SHOWN", 1);
    realtime_step(now, step_shown && cap < FPS_UNCAPPED ? shown : now, cap);
    /* A course/map handoff can change the guard in realtime_step; allow it to alter the next
       acquire immediately and discard this frame's old paced interval, as before. */
    const int next_cap = fps_max();
    const int64_t next_period = 1000000000LL / next_cap * interval;
    next_frame_at = next_frame_at && now - next_frame_at < next_period ? next_frame_at + next_period : now + next_period;
    shown_at[count & 15] = shown;
    shown_count = count + 1;
    const int64_t n = InterlockedIncrement64(&presents);
    present_trace(n, now, phases);
    {   /* (Longshot #4460; a movie's last update a second ago or less, a load or a pause: not play) */
        const uint64_t seen = __atomic_load_n(&movie_seen_at, __ATOMIC_RELAXED);
        hos_slow_stretch_present(cap, !(seen && now - (int64_t)seen < 1000000000LL) && !wonder_course_load_hold() &&
                                      !wonder_map_spawn_hold() && !wonder_exit_native_hold() && !wonder_pause_hold());
    }
    {   /* (hookshot) the mods' cheats that are on, once a presented frame (host/cheats.c) */
        void hos_cheats_frame(void);
        if (!hos_wonder_online_now()) hos_cheats_frame();
    }
    {   /* HOS_MKW_INTERVAL=<0|1|2>: the interval MKW's pacer is held at, through its own override (+0x210, any
           non-zero value is used as the interval): 1 (the default): a steady 60 fps; 2: 30; 0: the game's choice,
           which with frames between 16.7 and 33 ms swings between the two (25-27 fps, stutters). Its timing counts
           vsyncs, so an interval the renderer cannot keep slows the game down rather than dropping frames */
        static int forced = -1;
        if (forced < 0) forced = getenv("HOS_MKW_INTERVAL") ? atoi(getenv("HOS_MKW_INTERVAL")) : 1;
        if (hos_mkw_pacer && forced >= 0 && forced <= 2) G32(hos_mkw_pacer + 0x210) = (uint32_t)forced;
    }
    if (!window_start) window_start = now;
    frames_in_window++;
    /* (present-to-present intervals of the window, in buckets: which frames miss their vsync) */
    static int64_t last_present;
    static int hist[6];
    if (last_present) {
        const int64_t d = now - last_present;
        hist[d < 15500000 ? 0 : d < 17800000 ? 1 : d < 22000000 ? 2 : d < 30000000 ? 3 : d < 40000000 ? 4 : 5]++;
    }
    last_present = now;
    if (now - window_start >= 5000000000LL) {
        hos_log("vi: %lld frames presented (%.1f fps over the last %.1f s, interval %d)", (long long)n,
                frames_in_window * 1e9 / (double)(now - window_start), (now - window_start) / 1e9, present_interval);
        hos_log("vi: present intervals: <15.5 ms %d, 15.5-17.8 %d, 17.8-22 %d, 22-30 %d, 30-40 %d, over 40 %d", hist[0],
                hist[1], hist[2], hist[3], hist[4], hist[5]);
        memset(hist, 0, sizeof hist);
        window_start = now, frames_in_window = 0;
        const uint64_t pacer = hos_mkw_pacer, freq = pacer ? G64(0x837de940) : 0;   /* (MKW only: nvn_native.c) */
        if (pacer && freq)
            hos_log("vi: the game's pacer: frame work %.1f ms, excess %.1f ms, interval %d",
                    (double)(int64_t)G64(pacer + 0x128) * 1e3 / (double)freq,
                    (double)(int64_t)G64(pacer + 0x218) * 1e3 / (double)freq, (int)G32(pacer + 0x214)),
            hos_log("vi: pacer raw: now %llx f0 %llx 128 %llx e8 %llx 50 %x 210 %x 22c %x freq %llu", (unsigned long long)hos_ticks(),
                    (unsigned long long)G64(pacer + 0xf0), (unsigned long long)G64(pacer + 0x128),
                    (unsigned long long)G64(pacer + 0xe8), G32(pacer + 0x50), G32(pacer + 0x210), *(const uint8_t *)GP(pacer + 0x22c),
                    (unsigned long long)freq);
    }
}
/* (wonder_rewind.c) what the counters above carry outside the game's memory: a tick that is undone, or a picture between two,
   leaves none of it */
void hos_vi_rewind_state(void) {
    hos_rewind_host(&frame_whole_state, sizeof frame_whole_state);
    hos_rewind_host(&exb_whole_state, sizeof exb_whole_state);
    hos_rewind_host(&loop_step_state, sizeof loop_step_state);
    hos_rewind_host(&wonder_actor_state, sizeof wonder_actor_state);
    hos_rewind_host(wonder_float_players, sizeof wonder_float_players);
    hos_rewind_host(&wonder_float_serial, sizeof wonder_float_serial);
    hos_rewind_host(wonder_pendulum_slots, sizeof wonder_pendulum_slots);
    hos_rewind_host(&wonder_pendulum_calls, sizeof wonder_pendulum_calls);
    hos_rewind_host(&wonder_rotation_latch, sizeof wonder_rotation_latch);
    hos_rewind_host((void *)&wonder_rotation_live, sizeof wonder_rotation_live);
    hos_rewind_host((void *)&wonder_seed_actor, sizeof wonder_seed_actor);
    hos_rewind_host(&wonder_seed_started, sizeof wonder_seed_started);
    hos_rewind_host(&wonder_seed_landed, sizeof wonder_seed_landed);
}
