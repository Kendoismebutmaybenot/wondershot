"""Exercise the same persisted-ID, capability and sizing policy used by Wonder's runtime."""
import argparse
from pathlib import Path
import os
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="c++")
    args = parser.parse_args()
    code = r"""
#include "gpu/vk/wonder_upscaler.h"
#include "gpu/vk/xess_rules.h"
using namespace mkwvk::wonder_upscaler;
namespace xr = mkwvk::xess_rules;
static_assert(renderer(5 | 0x1350) == Xess && !is_dlss(Xess) && !is_fsr(Xess));
static_assert(quality(Xess, 0) == 0 && quality(Xess, 5) == 5);
static_assert(xr::wonder_preset(0) == xr::ULTRA_QUALITY && xr::wonder_preset(1) == xr::QUALITY);
static_assert(xr::wonder_preset(2) == xr::BALANCED && xr::wonder_preset(3) == xr::PERFORMANCE);
static_assert(xr::wonder_preset(4) == xr::ULTRA_PERFORMANCE && xr::wonder_preset(5) == xr::NATIVE_AA);
static_assert(xr::wonder_preset(-1) < 0 && xr::wonder_preset(6) < 0);
static_assert(renderer(4 | 0x1350) == Fsr4); // the old two-bit mask aliased FSR 4 to Off
static_assert(!is_dlss(Fsr3) && !is_dlss(Fsr4) && !is_fsr(Dlss) && !is_fsr(LegacyDlaa));
static_assert(quality(LegacyDlaa, 0) == 5 && quality(Dlss, 0) == 0);
static_assert(quality(Fsr3, 0) == 1 && quality(Fsr4, 0) == 1);
static_assert(fsr_mask(1920, 1080) == 0x3e && fsr_mask(0, 1080) == 0);
static_assert(!quality_enabled(0, -1) && !quality_enabled(0, 1)); // device/runtime missing
static_assert(quality_enabled(0x3e, -1) && !quality_enabled(0x3e, 0));
static_assert(!quality_enabled(0x3e, -2) && !quality_enabled(0x3e, 6));
static_assert(fsr_size(1920, 1080, 1).w == 1280 && fsr_size(1920, 1080, 1).h == 720);
static_assert(fsr_size(1920, 1080, 2).w == 1129 && fsr_size(1920, 1080, 2).h == 635);
static_assert(fsr_size(1920, 1080, 3).w == 960 && fsr_size(1920, 1080, 4).h == 360);
static_assert(fsr_size(1920, 1080, 5).w == 1920 && fsr_size(1920, 1080, 5).h == 1080);
static_assert(!fsr_size(1920, 1080, -1).w && !fsr_size(65536, 1080, 1).w);
static_assert(fsr_size(5120, 2160, 1).w == 3413 && fsr_size(5120, 2160, 1).h == 1440);
int main() { return 0; }
"""
    with tempfile.TemporaryDirectory(prefix="wonder-fsr-policy-") as folder:
        path = Path(folder)
        unit = path / "policy.cpp"
        unit.write_text(code, encoding="utf-8")
        exe = path / ("policy.exe" if os.name == "nt" else "policy")
        subprocess.run([args.cxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT),
                        str(unit), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print("Wonder FSR provider IDs, persisted quality, size ratios and unavailable-device policy passed")


if __name__ == "__main__":
    main()
