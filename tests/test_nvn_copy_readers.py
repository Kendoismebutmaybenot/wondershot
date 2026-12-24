"""A recording copy stays allocated while a thread is still reading it.

The crash this guards ("corrupt recording at submit"): the game added a recording's control memory again while another
thread was between its check of the handle and its last read of the copy (a submit, or CallCommands copying it into the
caller). The next walk of the dead copies freed it at once and the pool handed the block to another recording.

The real functions of host/nvn_native.c are compiled with stand-ins around them. The race is made deterministic: the
release and the walk run from inside the reader, right after its check. With the old source the copy is freed there.

python -I -B tests/test_nvn_copy_readers.py [--cc clang] [--source host/nvn_native.c]
"""
import argparse
import importlib.util
from pathlib import Path
import shutil
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cc", "clang"]

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="clang")
    parser.add_argument("--source", default=str(ROOT / "host" / "nvn_native.c"), type=Path)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("null_pool_fixture", ROOT / "tests/test_nvn_null_pool.py")
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    block = helpers.block
    nvn = args.source.resolve().read_text(encoding="utf-8")

    start = nvn.index("#define COPY_MAGIC")
    decls = nvn[start:nvn.index("static uint64_t *live_handles;", start)]
    start = nvn.index("static uint64_t dead_first")
    readers = nvn[start:nvn.index("static void free_dead_copies(void)", start)]   # (empty of readers in the old source)
    # (Wondershot: a session that goes back a tick; an older source has none of it, and the last part below fails on it)
    start = nvn.find("static void copy_let_go(")
    rewind = nvn[start:nvn.index("static void release_copies(")] if start >= 0 else ""
    pieces = [decls, readers,
              block(nvn, "static void free_dead_copies(void)"),
              block(nvn, "static void dead_copy_add("),
              rewind + block(nvn, "static void release_copies("),
              block(nvn, "static void check_handle("),
              block(nvn, "static void inline_recording("),
              block(nvn, "NV(nvnQueueSubmitCommands)")]

    fixture = r'''#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef long LONG;
typedef long long LONG64;
typedef int SRWLOCK;
typedef int CRITICAL_SECTION;
#define SRWLOCK_INIT 0
static void AcquireSRWLockExclusive(SRWLOCK *l) { (void)l; }
static void ReleaseSRWLockExclusive(SRWLOCK *l) { (void)l; }
static void AcquireSRWLockShared(SRWLOCK *l) { (void)l; }
static void ReleaseSRWLockShared(SRWLOCK *l) { (void)l; }
static void EnterCriticalSection(CRITICAL_SECTION *l) { (void)l; }
static void LeaveCriticalSection(CRITICAL_SECTION *l) { (void)l; }
static LONG InterlockedIncrement(volatile LONG *p) { return ++*p; }
static LONG64 InterlockedAdd64(volatile LONG64 *p, LONG64 v) { return *p += v; }
#define hos_xrealloc(p, n, w) realloc(p, n)

typedef struct { uint64_t x[32]; } Ctx;
typedef struct { uint64_t submits; } nvn_queue;
typedef struct { uint64_t cmd_used, hw_used, last_rec; } nvn_cmd;
typedef struct { uint8_t *cur; } cmd_rec;
#define NV(name) static void n_##name(Ctx *c, void *u_)
#define I(i) ((int)c->x[i])
#define P(i) ((void *)(uintptr_t)c->x[i])
#define PN(i, n) ((const void *)(uintptr_t)c->x[i])

typedef struct rec_node { uint64_t ctl; uint8_t *copy; struct rec_node *next; int marked; uint32_t made, gone; } rec_node;
#define REC_BUCKETS 16u
static rec_node **rec_buckets;
static size_t ncopies;
static unsigned rec_shift = 16;
static unsigned rec_bucket(uint64_t ctl) { return (unsigned)(ctl >> rec_shift) % REC_BUCKETS; }
static SRWLOCK copy_lock;
static volatile LONG64 copy_bytes;

static uint64_t pushed, replayed;
static uint64_t rx_nvn_pushed(void) { return pushed; }
static uint64_t rx_nvn_replayed(void) { return replayed; }
static void rx_nvn_submit_q(const uint64_t *h, int n, uint64_t q) { (void)h, (void)n, (void)q; pushed++; }
static void rx_nvn_submit(const uint64_t *h, int n) { (void)h, (void)n; pushed++; }
typedef struct { int n; uint64_t h[64]; } held_submit;
static held_submit held[256];
static volatile LONG nheld;
static CRITICAL_SECTION held_cs;
static int hold_on;
static void held_init(void) {}
static uint64_t held_count(void) { return (uint64_t)nheld; }

static int hos_rewind_on;
static void reg_rewind(uint32_t tick, int back) { (void)tick, (void)back; }
static uint64_t live;
static int live_handle_seen(uint64_t h) { return live == h; }
static int live_handle_has(uint64_t h) { return live == h; }
static void live_handle_remove(uint64_t h) { if (live == h) live = 0; }
static int frees;
static void pool_put(void *b, unsigned cls) { (void)b, (void)cls; frees++; }
static void die(const char *fmt, ...) { (void)fmt; puts("FAIL: died"); exit(1); }
static void hos_log(const char *fmt, ...) { (void)fmt; }
static void hos_renderer_wait(void) {}
static int hos_vcore_away(void) { return 0; }
static void hos_vcore_back(void) {}
static void cmd_reserve_rec(cmd_rec *r, size_t n) { (void)r, (void)n; }
static uint8_t out[256];
static cmd_rec rec = {out};
static cmd_rec *cmd_host(nvn_cmd *o) { (void)o; return &rec; }
static void release_copies(uint64_t lo, uint64_t hi);
static void check_handle(uint64_t h);
static void (*after_check)(void);
static void checked(uint64_t h);
static void resolve_deferred(uint8_t *p) { (void)p; if (after_check) after_check(); }
''' + "\n".join(pieces[:5]) + "\n" + pieces[5].replace("static void check_handle(", "static void check_handle_real(") + r'''
static void check_handle(uint64_t h) { check_handle_real(h); checked(h); }
static int in_call;
static void checked(uint64_t h) { (void)h; if (in_call && after_check) after_check(); }
''' + pieces[6] + "\n" + pieces[7] + r'''
static uint64_t make_copy(void) {
    static uint8_t block[2][sizeof(copy_prefix) + 64];
    static int k;
    copy_prefix *pre = (copy_prefix *)block[k++ % 2];
    memset(pre, 0, sizeof block[0]);
    pre->magic = COPY_MAGIC;
    pre->bytes = sizeof *pre + 32;
    rec_node *n = (rec_node *)calloc(1, sizeof *n);
    n->ctl = 0x10000;
    n->copy = (uint8_t *)(pre + 1);
    if (!rec_buckets) rec_buckets = (rec_node **)calloc(REC_BUCKETS, sizeof *rec_buckets);
    n->next = rec_buckets[rec_bucket(n->ctl)];
    rec_buckets[rec_bucket(n->ctl)] = n;
    return live = (uint64_t)(uintptr_t)n->copy;
}
/* the game adds the control memory again, and another thread's walk follows */
static void release_and_walk(void) {
    after_check = NULL;
    release_copies(0x10000, 0x20000);
    free_dead_copies();
}
static int failed;
static void expect(int ok, const char *what) {
    if (!ok) printf("FAIL: %s (%d copies freed)\n", what, frees), failed = 1;
}
int main(void) {
    Ctx c;
    nvn_queue q = {0};
    nvn_cmd cmd = {0};

    uint64_t h = make_copy();
    memset(&c, 0, sizeof c);
    c.x[0] = (uint64_t)(uintptr_t)&q, c.x[1] = 1, c.x[2] = (uint64_t)(uintptr_t)&h;
    after_check = release_and_walk;
    pushed = replayed = 5;
    n_nvnQueueSubmitCommands(&c, NULL);
    expect(frees == 0, "a copy released during its submit was let go before the push");
    free_dead_copies();
    expect(frees == 0, "it was let go while its push waits for the replay");
    replayed = pushed;
    free_dead_copies();
    expect(frees == 1, "it was not let go once the replay passed the push");

    frees = 0;
    h = make_copy();
    in_call = 1;
    after_check = release_and_walk;
    inline_recording(&cmd, h);
    expect(frees == 0, "a called copy was let go between its check and its copy into the caller");
    free_dead_copies();
    expect(frees == 1, "it was not let go after the call");

    /* a tick that is undone made a recording again: the one it let go is called once more, and let go once more */
    hos_rewind_on = 1;
    frees = 0;
    h = make_copy();
    in_call = 0;
    hos_nvn_rewind(7, 0, 0);
    release_copies(0x10000, 0x20000);
    hos_nvn_rewind(8, 0, 0);
    hos_nvn_rewind(7, 0, 1);
    check_handle(h);
    expect(rec_buckets[rec_bucket(0x10000)] != NULL, "a recording let go in a tick that was undone is not the game's again");
    release_copies(0x10000, 0x20000);
    hos_nvn_rewind(8, 7, 0);
    free_dead_copies();
    expect(frees == 0 && live == h, "a recording was let go for good while its tick could be undone");
    hos_nvn_rewind(9, 8, 0);
    free_dead_copies();
    expect(frees == 1 && !live, "it was not let go once nothing could go back before that");
    /* one that only the undone ticks made and let go */
    h = make_copy();
    rec_buckets[rec_bucket(0x10000)]->made = 9;
    release_copies(0x10000, 0x20000);
    hos_nvn_rewind(9, 0, 1);
    expect(!live && !rec_buckets[rec_bucket(0x10000)], "a recording made and let go in undone ticks was kept");

    if (!failed) puts("PASS: a recording copy is kept while a submit or a call reads it, then let go");
    return failed;
}
'''

    cc = shutil.which(args.cc)
    if not cc:
        raise SystemExit("test_nvn_copy_readers: no C compiler %r (pass --cc)" % args.cc)
    with tempfile.TemporaryDirectory(prefix="nvn-readers-") as temp:
        d = Path(temp)
        (d / "fixture.c").write_text(fixture, encoding="utf-8")
        exe = d / "fixture.exe"
        subprocess.run([cc, "-std=c11", "-O1", "-fno-strict-aliasing", "-w", str(d / "fixture.c"), "-o", str(exe)],
                       check=True)
        result = subprocess.run([str(exe)], capture_output=True, text=True)
        print(result.stdout, end="")
        if result.returncode:
            raise SystemExit("test_nvn_copy_readers: failed (exit %d)" % result.returncode)


if __name__ == "__main__":
    main()
