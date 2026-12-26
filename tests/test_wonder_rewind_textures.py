"""An online session goes back a tick: the renderer hears the opposite of what the undone ticks told it of textures and
samplers (host/nvn_native.c, reg_rewind). The real code beside a renderer that keeps what it was told; no game data."""
import argparse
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
typedef int SRWLOCK;
#define SRWLOCK_INIT 0
#define AcquireSRWLockExclusive(l) (void)(l)
#define ReleaseSRWLockExclusive(l) (void)(l)
#define AcquireSRWLockShared(l) (void)(l)
#define ReleaseSRWLockShared(l) (void)(l)
typedef struct { uint64_t gpu, serial; } nvn_tex;
typedef struct { uint8_t level; } nvn_view;
typedef struct { float lod; } nvn_samp_par;
typedef struct { uint32_t magic; nvn_samp_par p; } nvn_samp;
#define hos_xcalloc(n, size, what) calloc(n, size)
#define hos_guest_range(at, size) ((void *)(uintptr_t)(at))
static int hos_rewind_on = 1, told;
#define VBASE 0x10000000000ull
enum { IDS = 64, SERIALS = 1 << 16 };
static struct { uint64_t tex; int level; float lod; } slot[IDS];   /* what the renderer has */
static int alive[SERIALS];
static void live_put(const nvn_tex *t);
static void live_del(const nvn_tex *t);
static void rx_nvn_texture_created(const nvn_tex *t) { alive[t->serial] += t->gpu < VBASE; }
static void rx_nvn_texture_released(const nvn_tex *t) { alive[t->serial] -= t->gpu < VBASE; }
static void rx_nvn_register_texture(int id, const nvn_tex *t, const nvn_view *v) { told++, slot[id].tex = t->serial, slot[id].level = v ? v->level : -1; }
static void rx_nvn_register_sampler(int id, const nvn_samp_par *p) { told++, slot[id].lod = p->lod; }
'''
MAIN = r'''
static void live_put(const nvn_tex *t) { (void)t; }
static void live_del(const nvn_tex *t) { (void)t; }
static nvn_tex have[IDS];
static uint64_t serial;
static void step(int many) {   /* a tick of the game */
    while (many--) {
        const int id = rand() % IDS;
        if (rand() % 4) {
            if (have[id].serial) reg_life(REG_GONE, &have[id]), rx_nvn_texture_released(&have[id]);
            have[id].serial = ++serial, have[id].gpu = ((uint64_t)id << 12) + (id % 3 ? 0 : VBASE);
            assert(serial < SERIALS);
            reg_life(REG_MADE, &have[id]), rx_nvn_texture_created(&have[id]);
            nvn_view v = {(uint8_t)rand()};
            const uint64_t view = rand() % 2 ? (uint64_t)(uintptr_t)&v : 0;
            reg_set(0, id, (uint64_t)(uintptr_t)&have[id], view), rx_nvn_register_texture(id, &have[id], view ? &v : NULL);
        } else {
            nvn_samp s = {1, {(float)rand()}};
            reg_set(1, id, (uint64_t)(uintptr_t)&s, 0), rx_nvn_register_sampler(id, &s.p);
        }
    }
}
int main(void) {
    static struct { char slot[sizeof slot], have[sizeof have]; int alive[SERIALS]; } was[8];
    reg_pool(0, IDS), reg_pool(1, IDS);
    /* own_copy: all of both arrays and nothing beside them; an array grown, the old one is no longer claimed */
    for (int i = 0; i < 2; i++) {
        const char *a = (const char *)reg_now[i], *end = a + IDS * sizeof(reg_was);
        assert(hos_nvn_own_copy(a, 1) && hos_nvn_own_copy(end - 8, 8) && hos_nvn_own_copy(a, IDS * sizeof(reg_was)));
        assert(!hos_nvn_own_copy(end - 7, 8) && !hos_nvn_own_copy(end, 1) && !hos_nvn_own_copy(a - 1, 1) && !hos_nvn_own_copy(a, SIZE_MAX));
    }
    {
        int local = 0;
        assert(!hos_nvn_own_copy(&local, sizeof local) && !hos_nvn_own_copy(NULL, 1));
        const void *old = reg_now[0];
        reg_pool(0, IDS * 1000);   /* (too big to stay where it was) */
        assert(old != reg_now[0] && !hos_nvn_own_copy(old, 1) && hos_nvn_own_copy(reg_now[0] + IDS * 1000 - 1, sizeof(reg_was)));
    }
    step(IDS * 40);   /* (every slot had something, which is what there is to go back to) */
    uint32_t tick = 100;
    for (int round = 0; round < 60; round++) {
        const uint32_t from = tick;
        for (int k = 0; k < 8; k++, tick++) {
            reg_rewind(tick, 0);
            memcpy(was[k].slot, slot, sizeof slot), memcpy(was[k].have, have, sizeof have), memcpy(was[k].alive, alive, sizeof alive);
            step(rand() % 20);
        }
        const int k = rand() % 8;
        told = 0;
        reg_rewind(from + (uint32_t)k, 1);
        memcpy(have, was[k].have, sizeof have);
        assert(!memcmp(slot, was[k].slot, sizeof slot) && !memcmp(alive, was[k].alive, sizeof alive));
        assert(told <= 2 * IDS);   /* (each once) */
        tick = from + (uint32_t)k + 1;
        step(5);
    }
    /* a load: more than there is room for. The newest of it is undone, and nothing is touched that is not there */
    reg_rewind(tick, 0);
    have[0].gpu = 0x1000;
    for (int i = 0; i < REG_NOTES + 500; i++) reg_life(REG_MADE, &have[0]);
    alive[have[0].serial] = REG_NOTES + 500;
    reg_rewind(tick, 1);
    assert(alive[have[0].serial] == 500);
    /* a session that never undoes anything, and a game alone, keep nothing */
    hos_rewind_on = 0;
    const uint64_t n = reg_noted;
    step(50);
    assert(reg_noted == n);
    puts("PASS: the renderer's textures and samplers are those of the tick gone back to");
    return 0;
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="clang")
    args = parser.parse_args()
    source = (ROOT / "host" / "nvn_native.c").read_text(encoding="utf-8")
    start = source.index("typedef struct { nvn_tex t; nvn_view v; nvn_samp_par p; uint8_t ok, has_view; } reg_was;")
    code = source[start:source.index("/* ---- descriptor pools ---- */", start)]
    cc = shutil.which(args.cc)
    if not cc:
        raise SystemExit("no C compiler %r (pass --cc)" % args.cc)
    with tempfile.TemporaryDirectory(prefix="rewind-textures-") as temp:
        c, exe = Path(temp) / "t.c", Path(temp) / "t.exe"
        c.write_text(HOST + code + MAIN, encoding="utf-8")
        subprocess.run([cc, "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", str(c), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
