/* (Wondershot) Online couch co-op: every PC runs the game's own local co-op on the same ticks with the same controllers
   (host/wonder_coop_sync.c). This file is the game's side of it: one tick a frame (hos_wonder_coop_frame, at the start of the
   game's frame function f_801db9b0: nx2/oot_patches.py), the controllers the game reads on it, and its clock.
   HOS_COOP_LAB=<file>: a session with no network, its controllers from a script, to compare two runs of the game:
     players <n>
     <tick> <player> <buttons, hex> <left stick x> <y> <ticks held>
   (the tick and the ticks held may have decimals: 1200.37 is 37% into the real time after tick 1200 began; with whole
   numbers the press is made with the reading for that tick)
   HOS_COOP_DELAY=<0..4|auto>: with HOS_COOP_NET, the room's input delay in ticks (the lobby's setting; 0: none added).
   HOS_COOP_AUTO_MS=<n>: Auto's goal, a correction and its new tick within n ms (WC_AUTO_MS).
   HOS_COOP_EARLY=0: no subframe rollback (on with Rollback input response otherwise).
   HOS_COOP_KEEP_LATE=0: with subframe rollback, a tick already known to be wrong is copied all the same before going back.
   HOS_COOP_STICK=0: this player's left stick goes as it is read (with subframe rollback it is held while nothing the game
   can tell apart changes: wonder_coop_sync.c wc_steady).
   HOS_COOP_TRACE=<file>: a line a tick of the state two runs must have in common, and what was measured:
     i <ns> <tick it is for> <buttons hex> <x> <y>    the lab script's controller changed (ns: when the script has it)
     f <tick> <run again> <ns begin> <ns end> <4 x buttons:x:y>      a tick run, with the inputs it used
     v <tick> <part*1000> <ns begin> <ns presented> <4 x inputs>     a picture presented
     b <ns> <from tick> <to tick>                                    a go back
     h <ns> <player> <tick>                                          a hint taken
    a <ns> <tick> <delay> <depth> <redo>                            Auto moved our delay, for those
     n <ns> <datagrams sent> <bytes> <received> <bytes>              every 300 ticks, since the start */
#include "hos.h"
#include "wonder_coop.h"
#include "wonder_coop_net.h"
#include "wonder_coop_room.h"
#include "wonder_rewind.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>

enum { SHOWN = 32, LAB_MAX = 4096 };   /* (SHOWN: the 16 the game may read back, from the oldest tick run again, with the newer ones kept) */
static volatile int running;            /* a session holds the game's ticks */
enum { SEEDED = 100 };                   /* the tick the game's random numbers are made the same on */
static uint32_t tick;                   /* the tick the game is on (its thread) */
static uint32_t newest;                 /* the last one it got to: above `tick` while some are run again */
static WcFrame shown[SHOWN];            /* the last ticks' controllers, by tick */
static uint64_t seed = 0x57434f4f50ULL;   /* the session's: where its clock starts */
static struct { double at, held; uint32_t buttons; int slot; int16_t x, y; } lab[LAB_MAX];
static SRWLOCK lab_lock = SRWLOCK_INIT;   /* (the script read again, and a thread of its own reads from it) */
enum { BEGAN = 4096 };
static struct { uint32_t tick; int64_t ns; } began_at[BEGAN];   /* when each tick was first begun */
static int early;                        /* subframe rollback (wcn_early) */
static WcFrame ahead_frame;              /* what is pressed by now, the controllers of the picture being made between two ticks */
static int ahead;                        /* ... 1: it is made as the start of the next tick with those */
static int64_t presented_ns, run_ns;     /* (the trace's: the last picture's present, the last tick's start) */
static int run_open, run_again;
static uint32_t level_seen, map_seen;    /* the player updates counted when the tick began (preview's gate) */
static uint32_t lent;                    /* turns lent to the held threads during a picture between two ticks */
static int nlab, lab_players, lab_me = -1;   /* (lab_me: with HOS_COOP_NET, the player whose presses are this copy's) */
static FILE *trace;
static uint8_t pressed_by[32];          /* (hos_wonder_coop_pressed) */
static int64_t settled;                 /* how long the last tick waited for loads, ns (-1: too long) */
extern volatile uint32_t hos_frame_seconds_bits;
static uint32_t peek32(uint64_t at) { return hos_guest_range(at, 4) ? G32(at) : 0; }
static uint64_t peek64(uint64_t at) { return hos_guest_range(at, 8) ? G64(at) : 0; }

int hos_wonder_coop_on(void) { return __atomic_load_n(&running, __ATOMIC_ACQUIRE); }

void hos_wonder_second_seen(uint32_t *level, uint32_t *map);   /* (wonder_second.c) */
int hos_wonder_course_scene(void);                             /* (nn_vi.c) */
static void lab_frame(WcFrame *f, uint32_t tick);
static void lab_poll(WcInput *in);
static FILE *trace_open(const char *path) {
    FILE *f = fopen(path, "w");
    if (f) setvbuf(f, NULL, _IOFBF, 1 << 20);
    return f;
}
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
    AcquireSRWLockExclusive(&lab_lock);
    size = now, nlab = 0;
    rewind(f);
    char line[200];
    lab_players = 1;
    while (fgets(line, sizeof line, f)) {
        int n, x, y, slot;
        unsigned buttons;
        double at, ticks;
        if (sscanf(line, "players %d", &n) == 1) lab_players = n < 1 ? 1 : n > WC_PLAYERS ? WC_PLAYERS : n;
        else if (nlab < LAB_MAX && sscanf(line, "%lf %d %x %d %d %lf", &at, &slot, &buttons, &x, &y, &ticks) == 6 && slot >= 0 && slot < WC_PLAYERS) {
            lab[nlab].at = at, lab[nlab].slot = slot, lab[nlab].buttons = buttons, lab[nlab].held = ticks;
            lab[nlab].x = (int16_t)x, lab[nlab].y = (int16_t)y, nlab++;
        }
    }
    fclose(f);
    ReleaseSRWLockExclusive(&lab_lock);
    if (!first) return;
    if (out && *out) trace = trace_open(out);
    hos_log("wonder-coop: lab: %d players, %d scripted presses", lab_players, nlab);
    const char *guess = getenv("HOS_COOP_GUESS");
    const int guesses = !hos_rewind_on ? 0 : guess ? atoi(guess) : WC_GUESSES;
    hos_rewind_host(pressed_by, sizeof pressed_by);
    lab_me = wcn_lab(getenv("HOS_COOP_NET"), guesses);
    if (lab_me < 0 && guess && guesses > 0) wcn_lab_alone(lab_players, guesses, strstr(guess, ":1") != NULL, lab_frame), lab_me = 0;
    if (lab_me >= 0) early = wcn_early(lab_poll), wcn_trace(trace);
    __atomic_store_n(&running, 1, __ATOMIC_RELEASE);
}
static void lab_frame(WcFrame *f, uint32_t tick) {
    memset(f, 0, sizeof *f);
    f->active = (uint8_t)((1u << lab_players) - 1);
    for (int i = 0; i < nlab; i++)
        if (tick >= lab[i].at && tick < lab[i].at + lab[i].held) {
            WcInput *in = &f->in[lab[i].slot];
            in->buttons |= lab[i].buttons;
            if (lab[i].x) in->stick[0] = lab[i].x;
            if (lab[i].y) in->stick[1] = lab[i].y;
        }
}

/* When the script's time `t` (in ticks) is: not yet (INT64_MAX) until that tick has begun, long ago once forgotten */
static int64_t lab_time(double t) {
    const uint32_t n = (uint32_t)t;
    if (n > __atomic_load_n(&newest, __ATOMIC_ACQUIRE)) return INT64_MAX;
    if (began_at[n % BEGAN].tick != n) return 0;
    return began_at[n % BEGAN].ns + (int64_t)((t - n) * (1e9 / 60));
}
/* The lab's local controller, for a tick's reading or (tick 0) between two. A whole-numbered line counts from the reading
   for its tick on, as ever: between two readings the script is where the last one was. One with decimals goes by the clock;
   without early input a tick's reading also has what was pressed and let go since the one before, as the latch would */
static void lab_input(WcInput *in, int tick_reading) {
    static uint32_t read_for;
    static int64_t read_ns, event_ns;
    static WcInput was;
    const int64_t now = hos_now_ns(), since = read_ns;
    int64_t event = 0;
    if (tick_reading) read_for = __atomic_load_n(&newest, __ATOMIC_ACQUIRE) + 1, read_ns = now;
    memset(in, 0, sizeof *in);
    AcquireSRWLockShared(&lab_lock);
    for (int i = 0; i < nlab; i++) {
        if (lab[i].slot != lab_me) continue;
        int on;
        if (lab[i].at == (uint32_t)lab[i].at && lab[i].held == (uint32_t)lab[i].held) on = read_for >= lab[i].at && read_for < lab[i].at + lab[i].held;
        else {
            const int64_t start = lab_time(lab[i].at), end = lab_time(lab[i].at + lab[i].held);
            on = start <= now && (early ? now < end : end > since);
            if (start <= now && start > event) event = start;
            if (end <= now && end > event) event = end;
        }
        if (!on) continue;
        in->buttons |= lab[i].buttons;
        if (lab[i].x) in->stick[0] = lab[i].x;
        if (lab[i].y) in->stick[1] = lab[i].y;
    }
    ReleaseSRWLockShared(&lab_lock);
    if (memcmp(in, &was, sizeof was)) {
        was = *in;
        if (trace) fprintf(trace, "i %lld %d %x %d %d\n", (long long)(event > event_ns ? event : now), wcn_label(), (unsigned)in->buttons, in->stick[0], in->stick[1]);
        event_ns = event > event_ns ? event : event_ns;
    }
}
static void lab_local(WcInput *in) { lab_input(in, 1); }
static void lab_poll(WcInput *in) { lab_input(in, 0); }

void hos_hid_local_pad(uint64_t *buttons, int32_t stick[4]);   /* (nn_hid.c) */
static void player_local(WcInput *in) {
    uint64_t buttons;
    int32_t stick[4];
    hos_hid_local_pad(&buttons, stick);
    memset(in, 0, sizeof *in);
    in->buttons = (uint32_t)buttons;
    for (int i = 0; i < 4; i++) in->stick[i] = (int16_t)(stick[i] > 32767 ? 32767 : stick[i] < -32767 ? -32767 : stick[i]);
}
void hos_control_inputs_only(void);      /* (control.c) */
static void player_poll(WcInput *in) {    /* (the poll thread's: player_local from there) */
    hos_control_inputs_only();
    player_local(in);
}
static void session_read(void) {   /* (a session from the lobby: the game started again for it, wonder_coop_room.c) */
    static int looked;
    if (looked) return;
    looked = 1;
    if (!hos_coop_session()) return;
    const char *out = getenv("HOS_COOP_TRACE");
    if (out && *out) trace = trace_open(out);
    hos_rewind_host(pressed_by, sizeof pressed_by);
    hos_coop_session_begin();
    early = wcn_early(player_poll), wcn_trace(trace);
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
int hos_audio_tick_frame(uint32_t tick, int rescue);
void hos_audio_coop_begin(uint32_t tick), hos_audio_coop_end(uint32_t tick);
void hos_audio_coop_back(uint32_t wrong), hos_audio_coop_confirm(uint32_t sure);
void hos_ach_play_confirm(uint32_t sure);   /* (wonder_achievement_play.c) */
/* A timed-out worker has not handed its state back. Give it another chance before ending the session. */
static int64_t wait_workers(int (*which)(const char *), int64_t limit) {
    const char *busy = NULL;
    const int64_t took = hos_threads_settle(which, limit, &busy);
    if (took >= 0) {
        if (took > 30000000) hos_log("wonder-coop: tick %u waited %.0f ms for %s", tick, took / 1e6, busy ? busy : "?");
        return took;
    }
    hos_log("wonder-coop: tick %u: %s still busy after %.0f s, waiting again", tick, busy ? busy : "?", limit / 1e9);
    const int64_t retry = hos_threads_settle(which, 20000000000LL, &busy);
    if (retry < 0) {
        hos_log("wonder-coop: tick %u: %s did not settle, ending the session", tick, busy ? busy : "?");
        return -1;
    }
    return limit + retry;
}
static void settled_for(void) {
    const int64_t took = wait_workers(loads_and_workers, 20000000000LL);
    settled = took < 0 || settled < 0 ? -1 : settled + took;
}
static void settle(void) {
    hos_threads_aside(aside, 0);
    hos_threads_hold_classes(loads, frame, turns, late);
    hos_threads_late(0);
    hos_threads_hold(2);
    hos_audio_by_ticks();
    hos_audio_coop_begin(tick);
    settled = 0;
    settled_for();
    /* (nn_audio.c) the tick's 800 samples, in frames of 240; the sound's threads are done with one before the next */
    for (uint32_t n = (uint32_t)((tick + 1ULL) * 10 / 3 - tick * 10ULL / 3); n && settled >= 0 && hos_audio_tick_frame(tick, 0); n--) settled_for();
    if (settled >= 0) hos_audio_coop_end(tick);
}
static void settle_late(void) {
    hos_threads_late(1);
    settled_for();
    hos_threads_late(0);
    if (settled >= 0) settled += 5000000;   /* (no time for pictures) */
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

void hos_wonder_coop_lent(const char *why) {
    if (!part) return;
    const uint32_t n = __atomic_add_fetch(&lent, 1, __ATOMIC_RELAXED);
    if (n <= 8) hos_log("wonder-coop: tick %u: a turn lent to the held threads during a picture between two ticks (%s): %s", tick, ahead ? "previewed" : "not previewed", why);
}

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
int hos_wonder_coop_unseen(void) {   /* (asked at each present: nvn_native.c) */
    const int not_shown = __atomic_load_n(&unseen, __ATOMIC_ACQUIRE);
    if (!not_shown && trace) __atomic_store_n(&presented_ns, hos_now_ns(), __ATOMIC_RELAXED);
    return not_shown;
}
static void step_set(float part_of_tick) {
    const float secs = part_of_tick / 60.0f;
    uint32_t bits;
    memcpy(&bits, &secs, sizeof bits);
    __atomic_store_n(&step_bits, bits, __ATOMIC_RELAXED);
    __atomic_store_n(&hos_frame_seconds_bits, bits, __ATOMIC_RELAXED);
}
static int films(const char *name) { return !strncmp(name, "Movie", 5) || !strncmp(name, "Video", 5) || !strncmp(name, "Media", 5) || !strncmp(name, "\xe3\x83\xa0", 3); }
static int frame_and_picture(const char *name) { return loads(name) || (frame(name) && strcmp(name, "sead::MainThread")); }
/* the pictures a second there are to be now: 60, none but the ticks; 0: as many as there is time for */
static int rate_now(int course) {
    const char *busy = NULL;
    if (parts_most < 0) parts_most = hos_rewind_on ? PARTS : 1;
    /* An expensive but completed settle during established, reversible play is
       not a load. One such tick used to suppress fractional pictures for the
       next 30 ticks. The per-picture budget below still skips pictures that
       actually cannot be made in time. Keep the calm period around real scene
       boundaries, loading, and movies. */
    if (settled < 0 || (settled > 4000000 && (!course || calm < 30)) ||
        hos_threads_settle(films, 0, &busy) < 0) calm = 0;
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
/* Going back takes more than a tick has to spare. The time it made the next tick late is not lost: it is owed, and paid back by
   ticks that come a little sooner. Nothing else is: after a load, a film, a spell without copies, a wait for another player or a
   pause of the PC the clock goes on from there, as it did. `due` is always when the next tick is to start */
enum { CATCH_UP_PERCENT = 15,        /* a tick comes this much sooner at most while something is owed: */
       CATCH_UP_SOME = 10,           /* ... this much with under a tick and a half owed, */
       CATCH_UP_LITTLE = 5,          /* ... and this under half a tick: pictures stay more even */
       DEBT_MOST_TICKS = 6,          /* more than this is dropped */
       GONE_MOST = 250000000 };      /* a go back longer than this was a pause of the PC */
static struct { int64_t debt, cut, made, paid, dropped; } owed;   /* (cut: how much sooner than a tick's time this one comes) */
/* `gone`: what a go back that has just ended took, 0: none did */
static void owe(int64_t now, int64_t gone) {
    const int64_t late = now - due, lost = late < gone ? late : gone, room = DEBT_MOST_TICKS * (int64_t)WHOLE - owed.debt;
    if (lost <= 0 || gone > GONE_MOST) return;
    const int64_t some = lost < room ? lost : room;
    owed.debt += some, owed.made += some, owed.dropped += lost - some;
    due += lost;
}
static void forgive(void) { owed.dropped += owed.debt, owed.debt = 0; }
/* The next tick's time, at the end of one. `later`: what wonder_coop_net.c asks for; `still`: the game goes on as it was */
static void due_step(int64_t now, int64_t later, int64_t gone, int still) {
    if (!still) forgive();
    const int percent = owed.debt < WHOLE / 2 ? CATCH_UP_LITTLE : owed.debt < WHOLE * 3LL / 2 ? CATCH_UP_SOME : CATCH_UP_PERCENT;
    const int64_t most = (int64_t)WHOLE * percent / 100, pay = owed.debt < most ? owed.debt : most;
    owed.debt -= pay, owed.paid += pay, owed.cut = pay;
    due += WHOLE + later - pay;
    if (still) owe(now, gone);
    if (due < now - WHOLE || due > now + 2 * WHOLE) due = now, forgive();
}
/* end of the clock (tests/test_wonder_coop_clock.py runs it) */
static int over;                         /* the session: from then on this PC plays by itself */
static uint32_t sure;                    /* every tick below ran with what was really pressed */
static uint32_t look_for(int waits) {
    const uint32_t wrong = wcn_on() && !over ? wcn_look(&sure, waits) : (sure = WC_NEVER);
    if (!over) hos_audio_coop_confirm(wrong < sure ? wrong : sure);
    hos_ach_play_confirm(wrong < sure ? wrong : sure);
    return wrong;
}
static uint32_t look(void) { return look_for(0); }
/* Early input: hints make wrong guesses known at any moment. Each picture is looked for and gets one go back at most, made as
   late as it can be and still be in time, so that what comes meanwhile is in it too */
static int corrected;                    /* ... this picture has had its go back */
static uint32_t spell_until;             /* too much time went into going back: until this tick, only with a new tick */
static int64_t replay_cost = 4000000;    /* ns a tick run again takes, smoothed */
static int64_t back_cost = 2500000;      /* ... and the go back before them, once however many follow */
static uint32_t held_back;               /* go backs that waited for their picture, for the log */
/* 0: it is that late now; 1: what was guessed for a tick proved wrong: there is no better time to run it again */
static int wait_until(int64_t at) {
    int held = 0;
    for (;;) {
        const int64_t now = hos_now_ns();
        if (!early && now >= at) return 0;
        const int guesses = wcn_on() && sure <= newest;
        if (!early) {
            hos_sleep_ns(guesses && at - now > 1000000 ? 1000000 : at - now);
            if (guesses && look() != WC_NEVER) return 1;
            continue;
        }
        int64_t until = at;
        const int may = guesses && !corrected && tick >= spell_until;
        if (may) {
            const uint32_t wrong = look();
            if (wrong != WC_NEVER) {
                const int64_t back = at - (int64_t)(newest - wrong + 1) * replay_cost - back_cost - 1000000;
                if (now >= back) { corrected = 1; return 1; }
                if (!held) held = 1, held_back++;
                until = back;
            }
        }
        if (now >= at) return 0;
        hos_sleep_ns(may && until - now > 1000000 ? 1000000 : until - now);
    }
}
/* how far into the tick the next picture is, 0: none before the next one, -1: a guess was wrong. Waits for the time of either */
static float next_picture(int kept) {
    const int64_t span = WHOLE - owed.cut, from = due - span;   /* (less than a whole one while catching up) */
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
                at = from + (int64_t)(f * (float)span);
                const int64_t latest = due - n * one - LATE / 2;
                if (at > latest) at = latest > now ? latest : now;
            }
        } else {
            const int cap = hos_vi_wanted();
            at = cap < parts_most * 60 && made_at + 1000000000 / cap > now ? made_at + 1000000000 / cap : now;
            f = (float)(at - from) / (float)span;
            if (at + takes > due + LATE / 2 || f > 0.98f) f = 0;
            else if (f < 0.02f) f = 0.02f;
        }
    }
    if (!f) at = due, takes -= part ? 0 : takes / 32;   /* (one that took long is no reason never to try again) */
    if (wait_until(at)) return -1;
    corrected = 0;
    began = now = hos_now_ns(), made_at = now > at + WHOLE ? now : at;
    __atomic_store_n(&moment, f ? from + (int64_t)(f * (float)span) : due, __ATOMIC_RELEASE);
    return shown_part = f;
}
/* How long ago the time was that the picture being presented shows, -1 outside a session (nn_vi.c's present, any thread) */
int64_t hos_wonder_coop_shows_ago(void) {
    const int64_t at = hos_wonder_coop_on() ? __atomic_load_n(&moment, __ATOMIC_ACQUIRE) : 0, now = hos_now_ns();
    return !at ? -1 : now > at ? now - at : 0;
}
enum { LAP_ASIDE, LAP_SETTLE, LAP_QUIET, LAP_KEEP, LAP_BACK, LAP_REWIND, LAP_TICK, LAP_PICTURE, LAP_AGAIN, LAP_WAIT, LAPS };
static int64_t spent[LAPS], rerun[LAPS], lap_at;   /* (rerun: what the ticks run again took, kept apart from the new ones') */
static uint64_t total_backs;
static uint32_t backs, agains, longest;   /* how often a guess was wrong, the ticks run again for it, the most at once */
static uint32_t uncopied;                 /* ticks known to be wrong before their copy was made, which then was not */
static int64_t work;                     /* what this tick took so far, its waits and pictures left out */
static int own = 1;                      /* this run of the tick is not yet judged (strained): with Rollback input, its time counts */
static int64_t copied;                   /* of `work`, the copy of its state */
static WcCost cost = {.told = 1};        /* what a new tick, one run again and a go back take here (wc_redo) */
static void lap(int what) {
    const int64_t now = hos_now_ns();
    if (!lap_at) { lap_at = now; return; }   /* first sample is not the uptime of this PC */
    const int replayed = run_again && !part && (what == LAP_AGAIN || what == LAP_SETTLE || what == LAP_QUIET || what == LAP_KEEP || what == LAP_ASIDE);
    (replayed ? rerun : spent)[what] += now - lap_at;
    /* (with Rollback input, going back and running again is not the tick's own time: that has its own rule, the budget spell) */
    if (what != LAP_WAIT && what != LAP_PICTURE && (!early || ((own || part) && what != LAP_REWIND))) work += now - lap_at;
    if (!early && what == LAP_KEEP && own && !part) copied += now - lap_at;
    lap_at = now;
}
/* Where this PC cannot keep up with guesses (a map full of characters) it would run slow, and all the others with it. It then
   plays without, as Standard does: no guesses and no pictures between two ticks, which is what the copies are for. Any of:
   - the copies: a tick with its copy takes longer than a tick has, in SLOW of SPELL. Only when the copy (`copied`) is what
     puts it over: one too slow without it gains nothing by going without
   - a correction does not fit: what half the ticks take says so (wc_fits) for a second, and go backs are being made (where the
     input delay covers the way, nothing is run again and there is nothing to give up)
   - go backs take over half the time for some seconds (`heavy`) although the delay is not to be had higher (wcn_delay_spent)
   Rollback input resumes after a finished load or a stretch of calm ticks with enough headroom for the old correction costs.
   Each PC decides for itself; what is pressed stays the same on all. */
enum { SPELL = 60, SLOW = 45, HEAVY = 6, NOFIT = 60, NOFIT_BACKS = 3, EASED = 300, EASED_MOST = 270 };
static struct {
    uint32_t judged;
    uint64_t backs;
    int tired, loaded, ticks, slow, low, nofit, guesses, heavy, clear, quick;
    int64_t level, keep, correction, resumed, clear_from;
    const char *resume;
} strain;
static int loading(void);
static int tire(const char *why) {
    strain.tired = 1, strain.loaded = strain.ticks = strain.slow = strain.low = strain.nofit = strain.heavy = 0;
    strain.clear = 0, strain.clear_from = 0;
    if (early) {
        strain.quick = strain.resumed && hos_now_ns() - strain.resumed < 10000000000LL;
        strain.correction = back_cost + replay_cost;
    }
    hos_log("wonder-coop: tick %u: too much for this PC here (%s): no copies, a tick takes %.1f ms", tick, why, strain.level / 1e6);
    return 1;
}
static int rested(const char *why) {
    hos_log("wonder-coop: tick %u: guessing again (%s)", tick, why);
    strain.tired = strain.loaded = strain.ticks = strain.low = 0, strain.level = 0, strain.backs = total_backs;
    strain.resume = NULL;
    if (early) strain.resumed = hos_now_ns();
    memset(cost.n, 0, sizeof cost.n);   /* (measured elsewhere, or before it eased) */
    return 0;
}
static int strained(int64_t took, int64_t copied, int still) {
    const int64_t bare = took - copied;
    if (strain.tired && early) {
        strain.resume = NULL;
        if (loading()) {
            strain.loaded = 1, strain.clear = 0, strain.clear_from = 0;
            return 1;
        }
        if (calm < 30 || !hos_rewind_on) {
            strain.clear = 0, strain.clear_from = 0;
            return 1;
        }
        if (strain.loaded && !strain.quick) {
            if (++strain.clear >= 30) strain.resume = "another course or area";
            return 1;
        }
        const double scale = strain.level > 0 ? (double)bare / strain.level : 1;
        const int64_t goal = (int64_t)(cost.goal ? cost.goal : WC_AUTO_MS * 1000) * 1000;
        if (bare + scale * strain.keep > WHOLE - 200000 ||
            bare + scale * (strain.keep + strain.correction) > goal * 4 / 5) strain.clear = 0, strain.clear_from = 0;
        else {
            const int64_t now = hos_now_ns();
            const int samples = strain.quick ? 2 * EASED : EASED;
            if (!strain.clear_from) strain.clear_from = now;
            if (strain.clear < samples) strain.clear++;
            if (strain.clear == samples && now - strain.clear_from >= (strain.quick ? 10000000000LL : 5000000000LL))
                strain.resume = "a correction fits again";
        }
        return 1;
    }
    if (strain.tired) {
        if (loading()) strain.loaded = 1;
        if (calm < 30) return 1;   /* (a load, a film: not what a tick takes) */
        if (strain.loaded) return rested("another course or area");
        strain.low += bare < strain.level * 4 / 5;
        if (++strain.ticks < EASED) return 1;
        if (strain.low >= EASED_MOST) return rested("a tick takes clearly less");
        strain.ticks = strain.low = 0;
        return 1;
    }
    if (!hos_rewind_on || !still) return 0;   /* (a load: not what a tick takes) */
    strain.level = strain.level ? strain.level + (bare - strain.level) / 16 : bare;
    if (strain.heavy >= HEAVY && wcn_delay_spent()) return tire("go backs");
    if (wc_fits(&cost)) strain.nofit = 0;
    else {
        if (!strain.nofit) strain.backs = total_backs;
        if (strain.nofit < NOFIT) strain.nofit++;
        if (strain.nofit == NOFIT && total_backs - strain.backs >= NOFIT_BACKS) return tire("a correction does not fit");
    }
    strain.slow += took > WHOLE - 200000 && (!early || bare <= WHOLE - 200000);   /* (early off: `took` has the go backs) */
    if (++strain.ticks < SPELL) return 0;
    if (strain.slow >= SLOW) return tire("the copies");
    strain.ticks = strain.slow = 0;
    return 0;
}
/* The end of the newest tick: with Rollback input each is judged once, not again when it is run again */
static void judge_cost(void) {
    /* Auto uses work through the picture, before the check and checkpoint. */
    if (calm >= 30 && !loading() && wcn_on() && wcn_guesses()) {
        if (!cost.goal) {   /* (the lab's other goal for Auto) */
            const char *ms = getenv("HOS_COOP_AUTO_MS");
            cost.goal = (uint32_t)(ms && atoi(ms) > 0 ? atoi(ms) : WC_AUTO_MS) * 1000;
        }
        wc_cost(&cost, WC_COST_NEW, (uint32_t)(work / 1000)), wcn_redo(wc_redo(&cost));
    }
}
static int judge(int tired, int still) {
    if (early && tick <= strain.judged) return tired;
    if (early && copied > 0 && still) strain.keep = copied;
    strain.judged = tick, tired = strained(work, copied, still), work = copied = 0;
    return tired;
}
/* Going back must not move the next tick's time again: that tick had it moved when it first ran, and the pictures already
   shown of it are not shown again */
static uint32_t due_for;                 /* the last tick `due` was moved on for */
static int shifted, kept_missed;
static float kept_part;
static int64_t span_ns, span_backs, replay_ns, window_ns;   /* going back now since, of that in go backs; in this window of ticks, its start */
static uint32_t span_ticks, window_tick, spells;
/* A tick run again, as it begins. Counted here and not where a go back is asked for: another may cut it short, and what had
   not been run then was counted twice */
static void ran_again(void) {
    agains++;
    if (span_ns) span_ticks++;
}
static void replay_done(int64_t now) {
    if (span_ns) {
        if (span_ticks) {
            const int64_t one = (now - span_ns - span_backs) / (int64_t)span_ticks;
            replay_cost += (one - replay_cost) / 4;
            wc_cost(&cost, WC_COST_AGAIN, (uint32_t)(one / 1000));
        }
        replay_ns += now - span_ns, span_ns = span_backs = 0, span_ticks = 0;
    }
    if (tick - window_tick < 60) return;
    const int over_half = window_ns && replay_ns * 2 > now - window_ns;
    /* (for strained: up by two for each second of it, down by one for each without, not counting a spell's own) */
    if (over_half) strain.heavy += 2;
    else if (strain.heavy && tick >= spell_until) strain.heavy--;
    if (over_half && tick >= spell_until) {
        spell_until = tick + 120, spells++;
        hos_log("wonder-coop: tick %u: going back takes over half the time: only with a new tick for 120 ticks", tick);
    }
    window_tick = tick, window_ns = now, replay_ns = 0;
}
static void laps(void) {
    static uint32_t at, had;
    if (tick - at < 300) return;
    const double n = (tick - at) * 1e6; char t[120];
    hos_rewind_stats(t, sizeof t);
    static WcCounts had_counts;
    WcCounts c;
    wcn_counts(&c);
    if (trace) fprintf(trace, "n %lld %u %u %u %u\n", (long long)hos_now_ns(), c.sent, c.sent_bytes, c.got, c.got_bytes);
    if (early)
        hos_log("wonder-coop: tick %u: hints sent %u taken %u, %u go backs held for their picture, %u budget spells, %u copies left out", tick,
                c.hints_sent - had_counts.hints_sent, c.hints_taken - had_counts.hints_taken, held_back, spells, uncopied);
    if (early) {
        hos_log("wonder-coop: tick %u: catching up, ms: %.1f owed for going back, %.1f paid, %.1f dropped, %.1f still owed", tick,
                owed.made / 1e6, owed.paid / 1e6, owed.dropped / 1e6, owed.debt / 1e6);
        owed.made = owed.paid = owed.dropped = 0;
    }
    if (early)
        hos_log("wonder-coop: tick %u: stick readings that differed: %u held steady, %u taken, %u of those only for a threshold", tick,
                c.sticks_kept - had_counts.sticks_kept, c.sticks_taken - had_counts.sticks_taken, c.stick_edges - had_counts.stick_edges);
    had_counts = c, held_back = uncopied = 0;
    const double r = (agains ? agains : 1) * 1e6;
    if (backs)
        hos_log("wonder-coop: tick %u: ms a tick run again: the game's frame %.2f settle %.2f quiet %.2f keep %.2f aside %.2f; rewind %.2f a go back",
                tick, rerun[LAP_AGAIN] / r, rerun[LAP_SETTLE] / r, rerun[LAP_QUIET] / r, rerun[LAP_KEEP] / r, rerun[LAP_ASIDE] / r, spent[LAP_REWIND] / (backs * 1e6));
    if (lent) hos_log("wonder-coop: %u turns lent to the held threads during pictures between two ticks, so far", lent);
    hos_log("wonder-coop: tick %u: ms a tick: aside %.2f settle %.2f quiet %.2f keep %.2f back %.2f, the tick %.2f, pictures %.2f (%u in %u ticks), again %.2f (%u in %u goes, %u at most), waited %.2f; calm %d rate %d; %s",
            tick, spent[LAP_ASIDE] / n, spent[LAP_SETTLE] / n, spent[LAP_QUIET] / n, spent[LAP_KEEP] / n, spent[LAP_BACK] / n, spent[LAP_TICK] / n, spent[LAP_PICTURE] / n,
            betweens.shown - had, tick - at, (rerun[LAP_AGAIN] + rerun[LAP_SETTLE] + rerun[LAP_QUIET] + rerun[LAP_KEEP] + rerun[LAP_ASIDE] + spent[LAP_REWIND]) / n, agains, backs, longest, spent[LAP_WAIT] / n, calm, rate, t);
    backs = agains = longest = 0;
    memset(spent, 0, sizeof spent), memset(rerun, 0, sizeof rerun), at = tick, had = betweens.shown;
}
/* The game's own threads done with the frame before, so that nothing of theirs is half way */
static int quiet(void) {
    /* (a load the tick asked for is held until the tick is over: waiting for it here stood still for 20 s) */
    hos_threads_parked_still(1);
    const int64_t took = wait_workers(frame_and_picture, 1000000000LL);
    hos_threads_parked_still(0);
    if (took < 0) return 0;
    lap(LAP_QUIET);
    return 1;
}
static void presses_note(void);
static void trace_frame(char *text, size_t size, const WcFrame *f) {
    int at = 0;
    for (int i = 0; i < WC_PLAYERS; i++) at += snprintf(text + at, size - (size_t)at, " %x:%d:%d", (unsigned)f->in[i].buttons, f->in[i].stick[0], f->in[i].stick[1]);
}
static void trace_picture(int part_of, int64_t from, const WcFrame *f) {
    const int64_t at = __atomic_exchange_n(&presented_ns, 0, __ATOMIC_RELAXED);
    if (!trace || !at) return;
    char text[200];
    trace_frame(text, sizeof text, f);
    fprintf(trace, "v %u %d %lld %lld%s\n", tick, part_of, (long long)from, (long long)at, text);
}
static void run(const WcFrame *f) {   /* the next tick */
    tick++;
    run_ns = hos_now_ns(), run_open = 1, run_again = tick <= newest, ahead = 0, own = tick > strain.judged;
    if (run_again) ran_again();
    hos_wonder_second_seen(&level_seen, &map_seen);
    __atomic_store_n(&presented_ns, 0, __ATOMIC_RELAXED);
    if (tick > newest) {
        began_at[tick % BEGAN].ns = run_ns, began_at[tick % BEGAN].tick = tick;
        __atomic_store_n(&newest, tick, __ATOMIC_RELEASE);
    }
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
static void abort_workers(void) {
    wcn_leave();
    ends();
    /* Only the offline lab can return from the session-end screen. */
    __atomic_store_n(&running, 0, __ATOMIC_RELEASE);
    hos_threads_hold(0);
    hos_threads_aside(aside, 0);
    step_set(1);
}
/* Back to before `wrong`, the first tick run with a wrong guess; it and those after it are run again, shown nowhere: 1 */
static int back_to(uint32_t wrong) {
    const int64_t from = hos_now_ns();
    if (!hos_rewind_back(wrong - 1)) {   /* (ends the session: this PC's game is not the others' any more) */
        hos_log("wonder-coop: tick %u is not to be had back", wrong - 1);
        wcn_leave(), ends();
        return 0;
    }
    hos_audio_coop_back(wrong);
    const int64_t went = hos_now_ns() - from;
    back_cost += (went - back_cost) / 4;
    wc_cost(&cost, WC_COST_BACK, (uint32_t)(went / 1000));
    lap(LAP_REWIND);
    const uint32_t n = newest - wrong + 1;
    total_backs++, backs++, longest = n > longest ? n : longest;
    if (early) {
        if (!span_ns) span_ns = from;   /* (the go back made the next tick late as much as the ticks run again) */
        span_backs += went;
        if (!shifted && due_for == newest && tick == newest) shifted = 1, kept_part = shown_part, kept_missed = missed;
    }
    if (trace) fprintf(trace, "b %lld %u %u\n", (long long)hos_now_ns(), tick, wrong);
    tick = wrong - 1, part = 0, ahead = 0;
    int rx_option(int id, int otherwise);
    rx_option(953, 0);   /* (the renderer: the game was put right, frame generation makes nothing across it) */
    return 1;
}
static int again(void) {   /* 1: the next of those is on its way */
    WcFrame f;
    if (over || !wcn_on() || !wcn_again(&f)) return 0;
    __atomic_store_n(&unseen, 1, __ATOMIC_RELEASE);
    run(&f);
    return 1;
}
static int skips_wrong(void) {   /* (HOS_COOP_KEEP_LATE=0: every tick is copied, to compare) */
    static int skips = -1;
    if (skips < 0) {
        const char *e = getenv("HOS_COOP_KEEP_LATE");
        skips = !(e && !strcmp(e, "0"));
    }
    return skips;
}
/* Waits until this tick's guesses are known: the first tick with a wrong one, WC_NEVER with none */
static uint32_t tick_sure(void) {
    uint32_t wrong = look_for(loading() ? WC_CERTAIN_LOAD : WC_CERTAIN_SCENE);
    while (!over && wrong == WC_NEVER && sure <= tick) {
        if (wcn_state(NULL, NULL) == WCN_OVER) { ends(); break; }
        hos_sleep_ns(300000);
        wrong = look_for(loading() ? WC_CERTAIN_LOAD : WC_CERTAIN_SCENE);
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
/* On the world map, in a menu or a dialog one press starts a load, another scene or a save, and what a held thread then does
   in a turn lent to it (hos_thread.c, HOLD_LENT) is not all undone. So: in a course, playing, and nothing else. That is a
   course scene, a level's player updated in this tick and none of the map's, no event running and no load. What it sees is
   logged when it changes */
static int in_course(void) {
    static char said[96];
    static int lines;
    uint32_t level, map;
    hos_wonder_second_seen(&level, &map);
    const uint64_t events = peek64(0x83bb96d0ULL), flow = events ? peek64(events + 0x60) : 0, name = flow ? peek64(flow + 8) : 0;
    const char *event = name && hos_guest_range(name, 40) ? (const char *)GP(name) : "";
    const int scene = hos_wonder_course_scene(), played = level != level_seen, on_map = map != map_seen;
    const int ok = scene && played && !on_map && !*event && !loading();
    char sees[96];
    snprintf(sees, sizeof sees, "%s: course scene %d, level player %d, map player %d, event \"%.40s\"", ok ? "yes" : "no", scene, played, on_map, event);
    if (strcmp(sees, said)) {
        snprintf(said, sizeof said, "%s", sees);
        if (trace) fprintf(trace, "g %u %s\n", tick, sees);
        if (lines++ < 60) hos_log("wonder-coop: tick %u: in a course for previews: %s", tick, sees);
    }
    return ok;
}
/* The map and title no longer build a large rollback baseline. Prime only
   when entering a course (or loading another part of it), while all inputs
   are confirmed. Spreading the bounded copies over the course load prevents
   the first ordinary gameplay ticks from waiting for a cold baseline. */
static void prime_course(int course) {
    static int played;
    if (!hos_wonder_course_scene()) { played = 0; return; }
    if (course) { played = 1; return; }
    if ((!played || loading()) && !over && tick >= SEEDED && tick == newest &&
        sure > tick && tick % 4 == 0 && (wcn_guesses() || hos_vi_wanted() > 60))
        hos_rewind_prime(tick);
}
/* A picture between two ticks is made with what is pressed by now, as the start of the next tick: the game is put back after
   it, so it decides nothing. Only in a course; and not for Plus or Minus, which open a menu */
static int preview(void) {
    const char *busy = NULL;
    if (tick < SEEDED || tick != newest || !in_course() || hos_threads_settle(films, 0, &busy) < 0 || !wcn_preview(&ahead_frame)) return 0;
    for (int i = 0; i < WC_PLAYERS; i++)
        if (ahead_frame.active >> i & 1 && (ahead_frame.in[i].buttons & ~shown[tick % SHOWN].in[i].buttons & (1u << 10 | 1u << 11))) return 0;
    return 1;
}
/* The start of the game's frame: the next tick's controllers */
void hos_wonder_coop_frame(Ctx *c) {
    (void)c;
    session_read();
    lab_read();
    if (!hos_wonder_coop_on()) return;
    static int kept, tired, course;   /* course: this whole tick was ordinary, reversible gameplay */
    if (trace && !part && run_open) {
        char text[200];
        trace_frame(text, sizeof text, &shown[tick % SHOWN]);
        fprintf(trace, "f %u %d %lld %lld%s\n", tick, run_again, (long long)run_ns, (long long)hos_now_ns(), text);
        run_open = 0;
    }
    lap(part ? LAP_PICTURE : run_again ? LAP_AGAIN : LAP_TICK);
    if (part) {
        if (!quiet()) { abort_workers(); return; }
        trace_picture((int)(shown_part * 1000), began, ahead ? &ahead_frame : &shown[tick % SHOWN]);
        ahead = 0;
        if (!hos_rewind_back(tick)) { hos_log("wonder-coop: tick %u is not to be had back", tick); wcn_leave(), ends(); }
        const int64_t took = hos_now_ns() - began;
        takes += (took - takes) / (took > takes ? 2 : 8);
        betweens.shown++;
        if (trace) fprintf(trace, "p %u %d %lld %lld\n", tick, part, (long long)began, (long long)(began + took));
        lap(LAP_BACK);
    } else {
        /* the tick is over: what it asked of the loads is done now. Some of that is not undone: first the tick must be sure */
        /* A map input, pause, or event can start a save or scene transition before the load flag
           goes up. Validate the inputs before letting those guest workers perform irreversible work. */
        course = tick >= SEEDED && in_course();
        if (!over && !course && sure <= tick && wcn_guesses()) {
            hos_threads_hold_away(1);
            const uint32_t wrong = tick_sure();
            hos_threads_hold_away(0);
            lap(LAP_WAIT);
            if (wrong != WC_NEVER) {
                if (!quiet()) { abort_workers(); return; }
                if (back_to(wrong) && again()) return;
            }
        }
        settle();
        if (settled < 0) { abort_workers(); return; }
        while (!over && hos_threads_late_waits()) {
            lap(LAP_SETTLE);
            const uint32_t wrong = tick_sure();
            lap(LAP_WAIT);
            if (wrong != WC_NEVER) {
                hos_threads_hold(1), hos_threads_aside(aside, 1);
                if (!quiet()) { abort_workers(); return; }
                if (back_to(wrong) && again()) return;
            }
            settle_late();
            if (settled < 0) { abort_workers(); return; }
        }
        hos_threads_hold(1);
        lap(LAP_SETTLE);
        hos_threads_aside(aside, 1);
        lap(LAP_ASIDE);
        if (!quiet()) { abort_workers(); return; }
        trace_picture(0, run_ns, &shown[tick % SHOWN]);
        hos_threads_aside_home();
        rate = tick < newest ? rate : rate_now(course);
        /* A fractional picture runs the real game's frame even with unchanged input. On the
           map/in a dialog this can schedule the same guest jobs twice. Never run these extra
           frames across a non-reversible boundary; keep the requested presentation rate in play. */
        if (!course) rate = 60;
        if (early && tick > strain.judged) judge_cost();
        if (early && tired) rate = 60;
        if (!early && tick == newest) {
            const int had = wcn_on() ? wcn_guesses() : 0;
            tired = judge(tired, calm >= 30 && (had || rate != 60));
            if (tired) rate = 60;
            if (tired && had && wcn_guess(0)) strain.guesses = had;
            else if (!tired && strain.guesses && wcn_guess(strain.guesses)) strain.guesses = 0;
        }
        /* (before any look: one that makes this tick sure finds its check there. Before SEEDED the numbers drawn are each PC's
           own) */
        if (wcn_on() && tick > SEEDED) wcn_check(tick, state_sum());
        /* A tick known to be wrong already is not copied, only gone back from: what it wrote is found by its marks, and all else
           a go back undoes is as of the tick it goes to */
        const uint32_t known = early && !over && skips_wrong() ? look() : WC_NEVER;
        kept = 0;
        if (known == WC_NEVER) {
            if (rate != 60 || (course && wcn_guesses())) {
                const int64_t from = early && own ? hos_now_ns() : 0;
                kept = hos_rewind_keep(tick, sure <= tick);
                if (early && own) copied = hos_now_ns() - from;
            }
            if (!kept) hos_rewind_pass(tick);
            prime_course(course);
        } else {
            uncopied++;
            if (trace) fprintf(trace, "k %lld %u %u\n", (long long)hos_now_ns(), tick, known);
        }
        lap(LAP_KEEP);
        const int64_t bare = work - copied;
        if (early && tick > strain.judged) {
            const int had = wcn_on() ? wcn_guesses() : 0;
            tired = judge(tired, calm >= 30 && !loading() && (had || rate != 60));
            if (tired) rate = 60;
            if (tired && had && wcn_guess(0)) strain.guesses = had;
        }
        if (trace) {
            char woke[1500];
            state_trace();
            hos_threads_wakes(woke, sizeof woke);
            fprintf(trace, "= %u%s\n", tick, woke);
        }
        const uint32_t wrong = over ? WC_NEVER : known != WC_NEVER ? known : look();
        if (wrong != WC_NEVER && back_to(wrong) && again()) return;
        if (tick < newest && again()) return;
        if (early && own && tick == newest && strain.resume && !over) {
            /* The base must exist before the next tick can guess. A large dirty backlog can take more than one keep. */
            if (!kept && strain.guesses && tick >= SEEDED && sure > tick && hos_rewind_on) {
                const int64_t from = hos_now_ns();
                kept = hos_rewind_keep(tick, 0);
                lap_at = hos_now_ns(), strain.keep = lap_at - from;
                spent[LAP_KEEP] += strain.keep;
            }
            if (!strain.guesses || (kept && bare + strain.keep <= WHOLE - 200000 && wcn_guess(strain.guesses))) {
                strain.guesses = 0;
                tired = rested(strain.resume);
            } else if (kept) strain.loaded = strain.clear = 0, strain.clear_from = 0;   /* (not kept whole yet: the rest on the next tick) */
        }
        laps();
        /* (a go back is only timed with Rollback input. In a spell of going back with new ticks only, nothing more is owed: this PC
           has no time to spare for it) */
        const int64_t now = hos_now_ns(), gone = span_ns && tick >= spell_until ? now - span_ns : 0;
        const char *film = NULL;
        const int still = !over && !tired && !loading() && (!(gone || owed.debt) || hos_threads_settle(films, 0, &film) >= 0);
        if (early && tick <= due_for) {   /* (run again: the time was moved on when it first ran) */
            if (shifted) shown_part = kept_part, missed = kept_missed;
            if (still) owe(now, gone);
            else forgive();
        } else {
            due_step(now, hos_vi_frames_later(), gone, still);
            if (missed) missed--;
            due_for = tick;
        }
        shifted = 0;
        if (early) replay_done(now);
        __atomic_store_n(&unseen, 0, __ATOMIC_RELEASE);
    }
    WcFrame f;
    for (;;) {
        const float at = next_picture(kept);
        lap(LAP_WAIT);
        if (at > 0) { part++; ahead = early && kept && preview(); step_set(at); return; }
        if (at < 0) {
            const uint32_t wrong = look();
            if (wrong != WC_NEVER && back_to(wrong) && again()) return;
            continue;
        }
        if (over || !wcn_on()) { lab_frame(&f, tick + 1); if (over) memset(&f, 0, sizeof f); break; }
        const char *busy = NULL;
        hos_threads_hold_away(1);
        /* Keep the confirmed scene gate, but do not classify ordinary responsive menus
           as loading forever: otherwise Auto starts learning only after entering a course. */
        const int certain = tick <= SEEDED || loading() || hos_threads_settle(films, 0, &busy) < 0 ? WC_CERTAIN_LOAD :
                            (!course || (wcn_guesses() && !kept)) ? WC_CERTAIN_SCENE :
                            tired ? WC_CERTAIN_TIRED : WC_CERTAIN_NONE;
        const int got = wcn_frame(lab_me < 0 ? player_local : lab_local, &f, certain);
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
    const uint32_t last = tick + (uint32_t)ahead, at = last - (uint32_t)back;
    const WcFrame *f = at > tick ? &ahead_frame : &shown[at % SHOWN];
    *number = at, *buttons = 0;
    memset(stick, 0, 4 * sizeof *stick);
    if (id >= WC_PLAYERS || (uint32_t)back > last || back >= SHOWN || !(f->active >> id & 1)) return 0;
    const WcInput *in = &f->in[id];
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
