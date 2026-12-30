"""Compile the production frame generation rows and exercise what they offer and say for each answer of a runtime, the
multiplier and preset steps, and the lines under V-Sync and Reflex. No game or GPU.

    python -I -B tests/test_wonder_fg_menu.py [--cxx g++]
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

MAIN = r'''
#include "menu_module.h"
#include "wonder_framegen.h"
#include <cstdio>
#include <cstring>
#include <string>
namespace mkwvk {
Options opts;
bool wonder_hdr_rows_hidden() { return false; }
namespace wonder_fg {
Caps the_dlss, the_fsr;
int report = -1, changes = 0;
Caps caps(Engine e) { return e == Dlss ? the_dlss : e == Fsr ? the_fsr : Caps{}; }
Engine running() { return Off; }
float presented_fps() { return 0; }
int reported_model() { return report; }
void settings() { ++changes; }
}
}
using namespace mkwvk;
namespace fg = mkwvk::wonder_fg;

static int failures = 0, checks = 0;
#define CHECK(x) do { ++checks; if (!(x)) { ++failures; std::fprintf(stderr, "FAIL %d: %s\n", __LINE__, #x); } } while (0)

MENU_MODULE(core) {
    menu::tab("graphics", "Graphics").heading("resolution", "Resolution")
        .row({.key = "wonder_rr_model", .label = "DLSS Ray Reconstruction Model", .value = &opts.wonder_rr_model, .lo = 0, .hi = 1})
        .row({.key = "sharpness", .label = "Sharpness", .value = &opts.sharpness, .lo = 0, .hi = 1});
}

static bool step(const char* key, menu::Input in) { return menu::input_key("graphics", key, in).changed; }
static std::string order() {
    std::string out;
    for (const auto& v : menu::snapshot("graphics"))
        if (v.kind != menu::Kind::Heading) out += (out.empty() ? "" : " ") + std::string(v.key ? v.key : "");
    return out;
}
static bool says(const char* hint, const char* part) { return hint && std::strstr(hint, part); }

int main() {
    menu::set_log([](const char*) {});
    menu::build();
    CHECK(menu::diagnostics().empty());
    const auto* row = menu::find("wonder_fg");
    const auto* times = menu::find("wonder_fg_multiplier");
    const auto* model = menu::find("wonder_fg_model");
    CHECK(row && times && model);
    CHECK(row->preset_exempt && times->preset_exempt && model->preset_exempt && !row->restart);
    CHECK(opts.wonder_fg == 0 && opts.wonder_fg_multiplier == 2 && opts.wonder_fg_model == 0);

    // A build with neither engine: no row while Off, and nothing under V-Sync or Reflex.
    fg::the_dlss.state = fg::the_fsr.state = fg::State::not_built;
    CHECK(order() == "wonder_rr_model sharpness");
    CHECK(!wonder_fg_vsync_note() && !wonder_fg_reflex_note());

    // Not asked yet: both offered, one press each, and the row says what was chosen.
    fg::the_dlss = fg::the_fsr = fg::Caps{};
    CHECK(order() == "wonder_rr_model wonder_fg sharpness");
    CHECK(row->text(0) == "Off" && row->text(1) == "NVIDIA DLSS Frame Generation" && row->text(2) == "AMD FSR Frame Generation");
    CHECK(step("wonder_fg", menu::Input::Right) && opts.wonder_fg == fg::Dlss && fg::changes == 1);
    CHECK(order() == "wonder_rr_model wonder_fg wonder_fg_multiplier wonder_fg_model sharpness");
    CHECK(step("wonder_fg", menu::Input::Right) && opts.wonder_fg == fg::Fsr);
    CHECK(order() == "wonder_rr_model wonder_fg sharpness");
    CHECK(step("wonder_fg", menu::Input::Right) && opts.wonder_fg == fg::Off);

    // An engine that answered no is skipped, its saved choice kept and named "Unavailable", and the line says why.
    fg::the_dlss.state = fg::State::no_gpu;
    CHECK(step("wonder_fg", menu::Input::Right) && opts.wonder_fg == fg::Fsr);
    CHECK(step("wonder_fg", menu::Input::Right) && opts.wonder_fg == fg::Off);
    CHECK(says(row->hint(0, -1), "NVIDIA DLSS Frame Generation: Needs an RTX 40 series card or newer."));
    opts.wonder_fg = fg::Dlss;
    CHECK(row->text(opts.wonder_fg) == "Unavailable" && opts.wonder_fg == fg::Dlss);
    CHECK(order() == "wonder_rr_model wonder_fg sharpness");
    const struct { fg::State state; const char* why; } reasons[] = {
        {fg::State::no_runtime, "Not installed: turn it on in the Builder's Build Tools."},
        {fg::State::bad_runtime, "not the maker's own"},
        {fg::State::old_driver, "Update the NVIDIA driver."},
        {fg::State::no_gpu_scheduling, "hardware-accelerated GPU scheduling"},
        {fg::State::old_windows, "Needs a newer version of Windows."},
    };
    for (const auto& r : reasons) {
        fg::the_dlss.state = r.state;
        CHECK(row->text(fg::Dlss) == "Unavailable");
        CHECK(says(row->hint(fg::Dlss, -1), r.why));
    }
    // (a failed start stays offered, so it can be tried again)
    fg::the_dlss.state = fg::State::failed;
    CHECK(row->text(fg::Dlss) == "NVIDIA DLSS Frame Generation" && says(row->hint(fg::Dlss, -1), "It failed to start."));

    // The multiplier: every step until the runtime said its most, then only those, a larger saved one shown as the most.
    fg::the_dlss = fg::Caps{};
    opts.wonder_fg = fg::Dlss;
    opts.wonder_fg_multiplier = 6;
    CHECK(times->text(6) == "6x" && step("wonder_fg_multiplier", menu::Input::Right) && opts.wonder_fg_multiplier == 2);
    fg::the_dlss.state = fg::State::ok;
    fg::the_dlss.max_multiplier = 4;
    opts.wonder_fg_multiplier = 6;
    CHECK(times->text(6) == "4x");
    CHECK(step("wonder_fg_multiplier", menu::Input::Left) && opts.wonder_fg_multiplier == 3);
    CHECK(step("wonder_fg_multiplier", menu::Input::Right) && opts.wonder_fg_multiplier == 4);
    CHECK(step("wonder_fg_multiplier", menu::Input::Right) && opts.wonder_fg_multiplier == 2);
    CHECK(opts.wonder_fg_multiplier == 2);

    // The preset: B by default, only what the runtime can select, "(?)" until it reported, and what it took instead.
    fg::the_dlss.models = 1u << fg::PresetB | 1u << fg::PresetA;
    CHECK(model->text(0) == "Preset B (?)");
    CHECK(step("wonder_fg_model", menu::Input::Right) && opts.wonder_fg_model == fg::PresetA);
    CHECK(step("wonder_fg_model", menu::Input::Right) && opts.wonder_fg_model == fg::PresetB);
    opts.wonder_fg_model = fg::PresetC;   // (saved, and not selectable here: B is asked)
    CHECK(model->text(fg::PresetC) == "Preset B (?)");
    fg::report = fg::PresetB;
    CHECK(model->text(0) == "Preset B");
    fg::report = fg::PresetC;
    CHECK(model->text(0) == "Preset C (Preset B selected)");
    CHECK(says(model->hint(0, -1), "Preset C instead."));

    // V-Sync and Reflex say what DLSS Frame Generation does to them, only while it can run.
    fg::the_dlss.vsync = false;
    CHECK(says(wonder_fg_vsync_note(), "V-Sync cannot apply") && says(wonder_fg_reflex_note(), "which needs it"));
    fg::the_dlss.vsync = true;
    CHECK(!wonder_fg_vsync_note());
    opts.wonder_fg = fg::Fsr;
    CHECK(!wonder_fg_vsync_note() && !wonder_fg_reflex_note());

    // FSR's line names what runs: AMD's machine learning only when it is that.
    snprintf(fg::the_fsr.version, sizeof fg::the_fsr.version, "4.0.0");
    fg::the_fsr.state = fg::State::ok;
    fg::the_dlss.state = fg::State::unknown;
    fg::the_fsr.ml = true;
    CHECK(says(row->hint(fg::Fsr, -1), "AMD's machine learning, version 4.0.0."));
    fg::the_fsr.ml = false;
    CHECK(says(row->hint(fg::Fsr, -1), "Version 4.0.0.") && !says(row->hint(fg::Fsr, -1), "machine"));

    if (!failures) std::printf("PASS: frame generation rows, reasons, multiplier, presets and notes (%d checks)\n", checks);
    return failures ? 1 : 0;
}
'''


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    args = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="wonder-fg-menu-") as tmp:
        d = Path(tmp)
        (d / "menu_module.h").write_text(module_header(), encoding="utf-8")
        (d / "driver.cpp").write_text(MAIN, encoding="utf-8")
        exe = d / "menu-test.exe"
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-DNOMINMAX", "-I", str(d), "-I", str(VK),
                        str(d / "driver.cpp"), str(VK / "menu" / "wonder_framegen.cpp"), str(VK / "menu_model.cpp"),
                        "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
