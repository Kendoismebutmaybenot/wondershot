"""Compile the production Wonder Graphics rows and exercise them with controlled renderer capabilities. No game or GPU."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from menu_model_fixture import module_header  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu/vk"
RUN_ALL_ARGS = ["--cxx", "{cxx}"]

RENDERER = r"""
#pragma once
namespace mkwvk {
bool wonder_upscaler_available(int, int);
bool wonder_active();
bool wonder_smaa_locked();
int wonder_effective_model();
void wonder_settings();
}
"""
HOST = r"""
#pragma once
#include <cmath>
namespace mkwvk { struct MenuHost { bool (*screen_size)(int*, int*); }; inline MenuHost* host = nullptr; }
"""
MAIN = r"""
#include "menu_module.h"
#include "wonder_upscaler_menu.h"
#include <cassert>
#ifdef _WIN32
#include <windows.h>
#endif
namespace mkwvk {
Options opts;
unsigned providers;
int notifications;
bool wonder_hdr_rows_hidden() { return false; }
bool wonder_upscaler_available(int id, int q) {
    return id >= 0 && id <= 5 && (providers & (1u << id)) && (q == -1 || (q >= (id == 1 || id == 5 ? 0 : 1) && q <= 5));
}
bool wonder_active() { return opts.wonder_renderer && wonder_upscaler_available(opts.wonder_renderer, opts.wonder_quality); }
bool wonder_smaa_locked() { return wonder_active(); }
int wonder_effective_model() { return 13; }
void wonder_settings() { ++notifications; }
#ifdef _WIN32
HWND app_window() { return nullptr; }
#endif
}
MENU_MODULE(core) {
    using namespace mkwvk;
    menu::tab("graphics", "Graphics").heading("resolution", "Resolution").row({.key="@Custom output size", .label="Custom", .kind=menu::Kind::Line});
    menu::tab("debug", "Debug").heading("developer","Developer").row({.key="show_console", .label="Console", .kind=menu::Kind::Line});
}
int main() {
    using namespace mkwvk;
    menu::build();
    assert(menu::diagnostics().empty());
    const auto& row = *menu::find("wonder_renderer");
    const auto& quality = *menu::find("wonder_quality");
    const auto& model = *menu::find("wonder_model");
    const auto& aa = *menu::find("anti_aliasing");
    const auto step = [&](const menu::Setting& s, int dir) {
        return menu::input_key("graphics", s.key, dir > 0 ? menu::Input::Right : menu::Input::Left).changed;
    };
    assert(!opts.wonder_renderer && !row.shown() && !quality.shown() && !model.shown() && !aa.locked());
    providers = 1u << 3;
    assert(row.shown() && row.text(0) == "Off" && row.text(4) == "Unavailable");
    opts.wonder_quality = 0;
    assert(step(row, 1) && opts.wonder_renderer == 3 && quality.shown() && !model.shown());
    assert(row.text(3) == "AMD FSR 3.1" && !strcmp(aa.locked(), "AMD FSR 3.1"));
    assert(opts.wonder_quality == 1 && quality.text(1) == "Quality");
    assert(step(quality, -1) && opts.wonder_quality == 5 && quality.text(5) == "Native AA");
    assert(step(quality, 1) && opts.wonder_quality == 1);
    assert(step(row, 1) && opts.wonder_renderer == 0 && !aa.locked());

    providers |= (1u << 1) | (1u << 4);
    assert(step(row, 1) && opts.wonder_renderer == 1 && model.shown() && quality.text(5) == "DLAA");
    assert(step(row, 1) && opts.wonder_renderer == 3); // Never offer reserved legacy ID 2.
    assert(step(row, 1) && opts.wonder_renderer == 4 && row.text(4) == "AMD FSR 4" && !model.shown());
    assert(quality.text(5) == "Native AA");

    // Same underlying rows drive Insert and native PC Settings. XeSS is stored
    // independently of DLSS/FSR; expose only when its SDK returned valid sizes.
    assert(!strcmp(aa.locked(), "AMD FSR 4"));
    providers |= 1u << 5;
    assert(step(row, 1) && opts.wonder_renderer == 5 && row.text(5) == "Intel XeSS");
    assert(!strcmp(aa.locked(), "Intel XeSS") && !model.shown());
    assert(step(quality, -1) && opts.wonder_quality == 0 && quality.text(0) == "Ultra Quality");
    assert(step(quality, -1) && opts.wonder_quality == 5 && quality.text(5) == "Native AA");
    assert(step(row, -1) && opts.wonder_renderer == 4);
    providers = 0; // Moved the install to another GPU: never silently claim FSR 4, always allow selecting Off.
    assert(row.shown() && !quality.shown() && !aa.locked() && row.text(4) == "Unavailable");
    assert(step(row, -1) && opts.wonder_renderer == 0 && !row.shown());
    assert(notifications == 12);
    std::puts("PASS: shared provider/quality rows, capability filtering, native AA, DLSS-only models, return to Off.");
}
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    args = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="wonder-fsr-menu-") as tmp:
        d = Path(tmp)
        for name, text in {"vk_internal.h": HOST, "vk_dlss.h": RENDERER, "menu_module.h": module_header(),
                           "driver.cpp": MAIN}.items():
            (d / name).write_text(text, encoding="utf-8")
        exe = d / "menu-test.exe"
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-DNOMINMAX", "-I", str(d), "-I",
                        str(VK), str(d / "driver.cpp"), str(VK / "menu/output.cpp"), str(VK / "menu_model.cpp"),
                        "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
