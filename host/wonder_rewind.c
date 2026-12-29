/* (Wondershot) The game put back to how it was between two ticks, to run one again (another player's controller was not what
   was guessed) or to show a picture between two of them that the game never knows of.
   Every page of the game's memory that is written gets a copy a tick (a version), the newest first; to go back, the pages
   written since get the newest version that is old enough. A page written for the first time since the game started was
   zero before (the image's get a version at the start). What is written is known from the lifted code's own marks (rt/a64.h
   A64_MARK, here for every page and not the GPU's only) and the host's (hos.h GP, HOS_WRITTEN). The stacks have no marks: their used parts are kept whole, with the
   registers, by hos_thread.c. A tick writes ~11 MB in ~2800 pages: 0.6 ms to copy. */
#include "hos.h"
#include "wonder_rewind.h"
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef A64_DIRTY_PAGES
#define A64_DIRTY_PAGES (1ull << 27)
#endif
enum { TICKS = 16, CHUNK = 4096, CHUNKS = 1024, NONE = 0, BUDGET = 24000 };   /* (a chunk: 16 MB) */
extern uint8_t a64_gpu_pages[];
extern uint64_t hos_heap_size;
uint8_t hos_rewind_marks[A64_DIRTY_PAGES];
static uint8_t gpu_real[A64_DIRTY_PAGES / 8];
typedef struct { uint32_t page, older, tick; } Version;
static struct { uint8_t *bytes; Version *v; } chunks[CHUNKS];
static uint32_t *newest;                 /* a page's newest version, by page (0: none) */
static uint32_t free_list, made = 1;     /* (version numbers start at 1; `older` links the free ones) */
static struct { uint32_t tick, n, cap, *v; int valid; } kept[TICKS];
static uint32_t *found; static size_t nfound, capfound, nregion;
static uint64_t in_use, most_pages;

static struct { uint8_t *at, *kept; size_t size; } hosts[24];
static int nhosts;
void hos_rewind_host(void *at, size_t size) {
    if (nhosts < (int)(sizeof hosts / sizeof *hosts)) hosts[nhosts].at = at, hosts[nhosts].kept = hos_xcalloc(TICKS, size, "rewind: the host's"), hosts[nhosts++].size = size;
    else hos_log("rewind: no place for the host's %p", at);
}
static void hosts_copy(uint32_t tick, int back) {
    for (int i = 0; i < nhosts; i++) {
        uint8_t *const kept = hosts[i].kept + tick % TICKS * hosts[i].size;
        memcpy(back ? hosts[i].at : kept, back ? kept : hosts[i].at, hosts[i].size);
    }
}

/* (rx_backend.c takes marks for the renderer, on its threads: not while they are looked at and cleared here) */
static SRWLOCK marks_lock = SRWLOCK_INIT;
void hos_rewind_marks_lock(int on) { if (on) AcquireSRWLockShared(&marks_lock); else ReleaseSRWLockShared(&marks_lock); }

static Version *ver(uint32_t i) { return &chunks[i / CHUNK].v[i % CHUNK]; }
static uint8_t *bytes(uint32_t i) { return chunks[i / CHUNK].bytes + (size_t)(i % CHUNK) * 4096; }
static uint32_t version_new(void) {
    uint32_t i = free_list;
    if (i) free_list = ver(i)->older;
    else {
        if (made / CHUNK >= CHUNKS) return NONE;
        if (!chunks[made / CHUNK].v) {
            uint8_t *b = malloc((size_t)CHUNK * 4096);
            Version *v = calloc(CHUNK, sizeof *v);
            if (!b || !v) { free(b), free(v); return NONE; }
            chunks[made / CHUNK].bytes = b, chunks[made / CHUNK].v = v;
        }
        i = made++;
    }
    in_use++;
    return i;
}
static void version_free(uint32_t i) { ver(i)->older = free_list, free_list = i, in_use--; }

static int gpu_page(uint64_t p) { return __atomic_load_n(&gpu_real[p >> 3], __ATOMIC_RELAXED) >> (p & 7) & 1; }
void hos_rewind_gpu_pages(uint64_t first, uint64_t end) {   /* (mark_bitmap.c: the pages the renderer looks at itself) */
    for (; first < end && first < A64_DIRTY_PAGES; first++) {
        const uint8_t bit = (uint8_t)(1u << (first & 7));
        const uint8_t old = __atomic_fetch_or(&gpu_real[first >> 3], bit, __ATOMIC_RELEASE);
#if defined(A64_WRITE_TRACK) && !defined(__EMSCRIPTEN__)
        /* Only on the first actual mapping: the CPU may have filled the page before it
           was tracked, inside an already resident mirror. Registering it is not a guest
           write for rollback. Keep any existing write/ordering mark; never re-upload an
           already mapped page merely because a second pool overlaps its GPU-owned data.
           a64_gpu_pages is not this history: it includes guards, and rewind can fill it. */
        if (!(old & bit)) {
            uint8_t clean = 0;
            __atomic_compare_exchange_n(&a64_dirty[first], &clean, HOS_MARK_SEEN, 0, __ATOMIC_RELEASE, __ATOMIC_RELAXED);
        }
#else
        (void)old;
#endif
    }
}
void hos_rewind_begin(void) {
    newest = calloc(A64_DIRTY_PAGES, sizeof *newest);
    if (!newest) return;
    memset(a64_gpu_pages, 0xff, A64_DIRTY_PAGES / 8);
    memset(&hos_rewind_marks[hos_image_base >> 12], 1, (hos_image_end - hos_image_base + 0xfff) >> 12);   /* (not zero before the game's first store) */
    hos_rewind_on = 1;
}

/* Pages copied by this thread and a few more at once: thousands from all over the memory, most of the time waited for it */
enum { HANDS = 3, HANDFUL = 32 };
static struct { uint8_t *to; const uint8_t *from; } *copies;
static size_t ncopies, capcopies, copy_next, copied;
static SRWLOCK copy_lock = SRWLOCK_INIT;
static CONDITION_VARIABLE copy_cv = CONDITION_VARIABLE_INIT;
static uint32_t copy_go;                 /* which list; a hand that comes when it is done (not copy_open) leaves it alone */
static int copy_hands = -1, copy_open, copy_busy;
static void copy_add(uint8_t *to, const uint8_t *from) {   /* (from NULL: zeros) */
    if (ncopies == capcopies) copies = hos_xrealloc(copies, (capcopies = capcopies ? capcopies * 2 : 16384) * sizeof *copies, "rewind: copies");
    copies[ncopies].to = to, copies[ncopies++].from = from;
}
static void copy_some(void) {
    for (;;) {
        const size_t at = __atomic_fetch_add(&copy_next, HANDFUL, __ATOMIC_RELAXED), end = at + HANDFUL < ncopies ? at + HANDFUL : ncopies;
        if (at >= ncopies) return;
        for (size_t i = at; i < end; i++)
            if (copies[i].from) memcpy(copies[i].to, copies[i].from, 4096);
            else memset(copies[i].to, 0, 4096);
        __atomic_fetch_add(&copied, end - at, __ATOMIC_RELEASE);
    }
}
static DWORD WINAPI copy_hand(void *x) {
    uint32_t went = 0;
    (void)x;
    for (;;) {
        AcquireSRWLockExclusive(&copy_lock);
        while (copy_go == went || !copy_open) SleepConditionVariableSRW(&copy_cv, &copy_lock, INFINITE, 0);
        went = copy_go;
        __atomic_fetch_add(&copy_busy, 1, __ATOMIC_RELAXED);   /* (those that are done count down without the lock) */
        ReleaseSRWLockExclusive(&copy_lock);
        copy_some();
        __atomic_fetch_sub(&copy_busy, 1, __ATOMIC_RELEASE);
    }
    return 0;
}
static void copy_all(void) {
    if (copy_hands < 0) {
        SYSTEM_INFO cores;
        GetSystemInfo(&cores);
        copy_hands = 0;
        for (int i = 0; i < HANDS && cores.dwNumberOfProcessors > 4; i++) {
            HANDLE h = CreateThread(NULL, 0, copy_hand, NULL, 0, NULL);
            if (h) copy_hands++, CloseHandle(h);
        }
    }
    copy_next = copied = 0;
    if (copy_hands && ncopies > 256) {
        AcquireSRWLockExclusive(&copy_lock);
        copy_go++, copy_open = 1;
        ReleaseSRWLockExclusive(&copy_lock);
        WakeAllConditionVariable(&copy_cv);
    }
    copy_some();
    for (int n = 0; __atomic_load_n(&copied, __ATOMIC_ACQUIRE) < ncopies; n++) if (n < 2000) YieldProcessor(); else SwitchToThread();   /* (a busy PC: the hand has no processor) */
    AcquireSRWLockExclusive(&copy_lock);
    copy_open = 0;
    ReleaseSRWLockExclusive(&copy_lock);
    for (int n = 0; __atomic_load_n(&copy_busy, __ATOMIC_ACQUIRE); n++) if (n < 2000) YieldProcessor(); else SwitchToThread();
    ncopies = 0;
}

/* (the system's part and the image; the heap; the regions the game asked for, from the window's end down) */
static void look_at(uint64_t part[3][2]) {
    const uint64_t of[3][2] = {{HOS_SYSTEM_BASE >> 12, (hos_image_end + 0xffff) >> 12}, {HOS_HEAP_BASE >> 12, (HOS_HEAP_BASE + hos_heap_size + 0xffff) >> 12},
                               {hos_region_lowest() >> 12, HOS_GUEST_SPACE >> 12}};
    for (int r = 0; r < 3; r++) {   /* (whole blocks of 64 pages) */
        const uint64_t end = of[r][1] < A64_DIRTY_PAGES ? of[r][1] : A64_DIRTY_PAGES;
        part[r][0] = of[r][0] & ~63ull, part[r][1] = (end + 63) & ~63ull;
    }
}
static int written(uint64_t q) { return (a64_dirty[q] && a64_dirty[q] != HOS_MARK_SEEN) || hos_rewind_marks[q]; }
static void find(uint32_t q, int region) {
    if (nfound == capfound) {
        capfound = capfound ? capfound * 2 : 16384;
        found = hos_xrealloc(found, capfound * sizeof *found, "rewind: pages");
    }
    found[nfound++] = q, nregion += region;
}
/* the pages written since the last look (the threads stand still), in `found` */
static void look(void) {
    uint64_t part[3][2];
    look_at(part);
    nfound = nregion = 0;
    for (int r = 0; r < 3; r++) for (uint64_t p = part[r][0]; p < part[r][1]; p += 64) {
        uint64_t a[8], b[8], any = 0;
        memcpy(a, &a64_dirty[p], 64), memcpy(b, &hos_rewind_marks[p], 64);
        for (int i = 0; i < 8; i++) any |= a[i] | b[i];
        if (!any) continue;
        for (uint64_t q = p; q < p + 64; q++)
            if (written(q)) find((uint32_t)q, r == 2);
    }
}
/* The GPU's keep their mark for the renderer, which clears it, but as SEEN: some it has no more use for and never looks at, and
   after a course ten thousand of those were copied each tick. A store makes it 1 again */
static void unmark(uint32_t p) {
    hos_rewind_marks[p] = 0;
    if (a64_dirty[p]) a64_dirty[p] = gpu_page(p) ? HOS_MARK_SEEN : 0;
}

void hos_rewind_forget(uint32_t tick) {   /* the versions only an older tick would ask for */
    for (uint32_t t = tick < TICKS ? 0 : tick - TICKS; t != tick + 1; t++) {   /* (the oldest first: a version is let go once) */
        const int k = (int)(t % TICKS);
        if (!kept[k].valid || kept[k].tick != t) continue;
        for (uint32_t i = 0; i < kept[k].n; i++) {
            Version *v = ver(kept[k].v[i]);
            while (v->older) {
                const uint32_t o = v->older;
                v->older = ver(o)->older;
                /* (an older one still on a kept tick's list goes with that list) */
                version_free(o);
            }
        }
        kept[k].n = 0;
        if (kept[k].tick < tick) kept[k].valid = 0;
    }
    hos_obj_undo_forget(tick);
}

static int keep_found(uint32_t tick, int whole) {
    if (kept[tick % TICKS].valid) hos_rewind_forget(tick - TICKS + 1);
    if (nfound > most_pages) most_pages = nfound;
    const int k = (int)(tick % TICKS), all = whole || nfound <= BUDGET;
    if (!all) hos_rewind_forget(tick);   /* (nothing older can be gone back to: the rest of the pages is not kept yet) */
    const size_t n = all ? nfound : BUDGET;
    if (kept[k].cap < n) kept[k].v = hos_xrealloc(kept[k].v, (kept[k].cap = (uint32_t)n) * sizeof *kept[k].v, "rewind: versions");
    kept[k].n = 0, kept[k].tick = tick, kept[k].valid = all;
    for (size_t i = 0; i < n; i++) {
        const uint32_t p = found[i];
        const uint32_t v = version_new();
        if (v == NONE) { ncopies = 0, hos_rewind_on = 0; hos_log("rewind: no memory for more versions: off"); return 0; }
        unmark(p);
        copy_add(bytes(v), A64_PTR((uint64_t)p << 12));
        ver(v)->page = p, ver(v)->older = newest[p], ver(v)->tick = tick;
        newest[p] = v;
        kept[k].v[kept[k].n++] = v;
    }
    copy_all();
    if (!all) {   /* these are the only version of their page: nobody asks for the one before */
        kept[k].valid = 1;
        hos_rewind_forget(tick);
        kept[k].valid = 0;
        return 0;
    }
    return 1;
}
static int keep_pages(uint32_t tick, int whole) {
    look();
    return keep_found(tick, whole);
}

/* During a confirmed course load only, pay down a cold baseline's dirty backlog
   in the existing bounded chunks. A partial keep has no valid tick and cannot
   be restored. Leave the last small set for the first real checkpoint, so this
   never creates a speculative snapshot or copies unchanged host state. */
void hos_rewind_prime(uint32_t tick) {
    if (!hos_rewind_on) return;
    AcquireSRWLockExclusive(&marks_lock);
    look();
    if (nfound > BUDGET) (void)keep_found(tick, 0);
    ReleaseSRWLockExclusive(&marks_lock);
}

void hos_rewind_pass(uint32_t tick) {
    const uint32_t oldest = tick < TICKS ? 0 : tick - TICKS;
    hos_fs_rewind(tick, oldest, 0);
    hos_nvn_rewind(tick, oldest, 0);
}
int hos_rewind_keep(uint32_t tick, int whole) {
    if (!hos_rewind_on) return 0;
    AcquireSRWLockExclusive(&marks_lock);
    const int all = keep_pages(tick, whole);
    ReleaseSRWLockExclusive(&marks_lock);
    if (!all) return 0;
    hosts_copy(tick, 0);
    hos_audio_rewind((int)(tick % TICKS), TICKS, 0);
    hos_rewind_pass(tick);
    hos_threads_keep(tick);
    hos_obj_undo_mark(tick);
    return 1;
}

int hos_rewind_back(uint32_t tick) {
    if (!hos_rewind_on || !kept[tick % TICKS].valid || kept[tick % TICKS].tick != tick) return 0;
    if (!hos_threads_back(tick, 0) || !hos_obj_undo_to(tick)) return 0;
    AcquireSRWLockExclusive(&marks_lock);
    look();
    /* Later versions also need undoing. Producers can still mark a page after look(), so use only this scan's membership. */
    static uint8_t listed[(A64_DIRTY_PAGES + 7) / 8];
    for (size_t i = 0; i < nfound; i++) listed[found[i] >> 3] |= 1u << (found[i] & 7);
    uint64_t part[3][2];
    look_at(part);
    for (int k = 0; k < TICKS; k++) {
        if (!kept[k].valid || kept[k].tick <= tick) continue;
        for (uint32_t i = 0; i < kept[k].n; i++) {
            const uint32_t p = ver(kept[k].v[i])->page;
            const unsigned bit = 1u << (p & 7);
            if (listed[p >> 3] & bit) continue;
            for (int r = 0; r < 3; r++)
                if (p >= part[r][0] && p < part[r][1]) { listed[p >> 3] |= bit; find(p, r == 2); break; }
        }
    }
    for (size_t i = 0; i < nfound; i++) {
        const uint32_t p = found[i];
        listed[p >> 3] = 0;
        uint32_t v = newest[p];
        while (v && ver(v)->tick > tick) { const uint32_t o = ver(v)->older; version_free(v); v = o; }
        newest[p] = v;
        copy_add(A64_PTR((uint64_t)p << 12), v ? bytes(v) : NULL);
        unmark(p);
        if (gpu_page(p)) a64_dirty[p] = HOS_MARK_SEEN;   /* (the renderer's copy is of what was undone) */
    }
    copy_all();
    ReleaseSRWLockExclusive(&marks_lock);
    for (int k = 0; k < TICKS; k++) if (kept[k].valid && kept[k].tick > tick) kept[k].valid = 0, kept[k].n = 0;
    hosts_copy(tick, 1);
    hos_audio_rewind((int)(tick % TICKS), TICKS, 1);
    hos_fs_rewind(tick, 0, 1);
    hos_nvn_rewind(tick, 0, 1);
    hos_threads_back(tick, 1);   /* (the stacks over the pages) */
    return 1;
}
void hos_rewind_stats(char *out, unsigned cap) {
    snprintf(out, cap, "pages %zu (%zu in regions; most %llu), versions %llu (%llu MB)", nfound, nregion, (unsigned long long)most_pages, (unsigned long long)in_use, (unsigned long long)in_use >> 8);
}
