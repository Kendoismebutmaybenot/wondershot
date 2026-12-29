"""The traced light put into a lit fragment program (gpu/vk/rt_lit_patch.h): small programs of our own, shaped as a forward lit
one is, are patched, and what comes out is valid SPIR-V with the light in every term it was asked for and in no other. And Ray
Reconstruction's copy of them (guides): the game's main called three times over, the material's two guides written, depth tested
first, and a program that writes memory or its depth refused. No game or GPU.

    python -I -B tests/test_wonder_rt_patch.py [--cxx g++]

Needs glslangValidator; spirv-val too for the validity check (said when it is not there).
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
#include "rt_lit_patch.h"
#include <cstdio>
#include <cstdlib>
// A lit program's bank: the cubes are found where they stand first and behind a picture of the program's own
static bool bank(bool picture_first) {
    using W = mkwvk::rt_patch::Where;
    W w;
    uint32_t at = 0x20, binding = 7;
    const auto next = [&](W::Kind k) { w.bank(k, at, binding), at += 8, binding++; };
    if (picture_first) next(W::Kind::Other);
    const uint32_t first = binding;
    next(W::Kind::CubeArray), next(W::Kind::Cube), next(W::Kind::Cube), next(W::Kind::Other), next(W::Kind::Cube);
    W none;
    none.bank(W::Kind::Cube, 0x28, 3);   // (no reflections before it: not a lit program's)
    return w.mirror == first && w.irradiance == first + 1 && w.glossy == first + 2 && none.irradiance == mkwvk::rt_patch::kNone;
}
int main(int, char** v) {
    using namespace mkwvk::rt_patch;
    if (!bank(false) || !bank(true)) return 4;
    std::vector<uint32_t> in, out;
    uint32_t w;
    FILE* f = fopen(v[1], "rb");
    while (fread(&w, 4, 1, f) == 1) in.push_back(w);
    fclose(f);
    Where a;
    uint32_t* at[] = {&a.environment, &a.lights, &a.irradiance, &a.glossy, &a.mirror};
    for (int i = 0; i < 5; i++) *at[i] = (uint32_t)atoi(v[3 + i]);
    Found r;
    const bool guides = atoi(v[8]) != 0;
    const bool ok = patch(in, a, 1, out, r, guides);
    printf("%d %d %d %d %d %d %d %d %d\n", ok, r.sun, r.shadow, r.occlusion, r.local, r.irradiance, r.glossy, r.mirror, r.around);
    // a truncated program is refused, never read past
    std::vector<uint32_t> cut(in.begin(), in.begin() + in.size() / 2), none;
    cut.back() = 0xffff0000u;
    Found q;
    if (patch(cut, a, 1, none, q, guides)) return 3;
    if (!ok) return 0;
    f = fopen(v[2], "wb");
    fwrite(out.data(), 4, out.size(), f);
    fclose(f);
    return 0;
}
'''

HEAD = '''#version 460
#extension GL_EXT_scalar_block_layout : require
#extension GL_EXT_samplerless_texture_functions : require
layout(set = 0, binding = 0, scalar) uniform E { float data[1024]; } env;
layout(set = 0, binding = 1, scalar) uniform L { uint data[4096]; } lamps;
layout(set = 0, binding = 2) uniform samplerCubeArray mirror_cube;
layout(set = 0, binding = 3) uniform samplerCube irradiance_cube;
layout(set = 0, binding = 4) uniform samplerCube glossy_cube;
layout(set = 0, binding = 5) uniform sampler2D occlusion;
layout(set = 0, binding = 6) uniform sampler2D albedo;
layout(set = 0, binding = 7) uniform sampler2DShadow shadow_map;
layout(location = 0) in vec4 n;
layout(location = 1) in vec4 uv;
layout(location = 0) out vec4 colour;
void main() {
    vec2 at = gl_FragCoord.xy / 100.0;
'''
SUN = "vec3 sun = vec3(env.data[20], env.data[21], env.data[22]);"
AROUND = "vec3 above = mix(vec3(env.data[8], env.data[9], env.data[10]), vec3(env.data[4], env.data[5], env.data[6]), n.y);"
CUBES = '''vec3 sky = texture(irradiance_cube, n.xyz).rgb;
    vec3 glossy = textureLod(glossy_cube, n.xyz, 2.0).rgb, mirrored = textureLod(mirror_cube, vec4(n.xyz, 1.0), 3.0).rgb;'''
# (a record's words by its number's shift in place, as the recompiler writes them)
RECORD = "lamps.data[((%s << 6u)%s) >> 2u]"
def word(add):
    return RECORD % ("lamps.data[2048u + k]", f" + {add}u" if add else "")
LAMPS = f'''vec3 lamp = vec3(0);
    for (uint k = 0u; k < 4u; k++)
        lamp += uintBitsToFloat(uvec3({word(0)}, {word(4)}, {word(8)})) * uintBitsToFloat({word(16)});'''
PROGRAMS = {
    # name: (body, what is found: ok sun shadow occlusion local irradiance glossy mirror around)
    "whole": (f"{SUN} {CUBES} {LAMPS} float ao = textureLod(occlusion, at, 1.0).r;"
              "colour = vec4((texture(albedo, uv.xy).rgb * (sun + sky + lamp) + glossy + mirrored) * ao + env.data[23], 1);",
              "1 3 0 1 3 1 1 1 0"),
    # a program with the game's shadow map: its comparison takes the traced sun as well, its sun left as it is (else shadowed twice)
    # it has no occlusion of its own: the traced one goes on the light from the sky, from the ground and from the cubes
    "shadowed": (f"{SUN} {CUBES} {AROUND} float s = texture(shadow_map, uv.xyz);"
                 "colour = vec4(texture(albedo, uv.xy).rgb * (sun * s + sky + above) + glossy + mirrored, 1);", "1 0 1 0 0 1 1 1 8"),
    # no irradiance cube: not a lit program, left alone
    "unlit": (f"{SUN} colour = vec4(sun * texture(albedo, uv.xy).rgb, 1);", None),
}


# (lit programs Ray Reconstruction's copy must take too, or must not: name: (declarations, body, taken))
LIT = f"{SUN} {CUBES} "
END = "colour = vec4(texture(albedo, uv.xy).rgb * (sun + sky) + glossy + mirrored, 1);"
GUIDED = {
    "cut": ("", "if (texture(albedo, uv.xy).a < 0.5) discard; " + LIT + END, True),
    # (the program's own storage picture of the guides' format: its type is declared once)
    "picture": ("layout(set = 0, binding = 8, rgba16f) uniform readonly image2D before;",
                LIT + END.replace("+ mirrored", "+ mirrored + imageLoad(before, ivec2(0)).rgb"), True),
    "depth": ("", LIT + END + " gl_FragDepth = 0.5;", False),
    "writes": ("layout(set = 0, binding = 8) buffer W { uint seen[]; } w;", LIT + END + " w.seen[0] = 1u;", False),
}


def disassembly(path):
    return subprocess.run(["spirv-dis", "--raw-id", str(path)], check=True, capture_output=True, text=True).stdout


def guides_of(glslang, val, exe, d):
    programs = {"whole": ("", PROGRAMS["whole"][0], True), "shadowed": ("", PROGRAMS["shadowed"][0], True), **GUIDED}
    for name, (declare, body, taken) in programs.items():
        src, spv, out = d / f"g_{name}.frag", d / f"g_{name}.spv", d / f"g_{name}.out.spv"
        src.write_text(HEAD.replace("void main() {", declare + "\nvoid main() {") + "    " + body + "\n}\n", encoding="utf-8")
        for target in ("vulkan1.1", "vulkan1.2"):
            subprocess.run([glslang, "-V", "--target-env", target, "-o", str(spv), str(src)], check=True, stdout=subprocess.DEVNULL)
            got = subprocess.run([str(exe), str(spv), str(out), "0", "1", "3", "4", "2", "1"], check=True, capture_output=True,
                                 text=True).stdout
            assert got.startswith("1 " if taken else "0 "), f"guides, {name} {target}: {got}"
            if not taken:
                continue
            if val:
                r = subprocess.run([val, "--target-env", target, "--scalar-block-layout", str(out)], capture_output=True, text=True)
                assert r.returncode == 0, f"guides, {name} {target}: not valid SPIR-V: {r.stdout}{r.stderr}"
            if shutil.which("spirv-dis"):
                text = disassembly(out)
                assert text.count("OpFunctionCall") == 3 and text.count("OpImageWrite") == 2, f"guides, {name}: three calls, two guides"
                assert "EarlyFragmentTests" in text, f"guides, {name}: depth is tested first"
                assert text.index("OpImageWrite") < text.rindex("OpFunctionCall"), f"guides, {name}: the real light draws last"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    args = ap.parse_args()
    glslang = shutil.which("glslangValidator") or shutil.which("glslang")
    if not glslang:
        print("SKIP: no glslangValidator")
        return 0
    val = shutil.which("spirv-val")
    with tempfile.TemporaryDirectory(prefix="wonder-rt-patch-") as tmp:
        d = Path(tmp)
        (d / "t.cpp").write_text(SOURCE, encoding="utf-8")
        exe = d / "t.exe"
        subprocess.run([args.cxx, "-std=c++20", "-O1", "-Wall", "-Werror", f"-I{ROOT / 'gpu/vk'}", str(d / "t.cpp"), "-o", str(exe)],
                       check=True)
        for name, (body, want) in PROGRAMS.items():
            src, spv, out = d / f"{name}.frag", d / f"{name}.spv", d / f"{name}.out.spv"
            src.write_text(HEAD + "    " + body + "\n}\n", encoding="utf-8")
            for target in ("vulkan1.1", "vulkan1.2"):   # (SPIR-V 1.3 and 1.5: the interface lists other things)
                subprocess.run([glslang, "-V", "--target-env", target, "-o", str(spv), str(src)], check=True, stdout=subprocess.DEVNULL)
                got = subprocess.run([str(exe), str(spv), str(out), "0", "1", "3", "4", "2", "0"], check=True, capture_output=True,
                                     text=True).stdout.strip()
                if want is None:
                    assert got.startswith("0 "), f"{name} {target}: patched, and it is not lit: {got}"
                    continue
                assert got == want, f"{name} {target}: found {got}, want {want}"
                if val:
                    r = subprocess.run([val, "--target-env", target, "--scalar-block-layout", str(out)], capture_output=True, text=True)
                    assert r.returncode == 0, f"{name} {target}: not valid SPIR-V: {r.stdout}{r.stderr}"
        guides_of(glslang, val, exe, d)
    print("PASS: the traced light is in each term of a lit program, and an unlit one is left alone"
          + ("" if val else " (no spirv-val: validity not checked)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
