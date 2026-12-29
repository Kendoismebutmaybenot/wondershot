"""Which of the game's light the ray traced scene is lit with (gpu/vk/wonder_rt_light.h, shaders/wrt_hit.glsl). The game lights
terrain, characters, objects and backdrops each by an irradiance cube and a sun of their own. The rays took the cube of whatever
was lit last for all of them: a tree that scrolled out of view left the scene the backdrop's, and the bounced light on a rock beside
it jumped in one frame. Also: a new range of a terrain piece's indices takes that piece's material, not another's. No game or GPU.

    python -I -B tests/test_wonder_rt_light.py [--cxx g++]
"""

import argparse
from pathlib import Path
import re
import subprocess
import tempfile

VK = Path(__file__).resolve().parents[1] / "gpu" / "vk"
RUN_ALL_ARGS = ["--cxx", "{cxx}"]

CHECKS = r"""
#include "wonder_rt_light.h"
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <vector>
using namespace mkwvk::rt_light;
typedef unsigned uint;
struct vec3 { float x, y, z; vec3(float a, float b, float c) : x(a), y(b), z(c) {} vec3(float a) : vec3(a, a, a) {} };
struct Sampled { vec3 rgb; };
static vec3 operator*(vec3 a, float s) { return {a.x * s, a.y * s, a.z * s}; }
static vec3 operator/(vec3 a, float s) { return a * (1 / s); }
static vec3 operator+(vec3 a, vec3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
static vec3& operator+=(vec3& a, vec3 b) { return a = a + b; }
static vec3 mix(vec3 a, vec3 b, float t) { return a * (1 - t) + b * t; }
static vec3 max(vec3 a, vec3 b) { return {std::fmax(a.x, b.x), std::fmax(a.y, b.y), std::fmax(a.z, b.z)}; }
static const float kPi = 3.14159265f;
static const uint kNoTexture = ~0u;
struct Instance { vec3 above, below; uint sky; };
static uint nonuniformEXT(uint i) { return i; }
static float skies[16];                                                        // (a cube: its light, the same all around)
static Sampled textureLod(float cube, vec3, double) { return {{cube, cube, cube}}; }
AROUND

static void need(bool ok, const char* what) { if (!ok) { std::printf("FAIL: %s\n", what); std::exit(1); } }
// (a cube by its view: terrain 1, characters 2, objects 3, backdrop 4; its light is ten times that)
struct Draw { int object, cube; };
static std::map<int, float> frame(uint64_t now, const std::vector<Draw>& lit, FirstOf<int>& first) {
    Cubes<int, 16> cubes;
    std::map<int, float> out;
    for (const Draw& d : lit) first.note(now, d.cube);
    cubes.of(first.value, [] { return true; });
    for (const Draw& d : lit) {
        const Instance i{{0, 0, 0}, {0, 0, 0}, cubes.of(d.cube, [] { return true; })};
        for (uint k = 0; k < cubes.n; k++) skies[k] = cubes.views[k] * 10.f;
        out[d.object] = around(i, {0, 0, 1}).x;
    }
    return out;
}
int main() {
    // a rock, a character, a coin, a backdrop, and a tree lit last, which leaves the view
    FirstOf<int> first;
    const auto with = frame(1, {{'r', 1}, {'c', 2}, {'o', 3}, {'b', 4}, {'t', 1}}, first);
    const int stands = first.value;
    const auto without = frame(2, {{'r', 1}, {'c', 2}, {'o', 3}, {'b', 4}}, first);
    for (const auto& [object, light] : without) need(light == with.at(object), "what leaves the view takes no light from what stays");
    need(first.value == stands, "nor does what stands for the unknown change");
    need(with.at('r') == 10 && with.at('c') == 20 && with.at('o') == 30 && with.at('b') == 40, "each group has its own light");
    // the light from the sky and the ground is the group's own too
    need(std::fabs(around({{kPi, 0, 0}, {0, 0, 0}, kNoTexture}, {0, 1, 0}).x - 1) < 1e-5f, "a surface facing up has its sky's light");

    Cubes<int, 2> few;
    need(few.of(0, [] { return true; }) == kNone, "no cube at all: none");
    need(few.of(7, [] { return false; }) == kNone, "one that is not there any more: none");
    need(few.of(7, [] { return true; }) == 0 && few.of(8, [] { return true; }) == 1 && few.of(7, [] { return false; }) == 0, "each once");
    need(few.of(9, [] { return true; }) == 0 && few.of(0, [] { return true; }) == 0 && few.n == 2, "no room: the first");

    // two pieces of a terrain, one index buffer: grass at 1000 to 1600, stone at 2000 to 2600, stone lit last
    Pieces<int> pieces;
    pieces.put(1000, 1600, 'g'), pieces.put(2000, 2600, 's');
    need(pieces.find(1060, 1660) && *pieces.find(1060, 1660) == 'g', "a new range of the grass is grass");
    need(*pieces.find(1940, 2540) == 's', "and of the stone, stone");
    need(!pieces.find(1600, 2000), "between them: neither");
    for (uint64_t k = 0; k < 5000; k++) pieces.put(1000 + k % 7 * 12, 1600 + k % 7 * 12, 'g');
    need(pieces.pieces.size() == 2, "a piece is kept once, however often its range moves");
    for (uint64_t k = 0; k < 5000; k++) pieces.put(k * 100, k * 100 + 50, 'x');
    need(pieces.pieces.size() <= 256, "and never without end");
    std::puts("each group of the scene keeps its own light, and each piece its material");
}
"""


def function(text: str, head: str) -> str:
    start = text.index(head)
    return text[start : text.index("\n}\n", start) + 3]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cxx", default="g++")
    args = ap.parse_args()
    hit = (VK / "shaders" / "wrt_hit.glsl").read_text(encoding="utf-8")
    scene = (VK / "vk_rt_scene.cpp").read_text(encoding="utf-8")
    draw = (VK / "wonder_rt_draw.inc").read_text(encoding="utf-8")
    # What leaves a hit is lit by the hit object's own group
    leaving = function(hit, "vec3 leaving(")
    assert "around(i, h.normal)" in leaving and "i.sun * d" in leaving
    assert not re.search(r"scene\.(sun|above|below|sky)\b", leaving), "one light for the whole scene"
    assert "i.sky = cube_of(t.sky)" in scene and "x.sky = last.sky" in draw
    assert "sky_picture.note(texture_frame_no(), x.sky)" in draw, "the first of the frame stands for the unknown"
    # The piece a range lies over is asked before its kin
    assert scene.index("it->second.find(m.index") < scene.index("known(d.kin)")
    with tempfile.TemporaryDirectory(prefix="wonder-rt-light-") as tmp:
        src, exe = Path(tmp) / "light.cpp", Path(tmp) / "light.exe"
        src.write_text(CHECKS.replace("AROUND", function(hit, "vec3 around(")), encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-O1", "-I", str(VK), str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
