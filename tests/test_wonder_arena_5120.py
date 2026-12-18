"""The real-source scene-arena preflight for the explicit 5120 x 2160 startup picture (host/hos_main.c).

No game or GPU: compiles the host arena hooks with CPU stubs and checks:
  - the verified 7-entry preset table's 3840 x 2160 maximum sizes the 416 MiB (0x1a000000) game arena to a
    preflighted 576 MiB (+64 KiB host metadata) region at 32 MiB granularity, before the manager/virtual hook commits it;
  - an explicit 5120 x 2160 own-shape startup grows the arena and reports the arena as made;
  - an allocation refusal, disabled growth, missing virtual/mapping hooks, or wrong virtual size falls back to the old
    4416 x 1864 aspect and releases the pre-reserved region before committing the expanded manager;
  - neighboring outputs, defaults and a large fixed-boot screen never trigger the 5120 growth;
  - Window mode's existing screen/window growth path is unchanged;
  - the CPU graphics heaps for an explicit 5120 x 2160 startup grow through the HeapSizeDB entry and the
    GameGraphicsRoot create wrapper (64 MiB each, keeping the game's 1 MiB parent spare), only once the budget entry
    was grown and the parent heap is the enlarged GameGraphics; missing/refused growth falls back to 4416 x 1864.
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))   # (tests/srccut.py: python -I leaves this folder off the path)
from srccut import block   # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "gcc"]


def arena_fixture():
    host = (ROOT / "host/hos_main.c").read_text(encoding="utf-8")
    pre = host[host.index("static uint64_t wonder_preset_pixels(Ctx *c) {"):host.index("static void wonder_arena_release_reserved(void)")]
    arena = host[host.index("static void wonder_arena_release_reserved(void)"):host.index("/* The dynamic resolution controller multiplies each axis")]
    return r'''
#include <assert.h>
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "host/hos_wide_size.h"

#define SM_CXSCREEN 0
#define SM_CYSCREEN 1
typedef struct { uint64_t x[32]; } Ctx;

static char test_log[16384];
static void hos_log(const char *fmt, ...) {
    va_list a;
    va_start(a, fmt);
    size_t n = strlen(test_log);
    vsnprintf(test_log + n, sizeof test_log - n, fmt, a);
    va_end(a);
}

static int test_screen_w = 3840, test_screen_h = 2160;
static int GetSystemMetrics(int which) { return which ? test_screen_h : test_screen_w; }
static int test_allow_need = 1, test_split = 0;
static int env_on(const char *key) { return !strcmp(key, "HOS_WONDER_ARENA_SPLIT") ? test_split : 0; }
static int env_on_or(const char *key, int otherwise) {
    return !strcmp(key, "HOS_WONDER_ARENA_NEED") ? test_allow_need : otherwise;
}

static const uint32_t test_presets[7][2] = {
    {2560, 1440}, {1920, 1080}, {2048, 1152}, {3840, 2160}, {1280, 720}, {1024, 576}, {3440, 1440},
};
static uint32_t recomp_load32(Ctx *c, uint64_t a) {
    (void)c;
    for (int i = 0; i < 7; i++) {
        if (a == 0x82d6e3f8ULL + 8 * i) return test_presets[i][0];
        if (a == 0x82d6e3fcULL + 8 * i) return test_presets[i][1];
    }
    return 0;
}
static uint64_t recomp_load64(Ctx *c, uint64_t a) { (void)c; uint64_t v = 0; memcpy(&v, (void *)(uintptr_t)a, 8); return v; }
static uint8_t test_mem[4096];
static int hos_guest_range(uint64_t a, uint64_t n) {
    const uint64_t lo = (uint64_t)(uintptr_t)test_mem;
    return a >= lo && n <= sizeof test_mem && a - lo <= sizeof test_mem - n;
}
static void *GP(uint64_t a) { return (void *)(uintptr_t)a; }

static uint64_t test_live_pixels;
static uint64_t hos_wonder_live_pixels(void) { return test_live_pixels; }
int hos_wonder_window_aspect;
static int wonder_full_size;
uint64_t hos_wonder_wide_size;
static double wonder_aspect_req_ratio = 16.0 / 9.0;
static volatile int wonder_aspect_req_window, wonder_live_requested, wonder_aspect_rebuild_ok, wonder_aspect_failed_logged;
static volatile uint64_t wonder_aspect_rebuild_target;
static int commits;
static uint32_t commit_w, commit_h;
static int commit_window;
static void wonder_aspect_commit(uint32_t w, uint32_t h, int window_mode) {
    commits++; commit_w = w; commit_h = h; commit_window = window_mode;
    hos_wonder_wide_size = (uint64_t)h << 32 | w;
    wonder_aspect_req_ratio = (double)w / h;
    wonder_aspect_req_window = window_mode;
}
static int alloc_calls, free_calls, alloc_refuse;
static uint64_t alloc_size, alloc_align, alloc_addr, freed_addr;
static uint64_t hos_region_try_alloc(uint64_t size, uint64_t align) {
    alloc_calls++; alloc_size = size; alloc_align = align;
    if (alloc_refuse) return 0;
    return alloc_addr = 0x6000000000ULL - (uint64_t)alloc_calls * 0x100000000ULL;
}
static void hos_region_free(uint64_t addr) { free_calls++; freed_addr = addr; }

static uint64_t wonder_arena_game, wonder_arena_bytes;
static volatile int wonder_arena_pending;
static int wonder_arena_virtual_done, wonder_arena_expanded;
static uint64_t wonder_arena_host_addr, wonder_arena_host_rest, wonder_arena_host_first;
static int test_prepare_refuse, prepare_calls;
static uint64_t prepare_addr, prepare_rest;
''' + pre + arena + r'''
int hos_wonder_arena_prepare(Ctx *c, uint64_t addr, uint64_t rest) {
    (void)c;
    prepare_calls++; prepare_addr = addr; prepare_rest = rest;
    return !test_prepare_refuse;
}
void hos_wonder_arena_unprepare(Ctx *c) { (void)c; }
static void reset_state(void) {
    test_log[0] = 0;
    test_screen_w = 3840; test_screen_h = 2160;
    test_allow_need = 1; test_split = 0;
    test_live_pixels = 0;
    hos_wonder_window_aspect = 0;
    wonder_full_size = 0;
    hos_wonder_wide_size = 0;
    wonder_aspect_req_ratio = 16.0 / 9.0;
    wonder_aspect_req_window = wonder_live_requested = wonder_aspect_rebuild_ok = wonder_aspect_failed_logged = 0;
    wonder_aspect_rebuild_target = 0;
    commits = 0; commit_w = commit_h = 0; commit_window = -1;
    alloc_calls = free_calls = alloc_refuse = 0;
    alloc_size = alloc_align = alloc_addr = freed_addr = 0;
    wonder_arena_game = wonder_arena_bytes = 0;
    wonder_arena_pending = 0;
    wonder_arena_virtual_done = wonder_arena_expanded = 0;
    wonder_arena_host_addr = wonder_arena_host_rest = wonder_arena_host_first = 0;
    test_prepare_refuse = prepare_calls = 0;
    prepare_addr = prepare_rest = 0;
    wonder_gfx_budget_grown = wonder_gfx_root_grown = wonder_gfx_grow_warned = 0;
    memset(test_mem, 0, sizeof test_mem);
}
static void setup_gfx_name(Ctx *c, uint64_t *parent_out, const char *name, uint64_t parent_size) {
    char *str = (char *)(test_mem + 0x420);
    strcpy(str, name);
    const uint64_t str_addr = (uint64_t)(uintptr_t)str;
    memcpy(test_mem + 0x400, &str_addr, 8);
    const uint64_t parent = (uint64_t)(uintptr_t)(test_mem + 0x500);
    memcpy(test_mem + 0x500 + 0x30, &parent_size, 8);
    c->x[0] = WONDER_GFX_ROOT_BASE;
    c->x[1] = (uint64_t)(uintptr_t)(test_mem + 0x400);
    c->x[2] = parent;
    *parent_out = parent;
}
static uint64_t *setup_gfx_budget(Ctx *c, uint64_t base_value) {
    uint8_t *tab = test_mem + 0x800;
    const uint32_t count = 63;
    memcpy(tab, &count, 4);
    const uint64_t entries_addr = (uint64_t)(uintptr_t)(test_mem + 0x900);
    memcpy(tab + 8, &entries_addr, 8);
    uint64_t *entries = (uint64_t *)(test_mem + 0x900);
    for (int i = 0; i < 63; i++) entries[i] = 0x1000;
    entries[38] = base_value;
    c->x[6] = (uint64_t)(uintptr_t)tab;
    c->x[1] = 38 * 8;
    c->x[2] = 0;
    return entries;
}
static void setup_5120(Ctx *c, uint64_t *cfg, uint64_t game, uint64_t wide) {
    memset(c, 0, sizeof *c);
    memset(cfg, 0, 2 * sizeof *cfg);
    cfg[1] = game;
    c->x[20] = (uint64_t)(uintptr_t)cfg;
    wonder_full_size = 1;
    hos_wonder_wide_size = wide;
    wonder_arena_game = wonder_arena_bytes = 0;
    wonder_arena_pending = 0;
}
int main(void) {
    Ctx c;
    uint64_t cfg[2];
    uint64_t *entries = NULL, parent = 0;
    const uint64_t game = 0x1a000000ULL;   // 416 MiB (the game's shipped scene arena)
    const uint64_t full = 2160ULL << 32 | 5120, old = 1864ULL << 32 | 4416, def = 2160ULL << 32 | 3840;
    const uint64_t big = 0x1d000000ULL;    // 464 MiB rounded to 32 MiB? 416 * (5120*2160/3840*2160) = 554.7 -> 576 MiB

    // 1. Explicit 5120 x 2160 own-shape startup: 576 MiB preflight before the manager commit and split/map.
    reset_state();
    setup_5120(&c, cfg, game, full);
    hos_wonder_arena_size(&c);
    assert(alloc_calls == 1 && alloc_align == 0x10000);
    assert(alloc_size == (576ULL << 20) + 0x10000);   // 576 MiB host region (+64 KiB pool object/builder)
    assert(wonder_arena_pending == 1 && wonder_arena_bytes == (576ULL << 20));
    assert(wonder_arena_host_addr == alloc_addr && wonder_arena_host_first == 0 && wonder_arena_host_rest == (576ULL << 20));
    assert(strstr(test_log, "scene arena preflight:") && strstr(test_log, "576 MB"));
    c.x[20] = game;
    hos_wonder_arena_virtual(&c);
    assert(c.x[20] == (576ULL << 20) && wonder_arena_virtual_done == 1);
    assert(prepare_calls == 1 && prepare_addr == alloc_addr && prepare_rest == (576ULL << 20));
    uint64_t got_game = 0, got_addr = 0, got_rest = 0, got_first = 0;
    assert(hos_wonder_arena_split(&got_game, &got_addr, &got_rest, &got_first) == (576ULL << 20));
    assert(got_game == game && got_addr == alloc_addr && got_rest == (576ULL << 20) && got_first == 0);
    assert(wonder_arena_pending == 0);
    hos_wonder_arena_mapped(1);
    assert(wonder_arena_expanded == 1 && free_calls == 0);
    entries = setup_gfx_budget(&c, WONDER_GFX_HEAP_BASE);
    hos_wonder_graphics_budget(&c);
    setup_gfx_name(&c, &parent, "GameGraphicsRoot", WONDER_GFX_HEAP_BASE + 0x4000000);
    hos_wonder_graphics_root(&c);
    assert(wonder_gfx_budget_grown == 1 && wonder_gfx_root_grown == 1);
    assert(hos_wonder_arena_boot_check() == 0);
    hos_wonder_arena_made(&c);
    assert(wonder_full_size == 1 && hos_wonder_wide_size == full && commits == 0);
    assert(strstr(test_log, "576 MB made") && strstr(test_log, "416 MB physical pool kept"));

    // 2. Forced allocation refusal: fall back to the old 4416 x 1864 aspect before the manager sees 576 MiB.
    reset_state();
    setup_5120(&c, cfg, game, full);
    alloc_refuse = 1;
    hos_wonder_arena_size(&c);
    assert(alloc_calls == 1 && wonder_arena_pending == 0 && wonder_arena_bytes == game);
    assert(wonder_full_size == 0 && hos_wonder_wide_size == old);
    assert(commits == 1 && commit_w == 4416 && commit_h == 1864 && commit_window == 0);
    assert(fabs(wonder_aspect_req_ratio - 4416.0 / 1864.0) < 1e-9);
    assert(wonder_live_requested == 1 && wonder_aspect_rebuild_ok == 0 && wonder_aspect_rebuild_target == 0);
    assert(strstr(test_log, "scene arena preflight refused") && strstr(test_log, "falling back to 4416x1864"));
    c.x[20] = game;
    hos_wonder_arena_virtual(&c);
    assert(c.x[20] == game);   // the manager still gets the game's own size

    // 3. Growth disabled by the existing switch: the same fallback.
    reset_state();
    setup_5120(&c, cfg, game, full);
    test_allow_need = 0;
    hos_wonder_arena_size(&c);
    assert(alloc_calls == 0 && commits == 1 && hos_wonder_wide_size == old && wonder_arena_pending == 0);
    assert(strstr(test_log, "falling back to 4416x1864") && strstr(test_log, "growth disabled"));

    // 4. Missing later hooks do not commit an expanded manager and release the pre-reserved region.
    reset_state();
    setup_5120(&c, cfg, game, full);
    hos_wonder_arena_size(&c);
    c.x[20] = game + 1;   // wrong value at 0x804f43a4
    hos_wonder_arena_virtual(&c);
    assert(c.x[20] == game + 1 && commits == 1 && hos_wonder_wide_size == old && free_calls == 1 && freed_addr == alloc_addr);
    assert(wonder_arena_pending == 0 && wonder_arena_bytes == game && prepare_calls == 0);
    // Host pool initialization refused at the virtual hook: the manager stays at the game's size, the reservation is
    // released, and the explicit startup falls back before rendering.
    reset_state();
    setup_5120(&c, cfg, game, full);
    hos_wonder_arena_size(&c);
    test_prepare_refuse = 1;
    c.x[20] = game;
    hos_wonder_arena_virtual(&c);
    assert(prepare_calls == 1 && prepare_addr == alloc_addr && prepare_rest == (576ULL << 20));
    assert(c.x[20] == game && wonder_arena_pending == 0 && wonder_arena_virtual_done == 0 && wonder_arena_bytes == game);
    assert(free_calls == 1 && freed_addr == alloc_addr);
    assert(wonder_full_size == 0 && hos_wonder_wide_size == old && commits == 1);
    assert(strstr(test_log, "host pool init refused") && strstr(test_log, "falling back to 4416x1864"));
    reset_state();
    setup_5120(&c, cfg, game, full);
    hos_wonder_arena_size(&c);
    c.x[20] = game;
    hos_wonder_arena_virtual(&c);
    // The virtual hook changed x20 but 0x804f43a4/0x804f42f4 might never call split: made without mapping releases/falls back.
    hos_wonder_arena_made(&c);
    assert(commits == 1 && hos_wonder_wide_size == old && free_calls == 1 && wonder_arena_pending == 0);
    assert(strstr(test_log, "mapping did not run") && strstr(test_log, "falling back to 4416x1864"));
    reset_state();
    setup_5120(&c, cfg, game, full);
    hos_wonder_arena_size(&c);
    // Missing virtual hook (0x804f43a4): split refuses with the game's pool still 416 MiB and falls back.
    uint64_t split_game = 0, split_addr = 0, split_rest = 0, split_first = 0;
    assert(hos_wonder_arena_split(&split_game, &split_addr, &split_rest, &split_first) == 0);
    assert(commits == 1 && hos_wonder_wide_size == old && free_calls == 1 && wonder_arena_bytes == game);
    assert(strstr(test_log, "virtual hook did not run") && strstr(test_log, "falling back to 4416x1864"));
    // Boot check catches hooks that never ran before any first present expansion.
    reset_state();
    wonder_full_size = 1; hos_wonder_wide_size = full; wonder_arena_game = 0;
    assert(hos_wonder_arena_boot_check() == 1);
    assert(commits == 1 && hos_wonder_wide_size == old && strstr(test_log, "hooks did not run"));
    reset_state();
    wonder_full_size = 1; hos_wonder_wide_size = full; wonder_arena_game = game; wonder_arena_expanded = 0;
    assert(hos_wonder_arena_boot_check() == 1 && commits == 1 && hos_wonder_wide_size == old);
    // Boot check also catches graphics growth that did not happen before first present.
    reset_state();
    wonder_full_size = 1; hos_wonder_wide_size = full; wonder_arena_game = game; wonder_arena_expanded = 1;
    wonder_gfx_budget_grown = 1; wonder_gfx_root_grown = 0;
    assert(hos_wonder_arena_boot_check() == 1 && commits == 1 && hos_wonder_wide_size == old);
    assert(strstr(test_log, "graphics heap growth did not run"));
    reset_state();
    wonder_full_size = 1; hos_wonder_wide_size = full; wonder_arena_game = game; wonder_arena_expanded = 1;
    wonder_gfx_budget_grown = 0; wonder_gfx_root_grown = 1;
    assert(hos_wonder_arena_boot_check() == 1 && commits == 1 && hos_wonder_wide_size == old);

    // 5. Neighboring modes, defaults and large screens of a fixed non-5120 boot do not grow.
    reset_state();
    setup_5120(&c, cfg, game, def);
    hos_wonder_arena_size(&c);
    assert(alloc_calls == 0 && wonder_arena_bytes == game && commits == 0 && hos_wonder_wide_size == def);
    reset_state();
    setup_5120(&c, cfg, game, old);
    hos_wonder_arena_size(&c);
    assert(alloc_calls == 0 && wonder_arena_bytes == game && commits == 0 && hos_wonder_wide_size == old);
    reset_state();
    setup_5120(&c, cfg, game, def);
    test_screen_w = 5120; test_screen_h = 2880;   // a fixed boot does not follow the monitor's larger size
    hos_wonder_arena_size(&c);
    assert(alloc_calls == 0 && wonder_arena_bytes == game);
    // No hooks in the image is checked at boot in wonder_wide_init (test_wonder_output); nothing to grow here either.

    // 6. Window mode's existing screen/window arena growth still works and is not the 5120 explicit path.
    reset_state();
    setup_5120(&c, cfg, game, 1440ULL << 32 | 2560);
    wonder_full_size = 0;
    hos_wonder_window_aspect = 1;
    test_live_pixels = full;
    hos_wonder_arena_size(&c);
    assert(alloc_calls == 1 && wonder_arena_pending == 1 && wonder_arena_bytes == (576ULL << 20));
    assert(commits == 0);
    c.x[20] = game;
    hos_wonder_arena_virtual(&c);
    assert(c.x[20] == (576ULL << 20));
    assert(wonder_arena_pixels(&c) == 8294400ULL * (576ULL << 20) / game);

    // 7. The CPU graphics heaps: the GameGraphics HeapSizeDB entry and GameGraphicsRoot grow by 64 MiB, only for 5120.
    reset_state();
    setup_5120(&c, cfg, game, full);
    entries = setup_gfx_budget(&c, WONDER_GFX_HEAP_BASE);
    hos_wonder_graphics_budget(&c);
    assert(entries[38] == WONDER_GFX_HEAP_BASE + 0x4000000);
    assert(entries[37] == 0x1000 && entries[39] == 0x1000);
    assert(wonder_gfx_budget_grown == 1);
    assert(strstr(test_log, "graphics heap budget") && strstr(test_log, "188 MB"));
    // Repeated/live calls do not grow the budget again (not even if a new table still holds the old value).
    const uint64_t grown_budget = entries[38];
    hos_wonder_graphics_budget(&c);
    assert(entries[38] == grown_budget);
    entries[38] = WONDER_GFX_HEAP_BASE;
    hos_wonder_graphics_budget(&c);
    assert(entries[38] == WONDER_GFX_HEAP_BASE);
    entries[38] = grown_budget;
    setup_gfx_name(&c, &parent, "GameGraphicsRoot", WONDER_GFX_HEAP_BASE + 0x4000000);
    hos_wonder_graphics_root(&c);
    assert(c.x[0] == WONDER_GFX_ROOT_BASE + 0x4000000);
    assert(wonder_full_size == 1 && commits == 0);
    assert(strstr(test_log, "graphics scene heap") && strstr(test_log, "187 MB"));
    // A live repeat visit does not expand beyond the boot heap budget again.
    setup_gfx_name(&c, &parent, "GameGraphicsRoot", WONDER_GFX_HEAP_BASE + 0x4000000);
    hos_wonder_graphics_root(&c);
    assert(c.x[0] == WONDER_GFX_ROOT_BASE && wonder_full_size == 1 && commits == 0);
    // A second visit with the game's other heap name or size is left alone.
    setup_gfx_name(&c, &parent, "GameGraphics", WONDER_GFX_HEAP_BASE + 0x4000000);
    uint64_t other = c.x[0];
    hos_wonder_graphics_root(&c);
    assert(c.x[0] == other);

    // Only the GameGraphics slot (index 38) is patched; a 124 MiB value in any other slot is left alone.
    reset_state();
    setup_5120(&c, cfg, game, full);
    entries = setup_gfx_budget(&c, 0x1000);
    entries[0] = WONDER_GFX_HEAP_BASE;
    c.x[1] = 0; c.x[2] = 0;
    hos_wonder_graphics_budget(&c);
    assert(entries[0] == WONDER_GFX_HEAP_BASE && wonder_gfx_budget_grown == 0);
    entries[0] = 0x1000;
    entries[37] = WONDER_GFX_HEAP_BASE;
    c.x[1] = 37 * 8; c.x[2] = 0;
    hos_wonder_graphics_budget(&c);
    assert(entries[37] == WONDER_GFX_HEAP_BASE && wonder_gfx_budget_grown == 0);
    entries[37] = 0x1000;
    entries[38] = WONDER_GFX_HEAP_BASE;
    c.x[1] = 39 * 8; c.x[2] = 0;
    hos_wonder_graphics_budget(&c);
    assert(entries[38] == WONDER_GFX_HEAP_BASE && wonder_gfx_budget_grown == 0);

    // Non-5120: neither the budget entry nor the root size changes.
    reset_state();
    setup_5120(&c, cfg, game, def);
    wonder_full_size = 0;
    entries = setup_gfx_budget(&c, WONDER_GFX_HEAP_BASE);
    hos_wonder_graphics_budget(&c);
    assert(entries[38] == WONDER_GFX_HEAP_BASE && wonder_gfx_budget_grown == 0);
    setup_gfx_name(&c, &parent, "GameGraphicsRoot", WONDER_GFX_HEAP_BASE);
    hos_wonder_graphics_root(&c);
    assert(c.x[0] == WONDER_GFX_ROOT_BASE && commits == 0 && wonder_full_size == 0);

    // 8. Graphics-heap growth refused or unprepared: fall back to the capped aspect before any render; root stays its old size.
    reset_state();
    setup_5120(&c, cfg, game, full);
    (void)setup_gfx_budget(&c, WONDER_GFX_HEAP_BASE);   // (the budget hook was not run: budget_grown == 0)
    setup_gfx_name(&c, &parent, "GameGraphicsRoot", WONDER_GFX_HEAP_BASE + 0x4000000);
    hos_wonder_graphics_root(&c);
    assert(c.x[0] == WONDER_GFX_ROOT_BASE);
    assert(wonder_full_size == 0 && hos_wonder_wide_size == old && commits == 1 && commit_w == 4416 && commit_h == 1864);
    assert(strstr(test_log, "graphics heap growth unavailable") && strstr(test_log, "falling back to 4416x1864"));
    // Budget grew, but GameGraphics itself did not (parent still 124 MB): the same fallback, root kept at 123 MB.
    reset_state();
    setup_5120(&c, cfg, game, full);
    entries = setup_gfx_budget(&c, WONDER_GFX_HEAP_BASE);
    hos_wonder_graphics_budget(&c);
    assert(entries[38] == WONDER_GFX_HEAP_BASE + 0x4000000);
    setup_gfx_name(&c, &parent, "GameGraphicsRoot", WONDER_GFX_HEAP_BASE);
    hos_wonder_graphics_root(&c);
    assert(c.x[0] == WONDER_GFX_ROOT_BASE);
    assert(wonder_full_size == 0 && hos_wonder_wide_size == old && commits == 1);
    assert(strstr(test_log, "the GameGraphics heap 124 MB") && strstr(test_log, "falling back to 4416x1864"));
    // A mismatched GameGraphicsRoot size falls back even after the budget entry grew.
    reset_state();
    setup_5120(&c, cfg, game, full);
    entries = setup_gfx_budget(&c, WONDER_GFX_HEAP_BASE);
    hos_wonder_graphics_budget(&c);
    assert(wonder_gfx_budget_grown == 1);
    setup_gfx_name(&c, &parent, "GameGraphicsRoot", WONDER_GFX_HEAP_BASE + 0x4000000);
    c.x[0] = WONDER_GFX_ROOT_BASE + 0x10000;
    hos_wonder_graphics_root(&c);
    assert(c.x[0] == WONDER_GFX_ROOT_BASE + 0x10000 && wonder_gfx_root_grown == 0);
    assert(wonder_full_size == 0 && hos_wonder_wide_size == old && commits == 1);
    assert(strstr(test_log, "root size mismatch") && strstr(test_log, "falling back to 4416x1864"));

    // 9. The explicit 7680 x 2160 (32:9) startup: 832 MB arena preflight (2x the 4K preset) and a 128 MB graphics-heap
    // growth (GameScene gets 104 MB instead of negative with the 2 x 66.8 MB picture-sized CPU buffers).
    const uint64_t full32 = 2160ULL << 32 | 7680, old32 = 1520ULL << 32 | 5400;
    reset_state();
    setup_5120(&c, cfg, game, full32);
    hos_wonder_arena_size(&c);
    assert(alloc_calls == 1 && alloc_align == 0x10000 && alloc_size == (832ULL << 20) + 0x10000);
    assert(wonder_arena_pending == 1 && wonder_arena_bytes == (832ULL << 20));
    assert(strstr(test_log, "scene arena preflight:") && strstr(test_log, "832 MB") && strstr(test_log, "16588800 pixels"));
    c.x[20] = game;
    hos_wonder_arena_virtual(&c);
    assert(c.x[20] == (832ULL << 20));
    assert(prepare_calls == 1 && prepare_addr == alloc_addr && prepare_rest == (832ULL << 20));
    assert(hos_wonder_arena_split(&got_game, &got_addr, &got_rest, &got_first) == (832ULL << 20));
    assert(got_addr == alloc_addr && got_rest == (832ULL << 20) && got_first == 0);
    hos_wonder_arena_mapped(1);
    entries = setup_gfx_budget(&c, WONDER_GFX_HEAP_BASE);
    hos_wonder_graphics_budget(&c);
    setup_gfx_name(&c, &parent, "GameGraphicsRoot", WONDER_GFX_HEAP_BASE + 0x8000000);
    hos_wonder_graphics_root(&c);
    assert(wonder_gfx_budget_grown == 1 && wonder_gfx_root_grown == 1);
    assert(hos_wonder_arena_boot_check() == 0 && wonder_full_size == 1 && commits == 0);
    hos_wonder_arena_made(&c);
    assert(strstr(test_log, "832 MB made") && strstr(test_log, "416 MB physical pool kept"));
    // Its graphics heaps: budget 124 -> 252 MB, root 123 -> 251 MB (keeping the game's 1 MB parent spare).
    reset_state();
    setup_5120(&c, cfg, game, full32);
    entries = setup_gfx_budget(&c, WONDER_GFX_HEAP_BASE);
    hos_wonder_graphics_budget(&c);
    assert(entries[38] == WONDER_GFX_HEAP_BASE + 0x8000000 && wonder_gfx_budget_grown == 1);
    assert(strstr(test_log, "graphics heap budget") && strstr(test_log, "252 MB") && strstr(test_log, "7680x2160"));
    setup_gfx_name(&c, &parent, "GameGraphicsRoot", WONDER_GFX_HEAP_BASE + 0x8000000);
    hos_wonder_graphics_root(&c);
    assert(c.x[0] == WONDER_GFX_ROOT_BASE + 0x8000000 && wonder_full_size == 1 && commits == 0);
    assert(strstr(test_log, "graphics scene heap") && strstr(test_log, "251 MB") && strstr(test_log, "7680x2160"));
    // Refusal falls back to the old capped 32:9 picture 5400 x 1520.
    reset_state();
    setup_5120(&c, cfg, game, full32);
    alloc_refuse = 1;
    hos_wonder_arena_size(&c);
    assert(wonder_full_size == 0 && hos_wonder_wide_size == old32 && commits == 1 && commit_w == 5400 && commit_h == 1520);
    assert(strstr(test_log, "Wonder 7680x2160 unavailable") && strstr(test_log, "falling back to 5400x1520"));
    // Host pool refusal at the virtual hook for 7680: same fallback and manager stays at the game's size.
    reset_state();
    setup_5120(&c, cfg, game, full32);
    hos_wonder_arena_size(&c);
    test_prepare_refuse = 1;
    c.x[20] = game;
    hos_wonder_arena_virtual(&c);
    assert(c.x[20] == game && prepare_calls == 1 && prepare_rest == (832ULL << 20));
    assert(wonder_full_size == 0 && hos_wonder_wide_size == old32 && commits == 1 && free_calls == 1);
    assert(strstr(test_log, "host pool init refused") && strstr(test_log, "falling back to 5400x1520"));
    // Neighboring 32:9 5120x1440 is within the 4K pixel cap (no arena or heap growth).
    reset_state();
    setup_5120(&c, cfg, game, 1440ULL << 32 | 5120);
    wonder_full_size = 0;
    hos_wonder_arena_size(&c);
    assert(alloc_calls == 0 && wonder_arena_bytes == game && commits == 0);
    (void)big;
    puts("PASS: scene arena 5120/7680 preflight, allocation refusal fallback, missing-hook safety, graphics heap growth, neighboring/default modes, window growth");
    return 0;
}
'''


def nvn_fixture():
    """host/nvn_native.c's arena host-pool prepare and MapVirtual refusal/fallback path, with CPU stubs.

    The real prepare, unprepare, fallback and arena-map functions and nvnMemoryPoolMapVirtual are compiled as they are:
    a refused or mismatched host pool must return 0 from prepare (leaving the manager at the game's size) and, after a
    mapping refusal, MapVirtual must handle the fallback without falling through to the physical-pool die.
    """
    native = (ROOT / "host/nvn_native.c").read_text(encoding="utf-8")
    arena = native[native.index("static uint64_t wonder_arena_seam;"):native.index("/* NVNmappingRequest")]
    map_virtual = block(native, "NV(nvnMemoryPoolMapVirtual) {", "host/nvn_native.c")
    return r'''
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { uint64_t x[32]; } Ctx;
typedef struct {
    uint32_t magic, flags;
    uint64_t mem, size, gpu, reserved;
} nvn_pool;
typedef struct { void *dev; uint64_t mem, size; uint32_t flags; } nvn_pool_builder;
struct nvn_vmap { uint64_t gpu, size; uint64_t *page; uint32_t *run; struct nvn_vmap *next; };
typedef long LONG;
typedef int SRWLOCK;
#define SRWLOCK_INIT 0
#define InterlockedIncrement(p) (++*(p))
#define AcquireSRWLockExclusive(l) ((void)(l))
#define ReleaseSRWLockExclusive(l) ((void)(l))
#define NVN_MAGIC(a, b, c, d) ((uint32_t)(a) | (uint32_t)(b) << 8 | (uint32_t)(c) << 16 | (uint32_t)(d) << 24)
#define NVN_MEMORY_POOL_FLAGS_VIRTUAL 0x200u
#define VPAGE 0x10000ull
#define VBASE 0x10000000000ull
#define NV(name) static void n_##name(Ctx *c, void *u_ __attribute__((unused)))
#define P(i) ((void *)(uintptr_t)c->x[i])
#define PN(i, n) ((void *)(uintptr_t)c->x[i])
#define I(i) ((int)c->x[i])
#define U64(i) (c->x[i])
#define RET(v) (c->x[0] = (uint64_t)(v))
#define TIER_NV(...) ((void)0)

static char test_log[16384];
static void hos_log(const char *fmt, ...) {
    va_list a;
    va_start(a, fmt);
    const size_t n = strlen(test_log);
    vsnprintf(test_log + n, sizeof test_log - n, fmt, a);
    va_end(a);
}
static int test_died;
static void die(const char *fmt, ...) {
    test_died = 1;
    va_list a;
    va_start(a, fmt);
    fprintf(stderr, "FAIL: nvn die: ");
    vfprintf(stderr, fmt, a);
    fprintf(stderr, "\n");
    va_end(a);
    exit(2);
}
static int no_pool(Ctx *c, const char *what) { (void)what; return !c->x[0]; }
static void *GP(uint64_t a) { return (void *)(uintptr_t)a; }
static uint64_t h2g(const void *p) { return (uint64_t)(uintptr_t)p; }
static SRWLOCK vmap_lock;
static volatile LONG vpage_gen = 1;
static void vmap_runs(struct nvn_vmap *m) {
    const uint64_t n = m->size / VPAGE;
    for (uint64_t i = n; i-- > 0;)
        m->run[i] = !m->page[i] ? 0
                  : i + 1 < n && m->page[i + 1] && m->page[i + 1] == m->page[i] + VPAGE ? m->run[i + 1] + 1 : 1;
}
struct test_range { uint64_t lo, hi; };
static struct test_range test_ranges[8];
static int test_nranges;
static void add_range(uint64_t lo, uint64_t n) { test_ranges[test_nranges++] = (struct test_range){lo, lo + n}; }
static int hos_guest_range(uint64_t a, uint64_t n) {
    if (!n) return 1;
    for (int i = 0; i < test_nranges; i++)
        if (a >= test_ranges[i].lo && a <= test_ranges[i].hi && n <= test_ranges[i].hi - a) return 1;
    return 0;
}
static void *gw(uint64_t a, uint64_t n) {
    if (!hos_guest_range(a, n)) die("guest range %#llx + %#llx", (unsigned long long)a, (unsigned long long)n);
    return (void *)(uintptr_t)a;
}
static void rx_nvn_vmap_changing(uint64_t gpu, uint64_t size) { (void)gpu; (void)size; }

static struct nvn_vmap test_vm;
static nvn_pool test_virtual_pool;
static struct nvn_vmap *pool_vmap(const nvn_pool *o) {
    return o == &test_virtual_pool && (o->flags & NVN_MEMORY_POOL_FLAGS_VIRTUAL) ? &test_vm : NULL;
}

static int test_init_calls, test_init_refuse;
static uint64_t test_init_size_delta;
static void n_nvnMemoryPoolInitialize(Ctx *c, void *u_) {
    (void)u_;
    test_init_calls++;
    nvn_pool *o = (nvn_pool *)(uintptr_t)c->x[0];
    const nvn_pool_builder *b = (const nvn_pool_builder *)(uintptr_t)c->x[1];
    if (test_init_refuse || !o || !b) {
        if (o) memset(o, 0, sizeof *o);
        c->x[0] = 0;
        return;
    }
    memset(o, 0, sizeof *o);
    o->magic = NVN_MAGIC('P', 'O', 'O', 'L');
    o->flags = b->flags;
    o->size = b->size + test_init_size_delta;
    o->mem = o->gpu = b->mem;
    c->x[0] = 1;
}
static int test_finalize_calls;
static uint64_t test_finalized_addr;
static void n_nvnMemoryPoolFinalize(Ctx *c, void *u_) {
    (void)u_;
    test_finalize_calls++;
    test_finalized_addr = c->x[0];
    nvn_pool *o = (nvn_pool *)(uintptr_t)c->x[0];
    if (o && o->magic == NVN_MAGIC('P', 'O', 'O', 'L')) {
        o->magic = 0;
        o->mem = o->gpu = o->size = 0;
    }
}

@ARENA@

@MAP_VIRTUAL@

static int split_enabled, split_calls;
static uint64_t split_want, split_game, split_addr, split_rest, split_first;
uint64_t hos_wonder_arena_split(uint64_t *game, uint64_t *addr, uint64_t *rest, uint64_t *first) {
    split_calls++;
    if (!split_enabled) return 0;
    *game = split_game;
    *addr = split_addr;
    *rest = split_rest;
    *first = split_first;
    return split_want;
}
static int mapped_calls, mapped_ok, refused_calls;
void hos_wonder_arena_mapped(int ok) { mapped_calls++; mapped_ok = ok; }
void hos_wonder_arena_refused(void) { refused_calls++; mapped_calls++; mapped_ok = 0; }

static uint8_t *test_backing;
static uint64_t test_backing_addr, test_backing_rest;
static uint8_t *test_game_storage;
static uint64_t test_game_addr, test_game_size;
static nvn_pool test_game_pool;

static void reset_common(Ctx *c) {
    if (wonder_arena_prepared_addr) hos_wonder_arena_unprepare(c);
    memset(c, 0, sizeof *c);
    memset(test_log, 0, sizeof test_log);
    if (test_backing) memset(test_backing, 0, 0x10000);
    test_nranges = 0;
    test_init_calls = test_init_refuse = 0;
    test_init_size_delta = 0;
    test_finalize_calls = 0;
    test_finalized_addr = 0;
    split_enabled = split_calls = 0;
    split_want = split_game = split_addr = split_rest = split_first = 0;
    mapped_calls = refused_calls = 0;
    mapped_ok = -1;
    test_died = 0;
    wonder_arena_prepared_addr = 0;
    wonder_arena_vgpu = wonder_arena_vsize = wonder_arena_seam = 0;
}
static void setup_ranges(void) {
    add_range(test_backing_addr, 0x10000 + test_backing_rest);
    add_range(test_game_addr, test_game_size);
    add_range((uint64_t)(uintptr_t)&test_game_pool, sizeof test_game_pool);
}
static void setup_game_pool(void) {
    memset(&test_game_pool, 0, sizeof test_game_pool);
    test_game_pool.magic = NVN_MAGIC('P', 'O', 'O', 'L');
    test_game_pool.mem = test_game_pool.gpu = test_game_addr;
    test_game_pool.size = test_game_size;
}
static void setup_vm(uint64_t *pages, uint32_t *runs, uint64_t size, uint64_t gpu) {
    memset(pages, 0, (size / VPAGE) * sizeof *pages);
    memset(runs, 0, (size / VPAGE) * sizeof *runs);
    memset(&test_vm, 0, sizeof test_vm);
    test_vm.gpu = gpu;
    test_vm.size = size;
    test_vm.page = pages;
    test_vm.run = runs;
    memset(&test_virtual_pool, 0, sizeof test_virtual_pool);
    test_virtual_pool.magic = NVN_MAGIC('P', 'O', 'O', 'L');
    test_virtual_pool.flags = NVN_MEMORY_POOL_FLAGS_VIRTUAL;
    test_virtual_pool.size = size;
    test_virtual_pool.gpu = gpu;
}
static uint64_t run_map_virtual(Ctx *c, uint64_t pool_addr, uint64_t size, uint64_t vm_gpu) {
    uint64_t req[5] = {pool_addr, 0, 0, size, 0};
    memset(c, 0, sizeof *c);
    c->x[0] = (uint64_t)(uintptr_t)&test_virtual_pool;
    c->x[1] = 1;
    c->x[2] = (uint64_t)(uintptr_t)req;
    c->x[30] = 0x804f42f4;
    n_nvnMemoryPoolMapVirtual(c, NULL);
    (void)vm_gpu;
    return c->x[0];
}

int main(void) {
    Ctx c = {{0}};
    const uint64_t game = 4ULL << 20, want = 8ULL << 20, rest = want;
    const uint64_t vm_gpu = VBASE + 0x100000;
    uint64_t *pages = (uint64_t *)calloc(want / VPAGE, sizeof *pages);
    uint32_t *runs = (uint32_t *)calloc(want / VPAGE, sizeof *runs);
    uint8_t *backing_raw = (uint8_t *)calloc(1, 0x10000 + rest + VPAGE);
    uint8_t *game_raw = (uint8_t *)calloc(1, game + VPAGE);
    test_backing = (uint8_t *)(((uintptr_t)backing_raw + (VPAGE - 1)) & ~(uintptr_t)(VPAGE - 1));
    test_backing_addr = (uint64_t)(uintptr_t)test_backing;
    test_backing_rest = rest;
    test_game_storage = (uint8_t *)(((uintptr_t)game_raw + (VPAGE - 1)) & ~(uintptr_t)(VPAGE - 1));
    test_game_addr = (uint64_t)(uintptr_t)test_game_storage;
    test_game_size = game;
    assert(pages && runs && backing_raw && game_raw);

    // 1. Host pool prepare success, validation, and unprepare cleanup.
    reset_common(&c); setup_ranges();
    assert(hos_wonder_arena_prepare(&c, 0, rest) == 0 && test_init_calls == 0);
    assert(hos_wonder_arena_prepare(&c, 0x1000, rest) == 0 && test_init_calls == 0);
    assert(hos_wonder_arena_prepare(&c, test_backing_addr, rest) == 1);
    assert(test_init_calls == 1 && wonder_arena_prepared_addr == test_backing_addr);
    const nvn_pool *hp = (const nvn_pool *)(uintptr_t)test_backing_addr;
    assert(hp->magic == NVN_MAGIC('P', 'O', 'O', 'L') && !(hp->flags & NVN_MEMORY_POOL_FLAGS_VIRTUAL));
    assert(hp->size == rest && hp->mem == test_backing_addr + 0x10000 && hp->gpu == test_backing_addr + 0x10000);
    hos_wonder_arena_unprepare(&c);
    assert(test_finalize_calls == 1 && test_finalized_addr == test_backing_addr && wonder_arena_prepared_addr == 0);
    assert(hp->magic == 0);
    hos_wonder_arena_unprepare(&c);
    assert(test_finalize_calls == 1);

    // 2. Physical pool initialize refusal: prepare returns 0 and leaves nothing to map.
    reset_common(&c); setup_ranges();
    test_init_refuse = 1;
    assert(hos_wonder_arena_prepare(&c, test_backing_addr, rest) == 0);
    assert(test_init_calls == 1 && test_finalize_calls == 0 && wonder_arena_prepared_addr == 0);
    // 3. Initialized pool with mismatched size: prepare rejects it and undoes the tracking.
    reset_common(&c); setup_ranges();
    test_init_size_delta = 0x1000;
    assert(hos_wonder_arena_prepare(&c, test_backing_addr, rest) == 0);
    assert(test_init_calls == 1 && test_finalize_calls == 1 && test_finalized_addr == test_backing_addr);
    assert(wonder_arena_prepared_addr == 0 && hp->magic == 0);

    // 4. Expanded arena maps onto the prepared host pool; the host pool becomes the live mapping.
    reset_common(&c); setup_ranges(); setup_vm(pages, runs, want, vm_gpu); setup_game_pool();
    assert(hos_wonder_arena_prepare(&c, test_backing_addr, rest) == 1);
    split_enabled = 1; split_want = want; split_game = game; split_addr = test_backing_addr; split_rest = rest; split_first = 0;
    assert(run_map_virtual(&c, (uint64_t)(uintptr_t)&test_game_pool, want, vm_gpu) == 1 && !test_died);
    assert(split_calls == 1 && mapped_ok == 1 && mapped_calls == 1 && refused_calls == 0);
    assert(wonder_arena_prepared_addr == 0 && test_finalize_calls == 0 && hp->magic == NVN_MAGIC('P', 'O', 'O', 'L'));
    for (uint64_t k = 0; k < want / VPAGE; k++) assert(pages[k] == hp->gpu + k * VPAGE);
    assert(runs[0] == want / VPAGE && runs[want / VPAGE - 1] == 1);
    assert(wonder_arena_vgpu == vm_gpu && wonder_arena_vsize == want && wonder_arena_seam == 0);

    // 5. Mapping request when the host pool was never prepared: refusal does not fall through to die; only the game's
    // 4 MB pool is backed and the remaining 4 MB stay explicitly unmapped.
    reset_common(&c); setup_ranges(); setup_vm(pages, runs, want, vm_gpu); setup_game_pool();
    split_enabled = 1; split_want = want; split_game = game; split_addr = test_backing_addr; split_rest = rest; split_first = 0;
    assert(run_map_virtual(&c, (uint64_t)(uintptr_t)&test_game_pool, want, vm_gpu) == 1 && !test_died);
    assert(split_calls == 1 && refused_calls == 1 && mapped_calls == 1 && mapped_ok == 0 && test_finalize_calls == 0);
    for (uint64_t k = 0; k < game / VPAGE; k++) assert(pages[k] == test_game_addr + k * VPAGE);
    for (uint64_t k = game / VPAGE; k < want / VPAGE; k++) assert(pages[k] == 0);
    assert(runs[0] == game / VPAGE && runs[game / VPAGE - 1] == 1 && runs[game / VPAGE] == 0);
    assert(strstr(test_log, "fallback map kept 4 MB backed by the game's pool, 4 MB unbacked (unmapped)"));

    // 6. A prepared host pool whose expanded map later mismatches is finalized before its region is released; the
    // mapping request still returns handled, with no physical-pool die fallthrough.
    reset_common(&c); setup_ranges(); setup_vm(pages, runs, want, vm_gpu); setup_game_pool();
    assert(hos_wonder_arena_prepare(&c, test_backing_addr, rest) == 1);
    split_enabled = 1; split_want = want; split_game = game; split_addr = 0; split_rest = rest; split_first = 0;
    assert(run_map_virtual(&c, (uint64_t)(uintptr_t)&test_game_pool, want, vm_gpu) == 1 && !test_died);
    assert(refused_calls == 1 && mapped_ok == 0 && test_finalize_calls == 1 && test_finalized_addr == test_backing_addr);
    assert(wonder_arena_prepared_addr == 0 && hp->magic == 0);
    for (uint64_t k = 0; k < game / VPAGE; k++) assert(pages[k] == test_game_addr + k * VPAGE);
    for (uint64_t k = game / VPAGE; k < want / VPAGE; k++) assert(pages[k] == 0);
    assert(strstr(test_log, "preflight/map mismatch") && strstr(test_log, "4 MB unbacked (unmapped)"));

    // 7. The game's own 4 MB arena still maps normally onto its physical pool.
    reset_common(&c); setup_ranges(); setup_vm(pages, runs, game, vm_gpu); setup_game_pool();
    split_enabled = 0;
    assert(run_map_virtual(&c, (uint64_t)(uintptr_t)&test_game_pool, game, vm_gpu) == 1 && !test_died);
    assert(split_calls == 1 && refused_calls == 0 && mapped_calls == 0);
    for (uint64_t k = 0; k < game / VPAGE; k++) assert(pages[k] == test_game_addr + k * VPAGE);
    assert(runs[0] == game / VPAGE && runs[game / VPAGE - 1] == 1);

    printf("PASS: arena host-pool prepare refusal/mismatch cleanup and MapVirtual fallback without fatal fallthrough\n");
    free(pages); free(runs); free(backing_raw); free(game_raw);
    return 0;
}
'''.replace("@ARENA@", arena).replace("@MAP_VIRTUAL@", map_virtual)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="wonder-arena-5120-") as directory:
        for name, source_text in (("arena", arena_fixture()), ("nvn", nvn_fixture())):
            source, exe = Path(directory) / (name + ".c"), Path(directory) / (name + ".exe")
            source.write_text(source_text, encoding="utf-8")
            subprocess.run([args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT), str(source), "-o", str(exe),
                            "-lm"], check=True)
            subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
