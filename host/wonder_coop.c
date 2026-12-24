/* (Wondershot) Online couch co-op: every PC runs the game's own local co-op on the same ticks with the same controllers
   (host/wonder_coop_sync.c). This file is the game's side of it: one tick a frame (hos_wonder_coop_frame, at the start of the
   game's frame function f_801db9b0: nx2/oot_patches.py), the controllers the game reads on it, and its clock.
   HOS_COOP_LAB=<file>: a session with no network, its controllers from a script, to compare two runs of the game:
     players <n>
     <tick> <player> <buttons, hex> <left stick x> <y> <ticks held>
   HOS_COOP_TRACE=<file>: a line a tick of the state two runs must have in common. */
#include "hos.h"
#include "wonder_coop.h"
#include "wonder_coop_net.h"
#include "wonder_coop_room.h"
#include "wonder_rewind.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { SHOWN = 16, LAB_MAX = 4096 };
static volatile int running;            /* a session holds the game's ticks */
enum { SEEDED = 100 };                   /* the tick the game's random numbers are made the same on */
static uint32_t tick;                   /* the tick the game is on (its thread) */
static uint32_t newest;                 /* the last one it got to: above `tick` while some are run again */
static WcFrame shown[SHOWN];            /* the last ticks' controllers, by tick */
static uint64_t seed = 0x57434f4f50ULL;   /* the session's: where its clock starts */
static struct { uint32_t at, ticks, buttons; int slot; int16_t x, y; } lab[LAB_MAX];
static int nlab, lab_players, lab_me = -1;   /* (lab_me: with HOS_COOP_NET, the player whose presses are this copy's) */
static FILE *trace;
static uint8_t pressed_by[32];          /* (hos_wonder_coop_pressed) */
static int64_t settled;                 /* how long the last tick waited for loads, ns (-1: too long) */
extern volatile uint32_t hos_frame_seconds_bits;
static uint32_t peek32(uint64_t at) { return hos_guest_range(at, 4) ? G32(at) : 0; }
static uint64_t peek64(uint64_t at) { return hos_guest_range(at, 8) ? G64(at) : 0; }

int hos_wonder_coop_on(void) { return __atomic_load_n(&running, __ATOMIC_ACQUIRE); }

static void lab_frame(WcFrame *f, uint32_t tick);
static void lab_read(void) {
    static int looked;
    static long size;   /* (a line added while the game runs counts from then on: a script is written by playing it) */
    if (looked && (!nlab || tick % 10)) return;
    const char *path = getenv("HOS_COOP_LAB"), *out = getenv("HOS_COOP_TRACE");
    FILE *f = path && *path && !(looked && !size) ? fopen(path, "r") : NULL;
    const int first = !looked;
    looked = 1;
    if (!f) return;
    fseek(f, 0, SEEK_END);
    const long now = ftell(f);
    if (now == size) { fclose(f); return; }
    size = now, nlab = 0;
    rewind(f);
    char line[200];
    lab_players = 1;
    while (fgets(line, sizeof line, f)) {
        int n, x, y, slot;
        unsigned at, buttons, ticks;
        if (sscanf(line, "players %d", &n) == 1) lab_players = n < 1 ? 1 : n > WC_PLAYERS ? WC_PLAYERS : n;
        else if (nlab < LAB_MAX && sscanf(line, "%u %d %x %d %d %u", &at, &slot, &buttons, &x, &y, &ticks) == 6 && slot >= 0 && slot < WC_PLAYERS) {
            lab[nlab].at = at, lab[nlab].slot = slot, lab[nlab].buttons = buttons, lab[nlab].ticks = ticks;
            lab[nlab].x = (int16_t)x, lab[nlab].y = (int16_t)y, nlab++;
        }
    }
    fclose(f);
    if (!first) return;
    if (out && *out) trace = fopen(out, "w");
    hos_log("wonder-coop: lab: %d players, %d scripted presses", lab_players, nlab);
    const char *guess = getenv("HOS_COOP_GUESS");
    const int guesses = !hos_rewind_on ? 0 : guess ? atoi(guess) : WC_GUESSES;
    hos_rewind_host(pressed_by, sizeof pressed_by);
    lab_me = wcn_lab(getenv("HOS_COOP_NET"), guesses);
    if (lab_me < 0 && guess && guesses > 0) wcn_lab_alone(lab_players, guesses, strstr(guess, ":1") != NULL, lab_frame), lab_me = 0;
    __atomic_store_n(&running, 1, __ATOMIC_RELEASE);
}
static void lab_frame(WcFrame *f, uint32_t tick) {
    memset(f, 0, sizeof *f);
    f->active = (uint8_t)((1u << lab_players) - 1);
    for (int i = 0; i < nlab; i++)
        if (tick >= lab[i].at && tick < lab[i].at + lab[i].ticks) {
            WcInput *in = &f->in[lab[i].slot];
            in->buttons |= lab[i].buttons;
            if (lab[i].x) in->stick[0] = lab[i].x;
            if (lab[i].y) in->stick[1] = lab[i].y;
        }
}

static void lab_local(WcInput *in) {   /* (a script's tick is the one the press is made on, as a player's) */
    WcFrame f;
    lab_frame(&f, tick + 1);
    *in = f.in[lab_me];
}

void hos_hid_local_pad(uint64_t *buttons, int32_t stick[4]);   /* (nn_hid.c) */
static void player_local(WcInput *in) {
    uint64_t buttons;
    int32_t stick[4];
    hos_hid_local_pad(&buttons, stick);
    memset(in, 0, sizeof *in);
    in->buttons = (uint32_t)buttons;
    for (int i = 0; i < 4; i++) in->stick[i] = (int16_t)(stick[i] > 32767 ? 32767 : stick[i] < -32767 ? -32767 : stick[i]);
}
static void session_read(void) {   /* (a session from the lobby: the game started again for it, wonder_coop_room.c) */
    static int looked;
    if (looked) return;
    looked = 1;
    if (!hos_coop_session()) return;
    const char *out = getenv("HOS_COOP_TRACE");
    if (out && *out) trace = fopen(out, "w");
    hos_rewind_host(pressed_by, sizeof pressed_by);
    hos_coop_session_begin();
    __atomic_store_n(&running, 1, __ATOMIC_RELEASE);
}
static void session_over(void) {
    static const int says[] = {COOP_SAYS_NOTHING, COOP_SAYS_NOTHING, COOP_SAYS_HOST_GONE, COOP_SAYS_DROPPED, COOP_SAYS_OUT_OF_STEP};
    int why = 0;
    wcn_state(&why, NULL);
    if (hos_coop_session()) hos_coop_over(says[why >= 0 && why < 5 ? why : 0]);
}

void hos_wonder_coop_note(const char *what, const char *text) {
    if (trace) fprintf(trace, "+ %u %s %s [%s]\n", tick, what, text, hos_self() ? hos_thread_name(hos_self()) : "?");
}

/* Player n's actor, 0 with none (REA: f_80073fd0, f_800258d0; the manager's count f_800b39c0) */
static uint64_t player_actor(int n) {
    const uint64_t holder = peek64(0x83b22fa0ULL), mgr = holder ? peek64(holder + 0x50) : 0;
    if (!mgr) return 0;
    for (int i = 0; i < 2; i++) {
        const uint64_t e = mgr + (i ? 0x280 : 0x4c0) + (uint64_t)n * 0x18, unit = peek64(e + 8);
        const uint32_t id = peek32(e + 0x10);
        if (id == 0xffffffffu || !unit || peek32(unit + 0x48) != id) continue;
        const uint64_t actor = peek64(unit + 0x40);
        if (actor && peek32(actor + 0x2c) - 7u > 4u) return actor;
    }
    return 0;
}
static uint32_t mix(uint32_t h, uint32_t v) { return (h ^ v) * 16777619u; }
/* what two PCs in step have in common: the players' places, speeds and states, and the random numbers' state */
static uint32_t state_sum(void) {
    uint32_t h = 2166136261u;
    for (uint64_t at = 0; at < 16; at += 4) h = mix(h, peek32(0x83b93400ULL + at));
    for (int n = 0; n < WC_PLAYERS; n++) {
        const uint64_t a = player_actor(n), part = a && peek32(a + 0x208) > 0x24 ? peek64(peek64(a + 0x210) + 0x24 * 8) : 0;
        if (!a) continue;
        for (uint64_t at = 0x2bc; at < 0x2c8; at += 4) h = mix(h, peek32(a + at));
        for (uint64_t at = 0x328; at < 0x358; at += 4) h = mix(h, peek32(a + at));
        if (part) h = mix(mix(h, peek32(part + 0x878)), peek32(part + 0xe0));
    }
    return h;
}

/* The state after the last tick: the game's clock and frame count, its random numbers, the load state and the event running */
static void state_trace(void) {
    static int64_t before;
    const int64_t now = hos_now_ns();
    const uint64_t holder = peek64(0x83a3dc80ULL), ms = holder ? peek64(holder) : 0;
    const uint64_t load = peek64(0x83bb6850ULL), events = peek64(0x83bb96d0ULL);
    const uint64_t flow = events ? peek64(events + 0x60) : 0, name = flow ? peek64(flow + 8) : 0;
    const uint64_t players = peek64(0x83b22fa0ULL) ? peek64(peek64(0x83b22fa0ULL) + 0x50) : 0;
    float at[8] = {0};
    for (int n = 0; n < WC_PLAYERS; n++) {
        const uint64_t a = player_actor(n);
        if (a) memcpy(&at[2 * n], GP(a + 0x2bc), 8);
    }
    fprintf(trace, "%u rng %08x %08x %08x %08x frame %u clock %016llx load %d players %u sum %08x at %.6f,%.6f %.6f,%.6f %.6f,%.6f %.6f,%.6f event %.40s ms %.2f settle %.2f\n", tick,
            (unsigned)peek32(0x83b93400ULL), (unsigned)peek32(0x83b93404ULL), (unsigned)peek32(0x83b93408ULL),
            (unsigned)peek32(0x83b9340cULL), ms ? (unsigned)peek32(ms + 0xd34) : 0,
            ms ? (unsigned long long)peek64(ms + 0xd38) : 0, load ? (int)peek32(load + 0x108) : -1,
            players ? (unsigned)peek32(players + 0x1808) : 0, state_sum(), at[0], at[1], at[2], at[3], at[4], at[5], at[6], at[7], hos_guest_range(name, 40) && name ? (const char *)GP(name) : "-", before ? (now - before) / 1e6 : 0, settled / 1e6);
    before = now;
    if (tick % 10 == 0) fflush(trace);
}

/* Files are read by threads of their own and the game looks each frame whether they are done: on which tick depends on the
   PC. A tick starts once they have nothing left to do, so what was asked for on a tick is there on the next, everywhere */
static int named(const char *name, const char *const *names, unsigned n) {
    for (unsigned i = 0; i < n; i++)
        if (!strncmp(name, names[i], strlen(names[i]))) return 1;
    return 0;
}
static int frame(const char *name) {
    static const char *const names[] = {"sead::MainThread", "MainThread", "ModuleSystemWorker", "BaseProcExecutor", "Presentation Thread"};
    return named(name, names, sizeof names / sizeof *names);
}
/* the loads' threads: held while the game's frame runs (hos.h, hos_idle_woke). All but the frame's, and those that go by the
   clock and give the game's state nothing: rumble, the network, NFC, the picture. (Sound's are held: the game goes by its
   music's beat and by when a sound ends) */
static int loads(const char *name) {
    static const char *const names[] = {"VibrationThread", "StreamPlayGuestVibration", "rmbl::", "PlayReporter", "Nfc",
                                        "Nfp", "enl::", "Pia", "engine::GraphicsModule", "AppletThread",
                                        /* a help video plays by its own sound's clock, and looks for more to do all the time it
                                           plays: waited for, no tick would start. (MovieOperateThread, which opens one, is held) */
                                        "MovieDrawer", "MovieEventHandle", "MovieMediaSource", "MovieAudio", "MediaExtractor",
                                        "NuCachedSource", "VideoDecoder", "\xe3\x83\xa0\xe3\x83\xbc\xe3\x83\x93\xe3\x83\xbc"};
    return !frame(name) && !named(name, names, sizeof names / sizeof *names);
}
/* those that take turns: they make objects and run the game's own sequences, whose order shows */
static int turns(const char *name) {
    static const char *const names[] = {"BaseProc", "PlacementMgr", "MapUnitModule", "SequenceBackgroundWorker", "SceneLowPriority",
                                        "PreActorModelCompose"};
    return named(name, names, sizeof names / sizeof *names);
}
static int aside(const char *name) {
    static const char *const names[] = {"VibrationThread", "StreamPlayGuestVibration", "rmbl::", "PlayReporter", "Nfc",
                                        "Nfp", "enl::", "Pia", "engine::GraphicsModule", "AppletThread"};
    return named(name, names, sizeof names / sizeof *names);
}
/* Of the held ones, those whose work goes back with the game's memory: what they do for a tick that may yet be run again. The
   others open files, start threads, write the save: only for a tick that is sure */
static int late(const char *name) {
    static const char *const names[] = {"AudioFrameworkThread", "AudioUserTaskThread", "aal::", "Resource Control", "Resource Memory", "PreActorModelCompose",
                                        "PlacementMgr", "UpdateTextureCacheThread"};
    return loads(name) && !named(name, names, sizeof names / sizeof *names);
}
static int loads_and_workers(const char *name) { return loads(name) || !strncmp(name, "ModuleSystemWorker", 18) || !strncmp(name, "BaseProcExecutor", 16); }
void hos_audio_by_ticks(void);
void hos_threads_aside(int (*which)(const char *name), int shut);
void hos_threads_aside_home(void);
int hos_audio_tick_frame(int heard);
static uint32_t heard;                   /* the next tick whose sound is played: one that is run again was heard */
static int64_t settled_for(void) {
    static int late;
    const char *busy = NULL;
    const int64_t took = hos_threads_settle(loads_and_workers, 20000000000LL, &busy);
    if (took < 0 && late++ < 20) hos_log("wonder-coop: tick %u: %s still busy after 20 s", tick, busy ? busy : "?");
    else if (took > 30000000) hos_log("wonder-coop: tick %u waited %.0f ms for %s", tick, took / 1e6, busy ? busy : "?");
    settled = took < 0 || settled < 0 ? -1 : settled + took;
    return took;
}
static void settle(void) {
    hos_threads_aside(aside, 0);
    hos_threads_hold_classes(loads, frame, turns, late);
    hos_threads_late(0);
    hos_threads_hold(2);
    hos_audio_by_ticks();
    settled = 0;
    settled_for();
    /* (nn_audio.c) the tick's 800 samples, in frames of 240; the sound's threads are done with one before the next */
    for (uint32_t n = (uint32_t)((tick + 1ULL) * 10 / 3 - tick * 10ULL / 3); n && settled >= 0 && hos_audio_tick_frame(heard == tick); n--) settled_for();
    if (heard == tick) heard++;
}
static void settle_late(void) {
    hos_threads_late(1);
    settled_for();
    hos_threads_late(0);
    settled += 5000000;   /* (no time for pictures) */
}

int hos_wonder_coop_loaded(void) { return hos_wonder_coop_on() && settled >= 0; }
/* A lock another thread has just now: a try waits for a moment rather than fail on one PC only */
int hos_wonder_coop_try_waits(HosThread *owner) { return hos_wonder_coop_on() && owner && owner != hos_self() && !loads(hos_thread_name(owner)); }

/* The frame's job graphs (REA: f_8014d9e0 hands one to a queue's workers, f_8003bf00 runs its jobs). Two jobs the game does not
   put in order go either way, whoever is free first, and a step of a sequence came a tick apart on two PCs. In a session a
   graph that the frame waits for is given to no worker, which the game's own code allows for: the thread that hands it over
   runs it, in the order of the jobs' priorities. The one handed over at 0x8014d940 runs beside the next frame's start and only
   gets the picture ready: that one keeps its workers.
   A job may belong to one worker (it would wait for that one for ever): in such a graph anyone's (nx2/oot_patches.py).
   The actors have a graph of their own inside one of those: a job on each core starts that core's BaseProcExecutor and waits
   (f_8014d7a0). There the first one started does it all, as the main thread waits */
enum { QUEUES = 16 };
enum { IN_FRONT = 0x8014d940 };
static struct { uint64_t queue; uint32_t workers, flags; } queues[QUEUES];
static struct { uint64_t graph; int alone; } graphs[QUEUES];
static volatile int part;   /* which picture after the tick is made (between), 0: the tick itself */
static int in_turn;   /* the graph the main thread handed over last */
static int on_main(void) { return hos_self() && strstr(hos_thread_name(hos_self()), "MainThread"); }
static void graph_is(uint64_t graph, int alone) {
    int g = 0;
    while (g < QUEUES && graphs[g].graph && graphs[g].graph != graph) g++;
    if (g == QUEUES || (!alone && !graphs[g].graph)) return;
    __atomic_store_n(&graphs[g].alone, alone, __ATOMIC_RELEASE);
    __atomic_store_n(&graphs[g].graph, graph, __ATOMIC_RELEASE);
}
void hos_wonder_coop_submit(Ctx *c) {
    const uint64_t queue = c->x[0], graph = c->x[1];
    if (!hos_guest_range(queue, 0x108) || !on_main()) return;
    int q = 0;
    while (q < QUEUES && queues[q].queue && queues[q].queue != queue) q++;
    if (q == QUEUES) return;
    const int alone = hos_wonder_coop_on() && c->x[30] != IN_FRONT && !part;   /* (a picture between two ticks may be made in any order) */
    if (!alone && !queues[q].queue) return;
    if (!queues[q].queue) queues[q].workers = G32(queue + 0xf0), queues[q].flags = G32(queue + 0xfc), queues[q].queue = queue;
    G32(queue + 0xf0) = alone ? 0 : queues[q].workers;
    G32(queue + 0xfc) = alone ? queues[q].flags | 1 : queues[q].flags;
    graph_is(graph, in_turn = alone);
}
void hos_wonder_coop_actors(Ctx *c) {
    const uint64_t graph = peek64(c->x[0] + 0x100);
    if (graph && on_main()) graph_is(graph, in_turn);
}
int hos_wonder_coop_in_order(uint64_t graph) {
    if (part) return 0;
    for (int g = 0; g < QUEUES; g++)
        if (__atomic_load_n(&graphs[g].graph, __ATOMIC_ACQUIRE) == graph) return __atomic_load_n(&graphs[g].alone, __ATOMIC_ACQUIRE);
    return 0;
}

/* the actors' graph is done already: the other cores' jobs have nothing left to start */
int hos_wonder_coop_ran(uint64_t graph) { return hos_wonder_coop_in_order(graph) && (peek32(graph + 0xec) >> 1 & 1); }

/* A picture (or three) between two ticks, on a screen faster than 60: the game runs on from the tick for a part of a step, and
   is put back to it (wonder_rewind.c) before the next one. No other PC knows, so each player has their own rate. Not while a
   load or a help video runs: those are not put back */
int hos_vi_wanted(void);   /* (nn_vi.c: the frame rate cap) */
static volatile uint32_t step_bits;      /* the frame's step, seconds, as a float's bits */
static volatile int rate = 60;           /* pictures a second now, 0: as many as there is time for */
static volatile int unseen;
enum { PARTS = 16 };                     /* the most: 960 a second */
static int parts_most = -1, calm;
static float shown_part;                /* how far into the tick the last picture was */
static struct { uint32_t shown; } betweens;
uint32_t hos_wonder_coop_step(void) { return __atomic_load_n(&step_bits, __ATOMIC_RELAXED); }
int hos_wonder_coop_rate(void) { return __atomic_load_n(&rate, __ATOMIC_RELAXED); }
int hos_wonder_coop_whole(void) { return !part; }
int hos_wonder_coop_unseen(void) { return __atomic_load_n(&unseen, __ATOMIC_ACQUIRE); }
static void step_set(float part_of_tick) {
    const float secs = part_of_tick / 60.0f;
    uint32_t bits;
    memcpy(&bits, &secs, sizeof bits);
    __atomic_store_n(&step_bits, bits, __ATOMIC_RELAXED);
    __atomic_store_n(&hos_frame_seconds_bits, bits, __ATOMIC_RELAXED);
}
static int films(const char *name) { return !strncmp(name, "Movie", 5) || !strncmp(name, "Video", 5) || !strncmp(name, "Media", 5) || !strncmp(name, "\xe3\x83\xa0", 3); }
static int frame_and_picture(const char *name) { return frame(name) && strcmp(name, "sead::MainThread"); }
/* the pictures a second there are to be now: 60, none but the ticks; 0: as many as there is time for */
static int rate_now(void) {
    const char *busy = NULL;
    if (parts_most < 0) parts_most = hos_rewind_on ? PARTS : 1;
    if (settled < 0 || settled > 4000000 || hos_threads_settle(films, 0, &busy) < 0) calm = 0;
    calm++;
    const int asked = hos_vi_wanted();
    if (calm < 30 || tick < SEEDED || asked <= 60 || parts_most < 2) return 60;
    return asked > parts_most * 60 ? 0 : asked;
}
/* The ticks are paced here, before the controllers are read, and so are the pictures between two: under a cap at even times
   (picture k at k / rate: at 90 every other tick falls between two), else of the moment each is made at. What there is no time
   for before the next tick is due is left out: any rate, and one that changes all the time */
static int64_t due, made_at, takes;      /* when the next tick is, the last picture's time, and how long one takes */
static int64_t began;                    /* when the last picture was really begun: after its time where the tick took longer */
static int64_t moment;                   /* what is made now shows the game as it is at this time */
static int missed;                       /* the next tick is seen, whether its time is a picture's or not: one before it was left out */
int64_t hos_vi_frames_later(void);
enum { WHOLE = 1000000000 / 60, LATE = 1500000 };   /* (a picture may make the next tick this late: that one catches up) */
static int over;                         /* the session: from then on this PC plays by itself */
static uint32_t sure;                    /* every tick below ran with what was really pressed */
static uint32_t look_for(int waits) { return wcn_on() && !over ? wcn_look(&sure, waits) : (sure = WC_NEVER); }
static uint32_t look(void) { return look_for(0); }
/* 0: it is that late now; 1: what was guessed for a tick proved wrong: there is no better time to run it again */
static int wait_until(int64_t at) {
    for (;;) {
        const int64_t now = hos_now_ns();
        if (now >= at) return 0;
        const int guesses = wcn_on() && sure <= newest;
        hos_sleep_ns(guesses && at - now > 1000000 ? 1000000 : at - now);
        if (guesses && look() != WC_NEVER) return 1;
    }
}
/* how far into the tick the next picture is, 0: none before the next one, -1: a guess was wrong. Waits for the time of either */
static float next_picture(int kept) {
    const int64_t from = due - WHOLE;
    int64_t now = hos_now_ns(), at = due;
    float f = 0;
    if (kept && rate != 60 && part < parts_most) {
        if (rate) {
            /* those still to come before the next tick, and how many of them there is time for: with too little for all, as many
               as there is lie evenly up to the next tick, which is seen then. One is begun before its time if it would not be
               done in time: the renderer's presenter shows each at its time (gpu/vk/present_pace.h shown) */
            const uint64_t from_tick = (uint64_t)tick * rate, end = from_tick + rate;
            uint64_t k = from_tick / 60 + 1;
            while (k * 60 < end && (float)(k * 60 - from_tick) / (float)rate <= shown_part + 0.001f) k++;
            const int64_t left = due + LATE - now, one = takes > 0 ? takes : 1;
            const int m = k * 60 < end ? (int)((end - 1) / 60 - k + 1) : 0, n = left <= 0 ? 0 : left / one < m ? (int)(left / one) : m;
            if (n < m) missed = 1;
            if (n > 0) {
                f = n < m ? shown_part + (1 - shown_part) / (float)(n + 1) : (float)(k * 60 - from_tick) / (float)rate;
                at = from + (int64_t)(f * (float)WHOLE);
                const int64_t latest = due - n * one - LATE / 2;
                if (at > latest) at = latest > now ? latest : now;
            }
        } else {
            const int cap = hos_vi_wanted();
            at = cap < parts_most * 60 && made_at + 1000000000 / cap > now ? made_at + 1000000000 / cap : now;
            f = (float)(at - from) / (float)WHOLE;
            if (at + takes > due + LATE / 2 || f > 0.98f) f = 0;
            else if (f < 0.02f) f = 0.02f;
        }
    }
    if (!f) at = due, takes -= part ? 0 : takes / 32;   /* (one that took long is no reason never to try again) */
    if (wait_until(at)) return -1;
    began = now = hos_now_ns(), made_at = now > at + WHOLE ? now : at;
    __atomic_store_n(&moment, f ? from + (int64_t)(f * (float)WHOLE) : due, __ATOMIC_RELEASE);
    return shown_part = f;
}
/* How long ago the time was that the picture being presented shows, -1 outside a session (nn_vi.c's present, any thread) */
int64_t hos_wonder_coop_shows_ago(void) {
    const int64_t at = hos_wonder_coop_on() ? __atomic_load_n(&moment, __ATOMIC_ACQUIRE) : 0, now = hos_now_ns();
    return !at ? -1 : now > at ? now - at : 0;
}
enum { LAP_ASIDE, LAP_SETTLE, LAP_QUIET, LAP_KEEP, LAP_BACK, LAP_TICK, LAP_PICTURE, LAP_AGAIN, LAP_WAIT, LAPS };
static int64_t spent[LAPS], lap_at;
static uint32_t backs, agains, longest;   /* how often a guess was wrong, the ticks run again for it, the most at once */
static int64_t work;                     /* what this tick took so far, its waits and pictures left out */
static void lap(int what) {
    const int64_t now = hos_now_ns();
    spent[what] += now - lap_at;
    if (what != LAP_WAIT && what != LAP_PICTURE) work += now - lap_at;
    lap_at = now;
}
/* Where a tick with its copy takes longer than a tick has (a map full of characters), this PC would run slow, and all the others
   with it. It then plays without for a while, as Standard does: no guesses and no pictures between two ticks, which is what the
   copies are for. Tried again after ten seconds, later each time it was no better. Called at the end of a tick; 1: no copies */
enum { SPELL = 120, SLOW = 90, REST = 600, REST_MOST = 3600 };
static struct { uint32_t until; int ticks, slow, rest, guesses; } strain;
static int strained(int64_t took, int still) {
    if (tick < strain.until) return 1;
    if (strain.until) strain.until = 0, strain.ticks = strain.slow = 0;
    if (!hos_rewind_on || !still) return 0;   /* (a load: not what a tick takes) */
    strain.slow += took > WHOLE - 200000;
    if (++strain.ticks < SPELL) return 0;
    const int slow = strain.slow >= SLOW;
    strain.rest = !slow ? 0 : !strain.rest ? REST : strain.rest * 2 < REST_MOST ? strain.rest * 2 : REST_MOST;
    strain.ticks = strain.slow = 0;
    if (!slow) return 0;
    strain.until = tick + (uint32_t)strain.rest;
    hos_log("wonder-coop: tick %u: too much for this PC here: no copies for %d ticks", tick, strain.rest);
    return 1;
}
static void laps(void) {
    static uint32_t at, had;
    if (tick - at < 300) return;
    const double n = (tick - at) * 1e6; char t[120];
    hos_rewind_stats(t, sizeof t);
    hos_log("wonder-coop: tick %u: ms a tick: aside %.2f settle %.2f quiet %.2f keep %.2f back %.2f, the tick %.2f, pictures %.2f (%u in %u ticks), again %.2f (%u in %u goes, %u at most), waited %.2f; calm %d rate %d; %s",
            tick, spent[LAP_ASIDE] / n, spent[LAP_SETTLE] / n, spent[LAP_QUIET] / n, spent[LAP_KEEP] / n, spent[LAP_BACK] / n, spent[LAP_TICK] / n, spent[LAP_PICTURE] / n,
            betweens.shown - had, tick - at, spent[LAP_AGAIN] / n, agains, backs, longest, spent[LAP_WAIT] / n, calm, rate, t);
    backs = agains = longest = 0;
    memset(spent, 0, sizeof spent), at = tick, had = betweens.shown;
}
/* The game's own threads done with the frame before, so that nothing of theirs is half way */
static void quiet(void) {
    const char *busy = NULL;
    if (hos_threads_settle(frame_and_picture, 1000000000LL, &busy) < 0) hos_log("wonder-coop: %s still busy after a frame", busy ? busy : "?");
    lap(LAP_QUIET);
}
static void presses_note(void);
static void run(const WcFrame *f) {   /* the next tick */
    tick++;
    if (tick > newest) newest = tick;
    if (tick == SEEDED) {   /* (drawn from by several threads as the game starts: the same from here on) */
        uint32_t v = (uint32_t)(seed ^ hos_coop_seed());
        for (uint64_t at = 0x83b93400ULL; at < 0x83b93410ULL; at += 4) G32(at) = v = v * 1812433253u + 1;
    }
    shown[tick % SHOWN] = *f;
    part = 0, shown_part = 0;
    step_set(1);
    presses_note();
}
static void ends(void) { over = 1, session_over(); }
/* Back to before `wrong`, the first tick run with a wrong guess; it and those after it are run again, shown nowhere: 1 */
static int back_to(uint32_t wrong) {
    if (!hos_rewind_back(wrong - 1)) {   /* (ends the session: this PC's game is not the others' any more) */
        hos_log("wonder-coop: tick %u is not to be had back", wrong - 1);
        wcn_leave(), ends();
        return 0;
    }
    lap(LAP_BACK);
    const uint32_t n = newest - wrong + 1;
    backs++, agains += n, longest = n > longest ? n : longest;
    tick = wrong - 1, part = 0;
    return 1;
}
static int again(void) {   /* 1: the next of those is on its way */
    WcFrame f;
    if (over || !wcn_on() || !wcn_again(&f)) return 0;
    __atomic_store_n(&unseen, 1, __ATOMIC_RELEASE);
    run(&f);
    return 1;
}
/* Waits until this tick's guesses are known: the first tick with a wrong one, WC_NEVER with none */
static uint32_t tick_sure(void) {
    uint32_t wrong = look_for(1);
    while (!over && wrong == WC_NEVER && sure <= tick) {
        if (wcn_state(NULL, NULL) == WCN_OVER) { ends(); break; }
        hos_sleep_ns(300000);
        wrong = look_for(1);
    }
    return over ? WC_NEVER : wrong;
}
/* A load is on its way (6: done, 0 and less: none since the start): some ten ticks, in which any of the loads' threads may go on
   to something that is not undone */
static int loading(void) {
    const uint64_t load = peek64(0x83bb6850ULL);
    const int at = load ? (int)peek32(load + 0x108) : 0;
    return at > 0 && at < 6;
}
/* The start of the game's frame: the next tick's controllers */
void hos_wonder_coop_frame(Ctx *c) {
    (void)c;
    session_read();
    lab_read();
    if (!hos_wonder_coop_on()) return;
    static int kept, tired;   /* this tick can be gone back to; no copies for now */
    lap(part ? LAP_PICTURE : tick < newest ? LAP_AGAIN : LAP_TICK);
    if (part) {
        quiet();
        if (!hos_rewind_back(tick)) { hos_log("wonder-coop: tick %u is not to be had back", tick); wcn_leave(), ends(); }
        const int64_t took = hos_now_ns() - began;
        takes += (took - takes) / (took > takes ? 2 : 8);
        betweens.shown++;
        if (trace) fprintf(trace, "p %u %d %lld %lld\n", tick, part, (long long)began, (long long)(began + took));
        lap(LAP_BACK);
    } else {
        /* the tick is over: what it asked of the loads is done now. Some of that is not undone: first the tick must be sure */
        if (!over && loading()) {
            hos_threads_hold_away(1);
            const uint32_t wrong = tick_sure();
            hos_threads_hold_away(0);
            lap(LAP_WAIT);
            if (wrong != WC_NEVER) {
                quiet();
                if (back_to(wrong) && again()) return;
            }
        }
        settle();
        while (!over && hos_threads_late_waits()) {
            lap(LAP_SETTLE);
            const uint32_t wrong = tick_sure();
            lap(LAP_WAIT);
            if (wrong != WC_NEVER) {
                hos_threads_hold(1), hos_threads_aside(aside, 1);
                quiet();
                if (back_to(wrong) && again()) return;
            }
            settle_late();
        }
        hos_threads_hold(1);
        lap(LAP_SETTLE);
        hos_threads_aside(aside, 1);
        lap(LAP_ASIDE);
        quiet();
        hos_threads_aside_home();
        rate = tick < newest ? rate : rate_now();
        if (tick == newest) {
            const int had = wcn_on() ? wcn_guesses() : 0;
            tired = strained(work, calm >= 30 && (had || rate != 60)), work = 0;
            if (tired) rate = 60;
            if (tired && had && wcn_guess(0)) strain.guesses = had;
            else if (!tired && strain.guesses && wcn_guess(strain.guesses)) strain.guesses = 0;
        }
        kept = 0;
        if (rate != 60 || (wcn_guesses() && tick >= SEEDED)) kept = hos_rewind_keep(tick, sure <= tick);
        if (!kept) hos_rewind_pass(tick);
        lap(LAP_KEEP);
        if (wcn_on() && tick > SEEDED) wcn_check(tick, state_sum());   /* (before it the numbers drawn are each PC's own) */
        if (trace) {
            char woke[1500];
            state_trace();
            hos_threads_wakes(woke, sizeof woke);
            fprintf(trace, "= %u%s\n", tick, woke);
        }
        const uint32_t wrong = over ? WC_NEVER : look();
        if (wrong != WC_NEVER && back_to(wrong) && again()) return;
        if (tick < newest && again()) return;
        laps();
        const int64_t now = hos_now_ns();
        due += WHOLE + hos_vi_frames_later();
        if (due < now - WHOLE || due > now + 2 * WHOLE) due = now;
        if (missed) missed--;
        __atomic_store_n(&unseen, 0, __ATOMIC_RELEASE);
    }
    WcFrame f;
    for (;;) {
        const float at = next_picture(kept);
        lap(LAP_WAIT);
        if (at > 0) { part++; step_set(at); return; }
        if (at < 0) {
            const uint32_t wrong = look();
            if (wrong != WC_NEVER && back_to(wrong) && again()) return;
            continue;
        }
        if (over || !wcn_on()) { lab_frame(&f, tick + 1); if (over) memset(&f, 0, sizeof f); break; }
        const char *busy = NULL;
        hos_threads_hold_away(1);
        const int got = wcn_frame(lab_me < 0 ? player_local : lab_local, &f, (wcn_guesses() && !kept) || tick <= SEEDED || hos_threads_settle(films, 0, &busy) < 0 ? 1 : tired ? 2 : 0);
        hos_threads_hold_away(0);
        lap(LAP_WAIT);
        if (got == 1) break;
        if (!got) { ends(); continue; }
        const uint32_t wrong = look();
        if (wrong != WC_NEVER && back_to(wrong) && again()) return;
    }
    __atomic_store_n(&unseen, kept && rate && rate != 60 && !missed && (tick + 1ULL) * rate % 60 != 0, __ATOMIC_RELEASE);
    run(&f);
}

uint32_t hos_wonder_coop_tick(void) { return tick; }
int hos_wonder_coop_players(void) {
    int n = 0;
    for (uint32_t m = shown[tick % SHOWN].active; m; m &= m - 1) n++;
    return n;
}
int hos_wonder_coop_has(uint32_t id) { return id < WC_PLAYERS && (shown[tick % SHOWN].active >> id & 1); }
/* The controller of player `id` `back` ticks ago: 0 with none */
int hos_wonder_coop_pad(uint32_t id, int back, uint64_t *number, uint64_t *buttons, int32_t stick[4]) {
    const uint32_t at = tick - (uint32_t)back;
    *number = at, *buttons = 0;
    memset(stick, 0, 4 * sizeof *stick);
    if (id >= WC_PLAYERS || (uint32_t)back > tick || back >= SHOWN || !(shown[at % SHOWN].active >> id & 1)) return 0;
    const WcInput *in = &shown[at % SHOWN].in[id];
    *buttons = in->buttons;
    for (int i = 0; i < 4; i++) stick[i] = in->stick[i];
    return 1;
}

/* Who pressed each button last, one bit a player: a dialog's answer comes when its animation is done, long after the press */
static void presses_note(void) {
    const WcFrame *now = &shown[tick % SHOWN], *before = &shown[(tick - 1) % SHOWN];
    for (int button = 0; button < 32; button++) {
        unsigned who = 0;
        for (int id = 0; id < WC_PLAYERS; id++) {
            const uint32_t held = now->active >> id & 1 ? now->in[id].buttons : 0, was = before->active >> id & 1 ? before->in[id].buttons : 0;
            who |= ((held & ~was) >> button & 1) << id;
        }
        if (who) pressed_by[button] = (uint8_t)who;
    }
}
int hos_wonder_coop_pressed(int button) {
    if (!hos_wonder_coop_on()) return 1;
    const int me = wcn_on() ? wcn_slot() : 0;
    return pressed_by[button] ? pressed_by[button] >> me & 1 : me == 0;
}

/* The clock as the game's own threads read it: it stands still during a tick and moves 1/60 s with each. Random numbers
   start from it, and work is cut to so many microseconds a frame by it. A thread that waits for it to move gets there: it
   moves after some thousand reads. The frame's pacing, sound and the display keep the real one. Any thread */
int hos_wonder_coop_clock(uint64_t caller, uint64_t *value) {
    static int from_boot = -1;   /* (the first numbers are drawn before the first frame) */
    if (from_boot < 0) from_boot = getenv("HOS_COOP_LAB") != NULL || hos_coop_session();
    if (!from_boot && !hos_wonder_coop_on()) return 0;
    static _Thread_local uint32_t at, reads;
    const char *who = hos_self() ? hos_thread_name(hos_self()) : NULL;
    if (!who || (!loads(who) && !frame(who)) || !strcmp(who, "Presentation Thread")) return 0;
    if ((caller >= 0x801db000u && caller < 0x801dc000u) || (caller >= 0x800e0000u && caller < 0x800e8000u)) return 0;
    if (trace && hos_wonder_coop_on()) {   /* (who reads the clock, once each) */
        static uint64_t seen[256];
        const char *who = hos_self() ? hos_thread_name(hos_self()) : "?";
        const uint64_t key = caller << 8 | (uint8_t)(who[0] + who[strlen(who) / 2]);
        int i = 0;
        while (i < 256 && seen[i] && seen[i] != key) i++;
        if (i < 256 && !seen[i]) {
            char text[60];
            seen[i] = key;
            snprintf(text, sizeof text, "%llx", (unsigned long long)caller);
            hos_wonder_coop_note("clock", text);
        }
    }
    const uint32_t now = __atomic_load_n(&tick, __ATOMIC_RELAXED);
    if (now != at) at = now, reads = 0;
    reads++;
    *value = seed + (uint64_t)now * (HOS_TICK_HZ / 60) + (reads > 4000 ? (uint64_t)(reads - 4000) * 32 : 0);
    return 1;
}
