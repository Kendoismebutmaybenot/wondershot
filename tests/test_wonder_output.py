"""Exercise Wonder's real host framebuffer setup without game data or a GPU."""
import argparse
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    host = (ROOT / "host/hos_main.c").read_text(encoding="utf-8")
    state = host[host.index("float hos_aspect_ratio = 0;"):host.index("static float wonder_span_169;") + len("static float wonder_span_169;")]
    setup = host[host.index("/* The aspect= line of the settings file, when present. */"):host.index("int hos_camera_trace_enabled(")]
    fixture = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#ifdef _WIN32
#include <direct.h>
#define TEST_MKDIR(p) _mkdir(p)
#else
#include <sys/stat.h>
#define TEST_MKDIR(p) mkdir(p, 0755)
#endif
#include <stdlib.h>
#include <string.h>
#include "host/hos_wide_size.h"
#define IMAGE_BASE 0
#define SM_CXSCREEN 0
#define SM_CYSCREEN 1
typedef int64_t LONG64;
volatile LONG64 hos_present_count = 0;
static uint8_t memory[0x3aa0570 + 4];
static uint8_t *A64_MEM = memory;
char hos_wonder_wide_ui_dir[1024];
uint32_t hos_wonder_canvas_bits;
uint32_t hos_wonder_canvas_h_bits;
static int handheld, follow, sw, sh;
/* Window mode: the drawable at the start, 0 when it is not chosen */
static uint64_t window_pixels;
static const char *test_options_file = "";
const char *hos_options_file(void) { return test_options_file; }
uint64_t hos_wonder_window_pixels(void) { return window_pixels; }
int coop_session; int hos_coop_session(void) { return coop_session; }
uint64_t hos_wonder_live_pixels(void) { return window_pixels; }
int hos_output_handheld(void) { return handheld; }
uint32_t test_output_w = 2560, test_output_h = 1440;
uint32_t hos_output_size(int height) { return height ? test_output_h : test_output_w; }
int hos_ini_option(const char *key, int fallback) {
    if (key && !strcmp(key, "ultrawide") && test_options_file[0]) {
        FILE *f = fopen(test_options_file, "r");
        if (f) {
            char line[160];
            const size_t n = strlen(key);
            int found = 0, have = 0;
            while (fgets(line, sizeof line, f))
                if (!strncmp(line, key, n) && line[n] == '=') have = 1, found = atoi(line + n + 1);
            fclose(f);
            if (have) return found;
        }
    }
    return key && !strcmp(key, "ultrawide") ? follow : fallback;
}
void hos_monitor_prepare(void) {}
int hos_monitor_screen_size(int *w, int *h) { *w = sw; *h = sh; return sw && sh; }
int GetSystemMetrics(int which) { return which ? sh : sw; }
int hos_mods_romfs(const char *rel, char *out, size_t cap) { (void)rel; (void)out; (void)cap; return 0; }
const char *hos_mods_sizes_rel(void) { return ""; }
#define hos_log(...) ((void)0)
''' + state + setup + r'''
static void set_arena_hooks(int present) {
    const size_t at[] = {0x98a5a4, 0x4f43a4, 0x98a690, 0x1525b0, 0x889c20};
    const uint32_t word[] = {0xAA0003F3u, 0xF85E03A8u, 0xF9552A69u, 0xD503237Fu, 0xD503237Fu};
    for (int i = 0; i < 5; i++) {
        uint32_t v = present ? word[i] : 0;
        memcpy(memory + at[i], &v, 4);
    }
}
static void set_gfx_hooks(int present) {
    const size_t at[] = {0x1525b0, 0x889c20};
    const uint32_t word[] = {0xD503237Fu, 0xD503237Fu};
    for (int i = 0; i < 2; i++) {
        uint32_t v = present ? word[i] : 0;
        memcpy(memory + at[i], &v, 4);
    }
}
static void check_aspect(const char *text, unsigned exp_w, unsigned exp_h, unsigned base_w, unsigned base_h) {
    uint32_t original = 0x3fe38e3b;
    memcpy(memory + 0x2c71b14, &original, 4);
    hos_wonder_wide_size = hos_wide_out = 0;
    static char path[256] = "";
    snprintf(path, sizeof path, "aspect-test-options.ini");
    FILE *f = fopen(path, "w");
    assert(f);
    fputs(text, f);
    fclose(f);
    test_options_file = path;
    follow = 0; handheld = 0; window_pixels = 0;
    test_output_w = base_w; test_output_h = base_h;
    wonder_wide_init(sizeof memory, base_w, base_h);
    remove(path);
    test_options_file = "";
    assert((uint32_t)hos_wonder_wide_size == exp_w && (hos_wonder_wide_size >> 32) == exp_h);
    assert((exp_w == 5120 && exp_h == 2160) || (exp_w == 7680 && exp_h == 2160) ||
           (uint64_t)exp_w * exp_h <= 3840ULL * 2160);
    assert(wonder_span_169 == 0.0f);
    const float tall = hos_wonder_vertical_span(exp_w, exp_h);
    assert(fabsf(wonder_view_h - tall) < 1e-5f);
    assert(fabsf(wonder_view_w - tall * ((float)exp_w / exp_h) * (9.0f / 16.0f)) < 1e-4f);
}
/* Old option files without aspect= keep the output's own picture (bit-identical to the boot before the live path):
   compare each with the legacy hos_wonder_output_size() math. */
static void check_old(unsigned w, unsigned h, int ultrawide, unsigned mw, unsigned mh) {
    static char path[256] = "";
    snprintf(path, sizeof path, "aspect-old-options.ini");
    FILE *f = fopen(path, "w");
    assert(f);
    fprintf(f, "ultrawide=%d\noptions_version=6\n", ultrawide);
    fclose(f);
    uint32_t original = 0x3fe38e3b;
    memcpy(memory + 0x2c71b14, &original, 4);
    hos_wonder_wide_size = hos_wide_out = 0;
    test_options_file = path;
    follow = ultrawide; handheld = 0; window_pixels = 0; sw = (int)mw; sh = (int)mh;
    test_output_w = w; test_output_h = h;
    wonder_wide_init(sizeof memory, w, h);
    remove(path);
    test_options_file = "";
    unsigned ew = w, eh = h;
    hos_wonder_output_size(&ew, &eh, ultrawide, mw, mh);
    if ((uint32_t)hos_wonder_wide_size != ew || (hos_wonder_wide_size >> 32) != eh)
        fprintf(stderr, "old file %ux%u ultrawide %d screen %ux%u: got %ux%u want %ux%u\n",
                w, h, ultrawide, mw, mh, (unsigned)hos_wonder_wide_size, (unsigned)(hos_wonder_wide_size >> 32), ew, eh);
    assert((uint32_t)hos_wonder_wide_size == ew && (hos_wonder_wide_size >> 32) == eh);
    assert(wonder_span_169 == 0.0f);
}
static void check(unsigned w, unsigned h, int monitor, unsigned mw, unsigned mh, unsigned ew, unsigned eh) {
    uint32_t original = 0x3fe38e3b;
    memcpy(memory + 0x2c71b14, &original, 4);
    hos_wonder_wide_size = hos_wide_out = 0;
    follow = monitor; sw = (int)mw; sh = (int)mh;
    wonder_wide_init(sizeof memory, w, h);
    if ((uint32_t)hos_wonder_wide_size != ew || (hos_wonder_wide_size >> 32) != eh)
        fprintf(stderr, "got %ux%u want %ux%u (args %u %u %d %u %u)\n", (unsigned)hos_wonder_wide_size, (unsigned)(hos_wonder_wide_size >> 32), ew, eh, w, h, monitor, mw, mh);
    assert((uint32_t)hos_wonder_wide_size == ew);
    assert((hos_wonder_wide_size >> 32) == eh);
    assert(hos_wide_out == hos_wonder_wide_size);
    assert(!hos_wonder_wide_size || (hos_aspect_ratio == hos_wide_ratio && fabs(hos_wide_ratio - (double)ew / eh) < 0.00001));
    assert(hos_wonder_wide_size == 0 || (ew == 5120 && eh == 2160) || (ew == 7680 && eh == 2160) ||
           (uint64_t)ew * eh <= 3840ULL * 2160);
}
/* wide_ui loading: fixed 21:9/32:9/4:3/16:10 boots pick their folder and canvas width+height; loaded tall layouts
   clear the fitted-narrow projection flag, and Window mode loads no fixed layouts. */
static void check_ui_init(void) {
    assert(TEST_MKDIR("wide_ui") == 0 || errno == EEXIST);
    FILE* vf = fopen("wide_ui/version.txt", "w");
    assert(vf);
    fputs("2\n", vf);
    fclose(vf);
    static char path[256] = "ui-options.ini";
    struct { const char *text; unsigned w, h; int id; const char *folder; float cw, ch; } cases[] = {
        {"aspect=43:18\n", 2560, 1440, 1, "21x9", 2580.0f, 1080.0f},
        {"aspect=32:9\n", 2560, 1440, 2, "32x9", 3840.0f, 1080.0f},
        {"aspect=4:3\n", 2560, 1440, 3, "4x3", 1920.0f, 1440.0f},
        {"aspect=16:10\n", 2560, 1440, 4, "16x10", 1920.0f, 1200.0f},
    };
    for (size_t i = 0; i < sizeof cases / sizeof *cases; i++) {
        FILE* f = fopen(path, "w");
        assert(f);
        fputs(cases[i].text, f);
        fclose(f);
        test_options_file = path;
        follow = 0; handheld = 0; window_pixels = 0;
        test_output_w = cases[i].w; test_output_h = cases[i].h;
        wonder_wide_ui_active = 0; wonder_ui_projection_narrow = 0;
        hos_wonder_canvas_bits = hos_wonder_canvas_h_bits = 0; hos_wonder_wide_ui_dir[0] = 0;
        uint32_t original = 0x3fe38e3b;
        memcpy(memory + 0x2c71b14, &original, 4);
        hos_wonder_wide_size = hos_wide_out = 0;
        wonder_wide_init(sizeof memory, cases[i].w, cases[i].h);
        if (cases[i].id >= 3) assert(wonder_ui_projection_narrow == 1);
        wonder_wide_ui_init("image.bin");
        assert(wonder_wide_ui_active == cases[i].id);
        assert(strstr(hos_wonder_wide_ui_dir, cases[i].folder) != NULL);
        float cw, ch;
        memcpy(&cw, &hos_wonder_canvas_bits, 4);
        memcpy(&ch, &hos_wonder_canvas_h_bits, 4);
        assert(cw == cases[i].cw && ch == cases[i].ch);
        assert(wonder_ui_projection_narrow == 0);
    }
    remove(path);
    test_options_file = "";
    // Window mode changes shape live, so it loads no fixed layouts.
    hos_wonder_wide_size = (uint64_t)1440 << 32 | 2560;
    hos_wonder_wide_ui_dir[0] = 0;
    hos_wonder_canvas_bits = hos_wonder_canvas_h_bits = 0;
    wonder_wide_ui_active = 0; wonder_ui_projection_narrow = 1; hos_wonder_window_aspect = 1;
    wonder_wide_ui_init("image.bin");
    assert(hos_wonder_wide_ui_dir[0] == 0 && hos_wonder_canvas_bits == 0 && hos_wonder_canvas_h_bits == 0 &&
           wonder_wide_ui_active == 0 && wonder_ui_projection_narrow == 1);
    hos_wonder_window_aspect = 0;
}
/* The gameplay view's own 16:9 constants follow the picture, only when they hold the build's values. */
static void check_view(void) {
    static uint8_t image[0x3aa0570 + 4];
    const size_t at[] = {0x2c72098, 0x2c720f4, 0x2c72234, 0x3aa0568, 0x3aa0570, 0x2c722f4};
    const float stock[] = {27.555559f, -13.777780f, 13.777780f, 27.555559f, 27.555559f, 8.000002f};
    const float ratios[] = {64.0f / 27, 21.0f / 9, 43.0f / 18, 12.0f / 5, 32.0f / 9};
    for (int r = 0; r < 5; r++) {
        for (int i = 0; i < 6; i++) memcpy(image + at[i], &stock[i], 4);
        assert(hos_wonder_widen_view(image, sizeof image, ratios[r]) == 6);
        for (int i = 0; i < 6; i++) {
            float got;
            memcpy(&got, image + at[i], 4);
            assert(fabsf(got - stock[i] * ratios[r] / (16.0f / 9)) < 0.0001f);
        }
        assert(hos_wonder_widen_view(image, sizeof image, ratios[r]) == 0);   /* not widened twice */
    }
    for (int i = 0; i < 6; i++) memcpy(image + at[i], &stock[i], 4);
    assert(hos_wonder_widen_view(image, sizeof image, 16.0f / 9) == 0);
    assert(hos_wonder_widen_view(image, sizeof image, 4.0f / 3) == 0);
    assert(hos_wonder_widen_view(image, 0x2c72000, 12.0f / 5) == 0);
    /* a live resize: 16:9 -> 21:9 -> 32:9 -> portrait leaves the shipped values again */
    float was = 16.0f / 9;
    const float steps[] = {43.0f / 18, 32.0f / 9, 9.0f / 16};
    for (int s = 0; s < 3; s++) {
        assert(hos_wonder_rewiden_view(image, sizeof image, was, steps[s]) == 6);
        for (int i = 0; i < 6; i++) {
            float got;
            memcpy(&got, image + at[i], 4);
            assert(fabsf(got - stock[i] * hos_wonder_view_factor(steps[s])) < 0.0001f);
        }
        was = steps[s];
    }
    for (int i = 0; i < 6; i++) assert(!memcmp(image + at[i], &stock[i], 4));
}
/* DeadLine/Naraku backdrop: width = (viewW + zoomW * zoom) * scale and height = (15.5 + 4.5 * zoom) * scale.
   Widening both terms keeps width / height at the screen's shape for every zoom step, covering 21:9 and 32:9 without
   side gaps, while 16:9 and tall pictures keep the shipped constants. */
static void check_backdrop_zoom(void) {
    static uint8_t image[0x3aa0570 + 4];
    const size_t view_at = 0x2c72098, zoom_at = 0x2c722f4;
    const uint32_t view_stock_bits = 0x41dc71c9u, zoom_stock_bits = 0x41000002u;
    float view_stock, zoom_stock;
    memcpy(&view_stock, &view_stock_bits, 4);
    memcpy(&zoom_stock, &zoom_stock_bits, 4);
    const float ratios[] = {16.0f / 9.0f, 21.0f / 9.0f, 32.0f / 9.0f};
    for (int r = 0; r < 3; r++) {
        memcpy(image + view_at, &view_stock, 4);
        memcpy(image + zoom_at, &zoom_stock, 4);
        assert(hos_wonder_widen_view(image, sizeof image, ratios[r]) == (r == 0 ? 0 : 2));
        if (r == 0) {
            assert(!memcmp(image + view_at, &view_stock_bits, 4));
            assert(!memcmp(image + zoom_at, &zoom_stock_bits, 4));
        }
        float view_w, zoom_w;
        memcpy(&view_w, image + view_at, 4);
        memcpy(&zoom_w, image + zoom_at, 4);
        for (int step = 0; step <= 4; step++) {
            const float zoom = step * 0.25f;
            const float width = view_w + zoom_w * zoom;
            const float height = 15.5f + 4.5f * zoom;
            assert(fabsf(width / height - ratios[r]) < 0.0005f);
            assert(width >= view_w);
        }
    }
    memcpy(image + view_at, &view_stock, 4);
    memcpy(image + zoom_at, &zoom_stock, 4);
    assert(hos_wonder_widen_view(image, sizeof image, 4.0f / 3.0f) == 0);
    assert(!memcmp(image + view_at, &view_stock_bits, 4));
    assert(!memcmp(image + zoom_at, &zoom_stock_bits, 4));
}
int main(void) {
    check_view();
    check_backdrop_zoom();
    set_arena_hooks(1);
    assert(!hos_wonder_window_aspect && wonder_tall_scale == 1.0f && wonder_view_ratio > 0);
    check(1920, 1080, 0, 5120, 2160, 1920, 1080);
    check(2560, 1440, 0, 5120, 2160, 2560, 1440);
    check(3840, 2160, 0, 5120, 2160, 3840, 2160);
    check(2560, 1440, 1, 3440, 1440, 3440, 1440);
    check(1920, 1080, 1, 5120, 2160, 2560, 1080);
    check(3440, 1440, 0, 1920, 1080, 3440, 1440);
    check(5120, 2160, 0, 5120, 2160, 5120, 2160);   // the explicit 5120 x 2160 own-shape startup request
    check(7680, 2160, 0, 5120, 2160, 7680, 2160);   // the explicit 7680 x 2160 (32:9) own-shape startup request
    check(5120, 2880, 0, 5120, 2880, 3840, 2160);
    check(5120, 1440, 0, 5120, 1440, 5120, 1440);   // 32:9 within the 4K cap (its pixels are below it)
    check(7680, 1440, 0, 7680, 1440, 6528, 1224);   // 48:9 stays capped
    check(2560, 1440, 1, 0, 0, 2560, 1440);
    check(0, 0, 1, 3440, 1440, 0, 0);
    window_pixels = (uint64_t)1080 << 32 | 2560;   /* the drawable decides, not the size or the screen */
    check(1920, 1080, 0, 1920, 1080, 2560, 1080);
    assert(hos_wonder_window_aspect == 1 && wonder_view_ratio == 2560.0f / 1080);
    window_pixels = (uint64_t)2160 << 32 | 5120;   /* Window mode's drawable stays capped */
    check(1920, 1080, 0, 1920, 1080, 4416, 1864);
    assert(hos_wonder_window_aspect == 1);
    coop_session = 1;   /* an online co-op session is 16:9 on every PC, whatever the window or the settings ask for */
    check(1920, 1080, 0, 1920, 1080, 1920, 1080);
    assert(hos_wonder_window_aspect == 0 && wonder_view_ratio == 1920.0f / 1080);
    check_aspect("aspect=21:9\n", 3840, 2160, 5120, 2160);
    coop_session = 0;
    window_pixels = 0, hos_wonder_window_aspect = 0;
    set_arena_hooks(0);   /* missing arena hooks: the full requests fall back to the old capped aspect */
    check(5120, 2160, 0, 5120, 2160, 4416, 1864);
    check(7680, 2160, 0, 5120, 2160, 5400, 1520);
    set_arena_hooks(1);
    set_gfx_hooks(0);     /* missing graphics-heap hooks: the same early fallback before any target is made */
    check(5120, 2160, 0, 5120, 2160, 4416, 1864);
    check(7680, 2160, 0, 5120, 2160, 5400, 1520);
    set_gfx_hooks(1);
    check_aspect("aspect=64:27\n", 5120, 2160, 5120, 2160);
    check_aspect("aspect=16:9\n", 3840, 2160, 5120, 2160);
    check_aspect("aspect=21:9\n", 4384, 1880, 5120, 2160);
    check_aspect("aspect=32:9\n", 5400, 1520, 5120, 2160);
    check_aspect("aspect=32:9\n", 7680, 2160, 7680, 2160);   // (7680 x 2160 is 32:9's own exact shape)
    check_aspect("aspect=16:9\n", 3840, 2160, 7680, 2160);
    handheld = 1;
    check(2560, 1440, 1, 3440, 1440, 0, 0);
    // (Wondershot live aspect) aspect= drives the picture over output_res, with the same 4K pool cap as boot.
    check_aspect("aspect=43:18\n", 3440, 1440, 2560, 1440);
    check_aspect("aspect=64:27\n", 3416, 1440, 2560, 1440);
    check_aspect("aspect=32:9\n", 5120, 1440, 2560, 1440);
    check_aspect("aspect=16:9\n", 2560, 1440, 3440, 1440);
    check_aspect("aspect=16:10\n", 2304, 1440, 2560, 1440);
    assert(wonder_ui_projection_narrow == 1);
    check_aspect("aspect=4:3\n", 1920, 1440, 2560, 1440);
    assert(wonder_ui_projection_narrow == 1);
    check_aspect("aspect=48:9\n", 6528, 1224, 2560, 1440);
    assert(wonder_ui_projection_narrow == 0);
    // (Review round 1) Old option files without aspect= start at bit-identical pictures to be7ee9f, including outputs whose
    // width is not the rounded multiple of 8 (1366x768 stays 1366x768).
    const unsigned olds[][2] = {{1366, 768}, {2560, 1080}, {3440, 1440}, {1920, 1200}, {3840, 2160}};
    const unsigned screens[][2] = {{1920, 1080}, {3440, 1440}};
    for (size_t i = 0; i < sizeof olds / sizeof *olds; i++)
        for (int uw = 0; uw <= 1; uw++)
            for (size_t s = 0; s < sizeof screens / sizeof *screens; s++)
                check_old(olds[i][0], olds[i][1], uw, screens[s][0], screens[s][1]);
    check_ui_init();
    (void)wonder_wide_ui_shape;
    return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix="wonder-output-") as directory:
        source, exe = Path(directory)/"test.c", Path(directory)/"test.exe"
        source.write_text(fixture, encoding="utf-8")
        subprocess.run([args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT), str(source), "-o", str(exe), "-lm"],
                       check=True, cwd=directory)
        subprocess.run([str(exe)], check=True, cwd=directory)   # (temporary option files stay out of a read-only checkout)
    print("PASS: native Wonder docked output, monitor aspect, explicit sizes, pool cap and handheld isolation")


if __name__ == "__main__":
    main()
