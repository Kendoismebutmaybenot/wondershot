"""The ray tracing option presets and rows (gpu/vk/wonder_rt_options.h): every preset's rows round-trip through preset_of,
a changed row is Custom, all rows off is Off, and with_preset(Custom) keeps or seeds the rows. No game or GPU.

    python -I -B tests/test_wonder_rt_options.py [--cxx g++]
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"
RUN_ALL_ARGS = ["--cxx", "{cxx}"]

SOURCE = r'''
#include "wonder_rt_options.h"
#include <cassert>
#include <cstdio>
#include <initializer_list>
namespace rt = mkwvk::wonder_rt;
int main() {
    const rt::Rows off{};
    assert(!off.any());
    assert(rt::preset_of(off) == rt::kOff);
    for (int p : {rt::kOff, rt::kLow, rt::kMedium, rt::kHigh}) {
        const rt::Rows r = rt::rows_of(p);
        assert(rt::preset_of(r) == p);
        assert(r.any() == (p != rt::kOff));
    }
    assert((rt::rows_of(rt::kLow) == rt::Rows{1, 1, 0, 0, 0, 0, 0}));
    assert((rt::rows_of(rt::kMedium) == rt::Rows{2, 1, 1, 1, 1, 1, 0}));
    assert((rt::rows_of(rt::kHigh) == rt::Rows{3, 1, 1, 2, 2, 1, 1}));
    // A changed row is Custom; putting it back matches its preset again.
    rt::Rows high = rt::rows_of(rt::kHigh);
    high.ao = 2;
    assert(rt::preset_of(high) == rt::kCustom);
    high.ao = 3;
    assert(rt::preset_of(high) == rt::kHigh);
    // Any effect on is not Off, even when it matches no preset; resolution alone traces nothing.
    assert(rt::preset_of(rt::Rows{1, 0, 0, 0, 0, 0, 0}) == rt::kCustom);
    assert(rt::preset_of(rt::Rows{0, 0, 0, 0, 0, 0, 1}) == rt::kOff);
    assert(!(rt::Rows{0, 0, 0, 0, 0, 0, 1}.any()));
    // with_preset: a named preset replaces the rows; Custom keeps them, or seeds Medium from nothing.
    assert((rt::with_preset(rt::kLow, high) == rt::rows_of(rt::kLow)));
    assert((rt::with_preset(rt::kOff, high) == rt::Rows{}));
    assert((rt::with_preset(rt::kCustom, high) == high));
    assert((rt::with_preset(rt::kCustom, off) == rt::rows_of(rt::kMedium)));
    assert((rt::with_preset(rt::kCustom, rt::Rows{0, 0, 0, 0, 0, 0, 1}) == rt::rows_of(rt::kMedium)));
    std::puts("PASS: ray tracing presets, rows, Custom and with_preset.");
}
'''


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    args = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="wonder-rt-options-") as tmp:
        d = Path(tmp)
        src, exe = d / "rt_options.cpp", d / "rt_options.exe"
        src.write_text(SOURCE, encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", str(VK), str(src), "-o", str(exe)],
                       check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
