"""Wonder HDR switches live: REQUESTED (opts.hdr) and ACTIVE are apart, and window textures flip both ways at frame boundaries.

The old startup latch is gone. The menu's saved choice is the request; the renderer publishes ACTIVE (the HDR10 swapchain really
installed and Wonder's float path running). The host's windows remember each texture's original format (RGBA8 vs RGBA8_SRGB),
flip every live window (a resize makes a new one) to R11G11B10F on and back to the saved original off, and a render-target
view of a float window follows the mode. A hand-edited hdr=1 stays legacy HDR10 with SDR window textures.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--cxx', default=os.environ.get('CXX', 'clang++'))
args = parser.parse_args()

root = Path(__file__).resolve().parents[1]
menu = (root / 'gpu/vk/vk_menu.cpp').read_text(encoding='utf-8')


def function_at(text, start):
    at = text.index(start)
    opening = text.index("{", at)
    depth = 0
    for i in range(opening, len(text)):
        depth += text[i] == "{"
        depth -= text[i] == "}"
        if depth == 0:
            return text[at:i + 1]
    raise SystemExit("unterminated " + start)


functions = '\n'.join(function_at(menu, sig) for sig in
                      ('int menu_hdr_requested()', 'int menu_hdr_running()', 'void menu_hdr_set_replay(int mode)',
                       'bool wonder_hdr_on()', 'bool scene_tonemap_on()', 'bool wonder_hdr_programs_on()', 'bool menu_hdr_on()'))
program = r"""
#include <cassert>
#include <atomic>
enum HdrSdrWhy : int { hdr_sdr_none, hdr_sdr_no_extension, hdr_sdr_os_off, hdr_sdr_driver, hdr_sdr_unknown, hdr_sdr_swapchain_failed, hdr_sdr_count };
struct HdrSwapState { int active = 0; bool swap_hdr = false; HdrSdrWhy sdr_why = hdr_sdr_none; };
static HdrSwapState g_state;
HdrSwapState hdr_swap_state_load() { return g_state; }
void hdr_swap_state_publish(HdrSwapState s) { g_state = s; }
static std::atomic<int> hdr_request_atomic{0}, hdr_replay_mode{0};
struct { int hdr, hdr_tonemap; } opts;
FUNCTIONS
int main() {
    // (requested On does not make HDR active by itself: no HDR10 swapchain yet)
    opts.hdr = 2; opts.hdr_tonemap = 1; hdr_request_atomic.store(2);
    assert(menu_hdr_on() && menu_hdr_requested() == 2 && menu_hdr_running() == 0);
    assert(!wonder_hdr_on() && !scene_tonemap_on() && !wonder_hdr_programs_on());
    // (the renderer publishes ACTIVE after the swapchain switch; programs follow the ordered window flip)
    g_state = {2, true, hdr_sdr_none};
    assert(menu_hdr_running() == 2 && wonder_hdr_on() && scene_tonemap_on());
    assert(!wonder_hdr_programs_on());
    menu_hdr_set_replay(2);
    assert(wonder_hdr_programs_on());
    menu_hdr_set_replay(0);   // (windows still SDR: no hdr/ programs while the handover frame is replayed)
    assert(wonder_hdr_on() && !wonder_hdr_programs_on());
    // (requested off: the menu shows Off immediately; ACTIVE stays on until the renderer turns it off)
    opts.hdr = 0; hdr_request_atomic.store(0);
    assert(!menu_hdr_on() && wonder_hdr_on());
    g_state = {0, true, hdr_sdr_none};       // (content off, HDR10 swapchain still installed for the handover)
    assert(menu_hdr_running() == 0 && !wonder_hdr_on() && !scene_tonemap_on() && !wonder_hdr_programs_on());
    // (a queued float handover frame after ACTIVE went off still uses the hdr/ programs while the chain holds float content)
    menu_hdr_set_replay(2);
    assert(!wonder_hdr_on() && wonder_hdr_programs_on());
    menu_hdr_set_replay(0);
    assert(!wonder_hdr_programs_on());
    g_state = {0, false, hdr_sdr_none};      // (SDR swapchain back)
    assert(menu_hdr_running() == 0);
    // (off -> on again)
    opts.hdr = 2; hdr_request_atomic.store(2); g_state = {2, true, hdr_sdr_none}; menu_hdr_set_replay(2);
    assert(wonder_hdr_on() && wonder_hdr_programs_on());
    // (hand-edited 1: legacy HDR10 swapchain with SDR window textures; not Wonder HDR, no hdr/ programs)
    opts.hdr = 1; hdr_request_atomic.store(1); g_state = {1, true, hdr_sdr_none}; opts.hdr_tonemap = 0;
    menu_hdr_set_replay(0);
    assert(menu_hdr_on() && menu_hdr_requested() == 1 && menu_hdr_running() == 1);
    assert(!wonder_hdr_on() && !scene_tonemap_on() && !wonder_hdr_programs_on());
    // (a 1 that could not get an HDR10 swapchain: active stays 0)
    g_state = {0, false, hdr_sdr_driver};
    assert(menu_hdr_running() == 0 && !wonder_hdr_on());
}
""".replace('FUNCTIONS', functions)
with tempfile.TemporaryDirectory() as tmp:
    source = Path(tmp)/'test.cpp'; exe = Path(tmp)/'test.exe'
    source.write_text(program, encoding='utf-8')
    subprocess.run([args.cxx, '-std=c++20', '-Wall', '-Wextra', '-Werror', str(source), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)

# Every window gets the float format, not only the first: the Window aspect makes a new one at each resize. Flipping back
# restores each texture's ORIGINAL format (RGBA8 or RGBA8_SRGB); the renderer is told in both directions; views follow.
host = (root / 'host/nvn_native.c').read_text(encoding='utf-8')
window = host[host.index('/* (Wonder build, Wondershot live HDR)'):host.index('NV(nvnWindowInitialize)')]
program = r"""
#include <cassert>
#include <cstdint>
#include <cstring>
#include <initializer_list>
enum { NVN_FORMAT_RGBA8 = 0x24, NVN_FORMAT_RGBA8_SRGB = 0x25, NVN_FORMAT_R11G11B10F = 0x3f };
enum { HOS_OPT_WONDER_HDR_WINDOW = 900 };
struct nvn_tex { struct { int format, width, height; } d; uint64_t gpu; };
struct nvn_win { int ntex; uint64_t tex[4]; };
struct nvn_view { int set_format; int format; };
static nvn_tex textures[9];
static const nvn_tex *win_tex(const nvn_win *o, int i) { return &textures[o->tex[i] - 0x100]; }
static int saved_hdr, rx_want = -1;
int rx_option(int, int otherwise) { return rx_want < 0 ? otherwise : rx_want; }
int hos_ini_option(const char *, int) { return saved_hdr; }
static int notified_n, notified_on, notified_any;
static uint64_t notified_gpu[64];
static int notified_fmt[64];
void rx_nvn_window_hdr(int on, const uint64_t *gpus, const int32_t *formats, int n) {
    notified_on = on, notified_n = n, notified_any = 1;
    for (int i = 0; i < n && i < 64; i++) notified_gpu[i] = gpus[i], notified_fmt[i] = formats[i];
}
#define hos_log(...) ((void)0)
/*WINDOW_CODE*/
int main() {
    // tex 0,1: first window (sRGB + UNORM originals); 3,4,5: the resized window it is replaced by
    for (auto &t : textures) t = {{NVN_FORMAT_RGBA8_SRGB, 16, 16}, 0};
    textures[1].d.format = NVN_FORMAT_RGBA8;
    for (int i = 0; i < 9; i++) textures[i].gpu = 0x1000 + i * 0x100;
    const nvn_win first{2, {0x100, 0x101, 0, 0}};
    const nvn_win resized{3, {0x103, 0x104, 0x105, 0}};
    textures[4].d.format = NVN_FORMAT_RGBA8;
    saved_hdr = 2; rx_want = 1;                 // renderer ACTIVE On, saved On: float from the start
    wonder_hdr_window(&first);
    assert(textures[0].d.format == NVN_FORMAT_R11G11B10F && textures[1].d.format == NVN_FORMAT_R11G11B10F);
    assert(notified_any && notified_on == 1 && notified_n == 2);
    // a view of a float window drawn as RGBA8 sRGB / UNORM becomes the float format
    nvn_view v{1, NVN_FORMAT_RGBA8_SRGB};
    wonder_hdr_view(0x100, &v);
    assert(v.format == NVN_FORMAT_R11G11B10F);
    v.format = NVN_FORMAT_RGBA8;
    wonder_hdr_view(0x101, &v);
    assert(v.format == NVN_FORMAT_R11G11B10F);
    // the Window aspect's resize makes a new window; it is tracked and floated too, and finalizing the first keeps it alive
    wonder_hdr_window(&resized);
    for (int i : {3, 4, 5}) assert(textures[i].d.format == NVN_FORMAT_R11G11B10F);
    wonder_hdr_window_forget(&first);
    // Off: every live window texture goes back to its OWN original format (not all to one), and the renderer is told
    notified_any = 0; rx_want = 0;
    wonder_hdr_sync();
    assert(textures[3].d.format == NVN_FORMAT_RGBA8_SRGB && textures[4].d.format == NVN_FORMAT_RGBA8 &&
           textures[5].d.format == NVN_FORMAT_RGBA8_SRGB);
    assert(notified_any && notified_on == 0 && notified_n == 3);
    v.format = NVN_FORMAT_RGBA8_SRGB;
    wonder_hdr_view(0x103, &v);
    assert(v.format == NVN_FORMAT_RGBA8_SRGB);   // views no longer float when HDR is off
    // On again: both directions repeat
    notified_any = 0; rx_want = 1;
    wonder_hdr_sync();
    for (int i : {3, 4, 5}) assert(textures[i].d.format == NVN_FORMAT_R11G11B10F);
    assert(notified_any && notified_on == 1 && notified_n == 3);
    // a renderer not attached yet (-1) keeps the host's current mode
    notified_any = 0; rx_want = -1;
    wonder_hdr_sync();
    assert(!notified_any && textures[3].d.format == NVN_FORMAT_R11G11B10F);
    // Off -> On -> Off again
    rx_want = 0; wonder_hdr_sync();
    for (int i : {3, 4, 5}) assert(textures[i].d.format != NVN_FORMAT_R11G11B10F);
    rx_want = 1; wonder_hdr_sync();
    for (int i : {3, 4, 5}) assert(textures[i].d.format == NVN_FORMAT_R11G11B10F);
    // hand-edited hdr=1 at startup: the SDR window textures stay SDR (legacy HDR10 swapchain, no Wonder float path)
    for (auto &t : textures) t = {{NVN_FORMAT_RGBA8_SRGB, 16, 16}, 0};
    saved_hdr = 1; rx_want = 0;
    // (a fresh host run: run the same block in a second process below)
    (void)saved_hdr;
    return 0;
}
""".replace('/*WINDOW_CODE*/', window)
program2 = r"""
#include <cassert>
#include <cstdint>
#include <cstring>
#include <initializer_list>
enum { NVN_FORMAT_RGBA8 = 0x24, NVN_FORMAT_RGBA8_SRGB = 0x25, NVN_FORMAT_R11G11B10F = 0x3f };
enum { HOS_OPT_WONDER_HDR_WINDOW = 900 };
struct nvn_tex { struct { int format, width, height; } d; uint64_t gpu; };
struct nvn_win { int ntex; uint64_t tex[4]; };
struct nvn_view { int set_format; int format; };
static nvn_tex textures[4];
static const nvn_tex *win_tex(const nvn_win *o, int i) { return &textures[o->tex[i] - 0x100]; }
static int saved_hdr = 1, rx_want = 0;
int rx_option(int, int otherwise) { return rx_want < 0 ? otherwise : rx_want; }
int hos_ini_option(const char *, int) { return saved_hdr; }
void rx_nvn_window_hdr(int, const uint64_t *, const int32_t *, int) {}
#define hos_log(...) ((void)0)
/*WINDOW_CODE*/
int main() {
    (void)wonder_hdr_window_forget;
    (void)wonder_hdr_view;
    for (auto &t : textures) t = {{NVN_FORMAT_RGBA8_SRGB, 16, 16}, 0};
    const nvn_win w{2, {0x100, 0x101, 0, 0}};
    wonder_hdr_window(&w);
    assert(textures[0].d.format == NVN_FORMAT_RGBA8_SRGB && textures[1].d.format == NVN_FORMAT_RGBA8_SRGB);
    wonder_hdr_sync();
    assert(textures[0].d.format == NVN_FORMAT_RGBA8_SRGB);   // renderer says active != 2: no float path
    return 0;
}
""".replace('/*WINDOW_CODE*/', window)
# (startup churn: the renderer's option answers -1 ("no opinion yet") until hdr_startup_publish settles ACTIVE. A saved-On
# launch keeps the ini-based float window textures untouched: on a supported display no flip at all, on an unsupported display
# exactly one flip to SDR after startup publish)
startup_program = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <initializer_list>
enum { NVN_FORMAT_RGBA8 = 0x24, NVN_FORMAT_RGBA8_SRGB = 0x25, NVN_FORMAT_R11G11B10F = 0x3f };
enum { HOS_OPT_WONDER_HDR_WINDOW = 900 };
struct nvn_tex { struct { int format, width, height; } d; uint64_t gpu; };
struct nvn_win { int ntex; uint64_t tex[4]; };
struct nvn_view { int set_format; int format; };
static nvn_tex textures[4];
static const nvn_tex *win_tex(const nvn_win *o, int i) { return &textures[o->tex[i] - 0x100]; }
static int saved_hdr = 2, settled = 0, renderer_want = 1;
int rx_option(int id, int otherwise) {
    if (id == HOS_OPT_WONDER_HDR_WINDOW) return settled ? renderer_want : -1;
    return otherwise;
}
int hos_ini_option(const char *, int) { return saved_hdr; }
static int notes, last_on;
void rx_nvn_window_hdr(int on, const uint64_t *, const int32_t *formats, int n) {
    notes++, last_on = on;
    (void)formats; (void)n;
}
#define hos_log(...) ((void)0)
/*WINDOW_CODE*/
static int is_float_all(void) {
    for (int i = 0; i < 2; i++) if (textures[i].d.format != NVN_FORMAT_R11G11B10F) return 0;
    return 1;
}
static int is_sdr_all(void) {
    for (int i = 0; i < 2; i++) if (textures[i].d.format != NVN_FORMAT_RGBA8_SRGB) return 0;
    return 1;
}
int main(int argc, char **argv) {
    (void)wonder_hdr_window_forget; (void)wonder_hdr_view;
    const int supported = argc > 1 && !strcmp(argv[1], "supported");
    renderer_want = supported ? 1 : 0;
    for (auto &t : textures) t = {{NVN_FORMAT_RGBA8_SRGB, 16, 16}, 0};
    const nvn_win w{2, {0x100, 0x101, 0, 0}};
    // (saved On startup: the ini-based startup path makes the window float, and may notify the initial window init once)
    wonder_hdr_window(&w);
    assert(is_float_all());
    const int initial = notes;
    assert(initial == 1 && last_on == 1);
    // (renderer attached, but before hdr_startup_publish: -1 "no opinion yet" -> no flip, no job)
    settled = 0;
    for (int i = 0; i < 4; i++) {
        wonder_hdr_sync();
        assert(is_float_all() && notes == initial);
    }
    // (startup publish settles ACTIVE: supported stays float with no flip; unsupported flips to SDR exactly once)
    settled = 1;
    wonder_hdr_sync();
    if (supported) {
        assert(is_float_all() && notes == initial);
        for (int i = 0; i < 4; i++) { wonder_hdr_sync(); assert(is_float_all() && notes == initial); }
    } else {
        assert(is_sdr_all());
        assert(notes == initial + 1 && last_on == 0);
        for (int i = 0; i < 4; i++) { wonder_hdr_sync(); assert(is_sdr_all() && notes == initial + 1); }
    }
    std::puts(supported ? "PASS: saved-On supported startup: no flip, no extra window-hdr job"
                        : "PASS: saved-On unsupported startup: exactly one flip to SDR after startup publish");
    return 0;
}
""".replace('/*WINDOW_CODE*/', window)
replay = (root / 'gpu/vk/vk_replay.cpp').read_text(encoding='utf-8')
option_fn = function_at(replay, "int wonder_hdr_window_option() {")
option_program = r"""
#include <cassert>
#include <cstdio>
static bool settled = false;
static bool want = false;
bool hdr_startup_settled() { return settled; }
bool wonder_hdr_window_wanted() { return want; }
OPTION
int main() {
    assert(wonder_hdr_window_option() == -1);
    settled = true; want = true;
    assert(wonder_hdr_window_option() == 1);
    want = false;
    assert(wonder_hdr_window_option() == 0);
    std::puts("PASS: HOS_OPT_WONDER_HDR_WINDOW answers -1 until startup publish, then ACTIVE");
    return 0;
}
""".replace('OPTION', option_fn)
with tempfile.TemporaryDirectory() as tmp:
    for name, text in (('window.cpp', program), ('value1.cpp', program2)):
        source = Path(tmp)/name; exe = source.with_suffix('.exe')
        source.write_text(text, encoding='utf-8')
        subprocess.run([args.cxx, '-std=c++20', '-Wall', '-Wextra', '-Werror', str(source), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    source = Path(tmp)/'startup.cpp'; exe = source.with_suffix('.exe')
    source.write_text(startup_program, encoding='utf-8')
    subprocess.run([args.cxx, '-std=c++20', '-Wall', '-Wextra', '-Werror', str(source), '-o', str(exe)], check=True)
    for mode in ('supported', 'unsupported'):
        subprocess.run([str(exe), mode], check=True)
    source = Path(tmp)/'option.cpp'; exe = source.with_suffix('.exe')
    source.write_text(option_program, encoding='utf-8')
    subprocess.run([args.cxx, '-std=c++20', '-Wall', '-Wextra', '-Werror', str(source), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
print('PASS: live HDR requested vs active, window textures flip both ways (RGBA8/SRGB restored, resized window), views follow, 1 legacy, no startup churn')
