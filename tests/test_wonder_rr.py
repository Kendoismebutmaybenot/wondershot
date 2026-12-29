"""The plain parts of Ray Reconstruction for Wonder (gpu/vk/wonder_rr.h): the occlusion polynomial is right on average against
the power it stands for (the header's and wrt_trace.comp's alike), the preset and quality numbers and what is asked for after a
refused preset, the one choice a frame and its hold-off, and the matrices' layout. Compiled as C++. No game, NGX or GPU.

    python -I -B tests/test_wonder_rr.py [--cxx g++]
"""

import argparse
from pathlib import Path
import re
import subprocess
import tempfile

VK = Path(__file__).resolve().parents[1] / "gpu" / "vk"
RUN_ALL_ARGS = ["--cxx", "{cxx}"]

CHECKS = r"""
#include "wonder_rr.h"
#include <algorithm>
#include <cstdio>
#include <cstdlib>
using namespace mkwvk::wonder_rr;

static void need(bool ok, const char* what) { if (!ok) { std::printf("FAIL: %s\n", what); std::exit(1); } }

static float clamp(float v, double a, double b) { return v < a ? (float)a : v > b ? (float)b : v; }   // (GLSL's)
SHADER

// Every outcome of `count` independent rays, weighed by its chance: the exact mean, not a sampled one
template <class F>
static double mean_of(int count, F f) {
    const float value[3] = {0.f, 0.35f, 1.f};
    const double chance[3] = {0.2, 0.3, 0.5};
    int combos = 1;
    for (int k = 0; k < count; k++) combos *= 3;
    double sum = 0;
    for (int c = 0; c < combos; c++) {
        float rays[4] = {};
        double weight = 1;
        for (int k = 0, at = c; k < count; k++, at /= 3) rays[k] = value[at % 3], weight *= chance[at % 3];
        sum += weight * f(rays);
    }
    return sum;
}

int main() {
    const double x = 0.3 * 0.35 + 0.5;   // (the mean of one ray)
    for (int count = 1; count <= 4; count++)
        for (float power : {1.f, 1.5f, 2.f, 2.4f, 3.f, 3.45f, 4.f}) {
            const double p = std::min<double>(power, count), n = std::floor(p);
            const double want = std::pow(x, n) + (p - n) * (std::pow(x, n + 1) - std::pow(x, n));
            need(std::fabs(mean_of(count, [&](float* r) { return occlusion(r, count, power); }) - want) < 1e-6,
                 "the header's polynomial is right on average");
            need(mean_of(count, [&](float* r) { return std::fabs(glsl_occlusion(r, count, power) - occlusion(r, count, power)); }) < 1e-6,
                 "the shader's polynomial is the header's");
        }
    need(occlusion_rays(1, 1.5f) == 2 && occlusion_rays(2, 2.4f) == 3 && occlusion_rays(2, 3.45f) == 4 && occlusion_rays(4, 1.5f) == 4,
         "as many rays as the power takes, no more than four");

    need(preset_of(0) == 6 && preset_of(1) == 5 && preset_of(9) == 6 && preset_of(-1) == 6,
         "Preset F first and for anything unknown, then E");
    for (int model = 0; model < 2; model++) {
        int preset = preset_of(model), tries = 0;
        for (; preset >= 0; preset = next_preset(preset, preset_of(model))) tries++;
        need(tries == 2, "a refused preset falls back to the other once, then gives up");
    }
    const int quality[6] = {-1, 2, 1, 0, 3, 5};
    for (int i = 0; i < 6; i++) need(quality_of(i) == quality[i], "the quality mode is kept; Ultra Quality has none");
    need(quality_of(6) < 0 && quality_of(-1) < 0, "no other mode");
    need(jitter_phases(16, true) == 32 && jitter_phases(72, true) == 72 && jitter_phases(16, false) == 16, "at least 32 jitter positions");

    {
        Frames f;
        need(f.choose(1, true) && f.choose(1, false), "one choice a frame, whoever asks again");
        need(f.chosen(1) && !f.chosen(2), "and only of that frame");
        f.taken(1);
        need(f.choose(2, true), "a taken frame changes nothing");
        need(f.choose(3, true), "one frame nothing took is let pass");
        f.taken(3);
        need(f.choose(4, true) && f.choose(5, true), "the count starts again after a taken one");
        need(!f.choose(6, true) && f.held(6), "two noisy frames nobody took: none for a while");
        need(!f.choose(6 + Frames::kHold - 1, true), "for the whole while");
        need(f.choose(6 + Frames::kHold, true), "and then again");
    }
    {
        Frames f;
        need(f.choose(1, true), "ready");
        f.withdraw(1);
        need(!f.chosen(1) && !f.choose(1, true), "a trace that did not happen is no noisy frame");
        need(f.choose(2, true) && !f.choose(3, false) && !f.chosen(3), "not ready: not chosen");
    }

    // A camera turned and moved, and a projection like the game's (column vectors)
    const float c = 0.8f, s = 0.6f;
    const float view[16] = {c, 0, s, -3, 0, 1, 0, -2, -s, 0, c, -60, 0, 0, 0, 1};
    const auto times = [](const float m[16], const float v[4], float out[4]) {
        for (int r = 0; r < 4; r++) out[r] = m[r * 4] * v[0] + m[r * 4 + 1] * v[1] + m[r * 4 + 2] * v[2] + m[r * 4 + 3] * v[3];
    };
    const auto row_times = [](const float v[4], const float m[16], float out[4]) {
        for (int k = 0; k < 4; k++) out[k] = v[0] * m[k] + v[1] * m[4 + k] + v[2] * m[8 + k] + v[3] * m[12 + k];
    };
    for (bool minus_w : {false, true}) {
        const float projection[16] = {1.3f, 0, 0.05f, 0, 0, 2.3f, -0.1f, 0, 0, 0, minus_w ? -1.002f : -1.001f,
                                      minus_w ? -2.0f : -1.0f, 0, 0, -1, 0};
        float vp[16];
        for (int r = 0; r < 4; r++)
            for (int k = 0; k < 4; k++) {
                vp[r * 4 + k] = 0;
                for (int j = 0; j < 4; j++) vp[r * 4 + k] += projection[r * 4 + j] * view[j * 4 + k];
            }
        float to_view[16], to_clip[16];
        need(matrices(vp, projection, minus_w, to_view, to_clip), "a projection has an inverse");
        const float world[4] = {4, -7, 5, 1};
        float want_view[4], want_clip[4], got_view[4], got_clip[4];
        times(view, world, want_view);
        times(projection, want_view, want_clip);
        if (minus_w) want_clip[2] = (want_clip[2] + want_clip[3]) * 0.5f;   // (as the depth buffer holds it)
        row_times(world, to_view, got_view);
        row_times(got_view, to_clip, got_clip);
        for (int k = 0; k < 4; k++) {
            need(std::fabs(got_view[k] - want_view[k]) < 1e-3f, "world to view, row vectors");
            need(std::fabs(got_clip[k] - want_clip[k]) < 1e-3f, "view to clip, row vectors, clip z as the depth buffer's");
        }
    }
    const float none[16] = {};
    float a[16], b[16];
    need(!matrices(none, none, false, a, b), "no inverse: said so");
    std::puts("PASS: ray reconstruction's arithmetic.");
}
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    args = ap.parse_args()
    # The shader's polynomial, under another name, with GLSL's array constructor as a braced list
    trace = (VK / "shaders" / "wrt_trace.comp").read_text(encoding="utf-8")
    at = trace.index("float occlusion(")
    shader = trace[at : trace.index("\n}\n", at) + 3].replace("float occlusion(", "static float glsl_occlusion(")
    shader = re.sub(r"float\[\]\(([^)]*)\)", r"{\1}", shader)
    with tempfile.TemporaryDirectory(prefix="wonder-rr-") as tmp:
        src, exe = Path(tmp) / "rr.cpp", Path(tmp) / "rr.exe"
        src.write_text(CHECKS.replace("SHADER", shader), encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-O1", f"-I{VK}", str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
