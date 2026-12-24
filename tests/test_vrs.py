"""(longshot #4303) Variable-rate shading's rule (gpu/vk/vrs.h; no game/GPU), and that the renderer uses it only with
RX_VK_VRS=1: the extension asked for, the dynamic state on the game's pipelines, the rate set at each draw.

python -I -B tests/test_vrs.py --headers <Vulkan-Headers/include> [--cxx g++]
"""
import argparse
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}", "--headers", "{vulkan_headers}"]

ROOT = Path(__file__).resolve().parents[1]


def need(name, needles):
    text = (ROOT / name).read_text(encoding="utf-8")
    for needle in needles:
        if needle not in text:
            raise SystemExit(name + " no longer has: " + needle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    parser.add_argument("--headers", required=True)
    args = parser.parse_args()
    need("gpu/vk/vk_main.cpp", ['if (vrs::wanted(getenv("RX_VK_VRS"))) optional(VK_KHR_FRAGMENT_SHADING_RATE_EXTENSION_NAME, vrs_ext);',
                                "dev.vrs = vrs_ext && fsr_rate.pipelineFragmentShadingRate;"])
    need("gpu/vk/vk_draw.cpp", ["if (dev.vrs) dyn.push_back(VK_DYNAMIC_STATE_FRAGMENT_SHADING_RATE_KHR);",
                                "vrs::rate(at.depth != nullptr, d.dt, at.color_format[0], at.depth_format, at.width, at.height)"])
    with tempfile.TemporaryDirectory(prefix="vrs-") as tmp:
        exe = Path(tmp) / "vrs"
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-isystem", args.headers,
                        str(ROOT / "tests/vrs_test.cpp"), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
