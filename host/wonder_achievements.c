/* Achievements (wonder_achievements.h): the saved state and the one thread that writes it and talks to RecompLauncher.
   Plain C, built alone by tests/test_wonder_achievements.py. */
#if !defined(_WIN32) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE
#endif
#include "wonder_achievements.h"
#include "rl_achievements.h"
#include "hos_atomic_file.h"

#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <pthread.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

void hos_log(const char *fmt, ...);   /* (hos.h; declared here so a test builds this file alone) */

#define PATH_CAP 1024
#define VERSION_CAP 64
#define REASON_CAP 64
#define REASON_MAX 8
#define EXTRA_MAX 256
#define EXTRA_LEN 256
#define FILE_CAP (512 * 1024)
#define EVENT_CAP 64
#define NOTICE_MAX HOS_ACH_COUNT
#define SAVE_EVERY_MS 3000
#define FRAME_LIVE_MS 16
#define FRAME_IDLE_MS 120
#define READ_TRIES 8
#define READ_PAUSE_MS 25
#define FILE_HEADER "wondershot-achievements 1"

typedef struct {
    const char *event;
    int category, points, bonus;
    uint32_t target;
} Meta;
static const Meta kMeta[HOS_ACH_COUNT] = {
#define ACH(id, event, title, description, category, points, type, bonus, secret, target, icon) \
    { event, ACH_##category, points, bonus, (uint32_t)(target) },
#include "wonder_achievement_list.h"
};

typedef struct {
    int unlocked, how;
    int64_t when;
    uint32_t have;
    int pending_earlier, pending_live, live_offline;
    uint64_t live_seq;
} AchState;

typedef struct {
    char text[REASON_CAP];
    int used, sent;
    uint64_t seq;
} ReasonState;

typedef struct {
    int running, thread_started, stop, loaded, load_ok, worker_done;
    int write_ok, main_good, backup_done;
    char dir[PATH_CAP], version[VERSION_CAP];
    uint64_t coins;
    AchState ach[HOS_ACH_COUNT];
    char extras[EXTRA_MAX][EXTRA_LEN];
    int extra_count;
    int notices_on;
    ReasonState reasons[REASON_MAX];
    int reason_count, casual_active;
    int pending_save;
    uint64_t seq;
    int notice_ring[NOTICE_MAX], notice_head, notice_count;
    int dirty, urgent;
    uint64_t dirty_gen, last_write_ms;
#ifdef _WIN32
    HANDLE thread;
#else
    pthread_t thread;
#endif
} State;

static State g = { .notices_on = 1 };
static SRWLOCK g_lock = SRWLOCK_INIT;
static CONDITION_VARIABLE g_cv;
static int g_quiet, g_link, g_link_known;

static void lock(void) { AcquireSRWLockExclusive(&g_lock); }
static void unlock(void) { ReleaseSRWLockExclusive(&g_lock); }
static uint64_t now_ms(void) {
#ifdef _WIN32
    return (uint64_t)GetTickCount64();
#else
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)(ts.tv_nsec / 1000000);
#endif
}
static int64_t unix_now(void) {
    const time_t t = time(NULL);
    return t > 0 ? (int64_t)t : 0;
}
static size_t bounded_len(const char *s, size_t cap) {
    size_t n = 0;
    while (n < cap && s[n]) n++;
    return n;
}
static void copy_str(char *out, size_t cap, const char *s) {
    const size_t n = s ? bounded_len(s, cap - 1) : 0;
    if (n) memcpy(out, s, n);
    out[n] = 0;
}
static void wake_locked(void) {
    if (g.thread_started) WakeAllConditionVariable(&g_cv);
}
static int find_event(const char *s, size_t n) {
    for (int i = 0; i < HOS_ACH_COUNT; i++)
        if (strlen(kMeta[i].event) == n && !memcmp(kMeta[i].event, s, n)) return i;
    return -1;
}


/* ---- CRC32 and number parsing ---- */
static uint32_t crc32_bytes(const unsigned char *p, size_t n) {
    uint32_t c = 0xffffffffu;
    for (size_t i = 0; i < n; i++) {
        c ^= p[i];
        for (int b = 0; b < 8; b++) c = (c >> 1) ^ (0xedb88320u & (0u - (c & 1u)));
    }
    return c ^ 0xffffffffu;
}
static int parse_u64(const char *s, uint64_t *out) {
    if (!*s) return 0;
    uint64_t v = 0;
    for (; *s; s++) {
        if (*s < '0' || *s > '9') return 0;
        const unsigned d = (unsigned)(*s - '0');
        if (v > (UINT64_MAX - d) / 10u) return 0;
        v = v * 10u + d;
    }
    *out = v;
    return 1;
}
static int parse_uint32(const char *s, uint32_t *out) {
    uint64_t v;
    if (!parse_u64(s, &v) || v > UINT32_MAX) return 0;
    *out = (uint32_t)v;
    return 1;
}
static int parse_when(const char *s, int64_t *out) {
    uint64_t v;
    if (!parse_u64(s, &v) || v > (uint64_t)INT64_MAX) return 0;
    *out = (int64_t)v;
    return 1;
}
static int parse_hex32(const char *s, size_t n, uint32_t *out) {
    if (n == 0 || n > 8) return 0;
    uint32_t v = 0;
    for (size_t i = 0; i < n; i++) {
        const char c = s[i];
        unsigned d;
        if (c >= '0' && c <= '9') d = (unsigned)(c - '0');
        else if (c >= 'a' && c <= 'f') d = (unsigned)(c - 'a' + 10);
        else if (c >= 'A' && c <= 'F') d = (unsigned)(c - 'A' + 10);
        else return 0;
        v = (v << 4) | d;
    }
    *out = v;
    return 1;
}

/* ---- the file in memory ---- */
typedef struct {
    uint64_t coins;
    int notices_on;
    int unlocked[HOS_ACH_COUNT], how[HOS_ACH_COUNT];
    int64_t when[HOS_ACH_COUNT];
    uint32_t have[HOS_ACH_COUNT];
    char extras[EXTRA_MAX][EXTRA_LEN];
    int extra_count;
} Loaded;

static int join_path(char *out, const char *dir, const char *name) {
    const size_t dl = strlen(dir);
    const int sep = dl && dir[dl - 1] != '/' && dir[dl - 1] != '\\';
    const int n = snprintf(out, PATH_CAP, "%s%s%s", dir, sep ? "/" : "", name);
    return n > 0 && n < HOS_AF_PATH - 16;
}
static int file_exists(const char *path) {
#ifdef _WIN32
    return GetFileAttributesA(path) != INVALID_FILE_ATTRIBUTES;
#else
    struct stat st;
    return lstat(path, &st) == 0;
#endif
}
/* 1 read, 0 absent, -1 unreadable, -2 oversized (prefix returned) */
static int read_whole(const char *path, char **out, size_t *outlen) {
    *out = NULL, *outlen = 0;
    for (int tries = 0;; tries++) {
        FILE *f = fopen(path, "rb");
        if (f) {
            size_t cap = 4096, len = 0;
            char *buf = malloc(cap + 1);
            int bad = 0, big = 0;
            if (!buf) { fclose(f); return -1; }
            for (;;) {
                if (len == cap) {
                    if (cap >= FILE_CAP) { big = 1; break; }
                    size_t nc = cap * 2 > FILE_CAP ? FILE_CAP : cap * 2;
                    char *nb = realloc(buf, nc + 1);
                    if (!nb) { bad = 1; break; }
                    buf = nb, cap = nc;
                }
                const size_t got = fread(buf + len, 1, cap - len, f);
                len += got;
                if (got == 0) { if (ferror(f)) bad = 1; break; }
            }
            if (!big && !bad && fgetc(f) != EOF) big = 1;
            fclose(f);
            if (bad) { free(buf); return -1; }
            buf[len] = 0;
            *out = buf, *outlen = len;
            return big ? -2 : 1;
        }
        if (!file_exists(path)) return 0;
        if (tries >= READ_TRIES - 1) return -1;
#ifdef _WIN32
        Sleep(READ_PAUSE_MS);
#else
        usleep((useconds_t)READ_PAUSE_MS * 1000u);
#endif
    }
}

static int whole_good(const char *text, size_t len, size_t *end_at) {
    const char *nl = memchr(text, '\n', len);
    const size_t hlen = strlen(FILE_HEADER);
    if (!nl || (size_t)(nl - text) != hlen || memcmp(text, FILE_HEADER, hlen)) return 0;
    if (!len || text[len - 1] != '\n') return 0;
    size_t end = len - 1;
    size_t start = end;
    while (start > 0 && text[start - 1] != '\n') start--;
    if (end - start < 5 || memcmp(text + start, "end ", 4)) return 0;
    uint32_t want;
    if (!parse_hex32(text + start + 4, end - start - 4, &want)) return 0;
    if (crc32_bytes((const unsigned char *)text, start) != want) return 0;
    *end_at = start;
    return 1;
}

static int split_tokens(char *line, char **tok, int max) {
    int count = 0;
    char *p = line;
    while (*p) {
        while (*p == ' ' || *p == '\t') p++;
        if (!*p) break;
        if (count == max) return -1;
        tok[count++] = p;
        while (*p && *p != ' ' && *p != '\t') p++;
        if (*p) *p++ = 0;
    }
    return count;
}
static void keep_extra(Loaded *ld, const char *raw, size_t n) {
    if (!n || n >= EXTRA_LEN || ld->extra_count >= EXTRA_MAX) return;
    for (size_t i = 0; i < n; i++)
        if ((unsigned char)raw[i] < 32 || raw[i] == 127) return;
    memcpy(ld->extras[ld->extra_count], raw, n);
    ld->extras[ld->extra_count][n] = 0;
    ld->extra_count++;
}
static int extra_line_ok(const char *raw, size_t n) {
    if (!n || raw[0] < 'a' || raw[0] > 'z') return 0;
    size_t k = 1;
    for (; k < n && raw[k] != ' '; k++) {
        const char c = raw[k];
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_')) return 0;
    }
    return 1;
}
static void load_unlock(Loaded *ld, int idx, int how, int64_t when) {
    if (!ld->unlocked[idx]) {
        ld->unlocked[idx] = 1, ld->how[idx] = how, ld->when[idx] = when;
        return;
    }
    const int old = ld->how[idx];
    if (how == HOS_ACH_LIVE && old != HOS_ACH_LIVE) ld->how[idx] = HOS_ACH_LIVE;
    else if (how == HOS_ACH_CASUAL && old == HOS_ACH_BEFORE) ld->how[idx] = HOS_ACH_CASUAL;
}
static int kind_is(const char *raw, size_t n, const char *name) {
    const size_t k = strlen(name);
    return n >= k && !memcmp(raw, name, k) && (n == k || raw[k] == ' ');
}
static void parse_line(Loaded *ld, const char *raw, size_t n) {
    if (!n || n >= EXTRA_LEN) return;
    for (size_t i = 0; i < n; i++)
        if ((unsigned char)raw[i] < 32 || raw[i] == 127) return;
    const int known = kind_is(raw, n, "coins") || kind_is(raw, n, "notices") || kind_is(raw, n, "unlock") ||
                      kind_is(raw, n, "progress") || kind_is(raw, n, "end");
    if (!known) {
        if (extra_line_ok(raw, n)) keep_extra(ld, raw, n);
        return;
    }
    char tmp[EXTRA_LEN];
    memcpy(tmp, raw, n);
    tmp[n] = 0;
    char *tok[6];
    const int nt = split_tokens(tmp, tok, 6);
    if (nt <= 0) return;
    if (!strcmp(tok[0], "coins")) {
        uint64_t v;
        if (nt == 2 && parse_u64(tok[1], &v) && v > ld->coins) ld->coins = v;
    } else if (!strcmp(tok[0], "notices")) {
        if (nt == 2 && (!strcmp(tok[1], "0") || !strcmp(tok[1], "1"))) ld->notices_on = tok[1][0] == '1';
    } else if (!strcmp(tok[0], "unlock")) {
        int how = HOS_ACH_LOCKED;
        int64_t when;
        if (nt != 4 || !parse_when(tok[3], &when)) return;
        if (!strcmp(tok[2], "live")) how = HOS_ACH_LIVE;
        else if (!strcmp(tok[2], "before")) how = HOS_ACH_BEFORE;
        else if (!strcmp(tok[2], "casual")) how = HOS_ACH_CASUAL;
        else return;
        const int idx = find_event(tok[1], strlen(tok[1]));
        if (idx >= 0) load_unlock(ld, idx, how, when);
        else keep_extra(ld, raw, n);
    } else if (!strcmp(tok[0], "progress")) {
        uint32_t v;
        if (nt != 3 || !parse_uint32(tok[2], &v)) return;
        const int idx = find_event(tok[1], strlen(tok[1]));
        if (idx >= 0) {
            if (v > kMeta[idx].target) v = kMeta[idx].target;
            if (v > ld->have[idx]) ld->have[idx] = v;
        } else keep_extra(ld, raw, n);
    } else if (!strcmp(tok[0], "end")) {
    } else if (extra_line_ok(raw, n)) keep_extra(ld, raw, n);
}
static void parse_range(Loaded *ld, const char *text, size_t from, size_t to) {
    size_t p = from;
    while (p < to) {
        const char *nl = memchr(text + p, '\n', to - p);
        const size_t e = nl ? (size_t)(nl - text) : to;
        parse_line(ld, text + p, e - p);
        p = nl ? e + 1 : to;
    }
}
static void parse_salvage(Loaded *ld, const char *text, size_t len) {
    size_t p = 0;
    while (p < len) {
        const char *nl = memchr(text + p, '\n', len - p);
        const size_t e = nl ? (size_t)(nl - text) : len;
        const size_t n = e - p;
        const size_t hlen = strlen(FILE_HEADER);
        if (n != hlen || memcmp(text + p, FILE_HEADER, hlen)) parse_line(ld, text + p, n);
        p = nl ? e + 1 : len;
    }
}

/* ---- the worker: file, then the SDK ---- */
static int load_file(const char *dir, Loaded *ld, int *write_ok, int *main_good) {
    char mainp[PATH_CAP], bakp[PATH_CAP], dmgp[PATH_CAP];
    if (!join_path(mainp, dir, "achievements.txt") || !join_path(bakp, dir, "achievements.bak") ||
        !join_path(dmgp, dir, "achievements.damaged.txt"))
        return 0;
    memset(ld, 0, sizeof *ld);
    ld->notices_on = 1;
    *write_ok = 1, *main_good = 0;
    char *raw = NULL, *bak = NULL;
    size_t rawlen = 0, baklen = 0;
    const int got = read_whole(mainp, &raw, &rawlen);
    if (got == 0) {
        const int bgot = read_whole(bakp, &bak, &baklen);
        size_t end = 0;
        if (bgot > 0 && whole_good(bak, baklen, &end)) {
            const char *nl = memchr(bak, '\n', baklen);
            if (nl) parse_range(ld, bak, (size_t)(nl - bak) + 1, end);
        }
        free(bak);
        return 1;
    }
    if (got < 0) {
        *write_ok = 0;
        hos_log("achievements: %s cannot be opened; this run will not save achievements", mainp);
        free(raw);
        return 1;
    }
    size_t end = 0;
    if (got == 1 && whole_good(raw, rawlen, &end)) {
        const char *nl = memchr(raw, '\n', rawlen);
        if (nl) parse_range(ld, raw, (size_t)(nl - raw) + 1, end);
        *main_good = 1;
        free(raw);
        return 1;
    }
    /* damaged: keep it, then the backup if whole, else what can be read */
    if (!hos_atomic_write(dmgp, raw, rawlen))
        hos_log("achievements: could not keep the damaged file as achievements.damaged.txt");
    else
        hos_log("achievements: the file was damaged; a copy is in achievements.damaged.txt");
    const int bgot = read_whole(bakp, &bak, &baklen);
    if (bgot > 0 && whole_good(bak, baklen, &end)) {
        const char *nl = memchr(bak, '\n', baklen);
        if (nl) parse_range(ld, bak, (size_t)(nl - bak) + 1, end);
    } else {
        parse_salvage(ld, raw, rawlen);
    }
    free(bak);
    free(raw);
    return 1;
}

typedef struct {
    char dir[PATH_CAP], version[VERSION_CAP];
    char mainp[PATH_CAP], bakp[PATH_CAP];
    int paths_ok;
} WorkerPaths;

static int has_pending_locked(void) {
    if (g.pending_save > 0) return 1;
    for (int i = 0; i < HOS_ACH_COUNT; i++)
        if (g.ach[i].pending_earlier || g.ach[i].pending_live) return 1;
    for (int i = 0; i < g.reason_count; i++)
        if (g.reasons[i].used && !g.reasons[i].sent && g.reasons[i].seq) return 1;
    return 0;
}
static int build_text_locked(char **out, size_t *outlen) {
    const size_t cap = 1024 + (size_t)g.extra_count * (EXTRA_LEN + 2) + HOS_ACH_COUNT * 160;
    char *buf = malloc(cap);
    if (!buf) return 0;
    size_t n = 0;
    int w = snprintf(buf + n, cap - n, FILE_HEADER "\ncoins %llu\nnotices %d\n",
                     (unsigned long long)g.coins, g.notices_on ? 1 : 0);
    if (w < 0 || (size_t)w >= cap - n) { free(buf); return 0; }
    n += (size_t)w;
    for (int i = 0; i < HOS_ACH_COUNT; i++) {
        const AchState *a = &g.ach[i];
        if (!a->unlocked) continue;
        const char *how = a->how == HOS_ACH_LIVE ? "live" : a->how == HOS_ACH_BEFORE ? "before" : "casual";
        w = snprintf(buf + n, cap - n, "unlock %s %s %lld\n", kMeta[i].event, how, (long long)a->when);
        if (w < 0 || (size_t)w >= cap - n) { free(buf); return 0; }
        n += (size_t)w;
    }
    for (int i = 0; i < HOS_ACH_COUNT; i++) {
        if (!g.ach[i].have) continue;
        w = snprintf(buf + n, cap - n, "progress %s %u\n", kMeta[i].event, (unsigned)g.ach[i].have);
        if (w < 0 || (size_t)w >= cap - n) { free(buf); return 0; }
        n += (size_t)w;
    }
    for (int i = 0; i < g.extra_count; i++) {
        w = snprintf(buf + n, cap - n, "%s\n", g.extras[i]);
        if (w < 0 || (size_t)w >= cap - n) { free(buf); return 0; }
        n += (size_t)w;
    }
    const uint32_t crc = crc32_bytes((const unsigned char *)buf, n);
    w = snprintf(buf + n, cap - n, "end %08x\n", (unsigned)crc);
    if (w < 0 || (size_t)w >= cap - n) { free(buf); return 0; }
    n += (size_t)w;
    *out = buf, *outlen = n;
    return 1;
}
static void flush_write(const WorkerPaths *wp) {
    char *text = NULL;
    size_t len = 0, gen = 0;
    int backup = 0;
    lock();
    const uint64_t now = now_ms();
    const int due = wp->paths_ok && g.write_ok && g.dirty &&
                    (g.urgent || g.stop || now - g.last_write_ms >= SAVE_EVERY_MS);
    if (!due) { unlock(); return; }
    if (!build_text_locked(&text, &len)) {
        g.urgent = 0, g.last_write_ms = now;
        unlock();
        hos_log("achievements: not enough memory to write the file");
        return;
    }
    gen = g.dirty_gen;
    backup = g.main_good && !g.backup_done;
    g.urgent = 0, g.last_write_ms = now;
    unlock();
    if (backup) {
        if (hos_atomic_copy_file(wp->mainp, wp->bakp)) {
            lock();
            g.backup_done = 1;
            unlock();
        } else hos_log("achievements: could not keep the previous file as achievements.bak");
    }
    const int ok = hos_atomic_write(wp->mainp, text, len);
    if (!ok) hos_log("achievements: could not write %s", wp->mainp);
    free(text);
    lock();
    if (ok && g.dirty_gen == gen) g.dirty = 0;
    if (!ok) g.dirty = 1;
    unlock();
}
static void flush_events(WorkerPaths *wp) {
    (void)wp;
    for (;;) {
        char name[EVENT_CAP + 8];
        char reason[REASON_CAP];
        int kind = 0, ach = 0, offline = 0;
        lock();
        if (g.pending_save > 0) {
            g.pending_save--;
            kind = 1;
        } else {
            for (int i = 0; i < HOS_ACH_COUNT; i++)
                if (g.ach[i].pending_earlier) {
                    g.ach[i].pending_earlier = 0;
                    ach = i, kind = 2;
                    break;
                }
            if (!kind) {
                uint64_t best = 0;
                int best_reason = -1, best_ach = -1;
                for (int i = 0; i < g.reason_count; i++)
                    if (g.reasons[i].used && !g.reasons[i].sent && g.reasons[i].seq &&
                        (!best || g.reasons[i].seq < best)) {
                        best = g.reasons[i].seq, best_reason = i;
                    }
                for (int i = 0; i < HOS_ACH_COUNT; i++)
                    if (g.ach[i].pending_live && (!best || g.ach[i].live_seq < best)) {
                        best = g.ach[i].live_seq, best_reason = -1, best_ach = i;
                    }
                if (best_reason >= 0) {
                    g.reasons[best_reason].sent = 1;
                    copy_str(reason, sizeof reason, g.reasons[best_reason].text);
                    kind = 3;
                } else if (best_ach >= 0) {
                    g.ach[best_ach].pending_live = 0;
                    copy_str(name, sizeof name, kMeta[best_ach].event);
                    offline = g.ach[best_ach].live_offline;
                    kind = 4;
                }
            }
            if (kind == 2) copy_str(name, sizeof name, kMeta[ach].event);
        }
        unlock();
        if (!kind) return;
        if (kind == 1) rl_ach_save_loaded();
        else if (kind == 2) rl_ach_event_earlier(name);
        else if (kind == 3) rl_ach_casual(reason);
        else {
            if (offline || !rl_ach_connected()) rl_ach_event_earlier(name);
            else rl_ach_event(name);
        }
    }
}

static void worker_run(void) {
#ifdef _WIN32
    SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_LOWEST);
#else
    (void)setpriority(PRIO_PROCESS, 0, 10);
#endif
    WorkerPaths wp;
    memset(&wp, 0, sizeof wp);
    lock();
    copy_str(wp.dir, sizeof wp.dir, g.dir);
    copy_str(wp.version, sizeof wp.version, g.version);
    unlock();
    wp.paths_ok = join_path(wp.mainp, wp.dir, "achievements.txt") && join_path(wp.bakp, wp.dir, "achievements.bak");
    Loaded *ld = wp.paths_ok ? malloc(sizeof *ld) : NULL;
    int ok = 0, write_ok = 0, main_good = 0;
    if (ld) {
        ok = load_file(wp.dir, ld, &write_ok, &main_good);
        if (!ok) {
            free(ld);
            ld = NULL;
        }
    }
    lock();
    if (!ok) {
        g.load_ok = 0, g.loaded = 1, g.worker_done = 1;
        WakeAllConditionVariable(&g_cv);
        unlock();
        return;
    }
    g.coins = ld->coins;
    g.notices_on = ld->notices_on;
    g.extra_count = ld->extra_count;
    memcpy(g.extras, ld->extras, sizeof g.extras);
    for (int i = 0; i < HOS_ACH_COUNT; i++) {
        AchState *a = &g.ach[i];
        memset(a, 0, sizeof *a);
        a->unlocked = ld->unlocked[i];
        a->how = ld->how[i];
        a->when = ld->when[i];
        a->have = ld->have[i];
        if (a->unlocked) a->pending_earlier = 1;
    }
    g.write_ok = write_ok;
    g.main_good = main_good;
    g.backup_done = 0;
    g.dirty = 0, g.urgent = 0, g.dirty_gen = 0;
    g.last_write_ms = now_ms();
    g.load_ok = 1, g.loaded = 1;
    WakeAllConditionVariable(&g_cv);
    unlock();
    free(ld);

    rl_ach_set_info("wondershot", wp.version);
    rl_ach_init("", NULL, NULL);
    int link = rl_ach_connected() ? 1 : 0;
    int quiet = rl_ach_quiet_toasts() ? 1 : 0;
    __atomic_store_n(&g_link, link, __ATOMIC_RELEASE);
    __atomic_store_n(&g_link_known, 1, __ATOMIC_RELEASE);
    __atomic_store_n(&g_quiet, quiet, __ATOMIC_RELEASE);
    uint64_t next_frame = now_ms();
    for (;;) {
        flush_write(&wp);
        flush_events(&wp);
        lock();
        const int stopping = g.stop;
        unlock();
        if (stopping) break;
        const uint64_t now = now_ms();
        if (now >= next_frame) {
            rl_ach_frame();
            link = rl_ach_connected() ? 1 : 0;
            quiet = rl_ach_quiet_toasts() ? 1 : 0;
            __atomic_store_n(&g_link, link, __ATOMIC_RELEASE);
            __atomic_store_n(&g_link_known, 1, __ATOMIC_RELEASE);
            __atomic_store_n(&g_quiet, quiet, __ATOMIC_RELEASE);
            if (quiet) {
                lock();
                g.notice_head = g.notice_count = 0;
                unlock();
            }
            next_frame = now_ms() + (link ? FRAME_LIVE_MS : FRAME_IDLE_MS);
        }
        lock();
        if (g.stop || has_pending_locked() || (g.write_ok && g.dirty && g.urgent)) {
            unlock();
            continue;
        }
        const uint64_t t = now_ms();
        if (g.write_ok && g.dirty && t - g.last_write_ms >= SAVE_EVERY_MS) {
            unlock();
            continue;
        }
        uint64_t wake = next_frame;
        if (g.write_ok && g.dirty) {
            const uint64_t due = g.last_write_ms + SAVE_EVERY_MS;
            if (due < wake) wake = due;
        }
        const uint64_t wait = wake > t ? wake - t : 0;
        const DWORD ms = wait > 250 ? 250 : (DWORD)wait;
        SleepConditionVariableSRW(&g_cv, &g_lock, ms, 0);
        unlock();
    }
    flush_write(&wp);
    flush_events(&wp);
    rl_ach_shutdown();
    lock();
    g.worker_done = 1;
    WakeAllConditionVariable(&g_cv);
    unlock();
}
#ifdef _WIN32
static DWORD WINAPI worker_main(LPVOID arg) {
    (void)arg;
    worker_run();
    return 0;
}
#else
static void *worker_main(void *arg) {
    (void)arg;
    worker_run();
    return NULL;
}
#endif

/* ---- game threads ---- */
static void mark_dirty_locked(int urgent) {
    g.dirty = 1;
    g.dirty_gen++;
    if (urgent) {
        g.urgent = 1;
        wake_locked();
    }
}
static void add_notice_locked(int idx) {
    if (!g.notices_on || __atomic_load_n(&g_quiet, __ATOMIC_ACQUIRE) || g.notice_count >= NOTICE_MAX) return;
    const int at = (g.notice_head + g.notice_count) % NOTICE_MAX;
    g.notice_ring[at] = idx;
    g.notice_count++;
}
static void set_unlocked_locked(int idx, int how) {
    AchState *a = &g.ach[idx];
    if (how == HOS_ACH_BEFORE) {
        if (a->unlocked) return;
        a->unlocked = 1, a->how = HOS_ACH_BEFORE, a->when = unix_now();
        a->have = kMeta[idx].target;
        a->pending_earlier = 1;
        mark_dirty_locked(1);
        return;
    }
    if (!a->unlocked) {
        a->unlocked = 1, a->how = how, a->when = unix_now();
        a->have = kMeta[idx].target;
        a->pending_live = 1;
        a->live_seq = ++g.seq;
        a->live_offline = __atomic_load_n(&g_link_known, __ATOMIC_ACQUIRE) &&
                          !__atomic_load_n(&g_link, __ATOMIC_ACQUIRE);
        add_notice_locked(idx);
        mark_dirty_locked(1);
        return;
    }
    if (a->how == HOS_ACH_LIVE) return;
    if (a->how == HOS_ACH_CASUAL && how == HOS_ACH_CASUAL) return;
    if (a->how == HOS_ACH_BEFORE || (a->how == HOS_ACH_CASUAL && how == HOS_ACH_LIVE)) {
        a->how = how;
        a->pending_live = 1;
        a->live_seq = ++g.seq;
        a->live_offline = __atomic_load_n(&g_link_known, __ATOMIC_ACQUIRE) &&
                          !__atomic_load_n(&g_link, __ATOMIC_ACQUIRE);
        mark_dirty_locked(1);
    }
}

int hos_ach_start(const char *dir, const char *version) {
    if (!dir || !*dir) return 0;
    const size_t dir_len = bounded_len(dir, PATH_CAP);
    if (dir_len == 0 || dir_len >= PATH_CAP - 32) return 0;
    lock();
    if (g.thread_started) {
        unlock();
        return 1;
    }
    for (int i = 0; i < HOS_ACH_COUNT; i++) memset(&g.ach[i], 0, sizeof g.ach[i]);
    g.extra_count = 0;
    g.coins = 0;
    g.notices_on = 1;
    g.pending_save = 0;
    g.seq = 0;
    g.casual_active = g.reason_count > 0;
    for (int i = 0; i < g.reason_count; i++) {
        g.reasons[i].sent = 0;
        g.reasons[i].seq = g.reasons[i].used ? ++g.seq : 0;
    }
    g.notice_head = g.notice_count = 0;
    g.dirty = 0, g.urgent = 0, g.dirty_gen = 0, g.last_write_ms = now_ms();
    g.running = 0, g.stop = 0, g.loaded = 0, g.load_ok = 0, g.worker_done = 0;
    g.write_ok = 0, g.main_good = 0, g.backup_done = 0;
    copy_str(g.dir, sizeof g.dir, dir);
    g.version[0] = 0;
    copy_str(g.version, sizeof g.version, version ? version : "");
    __atomic_store_n(&g_quiet, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&g_link, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&g_link_known, 0, __ATOMIC_RELEASE);
    InitializeConditionVariable(&g_cv);
#ifdef _WIN32
    g.thread = CreateThread(NULL, 0, worker_main, NULL, 0, NULL);
    if (!g.thread) { unlock(); return 0; }
    g.thread_started = 1;
#else
    if (pthread_create(&g.thread, NULL, worker_main, NULL)) { unlock(); return 0; }
    g.thread_started = 1;
#endif
    while (!g.loaded) SleepConditionVariableSRW(&g_cv, &g_lock, INFINITE, 0);
    const int ok = g.load_ok;
#ifdef _WIN32
    const HANDLE th = g.thread;
#else
    const pthread_t th = g.thread;
#endif
    if (ok) g.running = 1;
    unlock();
    if (!ok) {
#ifdef _WIN32
        WaitForSingleObject(th, 2000);
        CloseHandle(th);
#else
        pthread_join(th, NULL);
#endif
        lock();
        g.thread_started = 0;
        unlock();
        return 0;
    }
    return 1;
}

void hos_ach_stop(void) {
    lock();
    if (!g.thread_started) {
        unlock();
        return;
    }
    g.running = 0;
    g.stop = 1;
    WakeAllConditionVariable(&g_cv);
#ifdef _WIN32
    const HANDLE th = g.thread;
#else
    const pthread_t th = g.thread;
    const uint64_t deadline = now_ms() + 2000;
    int done = 0;
#endif
    unlock();
#ifdef _WIN32
    if (WaitForSingleObject(th, 2000) != WAIT_OBJECT_0) hos_log("achievements: the worker did not stop in time");
    CloseHandle(th);
#else
    lock();
    while (!g.worker_done) {
        const uint64_t t = now_ms();
        if (t >= deadline) break;
        SleepConditionVariableSRW(&g_cv, &g_lock, (DWORD)(deadline - t), 0);
    }
    done = g.worker_done;
    unlock();
    if (done) pthread_join(th, NULL);
    else {
        pthread_detach(th);
        hos_log("achievements: the worker did not stop in time");
    }
#endif
    lock();
    g.thread_started = 0;
    g.running = 0;
    unlock();
}

static int live_locked(void) { return g.running && g.thread_started; }

void hos_ach_unlock(int index) {
    if (index < 0 || index >= HOS_ACH_COUNT) return;
    lock();
    if (live_locked()) set_unlocked_locked(index, g.casual_active ? HOS_ACH_CASUAL : HOS_ACH_LIVE);
    unlock();
}
void hos_ach_unlock_before(int index) {
    if (index < 0 || index >= HOS_ACH_COUNT) return;
    lock();
    if (live_locked()) set_unlocked_locked(index, HOS_ACH_BEFORE);
    unlock();
}
void hos_ach_progress(int index, uint32_t have) {
    if (index < 0 || index >= HOS_ACH_COUNT) return;
    lock();
    if (live_locked()) {
        AchState *a = &g.ach[index];
        const uint32_t want = kMeta[index].target;
        const uint32_t v = have > want ? want : have;
        if (v > a->have) { a->have = v; mark_dirty_locked(0); }
        /* (reached once: each save tells all it holds again, which is no second earning of what was there before or
           came with a cheat) */
        if (v >= want && want && !a->unlocked) set_unlocked_locked(index, g.casual_active ? HOS_ACH_CASUAL : HOS_ACH_LIVE);
    }
    unlock();
}
void hos_ach_progress_before(int index, uint32_t have) {
    if (index < 0 || index >= HOS_ACH_COUNT) return;
    lock();
    if (live_locked()) {
        AchState *a = &g.ach[index];
        const uint32_t want = kMeta[index].target;
        const uint32_t v = have > want ? want : have;
        if (v > a->have) { a->have = v; mark_dirty_locked(0); }
        if (v >= want && want) set_unlocked_locked(index, HOS_ACH_BEFORE);
    }
    unlock();
}
void hos_ach_streak(int index, uint32_t have) {
    if (index < 0 || index >= HOS_ACH_COUNT) return;
    lock();
    if (live_locked()) {
        AchState *a = &g.ach[index];
        const uint32_t want = kMeta[index].target;
        const uint32_t v = have > want ? want : have;
        if (v != a->have) { a->have = v; mark_dirty_locked(0); }
        if (v >= want && want) set_unlocked_locked(index, g.casual_active ? HOS_ACH_CASUAL : HOS_ACH_LIVE);
    }
    unlock();
}
void hos_ach_coins(uint32_t n) {
    if (!n) return;
    lock();
    if (live_locked()) {
        const uint64_t add = n;
        const uint64_t before = g.coins;
        g.coins = UINT64_MAX - g.coins < add ? UINT64_MAX : g.coins + add;
        if (g.coins != before) {
            mark_dirty_locked(0);
            for (int i = 0; i < HOS_ACH_COUNT; i++) {
                if (kMeta[i].category != ACH_COINS) continue;
                const uint32_t want = kMeta[i].target;
                const uint32_t p = g.coins > want ? want : (uint32_t)g.coins;
                if (p > g.ach[i].have) {
                    g.ach[i].have = p;
                    mark_dirty_locked(0);
                }
                if (g.coins >= want && !g.ach[i].unlocked) set_unlocked_locked(i, g.casual_active ? HOS_ACH_CASUAL : HOS_ACH_LIVE);
            }
        }
    }
    unlock();
}
/* A note is a line of its own among those kept as they are (extras): "note_<key> <text>" */
enum { NOTE_KEY = 32, NOTE_TEXT = 200 };
static int note_find_locked(const char *key) {
    const size_t n = strlen(key);
    for (int i = 0; i < g.extra_count; i++)
        if (!strncmp(g.extras[i], "note_", 5) && !strncmp(g.extras[i] + 5, key, n) && g.extras[i][5 + n] == ' ') return i;
    return -1;
}
static int note_key_ok(const char *key) {
    const size_t n = key ? strlen(key) : 0;
    for (size_t i = 0; i < n; i++)
        if (!((key[i] >= 'a' && key[i] <= 'z') || (key[i] >= '0' && key[i] <= '9') || key[i] == '_')) return 0;
    return n > 0 && n <= NOTE_KEY;
}
void hos_ach_note(const char *key, const char *text) {
    if (!note_key_ok(key) || !text || strlen(text) > NOTE_TEXT) return;
    for (const char *p = text; *p; p++)
        if ((unsigned char)*p < 32 || (unsigned char)*p > 126) return;
    char line[EXTRA_LEN];
    snprintf(line, sizeof line, "note_%s %s", key, text);
    lock();
    if (live_locked()) {
        int at = note_find_locked(key);
        if (at < 0 && g.extra_count < EXTRA_MAX) at = g.extra_count++, g.extras[at][0] = 0;
        if (at >= 0 && strcmp(g.extras[at], line)) {
            copy_str(g.extras[at], EXTRA_LEN, line);
            mark_dirty_locked(0);
        }
    }
    unlock();
}
int hos_ach_note_get(const char *key, char *out, size_t cap) {
    if (!note_key_ok(key) || !out || !cap) return 0;
    out[0] = 0;
    lock();
    const int at = g.running ? note_find_locked(key) : -1;
    if (at >= 0) copy_str(out, cap, g.extras[at] + 5 + strlen(key) + 1);
    unlock();
    return at >= 0;
}
void hos_ach_save_loaded(void) {
    lock();
    if (live_locked()) {
        if (g.pending_save < 16) g.pending_save++;
        wake_locked();
    }
    unlock();
}
void hos_ach_casual(const char *reason) {
    if (!reason || !*reason) return;
    char text[REASON_CAP];
    copy_str(text, sizeof text, reason);
    if (!text[0]) return;
    lock();
    int found = 0;
    for (int i = 0; i < g.reason_count; i++)
        if (g.reasons[i].used && !strcmp(g.reasons[i].text, text)) { found = 1; break; }
    if (!found && g.reason_count < REASON_MAX) {
        ReasonState *r = &g.reasons[g.reason_count++];
        copy_str(r->text, sizeof r->text, text);
        r->used = 1, r->sent = 0, r->seq = 0;
        if (live_locked()) {
            r->seq = ++g.seq;
            g.casual_active = 1;
            wake_locked();
        }
    } else if (found && live_locked()) {
        g.casual_active = 1;
    }
    unlock();
}

/* ---- menus and notice ---- */
int hos_ach_item(HosAchItem *item) {
    if (!item) return 0;
    lock();
    const int i = item->index;
    if (i < 0 || i >= HOS_ACH_COUNT || (!g.running && !g.thread_started)) {
        unlock();
        return 0;
    }
    const AchState *a = &g.ach[i];
    item->index = i;
    item->how = a->unlocked ? a->how : HOS_ACH_LOCKED;
    item->when = a->unlocked ? a->when : 0;
    item->have = a->have > kMeta[i].target ? kMeta[i].target : a->have;
    item->want = kMeta[i].target;
    unlock();
    return 1;
}
void hos_ach_totals(HosAchTotals *out) {
    if (!out) return;
    memset(out, 0, sizeof *out);
    lock();
    if (g.running || g.thread_started) {
        out->count = HOS_ACH_COUNT;
        out->coins = g.coins;
        int nonbonus = 0, done_nonbonus = 0;
        for (int i = 0; i < HOS_ACH_COUNT; i++) {
            if (!kMeta[i].bonus) nonbonus++;
            out->points_all += kMeta[i].points;
            if (!g.ach[i].unlocked) continue;
            out->unlocked++;
            out->points += kMeta[i].points;
            if (!kMeta[i].bonus) done_nonbonus++;
        }
        out->percent = nonbonus ? done_nonbonus == nonbonus ? 100 : (100 * done_nonbonus) / nonbonus : 100;
    }
    unlock();
}
int hos_ach_notice_next(void) {
    lock();
    if (!live_locked() || !g.notices_on || __atomic_load_n(&g_quiet, __ATOMIC_ACQUIRE)) {
        g.notice_head = g.notice_count = 0;
        unlock();
        return -1;
    }
    if (!g.notice_count) {
        unlock();
        return -1;
    }
    const int idx = g.notice_ring[g.notice_head];
    g.notice_head = (g.notice_head + 1) % NOTICE_MAX;
    g.notice_count--;
    unlock();
    return idx;
}
int hos_ach_notices(int set) {
    lock();
    if (set < 0) {
        const int v = g.notices_on;
        unlock();
        return v;
    }
    if (!live_locked()) {
        const int v = g.notices_on;
        unlock();
        return v;
    }
    const int on = set ? 1 : 0;
    if (on != g.notices_on) {
        g.notices_on = on;
        if (!on) g.notice_head = g.notice_count = 0;
        mark_dirty_locked(1);
    }
    unlock();
    return on;
}

#ifdef _WIN32
__declspec(dllexport)
#else
__attribute__((visibility("default")))
#endif
int wonder_ach_ui(int action, void *data, unsigned size) {
    if (action == HOS_ACH_UI_TOTALS) {
        if (!data || size != sizeof(HosAchTotals)) return 0;
        hos_ach_totals((HosAchTotals *)data);
        return 1;
    }
    if (action == HOS_ACH_UI_ITEM) {
        if (!data || size != sizeof(HosAchItem)) return 0;
        return hos_ach_item((HosAchItem *)data);
    }
    if (action == HOS_ACH_UI_NOTICE_NEXT) return hos_ach_notice_next();
    if (action == HOS_ACH_UI_NOTICES) {
        if (!data || size != sizeof(int)) return 0;
        int *v = (int *)data;
        *v = hos_ach_notices(*v);
        return *v;
    }
    return 0;
}
