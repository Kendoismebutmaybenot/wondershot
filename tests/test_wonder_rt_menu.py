"""Compile the production ray tracing rows and exercise their visibility, presets, effect changes and load step.
No game or GPU.

    python -I -B tests/test_wonder_rt_menu.py [--cxx g++]
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from menu_model_fixture import module_header  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"
RUN_ALL_ARGS = ["--cxx", "{cxx}"]

# (the renderer's side of the Ray Reconstruction rows, as vk_temporal.h and vk_dlss.h declare it)
TEMPORAL = r"""
#pragma once
namespace mkwvk {
enum class RrState { ok, not_built, off_by_env, needs_dlss, needs_rt, needs_rtx, needs_driver, no_runtime, bad_mode, failed };
RrState wonder_rr_state();
int wonder_rr_effective_model();
}
"""
DLSS = r"""
#pragma once
namespace mkwvk { void wonder_settings(); }
"""

MAIN = r'''
#include "menu_module.h"
#include "vk_dlss.h"
#include "vk_temporal.h"
#include "wonder_rt_menu.h"
#include "wonder_rt_options.h"
#include <cstdio>
#include <cstring>
#include <string>
#ifdef _WIN32
#include <windows.h>
#endif
namespace mkwvk {
void wonder_rt_load();
Options opts;
bool rt_available = false;
int rt_notifications = 0;
bool wonder_rt_available() { return rt_available; }
void wonder_rt_settings() { ++rt_notifications; }
bool wonder_hdr_rows_hidden() { return false; }
RrState rr_state = RrState::not_built;
int rr_preset = 0;
int settings_notifications = 0;
RrState wonder_rr_state() { return rr_state; }
int wonder_rr_effective_model() { return rr_preset; }
void wonder_settings() { ++settings_notifications; }
}
namespace rt = mkwvk::wonder_rt;
using namespace mkwvk;

static int failures = 0, checks = 0;
#define CHECK(x) do { ++checks; if (!(x)) { ++failures; std::fprintf(stderr, "FAIL %d: %s\n", __LINE__, #x); } } while (0)

MENU_MODULE(core) {
    menu::tab("graphics", "Graphics").heading("resolution", "Resolution")
        .row({.key = "wonder_bloom", .label = "Bloom", .value = &opts.wonder_bloom, .lo = 0, .hi = 1})
        .row({.key = "wonder_model", .label = "DLSS Model", .value = &opts.wonder_model, .lo = 0, .hi = 3})
        .row({.key = "sharpness", .label = "Sharpness", .value = &opts.sharpness, .lo = 0, .hi = 1});
}

static const char* const kEffects[] = {"wonder_rt_ao", "wonder_rt_sun", "wonder_rt_local", "wonder_rt_gi",
                                       "wonder_rt_reflections", "wonder_rt_emissive", "wonder_rt_strength",
                                       "wonder_rt_resolution"};

static rt::Rows rows_now() {
    return {opts.rt_ao, opts.rt_sun, opts.rt_local, opts.rt_gi, opts.rt_reflections, opts.rt_emissive, opts.rt_resolution};
}
static bool step(const char* key, menu::Input in) {
    return menu::input_key("graphics", key, in).changed;
}
static bool has_key(const char* key) {
    for (const auto& v : menu::snapshot("graphics"))
        if (v.key && !std::strcmp(v.key, key)) return true;
    return false;
}
static std::string order() {
    std::string out;
    for (const auto& v : menu::snapshot("graphics"))
        out += (out.empty() ? "" : " ") + std::string(v.kind == menu::Kind::Heading ? "#" : "") + (v.key ? v.key : "");
    return out;
}

int main() {
    menu::set_log([](const char*) {});
    menu::build();
    CHECK(menu::diagnostics().empty());

    const auto* preset = menu::find("wonder_rt");
    CHECK(preset != nullptr);
    const struct { const char* key; const char* label; } expected[] = {
        {"wonder_rt", "Ray tracing"},
        {"wonder_rt_ao", "Ambient occlusion"},
        {"wonder_rt_sun", "Sunlight shadows"},
        {"wonder_rt_local", "Local light shadows"},
        {"wonder_rt_gi", "Global illumination"},
        {"wonder_rt_reflections", "Reflections"},
        {"wonder_rt_emissive", "Emissive lighting"},
        {"wonder_rt_strength", "Effect strength"},
        {"wonder_rt_resolution", "Ray resolution"},
    };
    for (const auto& e : expected) {
        const auto* s = menu::find(e.key);
        CHECK(s != nullptr);
        if (s) {
            CHECK(s->label && !std::strcmp(s->label, e.label));
            CHECK(s->preset_exempt && !s->restart);
        }
    }

    // Hidden on a card without hardware ray tracing, heading and every row.
    rt_available = false;
    CHECK(preset && !preset->shown());
    for (const char* key : kEffects) {
        const auto* s = menu::find(key);
        CHECK(s && !s->shown());
        CHECK(!has_key(key));
    }
    CHECK(!has_key("ray_tracing"));
    CHECK(order() == "#resolution wonder_bloom wonder_model sharpness");

    // Available with the preset Off: only the preset row shows; the others wait.
    rt_available = true;
    opts = Options{};
    CHECK(preset && preset->shown());
    CHECK(order() == "#resolution wonder_bloom wonder_model sharpness #ray_tracing wonder_rt");
    for (const char* key : kEffects) {
        const auto* s = menu::find(key);
        CHECK(s && !s->shown());
        CHECK(!has_key(key));
    }

    // Every preset step right from Off, then left back through Custom to Off.
    const int notifications = rt_notifications;
    const int right_order[] = {rt::kLow, rt::kMedium, rt::kHigh, rt::kCustom, rt::kOff};
    const rt::Rows right_rows[] = {rt::rows_of(rt::kLow), rt::rows_of(rt::kMedium), rt::rows_of(rt::kHigh),
                                   rt::rows_of(rt::kHigh), rt::Rows{}};
    rt::Rows was{};
    for (int i = 0; i < 5; ++i) {
        CHECK(step("wonder_rt", menu::Input::Right));
        CHECK(opts.rt_preset == right_order[i]);
        CHECK(rows_now() == right_rows[i]);
        if (i < 4) {
            CHECK(rt::with_preset(opts.rt_preset, was) == rows_now());
            for (const char* key : kEffects) {
                const auto* s = menu::find(key);
                CHECK(s && s->shown());
                CHECK(has_key(key));
            }
        } else {
            for (const char* key : kEffects) {
                const auto* s = menu::find(key);
                CHECK(s && !s->shown());
                CHECK(!has_key(key));
            }
        }
        was = rows_now();
    }
    const int left_order[] = {rt::kCustom, rt::kHigh, rt::kMedium, rt::kLow, rt::kOff};
    const rt::Rows left_rows[] = {rt::rows_of(rt::kMedium), rt::rows_of(rt::kHigh), rt::rows_of(rt::kMedium),
                                  rt::rows_of(rt::kLow), rt::Rows{}};
    for (int i = 0; i < 5; ++i) {
        CHECK(step("wonder_rt", menu::Input::Left));
        CHECK(opts.rt_preset == left_order[i]);
        CHECK(rows_now() == left_rows[i]);
    }
    CHECK(rt_notifications == notifications + 10);

    // A changed effect row recomputes the preset (Custom), and back gives the matching preset again.
    opts = Options{};
    opts.rt_preset = rt::kHigh;
    wonder_rt_load();
    CHECK(opts.rt_preset == rt::kHigh && rows_now() == rt::rows_of(rt::kHigh));
    int before = rt_notifications;
    CHECK(step("wonder_rt_ao", menu::Input::Left));
    CHECK(opts.rt_ao == 2 && opts.rt_preset == rt::kCustom);
    CHECK(rt_notifications == before + 1);
    CHECK(step("wonder_rt_ao", menu::Input::Right));
    CHECK(opts.rt_ao == 3 && opts.rt_preset == rt::kHigh);
    CHECK(rt_notifications == before + 2);

    // Every effect row's on_change ends with wonder_rt_settings and recomputes the preset.
    for (const char* key : kEffects) {
        opts = Options{};
        opts.rt_preset = rt::kHigh;
        wonder_rt_load();
        before = rt_notifications;
        CHECK(step(key, menu::Input::Right));
        // (the strength is no part of a preset)
        CHECK(opts.rt_preset == (std::strcmp(key, "wonder_rt_strength") ? rt::kCustom : rt::kHigh));
        CHECK(rt_notifications == before + 1);
    }

    // The load step: saved rows win and fix the preset; a hand-edited preset with no effects applies its rows;
    // Custom with nothing seeds Medium; out-of-range values clamp.
    opts = Options{};
    opts.rt_preset = rt::kLow;
    wonder_rt_load();
    CHECK(opts.rt_preset == rt::kLow && rows_now() == rt::rows_of(rt::kLow));
    opts = Options{};
    opts.rt_ao = 2;
    opts.rt_preset = rt::kOff;
    wonder_rt_load();
    CHECK(opts.rt_ao == 2 && opts.rt_preset == rt::kCustom);
    opts = Options{};
    opts.rt_preset = rt::kCustom;
    wonder_rt_load();
    CHECK(opts.rt_preset == rt::kMedium && rows_now() == rt::rows_of(rt::kMedium));
    opts = Options{};
    opts.rt_preset = 99;
    opts.rt_ao = 99;
    opts.rt_gi = -5;
    opts.rt_sun = 7;
    opts.rt_resolution = 9;
    opts.rt_strength = 9;
    wonder_rt_load();
    CHECK(opts.rt_ao == 3 && opts.rt_gi == 0 && opts.rt_sun == 1 && opts.rt_resolution == 1 && opts.rt_strength == 2);
    CHECK(opts.rt_preset == rt::kCustom && opts.rt_preset == rt::preset_of(rows_now()));

    // Ray Reconstruction: no rows in a build without DLSS; a reason it cannot run locks the row and keeps the saved choice.
    rt_available = true;
    opts = Options{};
    CHECK(!has_key("wonder_rr") && !has_key("wonder_rr_model"));
    const auto* rr = menu::find("wonder_rr");
    const auto* model = menu::find("wonder_rr_model");
    CHECK(rr && model && rr->preset_exempt && model->preset_exempt && !rr->restart && !model->restart);
    CHECK(rr->kind == menu::Kind::Toggle && opts.wonder_rr == 0 && opts.wonder_rr_model == 0);
    rr_state = RrState::ok;
    CHECK(order() == "#resolution wonder_bloom wonder_model wonder_rr sharpness #ray_tracing wonder_rt");
    CHECK(!rr->locked() && !rr->hint(0, -1));
    CHECK(step("wonder_rr", menu::Input::Right) && opts.wonder_rr == 1 && settings_notifications == 1);
    CHECK(order() == "#resolution wonder_bloom wonder_model wonder_rr wonder_rr_model sharpness #ray_tracing wonder_rt");

    const struct { RrState state; const char* why; } reasons[] = {
        {RrState::off_by_env, "Turned off for this run."},
        {RrState::needs_dlss, "Needs DLSS upscaling."},
        {RrState::needs_rt, "Needs ray tracing."},
        {RrState::needs_rtx, "Needs an RTX card."},
        {RrState::needs_driver, "Update the NVIDIA driver."},
        {RrState::no_runtime, "Not installed: turn it on in the Builder's Build Tools."},
        {RrState::bad_mode, "Not for Ultra Quality."},
    };
    for (const auto& r : reasons) {
        rr_state = r.state;
        CHECK(has_key("wonder_rr") && !has_key("wonder_rr_model"));
        CHECK(rr->locked() && !std::strcmp(rr->locked(), r.why));
        CHECK(!step("wonder_rr", menu::Input::Left) && opts.wonder_rr == 1);
    }
    // (a failed start: said under the row, which stays usable so it can be tried again)
    rr_state = RrState::failed;
    CHECK(!rr->locked() && rr->hint(1, -1) && !std::strcmp(rr->hint(1, -1), "It failed to start. Turn it off and on to try again."));
    CHECK(has_key("wonder_rr_model"));
    CHECK(step("wonder_rr", menu::Input::Left) && opts.wonder_rr == 0 && !has_key("wonder_rr_model"));
    CHECK(step("wonder_rr", menu::Input::Right) && opts.wonder_rr == 1);

    // The model row: two presets, F by default, "(?)" until it has run, and the preset NVIDIA took instead.
    rr_state = RrState::ok;
    CHECK(model->hi == 1 && model->text(0) == "Preset F (?)" && model->text(1) == "Preset E (?)");
    rr_preset = 5;   // E
    CHECK(model->text(0) == "Preset E (Preset F selected)" && model->text(1) == "Preset E");
    rr_preset = 6;   // F
    CHECK(model->text(0) == "Preset F" && model->text(1) == "Preset F (Preset E selected)");
    const int told = settings_notifications;
    for (int i = 1; i <= 2; ++i) CHECK(step("wonder_rr_model", menu::Input::Right) && opts.wonder_rr_model == i % 2);
    CHECK(settings_notifications == told + 2);

    if (!failures) std::printf("PASS: ray tracing rows, visibility, presets, effect changes and load (%d checks)\n", checks);
    return failures ? 1 : 0;
}
'''


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    args = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="wonder-rt-menu-") as tmp:
        d = Path(tmp)
        (d / "menu_module.h").write_text(module_header(), encoding="utf-8")
        (d / "vk_temporal.h").write_text(TEMPORAL, encoding="utf-8")
        (d / "vk_dlss.h").write_text(DLSS, encoding="utf-8")
        (d / "driver.cpp").write_text(MAIN, encoding="utf-8")
        exe = d / "menu-test.exe"
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-DNOMINMAX", "-I", str(d), "-I", str(VK),
                        str(d / "driver.cpp"), str(VK / "menu" / "ray_tracing.cpp"), str(VK / "menu_model.cpp"),
                        "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
