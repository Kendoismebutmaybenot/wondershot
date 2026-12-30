"""The plain parts of Wonder's frame generation (gpu/vk/wonder_framegen.h, wonder_framegen_rules.h): the multiplier and preset
that run for a saved one, when a made frame may stand between two game frames, the UI layer (over the HUD-less picture it
gives the presented one back for alpha, premultiplied, additive, multiply, screen and opaque draws), which UI draws get a
coverage draw, and which side the swapchain calls go to. Compiled as C++. No game, Streamline, NGX or GPU.

    python -I -B tests/test_wonder_framegen.py [--cxx g++]
"""

import argparse
from pathlib import Path
import re
import subprocess
import tempfile

VK = Path(__file__).resolve().parents[1] / "gpu" / "vk"
RUN_ALL_ARGS = ["--cxx", "{cxx}"]

CHECKS = r"""
#include "wonder_framegen_rules.h"
#include <cmath>
#include <cstdio>
#include <cstdlib>
using namespace mkwvk::wonder_fg;

static void need(bool ok, const char* what) { if (!ok) { std::printf("FAIL: %s\n", what); std::exit(1); } }
static float clamp01(float v) { return v < 0.f ? 0.f : v > 1.f ? 1.f : v; }

// What the game does to the picture under one UI draw, and what that draw leaves of the transmittance mask
struct Draw { int src, dst; bool blend; float colour[3], alpha; };
static float factor(int f, const Draw& d, int i, float under) {
    switch (f) {
        case 1: return 0.f;                 // ZERO
        case 2: return 1.f;                 // ONE
        case 3: return d.colour[i];         // SRC_COLOR
        case 4: return 1.f - d.colour[i];   // ONE_MINUS_SRC_COLOR
        case 5: return d.alpha;             // SRC_ALPHA
        case 6: return 1.f - d.alpha;       // ONE_MINUS_SRC_ALPHA
        case 9: return under;               // DST_COLOR
    }
    need(false, "a factor this test knows");
    return 0.f;
}
static void apply(const Draw& d, float picture[3], float& t) {
    for (int i = 0; i < 3; i++) {
        const float u = picture[i];
        picture[i] = d.blend ? clamp01(d.colour[i] * factor(d.src, d, i, u) + u * factor(d.dst, d, i, u)) : d.colour[i];
    }
    const MaskOp op = mask_op(d.blend, d.src, d.dst, 1, 3, 15u);
    if (op == MaskOp::opaque) t = 0.f;
    if (op == MaskOp::coverage) t *= 1.f - d.alpha;
}

int main() {
    // the version out of a DLL's version resource (VS_FIXEDFILEINFO at a multiple of 4), and which runtimes may run
    const uint32_t info[] = {0x00340000, 0xFEEF04BD, 0x00010000, 310u << 16 | 9, 16u << 16, 0, 0};
    need(file_version(info, sizeof info) == ((uint64_t)310 << 48 | (uint64_t)9 << 32 | 16u << 16), "310.9.16.0 is read");
    need(!file_version(info, 16) && !file_version(nullptr, 0), "a resource cut short or missing has no version");
    need(dlssg_runtime_ok(file_version(info, sizeof info)) && dlssg_runtime_ok((uint64_t)310 << 48 | (uint64_t)6 << 32), "ours and NVIDIA's downloaded ones run");
    need(!dlssg_runtime_ok((uint64_t)310 << 48 | (uint64_t)2 << 32 | 1u << 16), "the driver's own 310.2.1 does not");
    need(!dlssg_runtime_ok((uint64_t)3 << 48 | (uint64_t)7 << 32) && !dlssg_runtime_ok((uint64_t)1 << 48), "DLSS 3 does not");
    need(dlssg_runtime_ok(0), "an unknown version is left to Streamline");
    Caps c;
    need(multiplier(0, c) == 2 && multiplier(6, c) == 2, "2x until the runtime said what it makes");
    c.max_multiplier = 4;
    need(multiplier(1, c) == 2 && multiplier(3, c) == 3 && multiplier(6, c) == 4, "clamped to the runtime's most");
    c.max_multiplier = 16;
    need(multiplier(16, c) == kMaxMultiplier, "never past 6x");
    c.models = 1u << PresetB | 1u << PresetA;
    need(model_offered(PresetB, c) && model_offered(PresetA, c) && !model_offered(PresetC, c), "the API's presets");
    need(!model_offered(-1, c) && !model_offered(3, c), "no other number is a preset");
    need(model(PresetA, c) == PresetA && model(PresetC, c) == PresetB && model(7, c) == PresetB, "B where the saved one cannot be");
    need(display_multiplier(Off, 4, c) == 0 && display_multiplier(Fsr, 4, c) == 2 && display_multiplier(Dlss, 4, c) == 4,
         "the display thread: nothing when off, FSR one frame, DLSS the row's");

    Moment m;
    m.gameplay = true, m.window = true;
    need(use(m) == Use::on, "made frames in gameplay");
    m.cut = true;
    need(use(m) == Use::reset, "a cut starts again");
    m.menu = true;
    need(use(m) == Use::off, "none in menus, cut or not");
    m.menu = false, m.window = false;
    need(use(m) == Use::off, "none with the window away");
    m.window = true, m.gameplay = false;
    need(use(m) == Use::off, "none without this frame's scene");

    need(mask_op(false, 2, 1, 1, 3, 15u) == MaskOp::opaque && mask_op(false, 2, 1, 1, 0, 15u) == MaskOp::opaque, "no blend");
    need(mask_op(true, 5, 6, 1, 3, 15u) == MaskOp::coverage && mask_op(true, 2, 6, 1, 3, 15u) == MaskOp::coverage,
         "alpha and premultiplied alpha");
    need(mask_op(true, 2, 1, 1, 3, 15u) == MaskOp::opaque, "ONE, ZERO replaces the picture");
    need(mask_op(true, 5, 2, 1, 3, 15u) == MaskOp::skip && mask_op(true, 2, 2, 1, 3, 15u) == MaskOp::skip, "additive");
    need(mask_op(true, 5, 6, 3, 3, 15u) == MaskOp::skip, "another equation");
    need(mask_op(false, 2, 1, 1, 5, 15u) == MaskOp::skip, "another logic op");
    need(mask_op(false, 2, 1, 1, 3, 8u) == MaskOp::skip, "alpha written alone leaves the picture");

    // Over the HUD-less picture the layer gives the presented one back, whatever the draws did
    const float scenes[][3] = {{0.f, 0.f, 0.f}, {1.f, 1.f, 1.f}, {0.8f, 0.4f, 0.1f}, {0.02f, 0.5f, 0.97f}};
    const Draw draws[] = {
        {5, 6, true, {0.9f, 0.1f, 0.3f}, 0.5f},  {2, 6, true, {0.2f, 0.3f, 0.1f}, 0.7f},
        {5, 2, true, {0.4f, 0.4f, 0.4f}, 0.8f},  {2, 2, true, {0.1f, 0.6f, 0.9f}, 0.0f},
        {9, 1, true, {0.3f, 0.5f, 0.2f}, 1.0f},  {2, 4, true, {0.5f, 0.2f, 0.9f}, 1.0f},
        {2, 1, false, {0.6f, 0.6f, 0.2f}, 0.0f}, {5, 6, true, {0.0f, 0.0f, 0.0f}, 0.6f},
    };
    const int n = sizeof draws / sizeof draws[0];
    for (const auto& scene : scenes)
        for (int i = 0; i < n; i++)
            for (int j = 0; j < n; j++) {
                float picture[3] = {scene[0], scene[1], scene[2]}, t = 1.f;
                apply(draws[i], picture, t);
                apply(draws[j], picture, t);
                const UiPixel u = ui_layer(picture, scene, t, false);
                const float colour[3] = {u.r, u.g, u.b};
                need(u.a >= 0.f && u.a <= 1.f, "coverage in range");
                need(u.a >= 1.f - t - 1e-6f, "at least what the draws took");
                for (int k = 0; k < 3; k++) {
                    need(colour[k] >= 0.f, "premultiplied colour is not negative");
                    // (under 1/1024 of scene a darkening cannot be told from nothing)
                    need(std::fabs(colour[k] + (1.f - u.a) * scene[k] - picture[k]) < 2.f / 1024.f,
                         "ui + (1 - a) * hudless is the backbuffer");
                }
            }
    {   // no UI: nothing in the layer, so a made frame is the picture's alone
        const float p[3] = {0.3f, 0.6f, 0.9f};
        const UiPixel u = ui_layer(p, p, 1.f, false);
        need(u.a == 0.f && u.r == 0.f && u.g == 0.f && u.b == 0.f, "empty where there is no UI");
        const UiPixel o = ui_layer(p, p, 1.f, true);
        need(o.a == 1.f && o.r == p[0] && o.g == p[1] && o.b == p[2], "the renderer's overlays are opaque UI");
    }

    {   // a flat course with perspective depth: everything slides alike, near or far, and its depth stays
        const float flat[16] = {1, 0, 0.5f, 0.02f, 0, 1, 0, -0.01f, 0, 0, 1, 0.3f, 0, 0, 0, 1};
        float m[16];
        slide(flat, m);
        for (const float w : {1.f, 200.f, 9000.f}) {
            const float now[4] = {0.25f * w, -0.5f * w, 1.f, w};
            float before[4]{};
            for (int i = 0; i < 4; i++)
                for (int j = 0; j < 4; j++) before[i] += m[i * 4 + j] * now[j];
            need(std::fabs(before[0] / before[3] - 0.27f) < 1e-5f && std::fabs(before[1] / before[3] + 0.51f) < 1e-5f &&
                     before[2] == 1.f && before[3] == w, "a flat camera's slide at every distance");
        }
    }

    SwapSide s;
    need(!s.must_switch(false) && s.must_switch(true) && s.may_switch(), "from the driver's side to Streamline's");
    s.surface = true;
    need(!s.may_switch(), "not with a surface of the other side");
    s.surface = false, s.swapchain = true;
    need(!s.may_switch(), "not with its swapchain");
    s.swapchain = false, s.streamline = true;
    need(!s.must_switch(true) && s.must_switch(false), "and back");
    std::puts("PASS: Wonder frame generation's clamps, when frames are made, the UI layer over every blend, the coverage "
              "draws and the swapchain's side");
}
"""


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cxx", default="clang++")
    a = p.parse_args()

    # (the shader is the header's ui_layer: the two lines of its arithmetic, so that neither is changed alone)
    shader = (VK / "shaders" / "wonder_ui.comp").read_text(encoding="utf-8")
    for line in (r"float a = 1\.0 - t;", r"if \(h\[i\] > 1\.0 / 1024\.0\) a = max\(a, 1\.0 - b\[i\] / h\[i\]\);",
                 r"vec4\(max\(b - \(1\.0 - a\) \* h, vec3\(0\.0\)\), a\)"):
        if not re.search(line, shader):
            raise SystemExit("FAIL: shaders/wonder_ui.comp is not wonder_framegen_rules.h's ui_layer: " + line)

    read = lambda name: (VK / name).read_text(encoding="utf-8")
    # (a Radeon has no D24S8: the scene's depth there is D32FS8, and a check for D24S8 alone found no scene at all)
    for name in ("vk_draw.cpp", "vk_temporal.cpp"):
        if re.search(r"(->format|depth_format) [!=]= VK_FORMAT_D24_UNORM_S8_UINT", read(name)):
            raise SystemExit("FAIL: %s looks for the scene's depth by D24S8, not scene_depth_format()" % name)
    # (the scene's route does not wait for Longshot's own, hidden, frame generation row)
    if "in.scene_only = true;" not in read("vk_framegen.cpp") or "in.scene_only ? !capable()" not in read("vk_fsr3fi.cpp"):
        raise SystemExit("FAIL: Wonder's FSR frames are made only while Longshot's hidden row asks for them")
    # Streamline starts the same NGX as DLSS: at the same time as DLSS's start, DLSS was missing from the menu or the game crashed
    if "std::thread([] { dlss_ngx_exclusive(load_runtime); })" not in read("vk_streamline.cpp"):
        raise SystemExit("FAIL: vk_streamline.cpp: Streamline is loaded outside dlss_ngx_exclusive")
    # ... and after the first ASTC decode, the start's first dispatch with scratch memory: where the two met, the device was lost
    if "&& streamline_may_start()) slfg::request();" not in read("wonder_framegen.cpp") or \
            "astc_decoded.store(true" not in read("vk_texture.cpp"):
        raise SystemExit("FAIL: Streamline does not wait for the first ASTC decode")
    dlss = read("vk_dlss.cpp")
    # NGX, started by DLSS, looks only in DLSS's folders: without Streamline's among them it ran the driver's own older
    # nvngx_dlssg.dll, which crashed (issue 88). Streamline's comes before the player's folders
    dirs = dlss.split("std::vector<fs::path> runtime_dirs(", 1)[1].split("#else", 1)[0]
    if 'L"streamline"' not in dirs or dirs.index('L"streamline"') > dirs.index('game / L"ngx");'):
        raise SystemExit("FAIL: vk_dlss.cpp: NGX is not told of ngx/streamline, where DLSS Frame Generation's runtime is")
    load = read("vk_streamline.cpp").split("void load_runtime() {", 1)[1].split("\n}", 1)[0]
    if "if (!runtime_ok()) return give_up(" not in load or load.index("!runtime_ok()") > load.index("s.load = Load::ok"):
        raise SystemExit("FAIL: vk_streamline.cpp: DLSS Frame Generation runs with a runtime too old for it")
    # Once Streamline has started NGX, NGX's log reaches only Streamline: every line is handed on, info lines first of all, or
    # the menu's model rows never know which preset runs
    said = read("vk_streamline.cpp").split("void log_message(", 1)[1].split("\n}", 1)[0]
    if "dlss_ngx_message(message);" not in said or said.index("dlss_ngx_message(") > said.index("LogType::eInfo"):
        raise SystemExit("FAIL: vk_streamline.cpp: NGX's lines are not handed on to vk_dlss.cpp")
    # (the menu that shows the model stops the frames: the model is not forgotten with them)
    model = read("wonder_framegen.cpp").split("int reported_model() {", 1)[1].split("\n}", 1)[0]
    if "running()" in model:
        raise SystemExit("FAIL: wonder_framegen.cpp: the model is known only while frames are made, never in the menu")
    if dlss.count("NVSDK_NGX_VULKAN_ReleaseFeature(") != 1:
        raise SystemExit("FAIL: vk_dlss.cpp: a feature is let go without NGX's lock (ngx_release_feature)")
    for name in ("int prepare", "bool evaluate", "bool dlssd_optimal", "int dlssd_prepare", "bool dlssd_evaluate",
                 "bool wonder_optimal", "bool ngx_init", "int dlss_fg_frames"):
        body = re.search(r"^%s\([^;{]*\{(.*?)^}" % name, dlss, re.M | re.S)
        if not body or "NgxLock" not in body[1]:
            raise SystemExit("FAIL: vk_dlss.cpp: %s calls NGX without its lock" % name)
    # (39, over the memory budget, is Streamline's warning: the call was done)
    if not re.search(r"bool worked\([^{]*\{[^}]*eWarnOutOfVRAM", read("vk_streamline.cpp")):
        raise SystemExit("FAIL: Streamline's out of memory warning turns DLSS Frame Generation off")

    with tempfile.TemporaryDirectory(prefix="wonder-framegen-") as tmp:
        cpp, exe = Path(tmp) / "checks.cpp", Path(tmp) / "checks.exe"
        cpp.write_text(CHECKS, encoding="utf-8", newline="\n")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-I" + str(VK), str(cpp), "-o", str(exe)], check=True)
        raise SystemExit(subprocess.run([str(exe)]).returncode)


if __name__ == "__main__":
    main()
