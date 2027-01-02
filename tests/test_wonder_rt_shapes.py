"""What the ray tracer reads in Wonder's programs beyond their light (gpu/vk/rt_lit_patch.h): which vertex programs bend their
meshes, the copy of one that also writes where its vertices came to, and what a lit program makes its glow of. Small programs of
our own. No game or GPU.

    python -I -B tests/test_wonder_rt_shapes.py [--cxx g++]

Needs glslangValidator and spirv-as; spirv-val too for the validity check (said when it is not there).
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
#include <cstring>
int main(int, char** v) {
    using namespace mkwvk::rt_patch;
    std::vector<uint32_t> in, out;
    uint32_t w;
    FILE* f = fopen(v[2], "rb");
    while (fread(&w, 4, 1, f) == 1) in.push_back(w);
    fclose(f);
    // (cut in the middle of an instruction: refused, never read past)
    std::vector<uint32_t> cut(in.begin(), in.begin() + in.size() / 2), none;
    cut.back() = 0xffff0000u;
    if (!strcmp(v[1], "vertex")) {
        if (patch_places(cut, 1, none)) return 3;
        const bool ok = patch_places(in, 1, out);
        printf("%d %d\n", bends(in, 0, 1), ok);
        if (!ok) return 0;
        f = fopen(v[3], "wb");
        fwrite(out.data(), 4, out.size(), f);
        fclose(f);
        return 0;
    }
    if (glow_of(cut, 1, 0).any) return 3;
    const Glow g = glow_of(in, 1, 0);
    printf("%d colour %d ramp %d w %d gains %u %u pictures %zu\n", g.any, g.colour, g.ramp, g.by_w, g.material_gain, g.frame_gain, g.pictures.size());
    return 0;
}
'''

# A vertex program as the recompiler writes them: gl_Position a variable of its own. `read` and `use`: its extra part
VERTEX = '''
OpCapability Shader
%%glsl = OpExtInstImport "GLSL.std.450"
OpMemoryModel Logical GLSL450
OpEntryPoint Vertex %%main "main" %%position %%place %%pos_extra
OpDecorate %%position BuiltIn Position
OpDecorate %%place Location 0
OpDecorate %%pos_extra Location 1
OpDecorate %%words ArrayStride 16
OpDecorate %%block Block
OpMemberDecorate %%block 0 Offset 0
OpDecorate %%object DescriptorSet 0
OpDecorate %%object Binding 0
OpDecorate %%shape DescriptorSet 0
OpDecorate %%shape Binding 1
%%void = OpTypeVoid
%%fn = OpTypeFunction %%void
%%float = OpTypeFloat 32
%%uint = OpTypeInt 32 0
%%v4 = OpTypeVector %%float 4
%%n = OpConstant %%uint 64
%%words = OpTypeArray %%v4 %%n
%%block = OpTypeStruct %%words
%%p_block = OpTypePointer Uniform %%block
%%p_v4 = OpTypePointer Uniform %%v4
%%in_v4 = OpTypePointer Input %%v4
%%out_v4 = OpTypePointer Output %%v4
%%zero = OpConstant %%uint 0
%%at = OpConstant %%uint 3
%%object = OpVariable %%p_block Uniform
%%shape = OpVariable %%p_block Uniform
%%place = OpVariable %%in_v4 Input
%%position = OpVariable %%out_v4 Output
%%pos_extra = OpVariable %%out_v4 Output
%%main = OpFunction %%void None %%fn
%%begin = OpLabel
%%p = OpLoad %%v4 %%place
%s
OpStore %%position %%q
OpStore %%pos_extra %%p
OpReturn
OpFunctionEnd
'''
VERTICES = {   # name: (body, what is found: bends, patched)
    "still": ("%row_at = OpAccessChain %p_v4 %object %zero %at\n%row = OpLoad %v4 %row_at\n%q = OpFAdd %v4 %p %row", "0 1"),
    "swaying": ("%x = OpCompositeExtract %float %p 0\n%s = OpExtInst %float %glsl Sin %x\n%q = OpCompositeInsert %v4 %s %p 0", "1 1"),
    "instanced": ("%ii = OpLoad %uint %inst\n%row_at = OpAccessChain %p_v4 %object %zero %at\n%row = OpLoad %v4 %row_at\n%q = OpFAdd %v4 %p %row", "0 1"),
}
# (a vertex stage that already reads its instance: the copy reuses that builtin)
VERTEX_INSTANCED = (VERTEX.replace("OpEntryPoint Vertex %%main \"main\" %%position %%place %%pos_extra",
                                   "OpEntryPoint Vertex %%main \"main\" %%position %%place %%pos_extra %%inst")
                    .replace("OpDecorate %%position BuiltIn Position",
                             "OpDecorate %%position BuiltIn Position\nOpDecorate %%inst BuiltIn InstanceIndex")
                    .replace("%%p_v4 = OpTypePointer Uniform %%v4", "%%p_v4 = OpTypePointer Uniform %%v4\n%%p_uint = OpTypePointer Input %%uint")
                    .replace("%%place = OpVariable %%in_v4 Input", "%%place = OpVariable %%in_v4 Input\n%%inst = OpVariable %%p_uint Input"))

FRAGMENT = '''#version 460
#extension GL_EXT_scalar_block_layout : require
layout(set = 0, binding = 0, scalar) uniform E { float data[1024]; } env;
layout(set = 0, binding = 1, scalar) uniform M { float data[1024]; } mat;
layout(set = 0, binding = 2) uniform sampler2D glow;
layout(location = 0) in vec4 uv;
layout(location = 0) out vec4 colour;
void main() {
    float lit = uv.z;
    colour = vec4(%s, 0.0, 0.0, 1.0);
}
'''
GLOWS = {
    "none": ("lit * mat.data[44]", "0 colour 0 ramp 0 w 0 gains 0 0 pictures 0"),
    "plain": ("fma(mat.data[108], mat.data[48], lit)", "1 colour 1 ramp 0 w 0 gains 0 0 pictures 0"),
    "edge": ("fma(mix(mat.data[56], mat.data[52], uv.w), mat.data[108], lit)", "1 colour 0 ramp 1 w 0 gains 0 0 pictures 0"),
    "picture": ("fma(texture(glow, uv.xy).x * mat.data[107] * env.data[188], mat.data[108], lit)",
                "1 colour 0 ramp 0 w 0 gains 107 188 pictures 1"),
    "by w": ("fma(texture(glow, uv.xy).w * mat.data[104], mat.data[108], lit)", "1 colour 0 ramp 0 w 1 gains 104 0 pictures 1"),
}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    args = ap.parse_args()
    glslang, spirv_as = shutil.which("glslangValidator") or shutil.which("glslang"), shutil.which("spirv-as")
    if not glslang or not spirv_as:
        print("SKIP: no glslangValidator or no spirv-as")
        return 0
    val = shutil.which("spirv-val")
    dis = shutil.which("spirv-dis")
    with tempfile.TemporaryDirectory(prefix="wonder-rt-shapes-") as tmp:
        d = Path(tmp)
        (d / "t.cpp").write_text(SOURCE, encoding="utf-8")
        exe = d / "t.exe"
        subprocess.run([args.cxx, "-std=c++20", "-O1", "-Wall", "-Werror", f"-I{ROOT / 'gpu/vk'}", str(d / "t.cpp"), "-o", str(exe)],
                       check=True)
        spv, out = d / "p.spv", d / "p.out.spv"

        def run(kind):
            return subprocess.run([str(exe), kind, str(spv), str(out)], check=True, capture_output=True, text=True).stdout.strip()

        for name, (body, want) in VERTICES.items():
            template = VERTEX_INSTANCED if name == "instanced" else VERTEX
            (d / "p.asm").write_text(template % body, encoding="utf-8")
            for target in ("spv1.3", "spv1.5"):   # (the interface lists other things from 1.4 on)
                text = (d / "p.asm").read_text(encoding="utf-8")
                if target == "spv1.5":
                    text = text.replace("%place %pos_extra", "%place %pos_extra %object %shape", 1)
                (d / "q.asm").write_text(text, encoding="utf-8")
                subprocess.run([spirv_as, "--target-env", target, "-o", str(spv), str(d / "q.asm")], check=True)
                got = run("vertex")
                assert got == want, f"{name} {target}: {got}, want {want}"
                if val:
                    env = "vulkan1.1" if target == "spv1.3" else "vulkan1.2"
                    r = subprocess.run([val, "--target-env", env, str(out)], capture_output=True, text=True)
                    assert r.returncode == 0, f"{name} {target}: not valid SPIR-V: {r.stdout}{r.stderr}"
                if dis:
                    text = subprocess.run([dis, str(out)], check=True, capture_output=True, text=True).stdout
                    assert "BuiltIn InstanceIndex" in text and "Offset 12" in text, \
                        f"{name} {target}: the copy does not index by the instance and the span's fourth word"
        for name, (body, want) in GLOWS.items():
            (d / "p.frag").write_text(FRAGMENT % body, encoding="utf-8")
            subprocess.run([glslang, "-V", "--target-env", "vulkan1.1", "-o", str(spv), str(d / "p.frag")], check=True, stdout=subprocess.DEVNULL)
            got = run("fragment")
            assert got == want, f"glow, {name}: {got}, want {want}"
    print("PASS: bending vertex programs are told apart and their copies write their places; a glow is read for what it is made of"
          + ("" if val else " (no spirv-val: validity not checked)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
