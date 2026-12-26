/* Horizon OS layer (HLE of the Nintendo SDK at the nn:: boundary) for a64-kit games.

   An import or SDK function the game calls is a C function `void imp_<mangled name>(Ctx *c)` (HLE(...) below):
   arguments in c->x[0..7], the result in c->x[0]. A symbol with such a definition is hooked both where the game
   imports it and at the sdk's own definition, so lifted SDK code reaching it lands here too (nx_image.py).
   Everything without a definition gets a generated stub that logs its first call and returns 0.

   Guest address map (mkw-recomp: the 64-bit window of a 39-bit process, reserved whole and committed as used):
     0x01000000 - 0x07000000      system region: our own guest objects (main stack, TLS blocks, thread regions)
     0x80000000 - image end       rtld, main, subsdk0, subsdk1, sdk in Eden's layout (hos_image_base, the lift's)
     0x1000000000 - ...           heap (SetMemoryHeapSize), up from 64 GB
     ... - 0x8000000000           address regions (AllocateAddressRegion), down from 512 GB */
#ifndef HOS_H
#define HOS_H
#include "a64.h"
#include <stdarg.h>
#include <stddef.h>

/* HOS_HLE_STATS=1 (off by default): each HLE function counts its calls, and hos_hostcall.c logs every 5 s how often each
   ran. Off, a call costs a test of the switch and a branch more: the counted arm is a tail call, so the function saves
   no registers for it and the body stays inlined in the other. */
typedef struct HleCount { const char *name; volatile long calls, listed; long before; struct HleCount *next; } HleCount;
extern int hos_hle_stats;
void hos_hle_counted(HleCount *h, void (*fn)(Ctx *c), Ctx *c);
#define HLE(sym) \
    static void hle_##sym(Ctx *c); \
    void imp_##sym(Ctx *c) { \
        static HleCount h = {#sym}; \
        if (hos_hle_stats) hos_hle_counted(&h, hle_##sym, c); \
        else hle_##sym(c); \
    } \
    static void hle_##sym(Ctx *c)
/* HOS_GAME_VERSION: the game update the address hooks below are for, from the build (build.py reads the main
   module's build id). An update moves the game's functions, so a hook compiles the address of the version it is
   for and the other version's hooks are left out (ENTRY_HOOKs: the address is not in the lift; SPLICE_AFTERs:
   skipped with a note). */
#ifndef HOS_GAME_VERSION
#define HOS_GAME_VERSION 100
#endif
/* ENTRY_HOOK(0x0xxxxxxx) { ... }: runs at the entry of the lifted guest function at that address (8 hex digits),
   with its arguments in c; return 1 when it handled the call (the function then returns at once, x0 is the result),
   0 to run the function as usual. (mkw-recomp's build.py spliced these in; Longshot's lift does not, so one defined here
   would never run. ENTRY_HOOK_SYM below is spliced.) */
#define ENTRY_HOOK(addr) int entry_##addr(Ctx *c)
/* ENTRY_HOOK_SYM(sym) { ... }: the same at the entry of the SDK's definition of the symbol (found in the image's symbol table),
   spliced in by the standalone lift (nx2/entry_hooks.py; a new one lifts again) */
#define ENTRY_HOOK_SYM(sym) int entry_sym_##sym(Ctx *c)
/* ENTRY_HOOK_SYM_FROM(sym, min) { ... }: the same, called only when x2 (the size argument) is min or more: the spliced line
   tests it, so smaller calls stay in the lifted code without a call (the hook declines them too) */
#define ENTRY_HOOK_SYM_FROM(sym, min) int entry_sym_##sym(Ctx *c)
/* SPLICE_AFTER(0x0xxxxxxx, "text") { ... }: runs inside the lifted guest function at that address, right after the
   first line of its lifted C that contains the text (a game patch in the middle of a function: c holds the guest
   registers there). build.py splices the call in and stops the build if the text is not found. One per function. */
#define SPLICE_AFTER(addr, anchor) void splice_##addr(Ctx *c)
/* SPLICE_AFTER_EACH(0x0xxxxxxx, "text") { ... }: the same after every line of that function with the text */
#define SPLICE_AFTER_EACH(addr, anchor) void splice_##addr(Ctx *c)
#define ARG(n) (c->x[n])
#define RET(v) (c->x[0] = (uint64_t)(v))
/* host pointer of a guest address. In a session that goes back in time (host/wonder_rewind.c) the page counts as written: the
   host fills in a structure of the game's behind it, or only reads one */
#if defined(A64_WRITE_TRACK) && !defined(__EMSCRIPTEN__)
#ifdef _WIN32
extern __declspec(selectany) int hos_rewind_on = 0;
#else
__attribute__((weak)) int hos_rewind_on;
#endif
#define HOS_REWIND_END 0x1100000000ULL   /* (above it are the renderer's own regions) */
extern uint8_t hos_rewind_marks[];
static inline void *hos_gp(uint64_t a) {
    /* (not the renderer's mark: it would take every texture that is only read for a new one) */
    if (__builtin_expect(hos_rewind_on, 0) && a < HOS_REWIND_END) hos_rewind_marks[a >> 12] = 1, hos_rewind_marks[(a + 511) >> 12] = 1;
    return (void *)A64_PTR(a);
}
#define GP(a) hos_gp(a)
#else
#define GP(a) ((void *)A64_PTR(a))
#endif
#define G64(a) (*(uint64_t *)GP(a))
#define G32(a) (*(uint32_t *)GP(a))

#define HOS_SYSTEM_BASE 0x01000000ULL
#define HOS_SYSTEM_END 0x07000000ULL
#define HOS_HEAP_BASE 0x1000000000ULL
#define HOS_GUEST_SPACE (1ULL << 39)
extern const uint64_t hos_image_base, hos_image_end;   /* (gen/hos_image.c) */
extern const uint64_t hos_program_id;                  /* (gen/hos_image.c: main.npdm's) */
extern const char hos_main_build_id[];                 /* (gen/hos_image.c: main's NSO build id, hex) */
uint64_t hos_wonder_live_pixels(void);              /* 0 outside Window mode */
/* (oot-recomp) MKW's own hooks at fixed guest addresses (its frame pacer in nvn_native.c / nn_vi.c, its idle loop in
   hos_thread.c) run only when the lifted main is Mario Kart World's: any other game has other code there */
int hos_game_is_mkw(void);
#define HOS_GAME_TITLE "Wondershot"
uint64_t hos_used_memory(uint64_t base);   /* (hos_mem.c) base + heap + the game's mapped pages: the used memory it is told */
int hos_tier_probe_phase(void);
int hos_commit(uint64_t addr, uint64_t size);          /* (mkw_glue.c) guest pages made usable by host APIs: 1, or 0 if refused */
/* (mkw_glue.c) host memory the game cannot go on without: never NULL (but for 0 bytes). At the commit limit a failed
   allocation is tried again for up to 5 s, as a guest commit is; then the out-of-memory line and notice, and the game stops.
   what names it in the log. hos_out_of_memory: that line and notice, once a run (wait: shown here, or waited for, before the
   caller stops the game) */
void *hos_xmalloc(size_t size, const char *what);
void *hos_xcalloc(size_t count, size_t size, const char *what);
void *hos_xrealloc(void *old, size_t size, const char *what);
void hos_out_of_memory(int wait);
/* (mkw_glue.c) the end of hos_alloc_failed's wait: the line, the notice and the stop (n 0: the size not known, as for
   the renderer's C++ allocations, MkwVkHost out_of_memory). Does not return */
void hos_alloc_gave_up(size_t n, const char *what);
int hos_mem_region(uint64_t addr, uint64_t size);      /* (hos_mem.c) the control bridge: 0 if not wholly in mapped guest memory */
#if defined(A64_WRITE_TRACK) && !defined(__EMSCRIPTEN__)
void hos_mark_written(const void *p, size_t n);   /* (hos_mem.c: guest memory written by host code, native soft watch) */
#define HOS_WRITTEN(p, n) hos_mark_written((p), (n))
void hos_mark_seen(const void *p, size_t n);      /* (rx_backend.c: the renderer's mark alone) */
#elif defined(A64_WRITE_TRACK)
void web_mark_written(const void *p, size_t n);   /* (hos/web/win32.c: guest memory written by host code) */
#define HOS_WRITTEN(p, n) web_mark_written((p), (n))
#else
#define HOS_WRITTEN(p, n) ((void)0)
#endif
#ifdef A64_MEM_ZERO
extern uint64_t hos_space_end;   /* web: the guest window ends where the host's own data starts (hos_main.c) */
#define HOS_SPACE_END hos_space_end
#else
#define HOS_SPACE_END 0x8000000000ULL
#endif
/* (longshot) host pointer of the n guest bytes at a, NULL unless all of them lie in the guest window. For addresses
   and sizes host code takes from guest memory or arguments before it reads or writes there: GP alone wraps around
   to any host address. */
static inline void *hos_guest_range(uint64_t a, uint64_t n) {
    return a < (uint64_t)HOS_SPACE_END && n <= (uint64_t)HOS_SPACE_END - a ? GP(a) : (void *)0;
}
/* (longshot) Before a write of more than a page: its pages marked now as well. The mark after it comes late, a file's read or a
   decompression milliseconds after its first bytes, and until then the renderer's write-back of an evicted texture took the
   memory for its own (gpu/vk/vk_memory.cpp memory_publish). Never instead of HOS_WRITTEN after the write: a capture may take
   this mark with the old bytes. tests/test_write_marks_rewind.py lists the writes
   that can be that long. (Longshot #4499, commit 36be0a4c) */
static inline void hos_writing(const void *p, size_t n) {
#if !defined(__EMSCRIPTEN__)
    (void)p;   /* (unused where HOS_WRITTEN is nothing) */
    if (n <= 4096) return;
    HOS_WRITTEN(p, n);
    __atomic_thread_fence(__ATOMIC_RELEASE);   /* (no byte of the write seen before its mark) */
#else
    (void)p, (void)n;
#endif
}
/* (longshot) Host code's bulk writes of guest memory: n bytes at guest address a filled with a value, or copied from
   host memory. The write, then the mark of its pages (HOS_WRITTEN), in that order: the renderer's capture takes a mark
   and then copies the page, so a mark set before the bytes could be taken with the old bytes, and nothing would say
   the page changed again. Any thread may call them at any time: the mark is a lock-free store, as the lifted code's
   own after each of its stores, and one made while a capture is being taken stays set for the next capture. Why they
   exist: memory the renderer had imported was zeroed at a free with no mark, and the renderer's copies of it (mirror,
   capture, write-back shadow) kept the old bytes. tests/test_host_guest_writes.py stops a new memset or memcpy into
   guest memory that is neither one of these nor followed by a mark, unless it is on its list with the reason.
   The caller has checked the range (hos_guest_range). */
static inline void hos_guest_fill(uint64_t a, int value, uint64_t n) {
    void *const p = GP(a);
    hos_writing(p, (size_t)n);
    memset(p, value, (size_t)n);
    HOS_WRITTEN(p, (size_t)n);
}
static inline void hos_guest_copy(uint64_t a, const void *src, uint64_t n) {
    void *const p = GP(a);
    hos_writing(p, (size_t)n);
    memcpy(p, src, (size_t)n);
    HOS_WRITTEN(p, (size_t)n);
}
#define HOS_TICK_HZ 31250000ULL   /* (mkw-recomp: the Switch 2 counter; the SDK checks it at init) */

/* ---- logging: HOS_TRACE=1 logs every HLE call that uses HOS_TRACE_CALL. hos_log is info; hos_log_at gives a line another level,
   written after the thread's tag ("[hos host] [trace] vk: ..."), for the launcher's log to show or leave out (docs/dev/developing.md, "Read the log") */
enum { HOS_LOG_ERROR, HOS_LOG_WARN, HOS_LOG_INFO, HOS_LOG_DEBUG, HOS_LOG_TRACE };
extern int hos_trace;
void hos_log(const char *fmt, ...);
void hos_log_at(int level, const char *fmt, ...);
void hos_log_flush(void);
#ifdef _WIN32
/* Mirror game log messages before the first line is written, keeping inherited stderr available. */
void hos_log_set_file(void *file);
#endif
/* (longshot) the slow-frame recorder (host/slow_frames.c, HOS_SLOW_FRAMES): its path (NULL: off), the sampler's interval, a
   present (rx_nvn_present), a sample and a sweep's end (the all-thread samplers) */
const char *hos_slow_frames_path(void);
int hos_slow_frames_every_ms(void);
void hos_slow_frame_present(void);
void hos_slow_sample(int64_t sweep_ns, const char *text);
void hos_slow_sweep_done(void);
/* (longshot) an A/B within one run (host/hos_ab.c, HOS_AB=<switch>=<value>[,<seconds>[,<warm-up seconds>]]): the side now,
   -1 when no A/B runs or in its warm-up, else 0 (the switch's normal value) or 1 (the A/B's value): one relaxed load, cheap
   enough for a per-call path. A switch's reader takes the A/B as v = hos_ab_value(<its name, a literal>, v_normal): v_normal
   unless the A/B names that switch and side 1 runs. Both sides pay the same for the call (a load, then a look at a small
   table of the names seen, by address), so the measured difference is the switch's. hos_ab_frame: the side of a frame from
   from_ns to to_ns (hos_now_ns), + 2 in a transition (a flip in the frame, or less than 0.3 s before its end), -1 outside */
extern int hos_ab_side_now;
static inline int hos_ab_side(void) { return __atomic_load_n(&hos_ab_side_now, __ATOMIC_RELAXED); }
int hos_ab_value_at(const char *name, int normal, int side);
static inline int hos_ab_value(const char *name, int normal) {
    const int side = hos_ab_side();
    return side < 0 ? normal : hos_ab_value_at(name, normal, side);
}
int hos_ab_frame(int64_t from_ns, int64_t to_ns);
void hos_ab_start(void);     /* (hos_main.c, before the game's threads) */
void hos_ab_present(void);   /* (rx_nvn_present: the host's per-side sums) */
void hos_ab_end(void);       /* (hos_close_finish: their line in the log) */
/* (longshot) the profiling mode (host/profiling.c, HOS_PROFILE=1): its folder (NULL: off), its switches set (after
   longshot_env.txt), its threads started (hos_prof_start), a timed event into its events.txt, and a sampler's line written
   (packed with HOS_SAMPLE_PACKED) */
const char *hos_profiling_dir(void);
void hos_profiling_env(void);
void hos_profiling_start(void);
void hos_profiling_event(const char *fmt, ...);
void hos_sample_write(void *file, const char *line);   /* (a FILE *: hos.h reads no stdio.h) */
#define HOS_TRACE_CALL(name) do { if (hos_trace) hos_log_at(HOS_LOG_TRACE, "%s(%#llx, %#llx, %#llx, %#llx) lr %#llx", name, \
    (unsigned long long)c->x[0], (unsigned long long)c->x[1], (unsigned long long)c->x[2], \
    (unsigned long long)c->x[3], (unsigned long long)c->x[30]); } while (0)
void hos_fatal(Ctx *c, const char *fmt, ...);

/* ---- guest memory (hos_mem.c) */
uint64_t hos_sys_alloc(uint64_t size, uint64_t align);     /* zeroed, from the system region, never freed */
uint64_t hos_region_alloc(uint64_t size, uint64_t align);  /* address space above the heap */
uint64_t hos_region_try_alloc(uint64_t size, uint64_t align);  /* the same, 0 (not fatal) when no space or commit refused */
void hos_region_free(uint64_t addr);
int hos_regions(uint64_t (*out)[2], int cap);   /* the regions: {start, end}, at most cap; how many */
void hos_mem_init(uint64_t image_end);
int hos_output_page_change_begin(uint64_t addr, uint64_t size);
void hos_output_page_change_end(void);
void hos_output_boot_region(uint64_t *addr, uint64_t *size);
uint64_t hos_region_lowest(void);   /* (HOS_GUEST_SPACE: there are none) */
extern uint64_t hos_heap_size, hos_heap_used, hos_total_memory, hos_program_size;

/* ---- threads (hos_thread.c) */
typedef struct HosThread HosThread;
HosThread *hos_self(void);
Ctx *hos_ctx(void);
uint64_t hos_thread_guest(HosThread *t);                   /* its nn::os::ThreadType in guest memory */
uint64_t hos_thread_id(HosThread *t);
HosThread *hos_thread_of(uint64_t guest_thread_type);      /* NULL if unknown */
HosThread *hos_thread_create(uint64_t guest_tt, uint64_t entry, uint64_t arg, uint64_t stack, uint64_t stack_size,
                             int priority, int core);
void hos_thread_start(HosThread *t);
void hos_thread_join(HosThread *t);
void hos_thread_destroy(HosThread *t);
void hos_thread_set_name(HosThread *t, const char *name);
void hos_thread_pin(void *h, const char *name);   /* HOS_PIN: host CPU affinity by thread name */
int hos_game_cores(void);   /* totk_cores.c: HOS_GAME_CORES, or 0 */
const char *hos_thread_name(HosThread *t);
int hos_thread_serial(const HosThread *t);   /* one of the frame's serial threads (game thread, Presentation Thread) */
int64_t hos_spin_ns(void);   /* the calling thread's spin before a wait sleeps, ns (HOS_SPIN_US, HOS_SPIN_OTHER_US) */
void hos_thread_affinity(HosThread *t, int ideal, uint64_t mask);
uint64_t hos_thread_mask(HosThread *t);
int hos_thread_priority(HosThread *t, int set, int value);
int hos_thread_core(HosThread *t);
int hos_cores(void);
/* virtual cores (hos_thread.c, HOS_VCORES=1): a guest thread gives its core up for a block (hos_vcore_away: 1 if it
   held one, or ran without one since an escape) and takes one again after it (hos_vcore_back); checkpoints hand it to a
   better waiter that asked */
int hos_vcores_on(void);
int hos_vcore_away(void);
/* (Wondershot) Which guest threads have nothing to do (hos_thread.c): a thread notes what it sleeps on around an untimed
   wait, so that one already signalled but not running yet does not pass for idle. hos_threads_settle waits until every
   thread `which` names is, for at most limit_ns: the ns it took, -1 for a time-out (the first busy one's name in *busy) */
enum { HOS_IDLE_NO, HOS_IDLE_WHILE_ZERO, HOS_IDLE_WHILE_ASLEEP, HOS_IDLE_WHILE_OWNED, HOS_IDLE_WHILE_SET, HOS_IDLE_JOINS, HOS_IDLE_POLLING, HOS_IDLE_OVER };
void hos_idle_begin(int how, const volatile void *at, uint64_t gen);
void hos_idle_end(void);
/* after such a wait, no lock held: a thread `held` names goes on only between hos_threads_hold(2) and hos_threads_hold(1),
   or once the rest of the game waits for it (every thread `frame` names is idle) */
void hos_idle_woke(void);
/* what such a thread waited for is there, but a frame runs: it leaves it there (the frame may be undone) and waits here */
int hos_idle_shut(void);
void hos_idle_park(void);
void hos_idle_took(void);   /* the calling thread took a piece of work (the object's lock still held) */
/* `turns`: those of the held ones that go on one at a time, in an order that does not depend on the PC. `late`: those that go on
   only while hos_threads_late(1) says so as well (what they do is not undone) */
void hos_threads_hold_classes(int (*held)(const char *name), int (*frame)(const char *name), int (*turns)(const char *name), int (*late)(const char *name));
void hos_threads_late(int open);
const char *hos_threads_late_waits(void);   /* one of them that has something to do (the others settled), NULL: none */
void hos_threads_hold_away(int on);
void hos_threads_hold(int how);   /* 0: nothing held, 1: held, 2: they run (their turns kept) */
void hos_threads_idle_log(void);
void hos_threads_wakes(char *out, size_t cap);
int64_t hos_threads_settle(int (*which)(const char *name), int64_t limit_ns, const char **busy);
/* 1: for the calling thread's settles, a held thread that has work but may not begin it (hos_threads_hold(1)) counts as well: it
   can only go on once the caller does */
void hos_threads_parked_still(int on);
void hos_vcore_back(void);
void hos_vcore_checkpoint(void);
/* HOS_CHAIN=<path> (hos_chain.c, diagnostic): blocks, wake-ups, sleeps and presents of the guest threads for
   scripts/perf.py chain's critical path. kind: a wait that blocks begins / ends, a signal that can end one, a sleep begins /
   ends, a present. lr 0: the current guest context's. */
enum { HOS_CHAIN_WAIT = 1, HOS_CHAIN_WOKE, HOS_CHAIN_SIGNAL, HOS_CHAIN_SLEEP, HOS_CHAIN_AWAKE, HOS_CHAIN_PRESENT };
extern volatile int hos_chain_on;
void hos_chain_note(int kind, uint64_t key, uint64_t lr);
#define HOS_CHAIN(kind, key) do { if (__builtin_expect(hos_chain_on, 0)) hos_chain_note((kind), (key), 0); } while (0)
int hos_vcore_yield(void);   /* 0: the calling thread held no virtual core to offer */
int hos_vcore_has_waiter(void);   /* 1 while the calling thread holds a core and another waits for one */
int hos_cv_sleep(void *cv, void *srw_lock, unsigned ms);   /* SleepConditionVariableSRW (exclusive) for guest threads */
void hos_thread_boost(int level);
void hos_thread_stack(HosThread *t, uint64_t *addr, uint64_t *size);
uint64_t *hos_tls_slots(HosThread *t);                     /* nn::os TLS slot values */
#define HOS_TLS_SLOTS 32
Ctx *hos_boot_main_thread(uint64_t stack_size);           /* the calling host thread becomes the guest main thread */
/* the kernel side: Horizon handles and blocking for hos_svc.c's arbitration */
uint32_t hos_thread_handle(HosThread *t);
HosThread *hos_thread_by_handle(uint32_t h);
int hos_thread_prio(HosThread *t);
void hos_thread_wait(HosThread *t, int64_t timeout_ns, int *timed_out);   /* < 0: forever */
void hos_thread_wait_lock(HosThread *t, int *timed_out);   /* (for a lock: no idling, hos_idle_begin) */
void hos_thread_wake(HosThread *t);

/* ---- for host-side devices: game files by guest path (nn_fs.c), guest events (nn_os_sync.c) */
int hos_fs_host_path(const char *guest, char *out, size_t cap);
void hos_event_signal(uint64_t guest_event);

/* ---- videos (movie_mf.c): a video file read as compressed samples or as decoded NV12 frames */
typedef struct MovieReader MovieReader;
MovieReader *movie_reader_open(const char *host_path, int decoded, int *width, int *height, int64_t *duration_us);
/* compressed: the next sample into dst; its size, 0 at the end, -1 on an error or if it does not fit */
int movie_reader_sample(MovieReader *r, void *dst, int cap, int64_t *time_us);
/* decoded: the next frame as NV12 (width x height luma rows of `width` bytes, then the interleaved chroma rows);
   1, or 0 at the end */
int movie_reader_frame(MovieReader *r, uint8_t *dst, int64_t *time_us);
void movie_reader_close(MovieReader *r);
uint32_t movie_reader_codec(MovieReader *r);   /* the stream's FourCC: 'VP90', 'VP80', 'H264', ... */

/* ---- time */
uint64_t hos_ticks(void);
void hos_sleep_ns(int64_t ns);
int64_t hos_now_ns(void);
#endif
