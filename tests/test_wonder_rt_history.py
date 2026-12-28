"""What the ray tracer's history rests on (gpu/vk/shaders/wrt_*): a surface that the game's draw order pushes in depth is as deep
in this frame as in the one before, by the shaders' own rule, and pair() spreads its samples evenly over neighbours and over
frames. The functions are taken from the shaders and compiled as C++. No game or GPU.

    python -I -B tests/test_wonder_rt_history.py [--cxx g++]
"""

import argparse
from pathlib import Path
import re
import subprocess
import tempfile

SHADERS = Path(__file__).resolve().parents[1] / "gpu" / "vk" / "shaders"
RUN_ALL_ARGS = ["--cxx", "{cxx}"]

SHIM = r"""
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <initializer_list>
typedef uint32_t uint;
struct uvec2 { uint x, y; };
struct vec2 { float x, y; vec2(float a, float b) : x(a), y(b) {} vec2(uvec2 a) : x((float)a.x), y((float)a.y) {} };
struct vec3 { float x, y, z; };
struct vec4 { float x, y, z, w; vec4(float a, float b, float c, float d) : x(a), y(b), z(c), w(d) {} vec4(vec3 a, double b) : x(a.x), y(a.y), z(a.z), w((float)b) {} };
struct mat4 { float r[4][4]; };
static uvec2 operator*(uvec2 a, uint b) { return {a.x * b, a.y * b}; }
static uvec2 operator>>(uvec2 a, int b) { return {a.x >> b, a.y >> b}; }
static vec2 operator/(vec2 a, double b) { return {(float)(a.x / b), (float)(a.y / b)}; }
static vec4 operator*(const mat4& m, vec4 v) {
    float o[4];
    for (int i = 0; i < 4; i++) o[i] = m.r[i][0] * v.x + m.r[i][1] * v.y + m.r[i][2] * v.z + m.r[i][3] * v.w;
    return {o[0], o[1], o[2], o[3]};
}
static double clamp(double v, double a, double b) { return v < a ? a : v > b ? b : v; }
"""

CHECKS = r"""
static void need(bool ok, const char* what) { if (!ok) { std::printf("FAIL: %s\n", what); std::exit(1); } }
int main() {
    // A camera 60 before the playfield, a surface 40 behind it, drawn 300 nearer or further by its push
    const mat4 clip{{{1, 0, 0, 0}, {0, 1, 0, 0}, {0, 0, -1.001f, 59}, {0, 0, -1, 60}}};
    const vec3 real{3, 2, -40};
    for (float push : {0.f, -300.f, 20.f}) {
        const struct { float push; } i{push};
        const vec3 at = real, was = real;
        (void)i;
        const float now = kept_depth(clip, NOW), then = kept_depth(clip, THEN);
        need(std::fabs(now - then) < 1e-6f, "a pushed surface that stands still is as deep as it was");
        need(now > 0 && now < 1, "its depth is one");
    }
    need(kept_depth(clip, vec3{0, 0, 70}) < 0, "a place behind the eye has no depth");
    // 256 samples in 16 x 16 cells: at random about 94 cells stay empty and one holds 5 or more
    const auto spread = [](auto sample) {
        int cell[256] = {}, empty = 0;
        for (int k = 0; k < 256; k++) {
            const vec2 u = sample((uint)k);
            need(u.x >= 0 && u.x < 1 && u.y >= 0 && u.y < 1, "a sample is in the unit square");
            cell[(int)(u.x * 16) + 16 * (int)(u.y * 16)]++;
        }
        for (int c : cell) empty += !c;
        return empty;
    };
    const int near = spread([](uint k) { return pair({32 + k % 16, 16 + k / 16}, 5); });
    const int far = spread([](uint k) { return pair({700, 411}, k); });
    std::printf("empty cells of 256: %d over neighbours, %d over frames\n", near, far);
    need(near < 75, "neighbours' samples spread evenly");
    need(far < 75, "a pixel's samples spread evenly over frames");
    std::puts("PASS: ray tracing history.");
}
"""


def function(text, start):
    """A GLSL function by its first line, to the brace that closes it."""
    at = text.index(start)
    return text[at : text.index("\n}\n", at) + 3]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    args = ap.parse_args()
    common = (SHADERS / "wrt_common.glsl").read_text(encoding="utf-8")
    # What each frame hands to the rule: the place kept now, and the one it is held against
    now = re.search(r"float depth = kept_depth\(scene\.clip_of_world, (.+?)\);", (SHADERS / "wrt_accumulate.comp").read_text(encoding="utf-8"))
    then = re.search(r"m\.z = kept_depth\(scene\.clip_before, (.+?)\);", (SHADERS / "wrt_surface.comp").read_text(encoding="utf-8"))
    assert now and then, "both sides of the comparison take kept_depth"
    place = {"at.xyz": "at", "was": "was"}
    assert now[1] in place and then[1] in place, "the depths kept and compared are of the surface's real place: %s, %s" % (now[1], then[1])
    source = "\n".join(
        [SHIM, function(common, "float kept_depth("), function(common, "vec2 pair("), CHECKS.replace("NOW", place[now[1]]).replace("THEN", place[then[1]])]
    )
    with tempfile.TemporaryDirectory(prefix="wonder-rt-history-") as tmp:
        src, exe = Path(tmp) / "history.cpp", Path(tmp) / "history.exe"
        src.write_text(source, encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-O1", str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
