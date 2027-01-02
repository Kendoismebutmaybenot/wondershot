"""Which constant-buffer words a vertex program's gl_Position depends on (gpu/vk/wonder_motion_deps.h).

Small GLSL vertex programs of our own; their SPIR-V is sliced backwards from the Position store and the byte ranges
are checked: the camera block is excluded, words used only by another output are excluded, time/offset words used by
Position are kept, a dynamic index makes the whole block a dependency and a function call / unmapped binding falls back
to conservative. No game or GPU; needs glslangValidator.

    python -I -B tests/test_wonder_motion_deps.py [--cxx g++]
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cxx", "{cxx}"]

SOURCE = r'''
#include "gpu/vk/wonder_motion_deps.h"
#include <cstdio>
#include <vector>
using namespace mkwvk::wonder_motion;
int main(int argc, char** argv) {
    if (argc < 3) return 2;
    FILE* f = fopen(argv[1], "rb");
    std::vector<uint32_t> in;
    uint32_t w;
    while (f && fread(&w, 4, 1, f) == 1) in.push_back(w);
    if (f) fclose(f);
    std::vector<DepBinding> map;
    for (int i = 2; i < argc; i++) {
        unsigned b = 0, c = 0, n = 1;
        if (sscanf(argv[i], "%u:%u:%u", &b, &c, &n) != 3) return 3;
        map.push_back({b, c, n});
    }
    PositionDeps d;
    const bool ok = position_deps(in.data(), in.size(), map.data(), map.size(), d);
    printf("%d %u %u", (int)ok, (unsigned)d.state, (unsigned)d.count);
    for (unsigned i = 0; i < d.count && i < kMaxDepRanges; i++) {
        const DepRange& r = d.ranges[i];
        printf(" %u:%u:%u", r.cbuf, r.offset, r.bytes);
        if (r.sel_kind) printf("@%u:%u:%u:%u", (unsigned)r.sel_kind, r.sel_cbuf, r.sel_offset, r.sel_stride);
    }
    printf("\n");
    return 0;
}
'''

HEAD = '''#version 450
layout(set=0,binding=0,std140) uniform Camera { mat4 vp; } cam;
layout(set=0,binding=1,std140) uniform Obj { mat4 model; vec4 extra; vec4 unused; } obj;
layout(set=0,binding=2,std140) uniform Anim { vec4 state; float time; float amount; float pad[2]; vec4 swell[4]; } anim;
layout(set=0,binding=3,std140) uniform Mat3 { mat3 m; vec4 after; } m3;
layout(location=0) in vec3 pos;
layout(location=0) out vec4 vcolor;
'''
TAIL = '''
void main(){
    vec3 p = %s;
    gl_Position = cam.vp * vec4(p, 1.0);
    vcolor = %s;
}
'''
# (position expression, colour expression, mapping, check function name)
CASES = {
    # object matrix words and extra.x feed Position; anim.time feeds only the colour output and is not a dependency
    "object": ("(obj.model * vec4(pos,1.0)).xyz + vec3(obj.extra.x)", "vec4(anim.time)", ["0:3:1", "1:4:1", "2:5:1"], "object"),
    # only the camera block: no mesh-word dependency at all (camera c3 is excluded)
    "camera": ("pos", "vec4(1.0)", ["0:3:1", "1:4:1", "2:5:1"], "camera"),
    # time and a neighbouring float feed Position; anim.state and anim.swell must not be dependencies
    "anim": ("pos + vec3(sin(anim.time) * anim.amount, 0.0, 0.0)",
             "vec4(anim.state.x + anim.swell[0].y)", ["0:3:1", "1:4:1", "2:5:1"], "anim"),
    # a dynamic array index into Position's input: the whole block is a dependency (bytes 0)
    "dynamic": ("pos + anim.swell[gl_VertexIndex & 3].xyz", "vec4(1.0)", ["0:3:1", "1:4:1", "2:5:1"], "dynamic"),
    # a binding not in the map / descriptor array: conservative
    "unmapped": ("(obj.model * vec4(pos,1.0)).xyz", "vec4(1.0)", ["0:3:1"], "conservative"),
    "array_desc": ("(obj.model * vec4(pos,1.0)).xyz", "vec4(1.0)", ["0:3:1", "1:4:2"], "conservative"),
    # a mat3 in std140 has 16-byte column strides: its whole load spans 44 bytes, not 36 (the padded last column is read)
    "mat3": ("m3.m * pos", "vec4(1.0)", ["0:3:1", "1:4:1", "2:5:1", "3:6:1"], "mat3"),
}
# the layer table: an index from one block selects one 16-byte record of a shared table block (only that record is
# hashed, not the whole table); a float selector is clamped and converted like the game's shaders
LAYER = '''#version 450
layout(set=0,binding=0,std140) uniform Camera { mat4 vp; } cam;
layout(set=0,binding=1,std140) uniform Obj { float f[64]; uint u[64]; } obj;
layout(set=0,binding=2,std140) uniform Table { uvec2 entries[128]; } table;
layout(location=0) in vec3 pos;
void main() {
    uvec2 e = table.entries[(((%s) << 4) + 1152) >> 4];
    gl_Position = cam.vp * vec4(pos + vec3(vec2(e & uvec2(255u)), 0.0) * 0.001, 1.0);
}
'''
# a helper function is a call in SPIR-V: conservative
HELPER = '''#version 450
layout(set=0,binding=0,std140) uniform Camera { mat4 vp; } cam;
layout(set=0,binding=1,std140) uniform Obj { mat4 model; vec4 extra; vec4 unused; } obj;
layout(location=0) in vec3 pos;
vec3 moved(vec3 p) { return (obj.model * vec4(p, 1.0)).xyz; }
void main() {
    gl_Position = cam.vp * vec4(moved(pos), 1.0);
}
'''


def covers(ranges, cbuf, start, end):
    """Whether the ranges cover every byte in [start, end) of cbuf."""
    for a in range(start, end):
        if not any(c == cbuf and (n == 0 or (o <= a < o + n)) for c, o, n, *_ in ranges):
            return False
    return True


def touched(ranges, cbuf, start, end):
    return any(c == cbuf and (n == 0 or not (o + n <= start or o >= end)) for c, o, n, *_ in ranges)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    args = ap.parse_args()
    glslang = shutil.which("glslangValidator") or shutil.which("glslang")
    if not glslang:
        print("SKIP: no glslangValidator")
        return 0
    with tempfile.TemporaryDirectory(prefix="wonder-motion-deps-") as tmp:
        d = Path(tmp)
        (d / "t.cpp").write_text(SOURCE, encoding="utf-8")
        exe = d / "t.exe"
        subprocess.run([args.cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", f"-I{ROOT}",
                        str(d / "t.cpp"), "-o", str(exe)], check=True)

        def run(src_text, name, mapping):
            src, spv = d / "p.vert", d / "p.spv"
            src.write_text(src_text, encoding="utf-8")
            for target in ("vulkan1.1", "vulkan1.2"):
                subprocess.run([glslang, "-V", "--target-env", target, "-o", str(spv), str(src)], check=True,
                               stdout=subprocess.DEVNULL)
                out = subprocess.run([str(exe), str(spv), *mapping], check=True, capture_output=True, text=True).stdout.strip()
                parts = out.split()
                ok, state, count = int(parts[0]), int(parts[1]), int(parts[2])
                ranges = []
                for tok in parts[3:3 + count]:
                    dims, _, sel = tok.partition("@")
                    c, o, n = (int(x) for x in dims.split(":"))
                    extra = tuple(int(x) for x in sel.split(":")) if sel else ()
                    ranges.append((c, o, n) + extra)
                if name == "conservative":
                    assert ok == 0 and state == 2 and count == 0, f"{name} {target}: {out}"
                    continue
                assert ok == 1 and state == 1, f"{name} {target}: not exact: {out}"
                yield target, ranges

        for name, (pexpr, cexpr, mapping, check) in CASES.items():
            src = HEAD + (TAIL % (pexpr, cexpr))
            for target, ranges in run(src, check, mapping):
                if check == "camera":
                    assert ranges == [], f"camera {target}: expected no mesh dependency, got {ranges}"
                elif check == "object":
                    assert covers(ranges, 4, 0, 64) and covers(ranges, 4, 64, 68), \
                        f"object {target}: model and extra.x not covered: {ranges}"
                    assert not any(c in (3, 5) for c, _, *_ in ranges), f"object {target}: camera/time taken: {ranges}"
                elif check == "anim":
                    assert covers(ranges, 5, 16, 24), f"anim {target}: time/amount not covered: {ranges}"
                    assert not touched(ranges, 5, 0, 16) and not touched(ranges, 5, 24, 200), \
                        f"anim {target}: unused anim words touched: {ranges}"
                    assert not touched(ranges, 4, 0, 100), f"anim {target}: unused object block touched: {ranges}"
                    assert not any(c == 3 for c, _, *_ in ranges), f"anim {target}: camera taken: {ranges}"
                elif check == "dynamic":
                    assert any(c == 5 and n == 0 for c, o, n, *_ in ranges), f"dynamic {target}: whole anim block missing: {ranges}"
                    assert not any(c == 3 for c, _, *_ in ranges), f"dynamic {target}: camera taken: {ranges}"
                elif check == "mat3":
                    assert covers(ranges, 6, 0, 44), f"mat3 {target}: padded columns not covered: {ranges}"
                    assert not touched(ranges, 6, 48, 128), f"mat3 {target}: unused after taken: {ranges}"
                    assert not any(c == 3 for c, _, *_ in ranges), f"mat3 {target}: camera taken: {ranges}"
        for target, _ in run(HELPER, "conservative", ["0:3:1", "1:4:1"]):
            assert False, "helper call should be conservative"
        # layer table: kind 1 (float selector at c4 byte 35*16), kind 2 (raw uint selector at 64*16 + 35*16)
        for name, decl, kind, sel_off in (
            ("layer_f", "uint(max(trunc(obj.f[35]), 0.0))", 1, 560),
            ("layer_u", "(obj.u[35] & 7u)", 2, 1584),
        ):
            src = LAYER % decl
            for target, ranges in run(src, "exact", ["0:3:1", "1:4:1", "2:6:1"]):
                assert len(ranges) == 1, f"{name} {target}: expected one indexed table range, got {ranges}"
                c, o, n, *sel = ranges[0]
                assert (c, o, n) == (6, 1152, 8), f"{name} {target}: table record range wrong: {ranges}"
                assert tuple(sel) == (kind, 4, sel_off, 16), f"{name} {target}: selector descriptor wrong: {ranges}"
    print("PASS: position dependencies take only the constant-buffer words gl_Position uses; camera excluded; conservative fallback")
    return 0


if __name__ == "__main__":
    sys.exit(main())
