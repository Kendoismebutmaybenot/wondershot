"""Wondershot live Aspect ratio: the host's one applied-aspect state (host/hos_main.c, host/hos_wide_size.h).

No game or GPU: the real applied-aspect, boot and live-size code is compiled with CPU stubs. Checks:
  - boot and live at the same fixed ratio produce the same picture and every aspect global, including the 4K pool cap;
  - a live change into or out of 4:3, 16:10, 21:9 or 32:9 keeps the restart prompt; 16:9 and Window mode stay live;
  - repeated Window-mode resizes (wide, tall, back to the start) leave no drift;
  - a failed apply (arena cap, device max, invalid size, refused or mismatched window rebuild) keeps the last good
    aspect everywhere and logs why; a waiting rebuild applies once the present has rebuilt the picture;
  - the live ratio is what DLSS jitter and the narrow-menu rule read (host/rx_backend.c), not the boot ratio.
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "gcc"]


def host_fixture():
    host = (ROOT / "host/hos_main.c").read_text(encoding="utf-8")
    state = host[host.index("float hos_aspect_ratio = 0;"):host.index("static float wonder_span_169;") + len("static float wonder_span_169;")]
    helpers = host[host.index("/* The aspect= line of the settings file, when present. */"):host.index("static void wonder_wide_ui_init(")]
    shared = host[host.index("/* ---- (Wondershot live aspect) one applied-aspect state ----"):host.index("int hos_camera_trace_enabled(")]
    tall = host[host.index("void hos_wonder_tall_span(Ctx *c) {"):host.index("void hos_wonder_wide_display(")]
    camera = host[host.index("typedef struct { uint64_t camera;"):host.index("/* ---- The scene arena sized from need")]
    live = host[host.index("void hos_wonder_aspect_window_rebuild("):]
    return r'''
#include <assert.h>
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "host/hos_wide_size.h"
#define IMAGE_BASE 0
#define SM_CXSCREEN 0
#define SM_CYSCREEN 1
typedef int64_t LONG64;
volatile LONG64 hos_present_count = 0;
typedef struct { uint64_t x[32]; uint8_t vreg[4][16]; } Ctx;
uint32_t hos_wonder_canvas_bits;
static uint8_t memory[0x3aa0570 + 4];
static uint8_t *A64_MEM = memory;
static int test_handheld, test_follow, test_sw = 5120, test_sh = 1440;
static uint32_t test_output_w = 2560, test_output_h = 1440;
static uint64_t test_window_pixels, test_live_pixels;
static uint64_t test_ready, test_arena_pixels;
static int test_most = 0;
static char test_log[8192];
static void hos_log(const char *fmt, ...) {
    va_list a;
    va_start(a, fmt);
    size_t n = strlen(test_log);
    vsnprintf(test_log + n, sizeof test_log - n, fmt, a);
    va_end(a);
}
const char *hos_options_file(void) { return "wonder_aspect_live_test.ini"; }
uint64_t hos_wonder_window_pixels(void) { return test_window_pixels; }
int coop_session; int hos_coop_session(void) { return coop_session; }
uint64_t hos_wonder_live_pixels(void) { return test_live_pixels; }
int hos_output_handheld(void) { return test_handheld; }
uint32_t hos_output_size(int height) { return height ? test_output_h : test_output_w; }
int hos_ini_option(const char *key, int fallback) { (void)key; return test_follow ? 1 : fallback; }
void hos_monitor_prepare(void) {}
int hos_monitor_screen_size(int *w, int *h) { *w = test_sw; *h = test_sh; return test_sw && test_sh; }
int GetSystemMetrics(int which) { return which ? test_sh : test_sw; }
static uint64_t wonder_arena_pixels(Ctx *c) { (void)c; return test_arena_pixels; }
static uint64_t hos_wonder_arena_take_high(void) { return 0; }
static uint64_t hos_wonder_arena_take_peak(uint64_t *n) { if (n) *n = 0; return 0; }
static uint64_t hos_wonder_window_ready(void) { return test_ready; }
static int rx_option(int id, int otherwise) { return id == 950 ? test_most : otherwise; }
static uint32_t recomp_load32(Ctx *c, uint64_t a) { (void)c; uint32_t v; memcpy(&v, (void *)(uintptr_t)a, 4); return v; }
static uint8_t recomp_load8(Ctx *c, uint64_t a) { (void)c; uint8_t v; memcpy(&v, (void *)(uintptr_t)a, 1); return v; }
static void recomp_store32(Ctx *c, uint64_t a, uint32_t v) { (void)c; memcpy((void *)(uintptr_t)a, &v, 4); }
''' + state + helpers + shared + tall + camera + live + r'''
static int test_ui_narrow(void) { return wonder_ui_projection_narrow; }
static int test_variant(unsigned w, unsigned h) { return wonder_wide_ui_variant_for(w, h); }
static const char *test_variant_folder(int v) { return wonder_wide_ui_folder(v); }
static const char *test_variant_shape(int v) { return wonder_wide_ui_shape(v); }
static const size_t view_at[] = {0x2c72098, 0x2c720f4, 0x2c72234, 0x3aa0568, 0x3aa0570, 0x2c722f4, 0x2c71d3c, 0x2c71dec};
static const float view_stock[] = {27.555559f, -13.777780f, 13.777780f, 27.555559f, 27.555559f, 8.000002f, -17.77778f, 17.77778f};
static int test_no_hooks;
static void init_image(void) {
    memset(memory, 0, sizeof memory);
    uint32_t original = 0x3fe38e3b;
    memcpy(memory + 0x2c71b14, &original, 4);
    for (int i = 0; i < 8; i++) memcpy(memory + view_at[i], &view_stock[i], 4);
    if (!test_no_hooks) {
        const size_t at[] = {0x98a5a4, 0x4f43a4, 0x98a690, 0x1525b0, 0x889c20};
        const uint32_t word[] = {0xAA0003F3u, 0xF85E03A8u, 0xF9552A69u, 0xD503237Fu, 0xD503237Fu};
        for (int i = 0; i < 5; i++) memcpy(memory + at[i], &word[i], 4);
    }
}
static void set_options(const char *text) {
    FILE *f = fopen(hos_options_file(), "w");
    assert(f);
    fputs(text, f);
    fclose(f);
}
static void check_backdrop_zoom_now(void);
static void boot(const char *options, unsigned base_w, unsigned base_h, uint64_t window_px) {
    init_image();
    if (options) set_options(options);
    else remove(hos_options_file());
    test_handheld = 0; test_follow = 0;
    test_output_w = base_w; test_output_h = base_h;
    test_window_pixels = test_live_pixels = window_px;
    test_ready = 0; test_arena_pixels = 0; test_most = 0;
    test_no_hooks = 0;
    test_log[0] = 0;
    wonder_wide_ui_active = 0;
    wonder_ui_projection_narrow = 0;
    wonder_wide_init(sizeof memory, base_w, base_h);
    assert(hos_wonder_wide_size);
    test_ready = hos_wonder_wide_size;
    check_backdrop_zoom_now();
}
typedef struct {
    uint64_t wide, wide_out, apply, apply_win;
    float wide_ratio, aspect_ratio, view_w, view_h, tall, view_ratio;
    uint32_t gen;
    uint8_t ratio_word[4];
    uint8_t views[8][4];
} Snap;
static Snap snap(void) {
    Snap s;
    s.wide = hos_wonder_wide_size; s.wide_out = hos_wide_out;
    s.apply = wonder_live_applied; s.apply_win = wonder_live_applied_window;
    s.wide_ratio = hos_wide_ratio; s.aspect_ratio = hos_aspect_ratio;
    s.view_w = wonder_view_w; s.view_h = wonder_view_h;
    s.tall = wonder_tall_scale; s.view_ratio = wonder_view_ratio;
    s.gen = wonder_aspect_gen;
    memcpy(s.ratio_word, memory + 0x2c71b14, 4);
    for (int i = 0; i < 8; i++) memcpy(s.views[i], memory + view_at[i], 4);
    return s;
}
/* The DeadLine/Naraku backdrop reads the patched view width and zoom-width margin; its zoomed width and unchanged
   vertical span cover each applied ultrawide shape, while 16:9 and tall pictures keep the shipped 16:9 ratio. */
static void check_backdrop_zoom_now(void) {
    const float factor = hos_wonder_view_factor(wonder_view_ratio);
    float view_w, zoom_w;
    memcpy(&view_w, memory + view_at[0], 4);
    memcpy(&zoom_w, memory + view_at[5], 4);
    assert(fabsf(view_w - view_stock[0] * factor) < 0.0002f);
    assert(fabsf(zoom_w - view_stock[5] * factor) < 0.0002f);
    const float want_aspect = factor > 1.01f ? wonder_view_ratio : 16.0f / 9.0f;
    for (int step = 0; step <= 4; step++) {
        const float zoom = step * 0.25f;
        const float width = view_w + zoom_w * zoom;
        const float height = 15.5f + 4.5f * zoom;
        assert(fabsf(width / height - want_aspect) < 0.0005f);
        assert(width >= view_w);
    }
}
static int snap_equal(const Snap *a, const Snap *b, int with_applied) {
    if (a->wide != b->wide || a->wide_out != b->wide_out || a->wide_ratio != b->wide_ratio ||
        a->aspect_ratio != b->aspect_ratio || a->view_w != b->view_w || a->view_h != b->view_h ||
        a->tall != b->tall || a->view_ratio != b->view_ratio || memcmp(a->ratio_word, b->ratio_word, 4) ||
        memcmp(a->views, b->views, sizeof a->views)) return 0;
    if (with_applied && (a->apply != b->apply || a->gen != b->gen)) return 0;
    return 1;
}
static Ctx make_ctx(uint8_t stack[64], uint8_t preset[64], uint32_t gw, uint32_t gh) {
    Ctx c;
    memset(&c, 0, sizeof c);
    memset(stack, 0, 64);
    memset(preset, 0, 64);
    memcpy(preset + 24, &gw, 4);
    memcpy(preset + 28, &gh, 4);
    c.x[31] = (uint64_t)(uintptr_t)stack;
    c.x[29] = (uint64_t)(uintptr_t)(preset + 32);
    return c;
}
static void sp_size(uint8_t stack[64], uint32_t *w, uint32_t *h) {
    memcpy(w, stack + 0x10, 4);
    memcpy(h, stack + 0x14, 4);
}
static void present_ready(uint64_t want) { test_ready = want; }
static void do_live_size(uint8_t stack[64], int force) {
    uint8_t preset[64];
    Ctx c = make_ctx(stack, preset, 2560, 1440);
    if (force) {
        hos_wonder_live_force(&c);
        assert(c.x[13] & 0x80000);
    }
    hos_wonder_live_size(&c);
    check_backdrop_zoom_now();
}
static void apply_fixed(double ratio) {
    assert(hos_wonder_aspect_set(0, ratio) == 1);
    const uint64_t want = hos_wonder_aspect_target_now();
    assert(want && want != hos_wonder_wide_size);
    present_ready(want);
    uint8_t stack[64];
    uint64_t before = wonder_aspect_gen;
    do_live_size(stack, 1);
    assert(hos_wonder_wide_size == want);
    assert(wonder_aspect_gen == before + 1);
    uint32_t w, h;
    sp_size(stack, &w, &h);
    assert(((uint64_t)h << 32 | w) == want);
}
static void resize_window(uint64_t px) {
    test_live_pixels = px;
    const uint64_t want = hos_wonder_aspect_target_now();
    assert(want && want != hos_wonder_wide_size);
    present_ready(want);
    uint8_t stack[64];
    do_live_size(stack, 1);
    assert(hos_wonder_wide_size == want);
    uint32_t w, h;
    sp_size(stack, &w, &h);
    assert(((uint64_t)h << 32 | w) == want);
}
static uint64_t size_of(unsigned w, unsigned h) { return (uint64_t)h << 32 | w; }
#define SNAP_EQ(ref, applied) do { const Snap cur_ = snap(); assert(snap_equal(&cur_, &(ref), applied)); } while (0)
int main(void) {
    // Variant selection: 21:9 -> 1, 32:9 -> 2, 4:3 -> 3, 16:10 -> 4, other shapes (or no height) -> 0.
    assert(test_variant(3440, 1440) == 1 && test_variant(2560, 1080) == 1);
    assert(test_variant(5120, 1440) == 2 && test_variant(3840, 1080) == 2);
    assert(test_variant(1920, 1440) == 3 && test_variant(1024, 768) == 3);
    assert(test_variant(2304, 1440) == 4 && test_variant(1920, 1200) == 4);
    assert(test_variant(2560, 1440) == 0 && test_variant(1280, 1024) == 0 && test_variant(3440, 0) == 0);
    assert(!strcmp(test_variant_folder(1), "21x9") && !strcmp(test_variant_folder(2), "32x9") &&
           !strcmp(test_variant_folder(3), "4x3") && !strcmp(test_variant_folder(4), "16x10") &&
           test_variant_folder(0) == NULL);
    assert(!strcmp(test_variant_shape(1), "21:9") && !strcmp(test_variant_shape(2), "32:9") &&
           !strcmp(test_variant_shape(3), "4:3") && !strcmp(test_variant_shape(4), "16:10"));

    // 1 & 4. Fresh boot math and live apply agree for every shape that applies live (16:9 and Window), including
    // the 4K pool cap. A live change into 4:3, 16:10, 21:9 or 32:9 from a 16:9 boot asks for a restart instead.
    struct { const char *text; double ratio; unsigned base_w, base_h, w, h; } cases[] = {
        {"aspect=16:9\n", 16.0 / 9.0, 2560, 1440, 2560, 1440},
        {"aspect=16:10\n", 16.0 / 10.0, 2560, 1440, 2304, 1440},
        {"aspect=4:3\n", 4.0 / 3.0, 2560, 1440, 1920, 1440},
        {"aspect=43:18\n", 43.0 / 18.0, 2560, 1440, 3440, 1440},
        {"aspect=32:9\n", 32.0 / 9.0, 2560, 1440, 5120, 1440},
        {"aspect=43:18\n", 43.0 / 18.0, 3840, 2160, 4432, 1856},
        {"aspect=32:9\n", 32.0 / 9.0, 3840, 2160, 5400, 1520},
        {"aspect=16:9\n", 16.0 / 9.0, 5120, 2880, 3840, 2160},
    };
    for (size_t i = 0; i < sizeof cases / sizeof *cases; i++) {
        const int restart = fabs(cases[i].ratio - 16.0 / 9.0) > 1e-9;
        boot(cases[i].text, cases[i].base_w, cases[i].base_h, 0);
        assert(hos_wonder_wide_size == size_of(cases[i].w, cases[i].h));
        assert((uint64_t)cases[i].w * cases[i].h <= 3840ULL * 2160);
        const Snap fresh = snap();
        boot("aspect=16:9\n", cases[i].base_w, cases[i].base_h, 0);
        if (restart) {
            test_log[0] = 0;
            assert(hos_wonder_aspect_set(0, cases[i].ratio) == 0);
            assert(strstr(test_log, "live: aspect change refused") &&
                   strstr(test_log, "needs the wide UI layout and a restart"));
            assert(hos_wonder_wide_size == size_of(cases[i].base_w, cases[i].base_h));
            continue;
        }
        SNAP_EQ(fresh, 0);
        assert(hos_wonder_wide_size == size_of(cases[i].w, cases[i].h));
    }
    // The one explicit 5120 x 2160 own-shape startup reaches 5120 x 2160; neighboring modes keep the old cap and the
    // missing arena hooks fall back to the old 4416 x 1864 aspect.
    boot("aspect=64:27\n", 5120, 2160, 0);
    assert(hos_wonder_wide_size == size_of(5120, 2160));
    boot("aspect=16:9\n", 5120, 2160, 0);
    assert(hos_wonder_wide_size == size_of(3840, 2160));
    boot("aspect=21:9\n", 5120, 2160, 0);
    assert(hos_wonder_wide_size == size_of(4384, 1880));
    boot(NULL, 5120, 2160, 0);
    assert(hos_wonder_wide_size == size_of(5120, 2160));   // no aspect=: the output's own 64:27 shape
    boot(NULL, 7680, 2160, 0);
    assert(hos_wonder_wide_size == size_of(7680, 2160));   // the explicit 32:9 full-size own-shape startup
    boot("aspect=32:9\n", 7680, 2160, 0);
    assert(hos_wonder_wide_size == size_of(7680, 2160));
    boot("aspect=16:9\n", 7680, 2160, 0);
    assert(hos_wonder_wide_size == size_of(3840, 2160));
    test_no_hooks = 1;
    boot("aspect=64:27\n", 5120, 2160, 0);
    test_no_hooks = 0;
    assert(hos_wonder_wide_size == size_of(4416, 1864));
    assert(strstr(test_log, "5120x2160 hooks missing") && strstr(test_log, "4416x1864"));
    test_no_hooks = 1;
    boot("aspect=32:9\n", 7680, 2160, 0);
    test_no_hooks = 0;
    assert(hos_wonder_wide_size == size_of(5400, 1520));
    assert(strstr(test_log, "7680x2160 hooks missing") && strstr(test_log, "5400x1520"));

    // 16:9 and Window mode stay live; 4:3, 16:10, 21:9 and 32:9 keep the restart prompt when entered or left.
    boot("aspect=16:9\n", 2560, 1440, 0);
    assert(test_ui_narrow() == 1);   // (fixed fitted path: no tall layouts loaded)
    const Snap base169 = snap();
    test_log[0] = 0;
    assert(hos_wonder_aspect_set(0, 16.0 / 10.0) == 0);
    assert(strstr(test_log, "live: aspect change refused") &&
           strstr(test_log, "16:10 needs the wide UI layout and a restart"));
    assert(hos_wonder_wide_size == size_of(2560, 1440));
    test_log[0] = 0;
    assert(hos_wonder_aspect_set(0, 4.0 / 3.0) == 0);
    assert(strstr(test_log, "4:3 needs the wide UI layout and a restart"));
    assert(hos_wonder_aspect_set(0, 43.0 / 18.0) == 0);
    assert(hos_wonder_aspect_set(0, 32.0 / 9.0) == 0);
    SNAP_EQ(base169, 0);

    // Fixed tall boots without their layout files keep the fitted-narrow flag; loaded tall layouts use the game's
    // own tall canvas, so a live commit leaves the fitted-narrow projection hook off (no double application).
    boot("aspect=16:10\n", 2560, 1440, 0);
    assert(test_ui_narrow() == 1);
    boot("aspect=4:3\n", 2560, 1440, 0);
    assert(test_ui_narrow() == 1);
    for (int variant = 3; variant <= 4; variant++) {
        const double ratio = variant == 3 ? 4.0 / 3.0 : 16.0 / 10.0;
        const unsigned want_w = variant == 3 ? 1920 : 2304;
        boot("aspect=16:9\n", 2560, 1440, 0);
        assert(test_ui_narrow() == 1);
        wonder_wide_ui_active = variant;
        test_log[0] = 0;
        assert(hos_wonder_aspect_set(0, ratio) == 1);
        const uint64_t want = hos_wonder_aspect_target_now();
        assert(want == size_of(want_w, 1440));
        present_ready(want);
        uint8_t stack[64];
        do_live_size(stack, 1);
        assert(hos_wonder_wide_size == want);
        assert(test_ui_narrow() == 0);
        test_log[0] = 0;
        assert(hos_wonder_aspect_set(0, variant == 3 ? 16.0 / 10.0 : 4.0 / 3.0) == 0);
        assert(strstr(test_log, "live: aspect change refused") &&
               strstr(test_log, variant == 3 ? "booted wide UI 4:3" : "booted wide UI 16:10"));
        assert(hos_wonder_aspect_set(0, 16.0 / 9.0) == 0);
        assert(hos_wonder_aspect_set(0, 43.0 / 18.0) == 0);
        assert(hos_wonder_aspect_set(0, 32.0 / 9.0) == 0);
        assert(hos_wonder_aspect_set(1, 0.0) == 0);
        assert(strstr(test_log, "leaving the booted wide UI layout for Window mode"));
    }
    wonder_wide_ui_active = 0;

    // A run that booted the 21:9 wide UI layouts can change between 21:9 sizes (same layout files) and back.
    boot("aspect=43:18\n", 2560, 1440, 0);
    wonder_wide_ui_active = 1;
    const Snap wide_boot = snap();
    test_log[0] = 0;
    apply_fixed(12.0 / 5.0);
    assert(strstr(test_log, "live: view widths 8 of 8 rewiden (ratio 2.3889 -> 2.4000, factor 1.3500)"));
    assert(test_ui_narrow() == 0);   // (wide layouts keep the game's 16:9 projection for the wider picture)
    assert(hos_wonder_wide_size == size_of(3456, 1440));
    apply_fixed(43.0 / 18.0);
    SNAP_EQ(wide_boot, 0);
    test_log[0] = 0;
    assert(hos_wonder_aspect_set(0, 16.0 / 9.0) == 0);
    assert(strstr(test_log, "booted wide UI 21:9"));
    assert(hos_wonder_aspect_set(0, 16.0 / 10.0) == 0);
    assert(hos_wonder_aspect_set(0, 4.0 / 3.0) == 0);
    assert(hos_wonder_aspect_set(0, 32.0 / 9.0) == 0);
    assert(hos_wonder_aspect_set(1, 0.0) == 0);
    assert(strstr(test_log, "leaving the booted wide UI layout for Window mode"));
    // A boot with the 32:9 wide_ui layouts active behaves the same.
    boot("aspect=32:9\n", 2560, 1440, 0);
    wonder_wide_ui_active = 2;
    test_log[0] = 0;
    assert(hos_wonder_aspect_set(0, 32.0 / 9.0) == 1);
    test_log[0] = 0;
    assert(hos_wonder_aspect_set(0, 43.0 / 18.0) == 0);
    assert(strstr(test_log, "booted wide UI 32:9"));
    assert(hos_wonder_aspect_set(0, 16.0 / 9.0) == 0);
    assert(hos_wonder_aspect_set(0, 16.0 / 10.0) == 0);
    assert(hos_wonder_aspect_set(0, 4.0 / 3.0) == 0);
    assert(hos_wonder_aspect_set(1, 0.0) == 0);
    wonder_wide_ui_active = 0;

    // 2. Repeated Window-mode resizes of many sizes, back to the start: no drift, no global left behind.
    boot("aspect=window\n", 2560, 1440, size_of(1280, 720));
    assert(hos_wonder_window_aspect == 1 && test_ui_narrow() == 0);
    const Snap window0 = snap();
    const uint64_t sizes[] = {
        size_of(1920, 1080), size_of(3440, 1440), size_of(1080, 1920), size_of(2560, 1600), size_of(800, 600),
        size_of(3840, 2160), size_of(1280, 1024), size_of(2560, 1080), size_of(5120, 1440), size_of(1080, 1920),
        size_of(1920, 1200), size_of(1280, 720),
    };
    for (int round = 0; round < 5; round++)
        for (size_t i = 0; i < sizeof sizes / sizeof *sizes; i++) resize_window(sizes[i]);
    SNAP_EQ(window0, 0);
    // many fixed-aspect cycles too: 16:9 <-> Window mode return bit-exactly, and tall/wide shape changes stay refused
    boot("aspect=16:9\n", 2560, 1440, 0);
    const Snap fixed0 = snap();
    for (int i = 0; i < 30; i++) {
        assert(hos_wonder_aspect_set(0, i % 2 ? 4.0 / 3.0 : 16.0 / 10.0) == 0);
        assert(hos_wonder_aspect_set(0, 43.0 / 18.0) == 0);
        SNAP_EQ(fixed0, 0);
    }
    for (int i = 0; i < 10; i++) {
        assert(hos_wonder_aspect_set(1, 0.0) == 1);
        resize_window(size_of(1000, 700));
        resize_window(size_of(1280, 720));
        apply_fixed(16.0 / 9.0);
        SNAP_EQ(fixed0, 0);
    }

    // 3. Failed applies keep the last good aspect everywhere and log why.
    boot("aspect=16:9\n", 2560, 1440, 0);
    const Snap good = snap();
    const uint64_t is169 = hos_wonder_wide_size;
    const int fails0 = hos_wonder_aspect_failure_count();
    const int applied169 = hos_wonder_aspect_applied_ratio();
    assert(hos_wonder_aspect_applied_window() == 0);
    // arena cap
    test_arena_pixels = 3000000;
    wonder_wide_ui_active = 4;   // (a tall layout boot's variant; its own shape applies live)
    assert(hos_wonder_aspect_set(0, 16.0 / 10.0) == 1);
    const uint64_t want1610 = hos_wonder_aspect_target_now();
    assert(want1610 == size_of(2304, 1440));
    present_ready(want1610);
    uint8_t stack[64];
    do_live_size(stack, 1);
    SNAP_EQ(good, 1);
    assert(hos_wonder_aspect_target_now() == is169);
    assert(strstr(test_log, "aspect apply failed") && strstr(test_log, "scene arena cap"));
    assert(hos_wonder_aspect_failure_count() == fails0 + 1);
    assert(hos_wonder_aspect_applied_ratio() == applied169);
    assert(hos_wonder_aspect_applied_window() == 0);
    uint32_t sw, sh;
    sp_size(stack, &sw, &sh);
    assert(size_of(sw, sh) == is169);
    // clears when the cap lets it through
    test_arena_pixels = 0;
    test_log[0] = 0;
    apply_fixed(16.0 / 10.0);
    assert(hos_wonder_wide_size == want1610);
    wonder_wide_ui_active = 0;
    apply_fixed(16.0 / 9.0);
    SNAP_EQ(good, 0);

    // device max image
    boot("aspect=16:9\n", 2560, 1440, 0);
    const Snap good2 = snap();
    test_most = 2000;
    wonder_wide_ui_active = 4;
    assert(hos_wonder_aspect_set(0, 16.0 / 10.0) == 1);
    present_ready(hos_wonder_aspect_target_now());
    do_live_size(stack, 1);
    SNAP_EQ(good2, 1);
    assert(strstr(test_log, "device max image"));

    // invalid sizes / ratios are refused and leave the last good aspect
    test_most = 0;
    test_log[0] = 0;
    const double bad_ratios[] = {0.0, -2.0, 0.5, 100.0, NAN, INFINITY};
    for (size_t i = 0; i < sizeof bad_ratios / sizeof *bad_ratios; i++)
        assert(hos_wonder_aspect_set(0, bad_ratios[i]) == 0);
    test_output_w = 0;
    assert(hos_wonder_aspect_set(0, 16.0 / 10.0) == 0);
    test_output_w = 2560;
    SNAP_EQ(good2, 1);
    assert(hos_wonder_aspect_target_now() == is169);
    wonder_wide_ui_active = 0;

    // rebuild refused
    boot("aspect=16:9\n", 2560, 1440, 0);
    const Snap good3 = snap();
    wonder_wide_ui_active = 4;
    assert(hos_wonder_aspect_set(0, 16.0 / 10.0) == 1);
    const uint64_t want1610b = hos_wonder_aspect_target_now();
    test_log[0] = 0;
    hos_wonder_aspect_window_rebuild(want1610b, 0);
    do_live_size(stack, 1);
    SNAP_EQ(good3, 1);
    assert(hos_wonder_aspect_target_now() == is169);
    assert(strstr(test_log, "window rebuild refused"));
    sp_size(stack, &sw, &sh);
    assert(size_of(sw, sh) == is169);
    wonder_wide_ui_active = 0;

    // waiting for the present's rebuild, then applying once it did
    boot("aspect=16:9\n", 2560, 1440, 0);
    const Snap good4 = snap();
    wonder_wide_ui_active = 4;
    assert(hos_wonder_aspect_set(0, 16.0 / 10.0) == 1);
    const uint64_t want1610c = hos_wonder_aspect_target_now();
    // live_size before the present rebuilt: waits, keeps last good render size and the request
    do_live_size(stack, 1);
    SNAP_EQ(good4, 0);
    assert(hos_wonder_aspect_target_now() == want1610c);
    sp_size(stack, &sw, &sh);
    assert(size_of(sw, sh) == is169);
    // present rebuilds, next frame applies
    present_ready(want1610c);
    do_live_size(stack, 1);
    assert(hos_wonder_wide_size == want1610c);
    assert(hos_wonder_window_aspect == 0);
    wonder_wide_ui_active = 0;
    apply_fixed(16.0 / 9.0);
    SNAP_EQ(good4, 0);

    // Window mode before the first present: the real client size can differ from the boot size (DPI scaling). live_size waits
    // for the present to make the window textures instead of failing the boot; the picture applies once they are rebuilt.
    boot("aspect=window\n", 2560, 1440, size_of(1280, 720));
    const Snap window_boot = snap();
    test_ready = 0;
    test_log[0] = 0;
    test_live_pixels = size_of(1000, 1000);
    const uint64_t window_want = hos_wonder_aspect_target_now();
    assert(window_want && window_want != hos_wonder_wide_size);
    do_live_size(stack, 1);
    SNAP_EQ(window_boot, 0);
    assert(strstr(test_log, "aspect apply failed") == NULL);
    assert(hos_wonder_aspect_target_now() == window_want);
    sp_size(stack, &sw, &sh);
    assert(size_of(sw, sh) == hos_wonder_wide_size);
    present_ready(window_want);
    do_live_size(stack, 1);
    assert(hos_wonder_wide_size == window_want);
    assert(hos_wonder_window_aspect == 1);
    sp_size(stack, &sw, &sh);
    assert(size_of(sw, sh) == window_want);

    // A fresh fixed wide boot leaves the live size hooks idle like main (no re-evaluate bit, requested size untouched).
    boot("aspect=32:9\n", 2560, 1440, 0);
    assert(!hos_wonder_live_requested());
    {
        uint8_t stack2[64], preset2[64];
        Ctx c = make_ctx(stack2, preset2, 2560, 1440);
        uint32_t w = 1234, h = 567;
        memcpy(stack2 + 0x10, &w, 4), memcpy(stack2 + 0x14, &h, 4);
        hos_wonder_live_force(&c);
        assert(!(c.x[13] & 0x80000));
        hos_wonder_live_size(&c);
        sp_size(stack2, &w, &h);
        assert(w == 1234 && h == 567);
    }

    // 7. Window mode live after a fixed (fullscreen) start: the display publishes the client size on every resize and
    // fullscreen toggle even when the boot was fixed, and Window mode follows it after fullscreen <-> windowed and drags.
    boot("aspect=16:9\n", 3840, 2160, 0);
    test_live_pixels = size_of(2560, 1440);   // (a fixed-aspect fullscreen start publishes its client area)
    assert(hos_wonder_aspect_set(1, 0.0) == 1);
    assert(hos_wonder_aspect_target_now() == size_of(2560, 1440));
    {
        const uint64_t want = hos_wonder_aspect_target_now();
        present_ready(want);
        uint8_t stack2[64];
        do_live_size(stack2, 1);
        assert(hos_wonder_wide_size == want && hos_wonder_window_aspect == 1);
        assert(hos_wonder_aspect_applied_window() == 1);
    }
    const uint64_t window_follow[] = {
        size_of(1280, 720), size_of(2560, 1440), size_of(1280, 720),   // fullscreen -> windowed -> fullscreen
        size_of(800, 600), size_of(1200, 500), size_of(1000, 900), size_of(640, 960), size_of(1280, 720),
    };
    for (size_t i = 0; i < sizeof window_follow / sizeof *window_follow; i++) {
        resize_window(window_follow[i]);
        assert(hos_wonder_window_aspect == 1);
    }
    // Leaving Window mode live for a fixed shape (16:9) puts the camera back on the picture.
    apply_fixed(16.0 / 9.0);
    assert(hos_wonder_window_aspect == 0 && wonder_tall_scale == 1.0f);

    // Window mode entered live before the window has published any size keeps the applied picture as a fallback, then
    // follows the first published client area instead of rolling the change back.
    boot("aspect=16:9\n", 2560, 1440, 0);
    assert(hos_wonder_aspect_set(1, 0.0) == 1);
    assert(hos_wonder_aspect_target_now() == size_of(2560, 1440));
    {
        const uint64_t want = hos_wonder_aspect_target_now();
        present_ready(want);
        uint8_t stack2[64];
        do_live_size(stack2, 1);
        assert(hos_wonder_wide_size == want && hos_wonder_window_aspect == 1);
        assert(hos_wonder_aspect_applied_window() == 1);
    }
    resize_window(size_of(1280, 720));
    // ... and leaving Window mode live returns to a fixed shape with its camera span reset.
    assert(hos_wonder_aspect_set(0, 16.0 / 9.0) == 1);
    {
        const uint64_t want = hos_wonder_aspect_target_now();
        assert(want == size_of(2560, 1440));
        present_ready(want);
        uint8_t stack2[64];
        do_live_size(stack2, 1);
        assert(hos_wonder_wide_size == want && hos_wonder_window_aspect == 0 && wonder_tall_scale == 1.0f);
    }

    // Window mode started fullscreen: the first present settles the applied window size, then fullscreen -> windowed
    // follows the restored client area and back again.
    boot("aspect=window\n", 3840, 2160, size_of(2560, 1440));
    assert(hos_wonder_window_aspect == 1 && hos_wonder_wide_size == size_of(2560, 1440));
    {
        uint8_t stack2[64];
        present_ready(hos_wonder_wide_size);
        do_live_size(stack2, 1);
        assert(hos_wonder_aspect_applied_window() == 1);
        assert(wonder_live_applied_window == hos_wonder_wide_size);
    }
    resize_window(size_of(1280, 720));
    resize_window(size_of(2560, 1440));
    resize_window(size_of(1920, 1080));
    assert(hos_wonder_window_aspect == 1);

    // 6. DLSS jitter and the narrow-menu rule read the applied ratio (hos_wide_ratio), not the boot one.
    boot("aspect=16:9\n", 2560, 1440, 0);
    const float boot_ratio = hos_wide_ratio;
    assert(hos_wonder_aspect_set(1, 0.0) == 1);
    test_live_pixels = size_of(1280, 800);
    const uint64_t want_ratio = hos_wonder_aspect_target_now();
    assert(want_ratio == size_of(1280, 800));
    present_ready(want_ratio);
    {
        uint8_t stack2[64];
        do_live_size(stack2, 1);
    }
    assert(hos_wonder_wide_size == want_ratio);
    assert(hos_wide_ratio != boot_ratio);
    assert(fabsf(hos_wide_ratio - 1280.0f / 800.0f) < 1e-6f);
    assert(abs(hos_wonder_aspect_applied_ratio() - (int)(1280.0 / 800.0 * 1e6 + 0.5)) <= 2);
    assert(hos_wonder_aspect_applied_window() == 1);

    // (Review round 1) Window mode -> fixed aspect: the Window-mode flag stops, the tall span is cleared, the camera
    // stops offsetting and the view rect returns to the whole picture; a tall span does not widen a fixed picture.
    boot("aspect=window\n", 2560, 1440, size_of(1280, 1024));
    assert(hos_wonder_window_aspect == 1);
    assert(wonder_tall_scale > 1.0f);
    static uint8_t cam_mem[128];
    Ctx span_ctx;
    memset(&span_ctx, 0, sizeof span_ctx);
    float span_in = 9.0f;
    memcpy(span_ctx.vreg[1], &span_in, 4);
    hos_wonder_tall_span(&span_ctx);
    assert(wonder_span_169 == 9.0f);
    float widened;
    memcpy(&widened, span_ctx.vreg[1], 4);
    assert(fabsf(widened - 9.0f * wonder_tall_scale) < 1e-4f);
    Ctx cam_ctx;
    memset(&cam_ctx, 0, sizeof cam_ctx);
    cam_ctx.x[21] = (uint64_t)(uintptr_t)cam_mem;
    float top = 19.5f, bottom = 9.0f, left = -10.0f, right = 10.0f;
    memcpy(cam_ctx.vreg[0], &top, 4), memcpy(cam_ctx.vreg[1], &bottom, 4);
    memcpy(cam_ctx.vreg[2], &left, 4), memcpy(cam_ctx.vreg[3], &right, 4);
    hos_wonder_cam_view(&cam_ctx);
    assert(wonder_view_rect[0] != 0.0f || wonder_view_rect[1] != 0.0f ||
           wonder_view_rect[2] != 1.0f || wonder_view_rect[3] != 1.0f);
    apply_fixed(16.0 / 9.0);
    assert(hos_wonder_window_aspect == 0);
    assert(wonder_tall_scale == 1.0f);
    assert(wonder_span_169 == 0.0f);
    assert(wonder_view_rect[0] == 0.0f && wonder_view_rect[1] == 0.0f &&
           wonder_view_rect[2] == 1.0f && wonder_view_rect[3] == 1.0f);
    Ctx fixed_ctx;
    memset(&fixed_ctx, 0, sizeof fixed_ctx);
    fixed_ctx.x[21] = (uint64_t)(uintptr_t)cam_mem;
    float ftop = 19.5f, fbottom = 9.0f, fleft = -10.0f, fright = 10.0f;
    memcpy(fixed_ctx.vreg[0], &ftop, 4), memcpy(fixed_ctx.vreg[1], &fbottom, 4);
    memcpy(fixed_ctx.vreg[2], &fleft, 4), memcpy(fixed_ctx.vreg[3], &fright, 4);
    hos_wonder_tall_span(&fixed_ctx);
    hos_wonder_cam_view(&fixed_ctx);
    float gtop, gbottom, gleft, gright;
    memcpy(&gtop, fixed_ctx.vreg[0], 4), memcpy(&gbottom, fixed_ctx.vreg[1], 4);
    memcpy(&gleft, fixed_ctx.vreg[2], 4), memcpy(&gright, fixed_ctx.vreg[3], 4);
    assert(gtop == ftop && gbottom == fbottom && gleft == fleft && gright == fright);
    assert(wonder_view_rect[0] == 0.0f && wonder_view_rect[1] == 0.0f &&
           wonder_view_rect[2] == 1.0f && wonder_view_rect[3] == 1.0f);

    // (Review round 1) Old files (no aspect=) keep the output's own pixels at boot; a live target at that same ratio
    // keeps them too, and a live target matches a fresh aspect= launch.
    test_sw = 1920, test_sh = 1080;
    boot("ultrawide=1\noptions_version=6\n", 1366, 768, 0);
    assert(hos_wonder_wide_size == size_of(1366, 768));
    assert(hos_wonder_aspect_set(0, 1366.0 / 768.0) == 1);
    assert(hos_wonder_aspect_target_now() == size_of(1366, 768));
    boot("aspect=16:9\n", 1366, 768, 0);
    assert(hos_wonder_wide_size == size_of(1368, 768));
    boot("aspect=4:3\n", 1366, 768, 0);
    assert(hos_wonder_wide_size == size_of(1024, 768));
    apply_fixed(16.0 / 9.0);
    assert(hos_wonder_wide_size == size_of(1368, 768));
    remove("wonder_aspect_live_test.ini");
    puts("PASS: live aspect state: boot/live equivalence, bit-exact return, resizes without drift, failed applies roll back, DLSS ratio tracks applied");
    return 0;
}
'''


def menu_fixture():
    menu = (ROOT / "gpu/vk/vk_menu.cpp").read_text(encoding="utf-8")
    source = (ROOT / "tests").as_posix()
    import sys
    if source not in sys.path:
        sys.path.insert(0, source)
    from menu_model_fixture import output_engine
    engine = output_engine(ROOT, "/// The Aspect ratio row (ultrawide=):")
    helpers = menu[menu.index("std::string aspect_key_read;"):menu.index("/// (longshot) The Aspect ratio and Output resolution rows' ends")]
    outputs_sync = menu[menu.index("void outputs_sync() {"):menu.index("\n}\n", menu.index("void outputs_sync() {")) + 3]
    aspect_follow = menu[menu.index("/// When Output resolution changes"):menu.index("void set_row(Row& r, int v, int dir, bool keep = true) {")]
    set_row = menu[menu.index("void set_row(Row& r, int v, int dir, bool keep = true) {"):menu.index("\n}\n", menu.index("void set_row(Row& r, int v, int dir, bool keep = true) {")) + 3]
    aspect_tick = menu[menu.index("void aspect_live_tick() {"):menu.index("\n}\n", menu.index("void aspect_live_tick() {")) + 3]
    return r'''
#include <algorithm>
#include <atomic>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#include "host/hos_wide_size.h"
#include "gpu/vk/display_modes.h"
#include "gpu/vk/menu_restart.h"
#include "gpu/vk/upscaler_rows.h"
#include "gpu/vk/compat/longshot_env.h"
using namespace mkwvk;
namespace ur = upscaler_rows;
namespace menu { struct Setting {
    int (*step_fn)(int, int) = nullptr;
    void (*on_change)(int) = nullptr;
}; }
struct { int output_res = 0, ultrawide = 0, handheld = 0, preset = 0, dlss = 0, resolution = 0, framegen_by = 0, hdr = 0,
         transition_autosave = 0, anisotropy = 0, dlss_model = 0, debug_tools = 0, budget = 0; } opts;
struct Row { int* value; int lo = 0, hi = 0, step = 1; const menu::Setting* setting = nullptr; bool preset_exempt = true; };
Row rows[2];
int output_pick = 0;
int ultrawide_read = 1;
static uint32_t screen_w = 1920, screen_h = 1080;
bool screen_size(uint32_t* w, uint32_t* h) { if (!screen_w || !screen_h) return false; *w = screen_w; *h = screen_h; return true; }
bool host_screen_size(uint32_t* w, uint32_t* h) { return screen_size(w, h); }
std::vector<display_modes::Size> screen_modes() { return {{1920, 1080}, {2560, 1600}, {3440, 1440}}; }
void logf(const char*, ...) {}
struct Host { int version = 52; int (*wonder_aspect_set)(int, double) = nullptr; uint64_t (*wonder_wide_size)() = nullptr;
              int (*ab_value)(const char*, int) = nullptr; };
Host host_value; Host* host = &host_value;
static int saves = 0, callback_mode = -1;
static double callback_ratio = 0;
static int callback_result = 1;
static int aspect_callback(int mode, double ratio) { callback_mode = mode; callback_ratio = ratio; return callback_result; }
static int host_failed = 0, host_applied_window = 0, host_applied_ratio = 1777778;
static int ab_value_cb(const char* name, int normal) {
    if (!strcmp(name, "WONDER_ASPECT_FAILED")) return host_failed;
    if (!strcmp(name, "WONDER_ASPECT_APPLIED_WINDOW")) return host_applied_window;
    if (!strcmp(name, "WONDER_ASPECT_APPLIED_RATIO")) return host_applied_ratio;
    return normal;
}
static uint64_t test_wide = 0;
static uint64_t wide_callback() { return test_wide; }
''' + engine + helpers + r'''
static void save() { saves++; }
static bool row_fixed(const int*) { return false; }
static bool output_forced() { return false; }
Out output_preview_target{};
int debug_warning = 0, debug_warning_choice = 0;
bool menu_refresh = false;
static bool request_native_preview(Out) { return false; }
static int upscaler() { return 0; }
static unsigned upscalers_available() { return 0; }
static bool framegen_by_dlss_offered() { return true; }
static bool stops_at_ends(const Row&) { return false; }
static void apply_preset(int) {}
static void sync_transition_autosave() {}
static void samplers_changed() {}
static void temporal_reset_failure() {}
static void prompts_at_once(const Row&) {}
namespace mr = menu_restart;
mr::State restart_state;
int restart_slot_of(const Row& r) { return r.value == &opts.ultrawide ? 0 : 1; }
void restart_values(int* now) { now[0] = *rows[0].value; now[1] = *rows[1].value; }
static std::atomic<int> hdr_request_atomic{0};
''' + outputs_sync + "\n" + aspect_follow + "\n" + set_row + "\n" + aspect_tick + r'''
static void expect_output_display(const char* label, uint32_t w, uint32_t h) {
    assert(strcmp(tx_output_res(opts.output_res), label) == 0);
    const Out o = shown_output();
    assert(o.w == w && o.h == h);
    uint32_t gw, gh;
    game_size(1.0f, gw, gh);
    assert(gw == w && gh == h);
}
int main() {
    rows[0] = {&opts.ultrawide, 0, 2, 1, nullptr, true};
    rows[1] = {&opts.output_res, 0, 0, 1, nullptr, true};
    host_value.version = 52;
    host_value.wonder_aspect_set = aspect_callback;
    host_value.wonder_wide_size = wide_callback;
    host_value.ab_value = ab_value_cb;
    // Old options file without aspect= loads as before (ultrawide + output_res shape).
    aspect_key_read.clear(); aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    screen_w = 1920; screen_h = 1080;
    opts.output_res = parse_output("2560x1440"); opts.ultrawide = 1;
    outputs_sync();
    assert(aspect_shape(opts.ultrawide) == "16:9" && opts.output_res == parse_output("2560x1440"));
    assert(aspect_text_value(opts.ultrawide) == "monitor");   // 16:9 on a 16:9 monitor is the monitor's shape
    opts.output_res = parse_output("3440x1440"); opts.ultrawide = 1;
    test_wide = (uint64_t)1440 << 32 | 3440;
    outputs_sync();
    assert(aspect_shape(opts.ultrawide) == "21:9" && opts.output_res == parse_output("3440x1440"));
    assert(aspect_text_value(opts.ultrawide) == "43:18");
    test_wide = 0;
    // Optional round trip of the saved aspect= text with the output resolution kept.
    const std::string saved_text = aspect_text_value(opts.ultrawide);
    aspect_key_read = saved_text; aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    opts.output_res = parse_output("2560x1440"); opts.ultrawide = 0;
    outputs_sync();
    assert(aspect_shape(opts.ultrawide) == "21:9");
    assert(opts.output_res == parse_output("2560x1440"));
    assert(aspect_text_value(opts.ultrawide) == saved_text);
    // aspect= wins over a 16:9 or own-shape output_res; output_res is not changed by it.
    aspect_key_read = "16:9"; aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    opts.output_res = parse_output("3440x1440"); opts.ultrawide = 1;
    outputs_sync();
    assert(aspect_shape(opts.ultrawide) == "16:9" && opts.output_res == parse_output("3440x1440"));
    // Monitor's shape follows the screen; Window is a value of its own.
    screen_w = 3440; screen_h = 1440;
    aspect_key_read = "monitor"; aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    opts.output_res = parse_output("2560x1440"); opts.ultrawide = 0;
    outputs_sync();
    assert(aspect_shape(opts.ultrawide) == "21:9" && aspect_text_value(opts.ultrawide) == "monitor");
    screen_w = 1920; screen_h = 1080;
    aspect_key_read = "window"; aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    outputs_sync();
    assert(opts.ultrawide == aspect_window_value() && aspect_text_value(opts.ultrawide) == "window");
    // Aspect ratio change leaves output_res unchanged and is not pending a restart when the host accepts it live.
    opts = {};
    opts.output_res = parse_output("2560x1440"); opts.ultrawide = 0;
    aspect_key_read = "16:9"; aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    outputs_sync();
    restart_state = {};
    restart_state.add(opts.ultrawide);
    restart_state.add(opts.output_res);
    callback_result = 1; saves = 0;
    const int old_output = opts.output_res;
    set_row(rows[0], aspect_index("21:9"), 1);
    assert(opts.output_res == old_output);
    assert(callback_mode == 0 && fabs(callback_ratio - output_shapes()[aspect_index("21:9")].r) < 1e-9);
    assert(saves == 1 && aspect_shape(opts.ultrawide) == "21:9");
    int now[2] = {*rows[0].value, *rows[1].value};
    assert(restart_state.pending(now) == 0);
    assert(opts.output_res == old_output);
    // A host refusal keeps the restart prompt for that transition.
    callback_result = 0;
    set_row(rows[0], aspect_index("16:9"), 1);
    assert(opts.output_res == old_output);
    now[0] = *rows[0].value; now[1] = *rows[1].value;
    assert(restart_state.pending(now) == 1u);
    // From a 16:9 boot, a change to a wide or tall shape the host needs a restart for is saved for the next start but
    // stays pending (the row's "After restart" state and close-menu prompt); returning to 16:9 clears it.
    opts = {};
    opts.output_res = parse_output("2560x1440"); opts.ultrawide = aspect_index("16:9");
    aspect_key_read = "16:9"; aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    outputs_sync();
    restart_state = {};
    restart_state.add(opts.ultrawide);
    restart_state.add(opts.output_res);
    callback_result = 0; callback_mode = -1; saves = 0;
    set_row(rows[0], aspect_index("21:9"), 1);
    assert(callback_mode == 0 && saves == 1 && aspect_shape(opts.ultrawide) == "21:9");
    assert(opts.output_res == parse_output("2560x1440"));
    now[0] = *rows[0].value; now[1] = *rows[1].value;
    assert(restart_state.pending(now) == 1u);
    set_row(rows[0], aspect_index("16:10"), 1);
    assert(callback_mode == 0 && saves == 2 && aspect_shape(opts.ultrawide) == "16:10");
    assert(opts.output_res == parse_output("2560x1440"));
    now[0] = *rows[0].value; now[1] = *rows[1].value;
    assert(restart_state.pending(now) == 1u);
    set_row(rows[0], aspect_index("4:3"), 1);
    assert(callback_mode == 0 && saves == 3 && aspect_shape(opts.ultrawide) == "4:3");
    assert(opts.output_res == parse_output("2560x1440"));
    now[0] = *rows[0].value; now[1] = *rows[1].value;
    assert(restart_state.pending(now) == 1u);
    callback_result = 1;
    set_row(rows[0], aspect_index("16:9"), 1);
    assert(callback_mode == 2 && saves == 4 && aspect_shape(opts.ultrawide) == "16:9");   // (monitor's shape)
    assert(opts.output_res == parse_output("2560x1440"));
    now[0] = *rows[0].value; now[1] = *rows[1].value;
    assert(restart_state.pending(now) == 0);
    // (Review round 1) A live apply that fails at the host is reported back: the row and its saved value go back to the
    // last picture the host applied (no pending restart, the failed value is not kept as the applied one).
    opts = {};
    opts.output_res = parse_output("2560x1440"); opts.ultrawide = 0;
    aspect_key_read = "16:9"; aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    outputs_sync();
    restart_state = {};
    restart_state.add(opts.ultrawide);
    restart_state.add(opts.output_res);
    host_failed = 0; host_applied_window = 0; host_applied_ratio = (int)(16.0 / 9.0 * 1e6 + 0.5);
    aspect_live_tick();   // (records the host's failure count at the start)
    callback_result = 1; saves = 0;
    set_row(rows[0], aspect_index("21:9"), 1);
    assert(saves == 1 && aspect_shape(opts.ultrawide) == "21:9");
    host_applied_ratio = (int)(callback_ratio * 1e6 + 0.5);
    aspect_live_tick();   // (the host applied it: now the applied value)
    assert(saves == 1 && aspect_shape(opts.ultrawide) == "21:9");
    set_row(rows[0], aspect_index("16:9"), 1);
    assert(saves == 2 && aspect_shape(opts.ultrawide) == "16:9");
    host_failed = 1;   // (the host rolled back to 21:9: the 16:9 apply failed)
    aspect_live_tick();
    assert(aspect_shape(opts.ultrawide) == "21:9");
    assert(opts.output_res == parse_output("2560x1440"));
    assert(saves == 3);
    int now2[2] = {*rows[0].value, *rows[1].value};
    assert(restart_state.pending(now2) == 0);
    const std::string kept_text = aspect_text_value(opts.ultrawide);
    assert(aspect_text_value(aspect_index("16:9")) != kept_text);
    assert(aspect_text_value(aspect_index("21:9")) == kept_text);
    aspect_live_tick();
    assert(saves == 3 && aspect_shape(opts.ultrawide) == "21:9");
    // Output resolution within the Aspect ratio row's shape saves the new size's exact ratio (both menus go through
    // set_row): 3840x1600 (12:5) -> 5120x2160 saves 64:27 and a restart's host picture is native 5120x2160.
    opts = {};
    screen_w = 1920; screen_h = 1080;
    opts.output_res = parse_output("3840x1600"); opts.ultrawide = 1;
    test_wide = (uint64_t)1600 << 32 | 3840;
    aspect_key_read.clear(); aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    outputs_sync();
    assert(aspect_shape(opts.ultrawide) == "21:9" && aspect_text_value(opts.ultrawide) == "12:5");
    set_row(rows[1], parse_output("5120x2160"), 0);
    assert(opts.output_res == parse_output("5120x2160") && aspect_shape(opts.ultrawide) == "21:9");
    assert(aspect_text_value(opts.ultrawide) == "64:27");
    {
        int aw = 0, am = 0; double ar = 0.0;
        assert(hos_aspect_text_parse(aspect_text_value(opts.ultrawide).c_str(), &aw, &am, &ar) && !aw && !am);
        unsigned pw = 0, ph = 0;
        hos_wonder_aspect_picture(5120, 2160, ar, &pw, &ph);
        assert(pw == 5120 && ph == 2160 && hos_wonder_full_own_shape(5120, 2160, ar));
    }
    // 16:9 -> 21:9 -> 5120x2160 saves exact 64:27 as well (not the literal 21:9 ratio).
    opts = {};
    opts.output_res = parse_output("3840x2160"); opts.ultrawide = aspect_index("16:9");
    aspect_key_read = "16:9"; aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    test_wide = (uint64_t)2160 << 32 | 3840;
    outputs_sync();
    callback_result = 1; saves = 0;
    set_row(rows[0], aspect_index("21:9"), 1);
    assert(saves == 1 && aspect_shape(opts.ultrawide) == "21:9");
    set_row(rows[1], parse_output("5120x2160"), 0);
    assert(aspect_text_value(opts.ultrawide) == "64:27");
    // 3840x1600 -> 5120x2160 with a legacy saved aspect=21:9 repairs the ratio; 5120x2160 -> 3840x1600 saves 12:5.
    opts = {};
    opts.output_res = parse_output("5120x2160"); opts.ultrawide = aspect_index("21:9");
    aspect_key_read = "21:9"; aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    test_wide = (uint64_t)2160 << 32 | 5120;
    outputs_sync();
    assert(aspect_text_value(opts.ultrawide) == "21:9");
    set_row(rows[1], parse_output("3840x1600"), 0);
    assert(aspect_text_value(opts.ultrawide) == "12:5");
    set_row(rows[1], parse_output("5120x2160"), 0);
    assert(aspect_text_value(opts.ultrawide) == "64:27");
    // 32:9: 3840x1080 -> 7680x2160 keeps exact 32:9 and a restart's host picture is native 7680x2160.
    opts = {};
    opts.output_res = parse_output("3840x1080"); opts.ultrawide = 1;
    test_wide = (uint64_t)1080 << 32 | 3840;
    aspect_key_read.clear(); aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    outputs_sync();
    assert(aspect_shape(opts.ultrawide) == "32:9" && aspect_text_value(opts.ultrawide) == "32:9");
    set_row(rows[1], parse_output("7680x2160"), 0);
    assert(opts.output_res == parse_output("7680x2160") && aspect_text_value(opts.ultrawide) == "32:9");
    {
        int aw = 0, am = 0; double ar = 0.0;
        assert(hos_aspect_text_parse(aspect_text_value(opts.ultrawide).c_str(), &aw, &am, &ar) && !aw && !am);
        unsigned pw = 0, ph = 0;
        hos_wonder_aspect_picture(7680, 2160, ar, &pw, &ph);
        assert(pw == 7680 && ph == 2160 && hos_wonder_full_own_shape(7680, 2160, ar));
    }
    screen_w = 1920; screen_h = 1080;
    // A runtime 5120x2160 -> 4416x1864 fallback reports the actual applied size while the saved 5120 request stays.
    // An older file without aspect= must not save the fallback picture's ratio over the 5120 request.
    opts = {};
    opts.output_res = parse_output("5120x2160"); opts.ultrawide = 1;
    test_wide = (uint64_t)1864 << 32 | 4416;
    aspect_key_read.clear(); aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    outputs_sync();
    assert(output_at(opts.output_res).w == 5120 && output_at(opts.output_res).h == 2160);
    assert(aspect_shape(opts.ultrawide) == "21:9" && aspect_text_value(opts.ultrawide) == "64:27");
    opts = {};
    opts.output_res = parse_output("5120x2160"); opts.ultrawide = aspect_index("21:9");
    aspect_key_read = "64:27"; aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    test_wide = (uint64_t)1864 << 32 | 4416;
    outputs_sync();
    assert(output_at(opts.output_res).w == 5120 && output_at(opts.output_res).h == 2160);
    assert(opts.output_res == parse_output("5120x2160"));
    assert(running_output.w == 4416 && running_output.h == 1864);
    test_wide = (uint64_t)2160 << 32 | 5120;
    outputs_poll_running();
    assert(running_output.w == 5120 && running_output.h == 2160);
    test_wide = 0;
    // --- Pending Aspect ratio restart keeps the queued Output resolution even when its ID is output_started.
    // Boot a fixed ultrawide shape with a 4K Output resolution and the host's applied 4416x1864 cap.
    opts = {};
    screen_w = 1920; screen_h = 1080;
    opts.output_res = parse_output("3840x2160");
    opts.ultrawide = aspect_index("21:9");
    assert(aspect_shape(opts.ultrawide) == "21:9" && output_at(opts.output_res).w == 3840 && output_at(opts.output_res).h == 2160);
    aspect_key_read = "21:9"; aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    test_wide = (uint64_t)1864 << 32 | 4416;
    outputs_sync();
    assert(opts.output_res == output_started && aspect_started == opts.ultrawide);
    expect_output_display("4416x1864", 4416, 1864);
    restart_state = {};
    restart_state.add(opts.ultrawide);
    restart_state.add(opts.output_res);
    const int saved_choice = opts.output_res;
    callback_result = 0;   // the host refuses leaving the fixed 21:9 boot shape for 16:9
    set_row(rows[0], aspect_index("16:9"), 1);
    now[0] = *rows[0].value; now[1] = *rows[1].value;
    assert(restart_state.pending(now) == 1u && opts.output_res == output_started);
    assert(aspect_started == aspect_index("21:9"));
    expect_output_display("3840x2160", 3840, 2160);   // queued, not the host's running 4416x1864 fallback
    // Save/reload: the saved 16:9 monitor shape and 4K request launch at the queued 3840x2160.
    assert(output_at(opts.output_res).w == 3840 && output_at(opts.output_res).h == 2160 && parse_output("3840x2160") == opts.output_res);
    int aw = 0, am = 0; double ar = 0.0;
    assert(hos_aspect_text_parse(aspect_text_value(opts.ultrawide).c_str(), &aw, &am, &ar) && !aw);
    if (am) ar = (double)screen_w / screen_h;
    assert(ar > 0.0);
    unsigned pw = 0, ph = 0;
    hos_wonder_aspect_picture(3840, 2160, ar, &pw, &ph);
    assert(pw == 3840 && ph == 2160);
    // Arrows walk 16:9 sizes: no Right arrow at 4K, Left steps down, Right steps back; aspect pending stays.
    assert(step_output_choice(saved_choice, 1) == saved_choice);
    const int down = step_output_choice(saved_choice, -1);
    assert(down != saved_choice && dm::ratio_name(size_of(output_at(down))) == "16:9");
    assert(step_output_choice(down, 1) == saved_choice);
    const Out down_pic = picture_for(down);
    assert(down_pic.w <= 3840 && down_pic.h <= 2160 && (down_pic.w < 3840 || down_pic.h < 2160));
    set_row(rows[1], down, 0);
    now[0] = *rows[0].value; now[1] = *rows[1].value;
    assert(restart_state.pending(now) == 3u && opts.output_res == down);
    {
        bool native = false;
        const Out p = picture_for(down, &native);
        char label[64];
        snprintf(label, sizeof label, "%ux%u%s", p.w, p.h, native ? " (native)" : down ? "" : " (reduced)");
        assert(strcmp(tx_output_res(down), label) == 0);
        const Out sh = shown_output();
        assert(sh.w == p.w && sh.h == p.h);
        uint32_t gw = 0, gh = 0;
        game_size(1.0f, gw, gh);
        assert(gw == p.w && gh == p.h);
    }
    set_row(rows[1], saved_choice, 0);
    now[0] = *rows[0].value; now[1] = *rows[1].value;
    assert(restart_state.pending(now) == 1u && opts.output_res == output_started);
    expect_output_display("3840x2160", 3840, 2160);
    // Cancel the aspect change back to the started 21:9: the truthful runtime fallback returns.
    callback_result = 0;
    set_row(rows[0], aspect_index("21:9"), 1);
    now[0] = *rows[0].value; now[1] = *rows[1].value;
    assert(restart_state.pending(now) == 0 && opts.ultrawide == aspect_index("21:9"));
    expect_output_display("4416x1864", 4416, 1864);
    // Stepping Output resolution down and back with no pending change restores the fallback at the started ID too.
    set_row(rows[1], down, 0);
    now[0] = *rows[0].value; now[1] = *rows[1].value;
    assert(restart_state.pending(now) == 2u);
    assert(shown_output().w == down_pic.w && shown_output().h == down_pic.h);
    set_row(rows[1], saved_choice, 0);
    now[0] = *rows[0].value; now[1] = *rows[1].value;
    assert(restart_state.pending(now) == 0);
    expect_output_display("4416x1864", 4416, 1864);
    // Live Window mode applies without a pending restart and still shows the host's applied window picture, while the
    // saved start's aspect stays for save().
    opts = {};
    opts.output_res = parse_output("3840x2160");
    opts.ultrawide = aspect_index("16:9");
    aspect_key_read = "16:9"; aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    test_wide = (uint64_t)2160 << 32 | 3840;
    outputs_sync();
    restart_state = {};
    restart_state.add(opts.ultrawide);
    restart_state.add(opts.output_res);
    callback_result = 1;
    const int win = aspect_window_value();
    assert(win >= 0);
    set_row(rows[0], win, 1);
    now[0] = *rows[0].value; now[1] = *rows[1].value;
    assert(restart_state.pending(now) == 0 && opts.ultrawide == win);
    assert(aspect_started == aspect_index("16:9"));
    test_wide = (uint64_t)720 << 32 | 1280;
    outputs_poll_running();
    assert(running_output.w == 1280 && running_output.h == 720);
    expect_output_display("1280x720", 1280, 720);
    // 32:9 boot with the 4K request: the host's 5400x1520 cap is shown while running; a refused 16:9 change queues 4K;
    // cancelling back returns to the applied 32:9 picture, and the 32:9 arrows stay on 32:9 choices both ways.
    opts = {};
    opts.output_res = parse_output("3840x2160");
    opts.ultrawide = aspect_index("32:9");
    assert(aspect_shape(opts.ultrawide) == "32:9");
    aspect_key_read = "32:9"; aspect_saved_ratio_valid = 0; aspect_saved_shape.clear();
    test_wide = (uint64_t)1520 << 32 | 5400;
    outputs_sync();
    assert(opts.output_res == output_started && aspect_started == opts.ultrawide);
    expect_output_display("5400x1520", 5400, 1520);
    restart_state = {};
    restart_state.add(opts.ultrawide);
    restart_state.add(opts.output_res);
    callback_result = 0;
    set_row(rows[0], aspect_index("16:9"), -1);
    now[0] = *rows[0].value; now[1] = *rows[1].value;
    assert(restart_state.pending(now) == 1u && opts.output_res == output_started);
    expect_output_display("3840x2160", 3840, 2160);
    set_row(rows[0], aspect_index("32:9"), 1);
    now[0] = *rows[0].value; now[1] = *rows[1].value;
    assert(restart_state.pending(now) == 0);
    expect_output_display("5400x1520", 5400, 1520);
    {
        opts.ultrawide = aspect_index("32:9");
        const int id32 = parse_output("5120x1440");
        assert(dm::ratio_name(size_of(output_at(id32))) == "32:9");
        for (int dir : {-1, 1}) {
            const int stepped = step_output_choice(id32, dir);
            assert(output_shape_of(stepped) == aspect_index("32:9"));
        }
    }
    test_wide = 0;
    std::puts("PASS: aspect menu: old files load as before, aspect= wins and round trips, output_res stays, live changes are live and wide/tall UI refusals keep the restart prompt");
    return 0;
}
'''


def panel_fixture():
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    fn = draw[draw.index("static bool wonder_panel("):draw.index("\n// Wonder's layout programs use 16:9 coordinates on any framebuffer.")]
    group = draw[draw.index("static int wonder_course_intro_group("):draw.index("\n/// p: the draw's program")]
    map_hud = draw[draw.index("static bool wonder_map_hud_opens("):draw.index("\n// The course-intro loading screen's anchored groups")]
    return r'''
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include "gpu/vk/wonder_plan.h"
struct Program { uint64_t key; };
struct nvn_p_bind_buf { uint64_t addr; uint64_t size; };
struct NvnState { nvn_p_bind_buf ubo[1][1]; };
struct Pass {
    bool wonder_map_hud = false;
    bool wonder_course_intro = false;
    int wonder_intro_group = 0;
};
static uint64_t code_key(const Program& p) { return p.key; }
static uint8_t ub[0x300];
static int sampled_mode = 0;
static uint32_t sm_w[2], sm_h[2];
static void sample(uint32_t w0, uint32_t h0, uint32_t w1 = 0, uint32_t h1 = 0) {
    sampled_mode = 3;
    sm_w[0] = w0, sm_h[0] = h0, sm_w[1] = w1, sm_h[1] = h1;
}
static bool ub_read(uint64_t addr, void* dst, uint64_t n) {
    if (addr < (uint64_t)(uintptr_t)ub || n > sizeof ub || addr - (uint64_t)(uintptr_t)ub > sizeof ub - n) return false;
    std::memcpy(dst, (const void*)(uintptr_t)addr, (size_t)n);
    return true;
}
static bool wonder_sampled_size(size_t i, uint32_t w, uint32_t h) {
    if (sampled_mode == 0) return i == 0 && w == 640 && h == 640;
    if (sampled_mode == 1) return i == 0 && w == 8 && h == 8;
    if (sampled_mode == 2) return i == 0 ? (w == 16 && h == 16) : (w == 2 && h == 2);
    return i < 2 && w == sm_w[i] && h == sm_h[i];
}
''' + fn + r'''
''' + group + r'''
''' + map_hud + r'''
static void model(float sx, float sy, float x, float y, float angle = 0.0f) {
    float m[8] = {sx, 0.0f, 0.0f, x, 0.0f, sy, 0.0f, y};
    m[1] = angle;
    std::memcpy(ub + 0x40, m, sizeof m);
}
static void quad(float w, float h) {
    float q[4] = {w, h, 0.0f, 0.0f};
    std::memcpy(ub + 0x210, q, sizeof q);
}
static void quad_at(float w, float h, float x, float y) {
    float q[4] = {w, h, x, y};
    std::memcpy(ub + 0x210, q, sizeof q);
}
static void glyph(float g0, float g3, float g5, float g7) {
    float g[8] = {g0, 0.0f, 0.0f, g3, 0.0f, g5, 0.0f, g7};
    std::memcpy(ub, g, sizeof g);
}
static NvnState state() {
    NvnState s{};
    s.ubo[0][0].addr = (uint64_t)(uintptr_t)ub;
    s.ubo[0][0].size = sizeof ub;
    return s;
}
int main() {
    const Program backdrop{0x17eae0d5631a64d9ULL}, edge{0xdb4df6bed55689e8ULL};
    NvnState s = state();
    // A whole-canvas backdrop is a panel (fills the window at ui_scale 1).
    sampled_mode = 0; model(1, 1, 0, 0); quad(1920, 1080);
    assert(wonder_panel(s, backdrop));
    quad(2580, 1080);
    assert(wonder_panel(s, backdrop));
    // A dialogue box's smaller panel follows the fitted UI layout instead of stretching over the whole window.
    quad(1280, 440);
    assert(!wonder_panel(s, backdrop));
    quad(1920, 440);
    assert(!wonder_panel(s, backdrop));
    // Moved or scaled backdrop quads stay as they were.
    quad(1920, 1080); model(1, 1, 10, 0);
    assert(!wonder_panel(s, backdrop));
    model(0.5f, 1, 0, 0);
    assert(!wonder_panel(s, backdrop));
    // A fresh fixed wide fitted shape keeps main's panel classification: any whole-canvas backdrop panel is a panel,
    // and the course intro's zigzag strip is not specially classified.
    sampled_mode = 0; model(1, 1, 0, 0); quad(1920, 440);
    assert(wonder_panel(s, backdrop, true));
    quad(1920, 1080);
    assert(wonder_panel(s, backdrop, true));
    sample(64, 64); model(1, 1, 0, 0); quad_at(1920, 32, -960, 0);
    assert(!wonder_panel(s, backdrop, true));
    sampled_mode = 0; model(1, 1, 0, 0); quad(1920, 1080);
    // Main-menu stripe.
    sampled_mode = 1; model(1, 1, 0, 400, -0.08716f);
    assert(wonder_panel(s, backdrop));
    model(1, 1, 50, 400, -0.08716f);
    assert(!wonder_panel(s, backdrop));
    // Menu edge uses its full-width check.
    sampled_mode = 2; model(1, 1, 0, 0);
    quad(1920, 20);
    assert(wonder_panel(s, edge));
    quad(800, 20);
    assert(!wonder_panel(s, edge));
    // The course intro's full-width zigzag strip is a full-canvas band too (not a fitted card or panel).
    sample(64, 64); model(1, 1, 0, 0); quad_at(1920, 32, -960, 0);
    assert(wonder_panel(s, backdrop));
    quad_at(800, 32, -400, 0);
    assert(!wonder_panel(s, backdrop));
    quad_at(1920, 32, -960, 0); model(1, 1, 10, 0);
    assert(!wonder_panel(s, backdrop));

    // The course intro's anchored groups are classified by their materials, independent of their animated position.
    const Program title{0x3678d4e334c59348ULL}, shadow{0xf71d3090df626f8aULL}, fill{0x76644328dc442686ULL};
    const Program btn{0x46cbdd20fb67741aULL};
    Pass ps{};
    assert(wonder_course_intro_group(ps, title) == 0);   // (outside a course intro)
    ps.wonder_course_intro = true;
    sample(2048, 11264);
    assert(wonder_course_intro_group(ps, title) == 2 && ps.wonder_intro_group == 2);
    assert(wonder_course_intro_group(ps, shadow) == 2);   // cached shadow follows the title
    sample(2048, 512);   // (the tips line's smaller font)
    assert(wonder_course_intro_group(ps, title) == 0 && ps.wonder_intro_group == 0);
    sample(320, 320, 2, 2);
    assert(wonder_course_intro_group(ps, btn) == 1 && ps.wonder_intro_group == 1);
    sample(48, 96);
    assert(wonder_course_intro_group(ps, fill) == 3 && ps.wonder_intro_group == 3);
    sample(48, 48);
    assert(wonder_course_intro_group(ps, backdrop) == 3);   // stars stay with the difficulty row
    sample(96, 192);
    assert(wonder_course_intro_group(ps, fill) == 0);   // Select Badge pill is not anchored
    sample(160, 160);
    ps.wonder_intro_group = 3;
    assert(wonder_course_intro_group(ps, fill) == 0);   // plant silhouette/fills end a group

    // The World Map HUD keeps the counter bar, lock fills and lock-count digits in the docked group without taking
    // unrelated draws (the selected-map-node marker at (-882, 278) stays world-anchored).
    Pass hud{};
    sample(460, 224); model(1, 1, -882, 278);
    assert(!wonder_map_hud(hud, s, backdrop) && !hud.wonder_map_hud);
    // While it fades in the group slides down and its bar comes last: the icons open it too.
    sample(80, 80); model(0.8f, 0.8f, -808, 485);
    assert(wonder_map_hud(hud, s, fill) && hud.wonder_map_hud);
    hud = {};
    sample(160, 160); model(0.8f, 0.8f, -892, 481.6f);
    assert(wonder_map_hud(hud, s, backdrop) && hud.wonder_map_hud);
    hud = {};
    const Program fading{0xdb4df6bed55689e8ULL};
    sample(320, 320, 2, 2); model(0.8f, 0.8f, -632.4f, 484.7f);
    assert(wonder_map_hud(hud, s, fading) && hud.wonder_map_hud);
    hud = {};
    sample(80, 80); model(1, 1, -808, 485);
    assert(!wonder_map_hud(hud, s, fill) && !hud.wonder_map_hud);
    sample(44, 88); model(1, 1, -960, 482.4f);
    assert(wonder_map_hud(hud, s, fill) && hud.wonder_map_hud);
    hud = {};
    sample(44, 88); model(1, 1, -960, 475);
    assert(wonder_map_hud(hud, s, backdrop) && hud.wonder_map_hud);
    sample(48, 112); model(1, 1, -887, 408);
    assert(wonder_map_hud(hud, s, fill));
    model(1, 1, 29, -264);
    assert(!wonder_map_hud(hud, s, fill));
    const Program glyph59{0x59d456a771f4bd6dULL};
    s.ubo[0][0].size = 128;
    glyph(1.0f, -881.0f, -1.0f, 406.0f);
    assert(wonder_map_hud(hud, s, glyph59));   // lock-count digit
    glyph(1.0f, -300.0f, -1.0f, 200.0f);
    assert(!wonder_map_hud(hud, s, glyph59));
    glyph(0.804f, -885.0f, -1.43f, 831.0f);
    assert(wonder_map_hud(hud, s, glyph59));   // top-left counter digits still dock
    hud = {};
    glyph(0.804f, -800.0f, -1.43f, 849.0f);
    assert(!wonder_map_hud(hud, s, glyph59));   // (nothing of the group drawn yet)
    glyph(0.804f, -885.0f, -1.43f, 849.0f);
    assert(wonder_map_hud(hud, s, glyph59) && hud.wonder_map_hud);   // the first digits of the fade
    glyph(0.804f, -800.0f, -1.43f, 800.0f);
    assert(wonder_map_hud(hud, s, glyph59));
    s.ubo[0][0].size = sizeof ub;

    // The map card follows the game's fitted layout coordinates (the same 16:9 units the rest of the map uses).
    const float w = 4416.0f, h = 1864.0f, cx = 585.0f, cy = 96.0f;
    const auto plan = wonder_plan::plan(w, h);
    const auto card = wonder_plan::map_card(w, h, plan, cx, cy);
    assert(std::fabs(card.x + (cx + wonder_plan::kLayoutW * 0.5f) * card.k - (0.5f * w + cx * plan.k)) < 0.01f);
    std::puts("PASS: WONDER_PANEL: backdrops, jag strip, course-intro groups, map HUD lock group and card placement");
    return 0;
}
'''


def band_fixture():
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    native = draw[draw.index("static bool wonder_native_ui_target("):draw.index("\n\nstruct WonderPauseCursor")]
    band = draw[draw.index("struct WonderBand"):draw.index("\n// (private live-size spike) The game's 16:9 view")]
    return r'''
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
struct Program { uint64_t key; };
struct nvn_p_bind_buf { uint64_t addr; uint64_t size; };
struct NvnState { nvn_p_bind_buf ubo[1][1]; };
struct Targets { uint32_t width, height; };
struct MkwVkHost {
    int version;
    uint64_t (*wonder_wide_size)(void);
    int (*wonder_wide_ui)(void);
};
static const MkwVkHost* host;
static uint32_t test_wide_w, test_wide_h;
static int test_wide_ui;
static uint64_t wide_size_cb(void) { return (uint64_t)test_wide_h << 32 | test_wide_w; }
static int wide_ui_cb(void) { return test_wide_ui; }
static uint64_t code_key(const Program& p) { return p.key; }
static uint8_t ub[0x300];
static int sampled_mode = 0;
static bool ub_read(uint64_t addr, void* dst, uint64_t n) {
    if (addr < (uint64_t)(uintptr_t)ub || n > sizeof ub || addr - (uint64_t)(uintptr_t)ub > sizeof ub - n) return false;
    std::memcpy(dst, (const void*)(uintptr_t)addr, (size_t)n);
    return true;
}
static bool wonder_sampled_size(size_t i, uint32_t w, uint32_t h) {
    if (sampled_mode == 0) return i == 0 && w == 640 && h == 640;
    return false;
}
''' + native + r'''
''' + band + r'''
static void model(float sx, float sy, float x, float y, float angle = 0.0f) {
    float m[8] = {sx, 0.0f, 0.0f, x, 0.0f, sy, 0.0f, y};
    m[1] = angle;
    std::memcpy(ub + 0x40, m, sizeof m);
}
static void quad(float w, float h, float x, float y) {
    float q[4] = {w, h, x, y};
    std::memcpy(ub + 0x210, q, sizeof q);
}
static NvnState state() {
    NvnState s{};
    s.ubo[0][0].addr = (uint64_t)(uintptr_t)ub;
    s.ubo[0][0].size = sizeof ub;
    return s;
}
static Targets target(uint32_t w, uint32_t h) { return {w, h}; }
static void use_host(uint32_t w, uint32_t h, int wide_ui) {
    test_wide_w = w, test_wide_h = h, test_wide_ui = wide_ui;
}
struct Place { float x, y, left, top, key; };
static Place fitted(const Targets& at) {
    const float ui_scale = (at.height * (16.0f / 9.0f)) / at.width;
    Place p;
    p.x = std::min(ui_scale, 1.0f);
    p.y = std::min(1.0f / ui_scale, 1.0f);
    p.left = at.width * (1.0f - p.x) * 0.5f;
    p.top = at.height * (1.0f - p.y) * 0.5f;
    p.key = ui_scale;
    return p;
}
static Place baseline(const Targets& at, bool window_live) {
    if (!window_live && !wonder_native_ui_target(at)) return {1.0f, 1.0f, 0.0f, 0.0f, 1.0f};
    return fitted(at);
}
static Place place_band(const NvnState& s, const Program& p, const Targets& at, bool window_live) {
    Place out = baseline(at, window_live);
    WonderBand band;
    if (window_live && wonder_full_width_band(s, p, band)) {
        out.x = 1.0f, out.left = 0.0f;
        if (band.full_height) out.y = 1.0f, out.top = 0.0f;
        out.key = 1000.0f + 10.0f * out.y + out.top / std::max(1.0f, (float)at.height);
    }
    return out;
}
static void near(float a, float b) { assert(std::fabs(a - b) < 1e-3f); }
int main() {
    MkwVkHost h{};
    h.version = 45;
    h.wonder_wide_size = wide_size_cb;
    h.wonder_wide_ui = wide_ui_cb;
    host = &h;
    const Program pattern{0x17eae0d5631a64d9ULL}, fill{0x76644328dc442686ULL};
    NvnState s = state();
    sampled_mode = 0;

    // A fixed 21:9/32:9 picture without the wide_ui files (a boot without them) uses the fitted 16:9 layout; its fixed
    // shape does not take Window mode's band stretch (a live change into 21:9/32:9 keeps the restart prompt).
    const Targets f219 = target(4416, 1864), f329 = target(5400, 1520);
    use_host(4416, 1864, 0);
    assert(wonder_native_ui_target(f219));
    use_host(5400, 1520, 0);
    assert(wonder_native_ui_target(f329));
    use_host(4416, 1864, 1);
    assert(!wonder_native_ui_target(f219));   // fresh wide_ui 21x9
    use_host(5400, 1520, 1);
    assert(!wonder_native_ui_target(f329));   // fresh wide_ui 32x9
    use_host(3840, 2160, 0);
    const Targets f169 = target(3840, 2160);
    assert(wonder_native_ui_target(f169));
    use_host(3456, 2160, 0);
    const Targets f1610 = target(3456, 2160);
    assert(wonder_native_ui_target(f1610));
    use_host(2880, 2160, 0);
    const Targets f43 = target(2880, 2160);
    assert(wonder_native_ui_target(f43));
    use_host(3456, 2160, 1);
    assert(!wonder_native_ui_target(f1610));   // fresh wide_ui 16x10
    use_host(2880, 2160, 1);
    assert(!wonder_native_ui_target(f43));     // fresh wide_ui 4x3
    // Wide Window mode stretches whole-width bands as it keeps doing, whatever its size.
    const Targets win_wide = target(1600, 700);

    // A dialogue backdrop / full-width panel: 1920 x 600 units, centred. Wide Window mode stretches it to the full
    // width while its height stays on the fitted 16:9 layout; a fixed wide fitted picture keeps it in the fitted layout.
    model(1, 0, 0, 0);
    quad(1920, 600, -960, 0);
    WonderBand b{};
    assert(wonder_full_width_band(s, pattern, b) && !b.full_height);
    {
        const Place base = baseline(win_wide, true);
        const Place got = place_band(s, pattern, win_wide, true);
        near(got.x, 1.0f);
        near(got.left, 0.0f);
        near(got.y, base.y);
        near(got.top, base.top);
        assert(got.y == 1.0f && got.top == 0.0f);
    }
    for (const Targets& at : {f219, f329}) {
        use_host(at.width, at.height, 0);
        const Place base = baseline(at, false), got = place_band(s, pattern, at, false);
        near(got.x, base.x), near(got.y, base.y), near(got.left, base.left), near(got.top, base.top);
        assert(got.x < 1.0f && got.left > 0.0f);
    }
    // A full-height panel / fade: 1920 x 1080 units fills the whole picture in wide Window mode.
    quad(1920, 1080, -960, 0);
    assert(wonder_full_width_band(s, fill, b) && b.full_height);
    {
        const Place got = place_band(s, fill, win_wide, true);
        near(got.x, 1.0f), near(got.y, 1.0f), near(got.left, 0.0f), near(got.top, 0.0f);
    }
    // Centred panels (narrower than the layout, or moved off the layout centre) and pictures stay on the fitted layout.
    use_host(4416, 1864, 0);
    struct Panel { float w, h, x; } panels[] = {{1280, 440, -640}, {1920, 440, -640}, {800, 300, 0}};
    for (const Panel& q : panels) {
        quad(q.w, q.h, q.x, 0);
        assert(!wonder_full_width_band(s, pattern, b));
        const Place base = baseline(f219, false), got = place_band(s, pattern, f219, false);
        near(got.x, base.x), near(got.y, base.y), near(got.left, base.left), near(got.top, base.top);
        assert(got.x < 1.0f && got.left > 0.0f);
    }
    // 16:9, 16:10, 4:3 and fitted fixed-wide shapes, and a fresh wide_ui launch, are untouched even for a full-width band.
    quad(1920, 1080, -960, 0);
    const Targets fixed_shapes[] = {f169, f1610, f43, f219, f329};
    for (const Targets& at : fixed_shapes) {
        use_host(at.width, at.height, 0);
        assert(wonder_full_width_band(s, fill, b));
        const Place base = baseline(at, false), got = place_band(s, fill, at, false);
        near(got.x, base.x), near(got.y, base.y), near(got.left, base.left), near(got.top, base.top);
    }
    for (const Targets& at : {f219, f329}) {
        use_host(at.width, at.height, 0);
        const Place got = place_band(s, fill, at, false);
        assert(got.x < 1.0f && got.left > 0.0f);   // (a fixed wide fitted picture stays centred, not stretched)
    }
    for (const Targets& at : {f219, f329}) {
        use_host(at.width, at.height, 1);
        const Place base = baseline(at, false), got = place_band(s, fill, at, false);
        near(got.x, 1.0f), near(got.y, 1.0f), near(got.left, 0.0f), near(got.top, 0.0f);
        near(got.x, base.x), near(got.y, base.y), near(got.left, base.left), near(got.top, base.top);
    }
    // Fresh fixed 16:10 and 4:3 boots with their tall wide_ui layouts loaded draw their own layouts: the fitted
    // narrow path must not double-apply its scale (the identity, not the fitted 16:9 height scale).
    for (const Targets& at : {f1610, f43}) {
        use_host(at.width, at.height, 1);
        assert(!wonder_native_ui_target(at));
        const Place base = baseline(at, false), got = place_band(s, fill, at, false);
        assert(base.x == 1.0f && base.y == 1.0f && base.left == 0.0f && base.top == 0.0f);
        assert(got.x == 1.0f && got.y == 1.0f && got.left == 0.0f && got.top == 0.0f);
    }
    std::puts("PASS: WONDER_BAND: full-width backdrops, panels and fades stretch across wide Window mode only; fixed shapes and fresh wide/tall wide_ui layouts stay on their own layout");
    return 0;
}
'''


def kingdom_map_fixture():
    """The kingdom map in Window mode: the picture and outlines fill, each name keeps its place on the picture."""
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    box = draw[draw.index("struct WonderBox {"):draw.index("\n// MkwVkHost.wonder_ui_placed for one draw")]
    kingdom = draw[draw.index("struct WonderKingdomMap {"):draw.index("// (private live-size spike) HOS_WONDER_DRAWLOG=<file>: on")]
    return r'''
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include "gpu/vk/wonder_plan.h"
#define TLS_OBJECT(name, T) static T& name() { static thread_local T v; return v; }
struct Program { uint64_t key; };
struct nvn_p_bind_buf { uint64_t addr; uint64_t size; };
struct NvnState { nvn_p_bind_buf ubo[1][1]; };
static uint64_t code_key(const Program& p) { return p.key; }
static float ub[0x300 / 4];
static uint32_t tex_w, tex_h;
static bool ub_read(uint64_t addr, void* dst, uint64_t n) { std::memcpy(dst, (const void*)(uintptr_t)addr, (size_t)n); return true; }
static bool wonder_sampled_size(size_t i, uint32_t w, uint32_t h) { return i == 0 && w == tex_w && h == tex_h; }
''' + box + kingdom + r'''
struct Place { bool hit; float x, y, left, top; };
static float W, H;
static Place put(uint64_t key, uint32_t tw, uint32_t th, uint64_t frame = 7) {
    NvnState s{};
    s.ubo[0][0] = {(uint64_t)(uintptr_t)ub, sizeof ub};
    tex_w = tw, tex_h = th;
    Place r{};
    r.hit = wonder_place_kingdom_map(s, Program{key}, frame, 3, W, H, H * (16.0f / 9.0f) / W, r.x, r.y, r.left, r.top);
    return r;
}
static void quad(float x, float y, float w, float h) {
    std::memset(ub, 0, sizeof ub);
    ub[16] = ub[21] = 1.0f, ub[19] = x, ub[23] = y;
    ub[132] = w, ub[133] = h, ub[134] = -w / 2, ub[135] = h / 2;
}
static void near(float a, float b) { assert(std::fabs(a - b) < 0.05f); }
// where a layout point of a placed draw lands, and where the filled picture has the same point
static void lands(const Place& r, float x, float y, float at_x, float at_y) {
    assert(r.hit);
    near(r.left + (0.5f + x / 1920.0f) * W * r.x, at_x);
    near(r.top + (0.5f - y / 1080.0f) * H * r.y, at_y);
}
int main() {
    const float shapes[][2] = {{1920, 540}, {3440, 1440}, {1280, 960}, {700, 1000}};
    for (auto& shape : shapes) {
        W = shape[0], H = shape[1];
        const float unit = std::min(W / 1920.0f, H / 1080.0f);
        quad(652, -182, 360, 96);
        assert(!put(0x090a7e2988df84a8ULL, 48, 96).hit);   // no map this frame: a pause plate stays where it was
        quad(0, 0, 1920, 1080);
        Place r = put(0x443b1998ab8811c6ULL, 1920, 1080);
        assert(r.hit && r.x == 1.0f && r.y == 1.0f && r.left == 0.0f && r.top == 0.0f);
        quad(590, 0, 740, 495);
        for (uint64_t outline : {0xfc83575fd66091b9ULL, 0xa023a0f885f649f0ULL}) {
            r = put(outline, 740, 495);
            assert(r.hit && r.x == 1.0f && r.y == 1.0f && r.left == 0.0f && r.top == 0.0f);
        }
        const float px = (0.5f + 652 / 1920.0f) * W, py = (0.5f + 182 / 1080.0f) * H;
        quad(652, -182, 360, 96);
        r = put(0x090a7e2988df84a8ULL, 48, 96);
        lands(r, 652, -182, px, py);
        near(r.x * W / 1920.0f, unit), near(r.y * H / 1080.0f, unit);   // its own shape
        quad(652, -118, 80, 80);   // its Wonder Seed keeps its distance from the plate
        lands(put(0x17eae0d5631a64d9ULL, 160, 160), 652, -118, px, py - 64 * unit);
        std::memset(ub, 0, sizeof ub);   // its cached text shadow
        ub[8] = 419, ub[11] = 657.2f, ub[13] = 104, ub[15] = -326.1f;
        lands(put(0xf71d3090df626f8aULL, 208, 29), 652, -182, px, py);
        ub[11] = 814, ub[15] = -880;   // the Back prompt's shadow docks with its prompt
        assert(!put(0xf71d3090df626f8aULL, 58, 29).hit);
        quad(652, -182, 360, 96);
        assert(!put(0x090a7e2988df84a8ULL, 48, 96, 8).hit);   // the next frame has no map
        wonder_kingdom_map() = {};
    }
    std::puts("PASS: kingdom map: picture, outlines and names keep together in wide and tall windows");
    return 0;
}
'''


def display_live_fixture():
    display = (ROOT / "host/display.c").read_text(encoding="utf-8")
    body = display[display.index("/* Window aspect (as host/posix/display_sdl.c): the game's picture follows the client area. */"):
                   display.index("uint64_t hos_wonder_window_pixels(void) {")]
    return r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
typedef int HWND;
typedef struct { int left, top, right, bottom; } RECT;
static RECT test_client = {0, 0, 1280, 720};
static int test_has_client = 1;
static int GetClientRect(HWND w, RECT* rc) {
    (void)w;
    if (!test_has_client) return 0;
    *rc = test_client;
    return 1;
}
''' + body + r'''
int main(void) {
    /* A fixed-aspect boot leaves wonder_window_pixels 0; WM_SIZE / fullscreen toggles must still publish the
       client area so entering Window mode live can follow it. */
    assert(wonder_window_pixels == 0);
    wonder_live_publish(1280, 720);
    assert(hos_wonder_live_pixels() == ((uint64_t)720 << 32 | 1280));
    wonder_publish_client(1);
    assert(hos_wonder_live_pixels() == ((uint64_t)720 << 32 | 1280));
    test_client = (RECT){0, 0, 2560, 1440};
    wonder_publish_client(1);
    assert(hos_wonder_live_pixels() == ((uint64_t)1440 << 32 | 2560));
    test_client = (RECT){0, 0, 800, 600};
    wonder_publish_client(1);
    assert(hos_wonder_live_pixels() == ((uint64_t)600 << 32 | 800));
    /* A minimised window (0 x 0) keeps the last real client area. */
    wonder_live_publish(0, 0);
    assert(hos_wonder_live_pixels() == ((uint64_t)600 << 32 | 800));
    wonder_live_publish(1280, -1);
    assert(hos_wonder_live_pixels() == ((uint64_t)600 << 32 | 800));
    puts("PASS: display live pixels publish client sizes even from a fixed-aspect boot");
    return 0;
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="gcc")
    p.add_argument("--cxx", default="g++")
    a = p.parse_args()
    rx = (ROOT / "host/rx_backend.c").read_text(encoding="utf-8")
    if "return dlss_jitter_clip(p, hos_wide_ratio," not in rx:
        raise SystemExit("FAIL: DLSS jitter clip no longer reads the applied ratio hos_wide_ratio")
    if "if (!forced && hos_wide_ratio > 0.0f && hos_wide_ratio < 16.0f / 9.0f * 0.999f) hos_wide_keep_mask &= ~2u;" not in rx:
        raise SystemExit("FAIL: narrow menu mask no longer reads the applied ratio hos_wide_ratio")
    if "if (hos_wonder_window_aspect && hos_wonder_live_pixels()) return 0.0f;" not in rx:
        raise SystemExit("FAIL: Window mode no longer fits the live crop")
    if "return hos_wonder_window_aspect && hos_wonder_live_pixels() != 0;" not in rx:
        raise SystemExit("FAIL: WONDER_WINDOW_LIVE stays on for a fixed picture reached from Window mode")
    if '"WONDER_ASPECT_FAILED"' not in rx or '"WONDER_ASPECT_APPLIED_RATIO"' not in rx:
        raise SystemExit("FAIL: host does not report live aspect apply failures/applied state")
    menu_src = (ROOT / "gpu/vk/vk_menu.cpp").read_text(encoding="utf-8")
    if "aspect_live_tick();" not in menu_src or "void aspect_live_tick()" not in menu_src:
        raise SystemExit("FAIL: menu does not poll the live aspect apply state")
    if "live Aspect ratio change failed; kept" not in menu_src:
        raise SystemExit("FAIL: menu does not roll back a failed live aspect change")
    menu = (ROOT / "gpu/vk/vk_menu.cpp").read_text(encoding="utf-8")
    if 'fprintf(f, "aspect=%s\\n", aspect_text_value(v).c_str());' not in menu:
        raise SystemExit("FAIL: save() does not write aspect=")
    if "const int out = output_for_aspect(*r.value);" in menu:
        raise SystemExit("FAIL: set_row still moves Output resolution when Aspect ratio changes")
    sdl = (ROOT / "host/posix/display_sdl.c").read_text(encoding="utf-8")
    if "wonder_publish_drawable();   /* (fullscreen <-> windowed: the live Window-mode size follows the drawable) */" not in sdl:
        raise SystemExit("FAIL: SDL fullscreen toggle does not publish the drawable size")
    if "wonder_publish_drawable();" not in sdl[sdl.index("static void create_window(void) {"):]:
        raise SystemExit("FAIL: SDL window creation does not publish the drawable size")
    if "static void wonder_live_publish(int w, int h) {\n    if (w > 0 && h > 0)" not in sdl:
        raise SystemExit("FAIL: SDL live pixels are gated on a Window-mode boot")
    host_src = (ROOT / "host/hos_main.c").read_text(encoding="utf-8")
    if "const float canvas_w = variant_id == 2 ? 3840.0f : variant_id >= 3 ? 1920.0f : 2580.0f;" not in host_src or \
       "const float canvas_h = variant_id == 3 ? 1440.0f : variant_id == 4 ? 1200.0f : 1080.0f;" not in host_src:
        raise SystemExit("FAIL: the wide/tall UI canvases must match the generated 21x9/32x9/4x3/16x10 layouts")
    if "fitted 16:9 UI layout" in host_src or "needs the wide UI layout and a restart" not in host_src:
        raise SystemExit("FAIL: a live change into a wide/tall UI shape must keep the restart prompt")
    if 'variant == 3 ? "4x3" : variant == 4 ? "16x10"' not in host_src or \
       "fabs(ratio / (4.0 / 3.0) - 1.0) < 0.02" not in host_src or \
       "fabs(ratio / (16.0 / 10.0) - 1.0) < 0.02" not in host_src:
        raise SystemExit("FAIL: 4:3 and 16:10 wide/tall UI variants are not selected and named")
    if "wonder_wide_ui_active = variant_id;\n    wonder_ui_projection_narrow = 0;" not in host_src:
        raise SystemExit("FAIL: loading a wide/tall UI layout must turn the fitted-narrow projection hook off")
    if "ratio <= 16.0f / 9.0f + 1e-4f && !wonder_wide_ui_active;" not in host_src:
        raise SystemExit("FAIL: the fitted-narrow projection hook must stay off for loaded tall layouts")
    wide_py = (ROOT / "nx2/wonder_wide.py").read_text(encoding="utf-8")
    if ('MAP_LIVE = ((0x8085782C, 0xBD00B268, "hos_wonder_map_perspective_created"),\n'
        '                (0x803FE37C, 0x3909A668, "hos_wonder_map_live_aspect"))') not in wide_py:
        raise SystemExit("FAIL: the map live hooks must keep main's two-hook registration")
    if "(0x80960948, 0x52A890E8," not in wide_py or "(0x80097E44, 0x52A880E8," not in wide_py or \
       '"extern uint32_t hos_wonder_canvas_h_bits; ' not in wide_py:
        raise SystemExit("FAIL: the guest canvas width/height hooks must follow the tall UI canvas")
    if "if ((hos_wonder_window_aspect || wonder_ui_projection_narrow) &&" not in host_src or \
       "if (!hos_wonder_window_aspect && !wonder_ui_projection_narrow) return;" not in host_src:
        raise SystemExit("FAIL: the map perspective hooks must leave a fresh wide fixed boot untouched")
    if "const uint64_t window = hos_wonder_window_aspect ? hos_wonder_live_pixels() : 0;" not in host_src:
        raise SystemExit("FAIL: the scene arena must not read a fresh fixed boot's client size")
    if "const uint64_t want = hos_wonder_live_requested() ? hos_wonder_aspect_target_now() : 0;" not in \
            (ROOT / "host/nvn_native.c").read_text(encoding="utf-8"):
        raise SystemExit("FAIL: the window present rebuild must stay idle on a fresh fixed boot")
    out_src = (ROOT / "gpu/vk/menu/output.cpp").read_text(encoding="utf-8")
    if "Switching to or from 4:3, 16:10, 21:9 or 32:9 needs a restart for the UI layouts" not in out_src or \
       "anchor them to the side" not in out_src or \
       "anchor them to the top and bottom edges; switching to or from this shape needs a restart." not in out_src:
        raise SystemExit("FAIL: Aspect ratio help/hint must say which changes are live and which need a restart")
    draw_src = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    if "if (!wonder_native_ui_target(at)) return 1.0f;" not in draw_src:
        raise SystemExit("FAIL: fitted UI scaling is not gated off native wide/tall layouts")
    pause = draw_src[draw_src.index("void wonder_place_pause_controls("):]
    if "ps.wonder_hud_badge = false;" not in pause[:pause.index("\n}")]:
        raise SystemExit("FAIL: the pause screen does not end the course HUD's group")
    if "if (live && ui_scale != 1.0f && !top_left_hud && !map_hud)" not in draw_src:
        raise SystemExit("FAIL: full-width Window-mode band layout is not gated on Window mode")
    if "ps.wonder_map_hud = false, map_group = {};" not in draw_src or "0xad0d9c6df3c43c99ULL" not in draw_src:
        raise SystemExit("FAIL: a menu's backdrop does not end the map counters' group: its title would dock as a counter")
    if "if (band_hit) {" not in draw_src or "wonder_stretch_band" in draw_src:
        raise SystemExit("FAIL: the full-width band layout must keep main's Window-only inline placement")
    if "wonder_stretches_wide_bands" in draw_src:
        raise SystemExit("FAIL: the removed live fixed-wide band stretch is still present")
    if "const bool wide_fixed = !wonder_window_live() && (uint64_t)at.width * 9 > (uint64_t)at.height * 16;" not in draw_src or \
       "const bool wide_fixed = !live && (uint64_t)live_at.width * 9 > (uint64_t)live_at.height * 16;" not in draw_src:
        raise SystemExit("FAIL: fresh fixed wide shapes are not kept on main's fitted UI path")
    if "if (wide_fixed) return 1.0f;" not in draw_src or \
       "return wonder_panel(s, p, wide_fixed) ? 1.0f : (at.height * (16.0f / 9.0f)) / at.width;" not in draw_src or \
       "if (main_wide) return x == 0.0f && y == 0.0f && model[0] == 1.0f && model[5] == 1.0f;" not in draw_src:
        raise SystemExit("FAIL: a fresh fixed wide fitted shape does not use main's panel and card scale rules")
    if "if (!mesh && !wide_fixed && wonder_native_ui_target(live_at) && code_key(p) == 0xb8137d604f8f3c66ULL &&" not in draw_src or \
       "wonder_panel(s, p)) ps.wonder_course_intro = true;" not in draw_src or \
       "const bool intro_fitted = ps.wonder_course_intro && !mesh && ui_scale != 1.0f && !wide_fixed;" not in draw_src or \
       "const bool map_hud = ui_scale != 1.0f && !wide_fixed && !top_left_hud && wonder_map_hud(ps, s, p);" not in draw_src or \
       "if (!mesh && ui_scale != 1.0f && !wide_fixed && !top_left_hud && !map_hud && !pause_layout && !ps.wonder_dock &&" not in draw_src or \
       "if ((live || ui_scale != 1.0f) && !wide_fixed && !mesh && !pause_layout && !top_left_hud &&" not in draw_src or \
       "if (ui_scale != 1.0f && !wide_fixed && !top_left_hud && code_key(p) == 0x17eae0d5631a64d9ULL &&" not in draw_src:
        raise SystemExit("FAIL: fitted wide course-intro, map card, prompt or iris layout is not gated off a fresh wide boot")
    if "0x88273b441f2a9230ULL" in (ROOT / "gpu/vk/vk_shader.h").read_text(encoding="utf-8"):
        raise SystemExit("FAIL: the map card's badge detail must use the card viewport, not the pause-clip push")
    if "const bool map_card_badge = code_key(p) == 0x88273b441f2a9230ULL;" not in draw_src or \
       "(wonder_pause_clip_program(code_key(p)) || map_card_badge))" not in draw_src or \
       "card_clip = !map_card_badge &&" not in draw_src:
        raise SystemExit("FAIL: the map card's badge detail does not follow the card viewport")
    for card_key in ("case 0x358733aca6fce19eULL: // the world-map course card's body and frame pieces",
                     "case 0xd78b6f219d230773ULL:", "case 0xb7c0f9ec41788e04ULL:"):
        if card_key not in draw_src:
            raise SystemExit("FAIL: a world-map course card body/frame program is not in the fitted UI scale list")
    if "return ps.wonder_intro_group = wonder_sampled_size(0, 2048, 11264) ? 2 : 0;" not in draw_src:
        raise SystemExit("FAIL: course-intro groups are not classified by material, independent of their slide")
    if "&& prompt.x0 > 540.0f && prompt.y1 < -380.0f)" not in draw_src:
        raise SystemExit("FAIL: fitted bottom-right prompts are not docked to the picture corner")
    pc_menu = (ROOT / "host/wonder_pc_menu.c").read_text(encoding="utf-8")
    if "static uint64_t pcm_items_hash(" not in pc_menu or "h != pcm_items_seen" not in pc_menu:
        raise SystemExit("FAIL: PC Settings does not refresh shown rows changed from the Insert menu")
    source = host_fixture()
    with tempfile.TemporaryDirectory(prefix="wonder-aspect-live-") as tmp:
        src, exe = Path(tmp) / "aspect_live.c", Path(tmp) / "aspect_live.exe"
        src.write_text(source, encoding="utf-8")
        subprocess.run([a.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT), str(src), "-o", str(exe), "-lm"],
                       check=True, cwd=tmp)
        subprocess.run([str(exe)], check=True, cwd=tmp)
        msrc, mexE = Path(tmp) / "aspect_menu.cpp", Path(tmp) / "aspect_menu.exe"
        # menufixture compile
        mcode = menu_fixture()
        msrc.write_text(mcode, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT), "-I" + str(ROOT / "gpu/vk"),
                        str(msrc), "-o", str(mexE)], check=True, cwd=tmp)
        subprocess.run([str(mexE)], check=True, cwd=tmp)
        psrc, pexe = Path(tmp) / "aspect_panel.cpp", Path(tmp) / "aspect_panel.exe"
        psrc.write_text(panel_fixture(), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT), "-I" + str(ROOT / "gpu/vk"),
                        str(psrc), "-o", str(pexe)], check=True, cwd=tmp)
        subprocess.run([str(pexe)], check=True, cwd=tmp)
        dsrc, dexe = Path(tmp) / "display_live.c", Path(tmp) / "display_live.exe"
        dsrc.write_text(display_live_fixture(), encoding="utf-8")
        subprocess.run([a.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", str(dsrc), "-o", str(dexe)], check=True, cwd=tmp)
        subprocess.run([str(dexe)], check=True, cwd=tmp)
        bsrc, bexe = Path(tmp) / "aspect_band.cpp", Path(tmp) / "aspect_band.exe"
        bsrc.write_text(band_fixture(), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT), "-I" + str(ROOT / "gpu/vk"),
                        str(bsrc), "-o", str(bexe)], check=True, cwd=tmp)
        subprocess.run([str(bexe)], check=True, cwd=tmp)
        ksrc, kexe = Path(tmp) / "aspect_kingdom.cpp", Path(tmp) / "aspect_kingdom.exe"
        ksrc.write_text(kingdom_map_fixture(), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT), "-I" + str(ROOT / "gpu/vk"),
                        str(ksrc), "-o", str(kexe)], check=True, cwd=tmp)
        subprocess.run([str(kexe)], check=True, cwd=tmp)


if __name__ == "__main__":
    main()
