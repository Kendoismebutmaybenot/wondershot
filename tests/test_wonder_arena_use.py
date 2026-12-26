"""Wonder's scene arena's live textures (host/nvn_native.c): kept in order as they come and go (HOS_ARENA_SORTED, on by
default), the union and its peak are those of the sort it replaces (HOS_ARENA_SORTED=0) and of a count granule by granule.
The real code, random textures made, made again over themselves and finalized. No game data. --times: how long one takes."""
import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cc", "{cc}"]
ROOT = Path(__file__).resolve().parents[1]

HOST = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>
typedef struct { uint64_t gpu, size; uint32_t flags; } nvn_pool;
typedef struct { const nvn_pool *pool; int64_t off; struct { uint64_t size; } L; struct { uint32_t width, height, format; } d; uint64_t gpu; } nvn_tex;
#define NVN_MEMORY_POOL_FLAGS_VIRTUAL 1
#define hos_log(...) ((void)0)
static uint64_t wonder_arena_seam, wonder_arena_vgpu = 0x1000, wonder_arena_vsize = 1ull << 30;
'''
MAIN = r'''
enum { TEX = 6000, GRANULES = 1 << 12 };
static nvn_pool pool = {0x1000, 1ull << 30, NVN_MEMORY_POOL_FLAGS_VIRTUAL};
static nvn_tex tex[TEX];
static uint64_t counted[TEX][2];   /* the ranges counted: the first WONDER_ARENA_LIVE that fit */
static int in[TEX], n_in;
static uint64_t by_granules(void) {
    static uint8_t used[GRANULES];
    memset(used, 0, sizeof used);
    for (int i = 0; i < TEX; i++)
        if (in[i]) memset(used + counted[i][0], 1, counted[i][1] - counted[i][0]);
    uint64_t total = 0;
    for (int i = 0; i < GRANULES; i++) total += used[i];
    return total;
}
static int times(void) {
    LARGE_INTEGER f, a, b;
    QueryPerformanceFrequency(&f);
    static const int many[] = {250, 1000, 3000};
    for (int m = 0; m < 3; m++) {
        for (int i = 0; i < TEX; i++) wonder_arena_use_del(&tex[i]);
        for (int i = 0; i < many[m]; i++)
            tex[i].pool = &pool, tex[i].off = rand() * 64ll, tex[i].L.size = 1 + rand(), wonder_arena_use_add(&tex[i]);
        QueryPerformanceCounter(&a);
        for (int k = 0; k < 2000; k++) {   /* one finalized, made again elsewhere: the peak is worked out each time */
            nvn_tex *t = &tex[rand() % many[m]];
            wonder_arena_use_del(t);
            t->off = rand() * 64ll;
            wonder_arena_peak = 0;
            wonder_arena_use_add(t);
        }
        QueryPerformanceCounter(&b);
        printf("  %4d live: %.2f us a texture made again\n", many[m], (double)(b.QuadPart - a.QuadPart) * 1e6 / (double)f.QuadPart / 2000);
    }
    return 0;
}
int main(int argc, char **argv) {
    (void)argv;
    if (argc > 1) return times();
    uint64_t peak = 0, peak_n = 0;
    for (int run = 0; run < 3; run++) {
        const int ids = run == 2 ? TEX : run ? 400 : 12;   /* (the last: more than the list holds) */
        for (int step = 0; step < (run == 2 ? 30000 : 20000); step++) {
            const int i = rand() % ids;
            if (rand() % (run == 2 ? 20 : 3)) {
                tex[i].pool = &pool, tex[i].off = rand() % (GRANULES - 64), tex[i].L.size = rand() % (rand() % 8 ? 64 : 1);
                if (rand() % 8 == 0) tex[i].off = 100;   /* (one start for many) */
                wonder_arena_use_add(&tex[i]);
                n_in -= in[i], in[i] = 0;
                if (n_in < WONDER_ARENA_LIVE) in[i] = 1, n_in++, counted[i][0] = (uint64_t)tex[i].off, counted[i][1] = counted[i][0] + tex[i].L.size;
            } else if (tex[i].pool) {
                wonder_arena_use_del(&tex[i]);
                n_in -= in[i], in[i] = 0;
                continue;
            } else continue;
            assert(wonder_arena_live_n == n_in);
            if (run < 2 || step % 64 == 0) assert(wonder_arena_union_locked() == by_granules());
            if (run < 2) {   /* the peak, as the sum lets it be worked out: the union at the makes */
                const uint64_t u = by_granules();
                if (u > peak) peak = u, peak_n = (uint64_t)n_in;
                assert(wonder_arena_peak == peak && wonder_arena_peak_n == peak_n);
                if (rand() % 500 == 0) {
                    uint64_t n;
                    assert(hos_wonder_arena_take_peak(&n) == peak && n == peak_n);
                    peak = 0, peak_n = 0;
                }
            }
        }
    }
    printf("union and peak as counted (sorted list: %d)\n", wonder_arena_sorted());
    return 0;
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="clang")
    parser.add_argument("--times", action="store_true")
    args = parser.parse_args()
    source = (ROOT / "host" / "nvn_native.c").read_text(encoding="utf-8")
    start = source.index("#define WONDER_ARENA_LIVE 4096")
    code = source[start:source.index("NV(nvnTextureInitialize) {", start)]
    cc = shutil.which(args.cc)
    if not cc:
        raise SystemExit("no C compiler %r (pass --cc)" % args.cc)
    with tempfile.TemporaryDirectory(prefix="arena-use-") as temp:
        c, exe = Path(temp) / "t.c", Path(temp) / "t.exe"
        c.write_text(HOST + code + MAIN, encoding="utf-8")
        posix = [] if os.name == "nt" else ["-Wno-error", "-I", str(ROOT / "host" / "posix"), str(ROOT / "host" / "posix" / "win32_posix.c"), "-pthread", "-ldl", "-lm"]
        subprocess.run([cc, "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", str(c), "-o", str(exe)] + posix, check=True)
        for way in ("1", "0"):
            env = dict(os.environ, HOS_ARENA_SORTED=way)
            if args.times:
                print("HOS_ARENA_SORTED=%s" % way, flush=True)
            subprocess.run([str(exe)] + (["times"] if args.times else []), check=True, env=env)


if __name__ == "__main__":
    main()
