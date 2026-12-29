"""What the ray tracer's history rests on (gpu/vk/shaders/wrt_*): a surface that the game's draw order pushes in depth is as deep
in this frame as in the one before, by the shaders' own rule, and pair() spreads its samples evenly over neighbours and over
frames. And a mesh drawn with another range of its indices (the game culls its terrain so as the camera pans) keeps its
material and its history (vk_rt_scene.cpp Mesh::kin). The functions are taken from the sources and compiled as C++. No game
or GPU.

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
    // The legacy wide ray picked the frontmost triangle even when its alpha cutout was empty.
    // Move that cutout before/behind the rasterized blade while preserving the receiver's depth.
    // BVH traversal order must not choose another surface, in either direction.
    struct Candidate { float offset; bool covered; int id; };
    auto recover = [](std::initializer_list<Candidate> hits, float footprint) {
        float best = 1.001f; int id = -1;
        for (const auto h : hits) {
            const float d = std::fabs(h.offset);
            if (receiver_better(d, best, footprint, h.covered)) { best = d; id = h.id; }
        }
        return id;
    };
    for (int k = -32; k <= 32; ++k) {
        const float offset = k * 0.001f;
        const Candidate hole = {-0.25f + offset, false, 1};
        const Candidate blade = {0.035f + offset, true, 2};
        const Candidate behind = {0.6f - offset, true, 3};
        need(recover({hole,blade,behind},0.01f)==2 && recover({behind,blade,hole},0.01f)==2,
             "panning across a transparent card keeps the depth-matched blade and its shadow");
    }
    need(recover({{-0.05f,false,4}},0.01f)==-1, "transparent triangles away from the written depth are not receivers");
    need(recover({{0.002f,false,4}},0.01f)==4, "raster coverage wins at the depth-matched edge of a cutout");
    need(recover({{-0.5f,true,3},{0.03f,true,4}},0.01f)==4, "a nearer-to-eye triangle must not beat the nearest-to-raster receiver");
    // Nearly coplanar ground/grass can have identical depth and normal.
    // Scrolling changes the TLAS slot, never the surface tag. Every payload
    // (including extreme quantized normals) must still reject another surface.
    for (uint tag = 0; tag < 4096; ++tag) {
        for (uint normal : {0u, 517u, 0xfffffu}) {
            const uint packed = (tag << 20) | normal;
            need(guide_surface(packed, tag), "same surface survives instance slot changes");
            need(!guide_surface(packed, (tag + 1) & 4095u), "other surface cannot inherit its light");
        }
    }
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
    {
        Mesh m;
        m.place = {0x10000, 32}, m.base_vertex = 5, m.index = 0x20000, m.count = 900, m.object[19] = 7;
        Mesh culled = m;
        culled.index = 0x20300, culled.count = 600;
        need(culled.kin() == m.kin(), "another range of its indices is the same mesh");
        Mesh other = m;
        other.object[19] = 8;
        need(other.kin() != m.kin(), "another object is not");
        other = m, other.place.at += 4096;
        need(other.kin() != m.kin(), "another mesh is not");
        other = m, other.base_vertex = 6;
        need(other.kin() != m.kin(), "nor other vertices of one buffer");
        m.batch = culled.batch = true, m.extra = culled.extra = 0x30000;
        need(culled.kin() == m.kin(), "the same for a batch");
        other = culled, other.extra = 0x31000;
        need(other.kin() != m.kin(), "another batch is not");
    }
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
    surface = (SHADERS / "wrt_surface.comp").read_text(encoding="utf-8")
    hit = (SHADERS / "wrt_hit.glsl").read_text(encoding="utf-8")
    recovery = function(hit, "bool receiver_near_depth(")
    assert "receiver_near_depth(seen, to, wide, raster_slack, h)" in surface and "gl_RayFlagsOpaqueEXT" not in surface
    assert "gl_RayFlagsNoOpaqueEXT" in recovery and "solid(i, p, b)" in recovery and "receiver_better(" in recovery

    accumulate = (SHADERS / "wrt_accumulate.comp").read_text(encoding="utf-8")
    scene = (SHADERS.parent / "vk_rt_scene.cpp").read_text(encoding="utf-8")
    assert "uint32_t history_tag; float before_push" in scene and "uint history_tag; float before_push" in common
    assert "m = before(was + vec3(0, 0, i.before_push))" in surface
    assert "i.before_push = tracked ? b.push : i.push" in scene and "if (!tracked) i.before = i.points" in scene
    assert "if (guide_frames(g) <= 0.0 || !guide_surface(g.x, tag)" in accumulate
    assert "turn4[(scene.frame - 1u) & 3u]" in accumulate and "face_of(texelFetch(normals, px, 0).xy).flat_n" in accumulate
    assert "level_of(i, c, map, cutout_footprint)" in hit
    assert "cutout_footprint = footprint" in surface
    trace = (SHADERS / "wrt_trace.comp").read_text(encoding="utf-8")
    anchor = function(trace, "uvec2 shadow_cell(")
    assert "scene.frame" not in anchor and "gl_GlobalInvocationID" not in anchor and "uvec2(mod(" in anchor
    assert "shadow_cell(at.xyz, face.flat_n, cutout_footprint)" in trace
    # (draw() is pair() wherever the light is smoothed here; only Ray Reconstruction's frames take white noise)
    assert "if (scene.rr == 0u) return pair(cell, n);" in function(trace, "vec2 draw(")
    for sample in ("draw(shadow_px, scene.frame)", "draw(shadow_px + 7u", "between_layers(shadow_px, from, eye"):
        assert sample in trace, "world-anchored shadow sequence: " + sample
    place = {"at.xyz": "at", "was": "was"}
    assert now[1] in place and then[1] in place, "the depths kept and compared are of the surface's real place: %s, %s" % (now[1], then[1])
    # The material is found, and the history tagged, by what the range of indices does not change
    assert "s.materials[m.kin()] = x;" in scene and "const uint64_t stable = mix(twin ? owner : d.kin, " in scene
    assert re.search(r"known\(d\.owner\);\s*\n.*known\(d\.shape\);(?s:.*?)known\(d\.kin\);", scene), "owner, shape, then kin"
    mesh = (
        "static uint32_t word(float f) { uint32_t w; std::memcpy(&w, &f, 4); return w; }\n"
        + function(scene, "uint64_t mix(uint64_t h, uint64_t v) {").replace("uint64_t mix", "static uint64_t mix")
        + "struct Mesh { struct { uint64_t at = 0; uint32_t stride = 0; } place; uint64_t index = 0, extra = 0; uint32_t count = 0;\n"
        + "    int base_vertex = 0; bool batch = false; float object[36]{}; uint64_t kin() const; };\n"
        + function(scene, "uint64_t Mesh::kin() const {")
    )
    source = "\n".join(
        [SHIM, "#include <cstring>\n", mesh, function(common, "float kept_depth("), function(hit, "bool receiver_better("),
         function(common, "bool guide_surface("), function(common, "vec2 pair("),
         CHECKS.replace("NOW", place[now[1]]).replace("THEN", place[then[1]])]
    )
    with tempfile.TemporaryDirectory(prefix="wonder-rt-history-") as tmp:
        src, exe = Path(tmp) / "history.cpp", Path(tmp) / "history.exe"
        src.write_text(source, encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-O1", str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
