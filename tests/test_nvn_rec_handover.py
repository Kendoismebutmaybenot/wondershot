"""A large finished NVN recording becomes its handle in place (#4279, host/nvn_native.c rec_hand_over): its bytes and prefix
as a copy's, the command buffer on a fresh block, a small one left to be copied, and always copied in an online session
(hos_rewind_on) or with HOS_NVN_REC_HANDOVER=0.

    python -I -B tests/test_nvn_rec_handover.py [--cc clang]
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "{cc}"]

HARNESS = r'''
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { printf("FAIL line %%d: %%s\n", __LINE__, #x); return 1; } } while (0)
typedef long long LONG64;
#define InterlockedAdd64(p, v) (*(p) += (v))
#define InterlockedIncrement64(p) (++*(p))
#define InterlockedDecrement64(p) (--*(p))
#define OP_RESERVE 64
#define POOL_MAX 26
#define COPY_MAGIC 0x59504f43444d43ull
#define SEG_PFX 32
typedef struct { uint8_t *seg, *cur, *end; } cmd_rec;
typedef struct { uint64_t magic, bytes, cls, queued; } copy_prefix;
static LONG64 seg_bytes, seg_count, copy_bytes;
static int hos_rewind_on, enabled = 1;
static int env_on_or(const char *n, int d) { (void)n; (void)d; return enabled; }
static int pool_off(void) { return 0; }
static unsigned pool_class(size_t n) { unsigned c = 0; while (((size_t)1 << c) < n) c++; return c; }
static void *pool_get(size_t n, unsigned *cls, const char *what) { (void)what; *cls = pool_class(n); return malloc((size_t)1 << *cls); }
static void pool_put(void *b, unsigned cls) { (void)cls; free(b); }
%s
int main(void) {
    cmd_rec r = {0, 0, 0};
    cmd_reserve_rec(&r, 8);
    CHECK(seg_cap(&r) == 65536 && r.seg == seg_block(&r) + SEG_PFX);
    memset(r.cur, 0x5a, 1000), r.cur += 1000;
    CHECK(!rec_hand_over(&r));   /* (small: copied) */
    cmd_reserve_rec(&r, 100000);   /* (grows: the bytes so far kept) */
    CHECK(seg_cap(&r) == 131072 && r.cur - r.seg == 1000 && r.seg[999] == 0x5a);
    memset(r.cur, 0x6b, 100000), r.cur += 100000;
    hos_rewind_on = 1;
    CHECK(!rec_hand_over(&r));
    hos_rewind_on = 0;
    uint8_t *seg = r.seg;
    uint8_t *copy = rec_hand_over(&r);
    CHECK(copy == seg && copy[999] == 0x5a && copy[100999] == 0x6b);
    const copy_prefix *pre = (const copy_prefix *)copy - 1;
    CHECK(pre->magic == COPY_MAGIC && pre->bytes == SEG_PFX + 101000 && pre->cls == 17 && !pre->queued);
    CHECK(r.seg != seg && r.cur == r.seg && seg_cap(&r) == 131072);
    CHECK(seg_count == 1 && seg_bytes == 131072 && copy_bytes == (LONG64)pre->bytes);
    pool_put((void *)pre, (unsigned)pre->cls);
    pool_put(seg_block(&r), pool_class(seg_cap(&r)));
    puts("PASS: NVN recording handover");
    return 0;
}
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default="clang")
    args = ap.parse_args()
    source = (ROOT / "host" / "nvn_native.c").read_text(encoding="utf-8")
    parts = [block(source, "static uint8_t *seg_block(const cmd_rec *r) {"),
             block(source, "static size_t seg_cap(const cmd_rec *r) {"),
             block(source, "static void cmd_reserve_rec(cmd_rec *o, size_t need) {"),
             block(source, "static uint8_t *rec_hand_over(cmd_rec *r) {")]
    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp) / "t.c"
        c.write_text(HARNESS % "\n".join(parts), encoding="utf-8")
        exe = Path(tmp) / "t.exe"
        subprocess.run([args.cc, "-std=gnu11", "-O1", "-o", str(exe), str(c)], check=True)
        return subprocess.run([str(exe)]).returncode


if __name__ == "__main__":
    sys.exit(main())
