"""The scene's detail bias (gpu/vk/texture_detail.h, texture_detail::by_derivatives and bias()): which fragment-stage
textures choose their mip from the screen's derivatives, the bias value, and where the bias reaches a sampler.
Compiled as C++ and checked in vk_draw.cpp, vk_progcache.cpp, vk_shader.h and vk_temporal.cpp. No game, SDK or GPU.

    python -I -B tests/test_wonder_texture_detail.py [--cxx g++] [--source ROOT]
"""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]


def flat(text):
    return re.sub(r"\s+", " ", text)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="g++")
    p.add_argument("--source", type=Path, default=ROOT)
    a = p.parse_args()
    vk = a.source / "gpu" / "vk"
    header = vk / "texture_detail.h"
    if not header.is_file():
        raise SystemExit("gpu/vk/texture_detail.h is missing")
    draw = flat((vk / "vk_draw.cpp").read_text(encoding="utf-8"))
    progcache = flat((vk / "vk_progcache.cpp").read_text(encoding="utf-8"))
    shader = flat((vk / "vk_shader.h").read_text(encoding="utf-8"))
    temporal = flat((vk / "vk_temporal.cpp").read_text(encoding="utf-8"))

    # The scene_detail condition: only scene draws at Wonder's upscaler size, into scene colour and depth.
    scene = ("const bool scene_detail = wonder_size && at.n && at.color[0] && at.depth && "
             "at.color_format[0] == VK_FORMAT_B10G11R11_UFLOAT_PACK32 && at.depth_format == scene_depth_format() && "
             "(at.width | (at.height << 16)) == wonder_size;")
    assert scene in draw, "vk_draw.cpp: scene_detail is not the scene draw condition"
    assert "build_descriptors(s, p, (want_smaa || temporal) ? &smaa : nullptr, scene_detail);" in draw, \
        "vk_draw.cpp: build_descriptors is not given scene_detail"
    assert "void build_descriptors(const NvnState& s, const Program& p, SmaaSource* smaa = nullptr, bool wonder_scene = false)" in draw, \
        "vk_draw.cpp: build_descriptors has no wonder_scene flag"
    assert "wonder_scene && st.vk_stage == VK_SHADER_STAGE_FRAGMENT_BIT && tex && tex->levels > 1 && st.detail.has(w.dstBinding)" in " ".join(draw.split()), \
        "vk_draw.cpp: sampler detail is not gated by wonder_scene, mip levels and the scanned binding"
    # Descriptor reuse compares the scene flag, memory and an old binding rebuilt for the other mode.
    assert "cb.desc.wonder_scene == scene_detail" in draw, "vk_draw.cpp: descriptor reuse does not compare wonder_scene"
    assert "cb.desc.wonder_scene = scene_detail;" in draw, "vk_draw.cpp: descriptor reuse does not record wonder_scene"
    assert "bool wonder_scene = false;" in draw and "detail ? 1 : 0" in draw, \
        "vk_draw.cpp: sampler cache does not separate detail from plain samplers"
    assert "Entry table[2][2][2][4096];" in draw and \
        "table[detail ? 1 : 0][compare ? 1 : 0][one_level ? 1 : 0][id]" in draw, \
        "vk_draw.cpp: the sampler cache table is not indexed by detail"
    # The bias reaches a sampler only through sampler_make's detail argument, and is part of its key.
    assert draw.count("wonder_detail_bias()") == 1, "vk_draw.cpp: wonder_detail_bias is used outside sampler_make"
    assert "+ (detail ? wonder_detail_bias() : 0.0f)" in draw, \
        "vk_draw.cpp: sampler_make does not add wonder_detail_bias only when detail is set"
    assert "VkSampler sampler_for(int id, bool compare, bool one_level, bool detail)" in draw and \
        "VkSampler sampler_make(int id, bool compare, bool one_level, bool detail)" in draw, \
        "vk_draw.cpp: sampler_for/make no longer carry the detail flag"
    assert "uint64_t key = mix(mix(compare ? 0xC0 : 0xAB, row_aniso), up_bits);" in draw, \
        "vk_draw.cpp: the sampler key does not include the bias"
    assert "ci.mipLodBias = std::clamp(p.lod_bias + up_bias," in draw, \
        "vk_draw.cpp: the LOD bias is not added to the sampler"
    # The fragment stage's scan lives in the stage and is noted when programs are saved or read.
    assert "texture_detail::Bindings detail;" in shader, "vk_shader.h: Stage has no detail bindings"
    assert "p.stages[k].detail = texture_detail::by_derivatives(spirv[k].data(), spirv[k].size());" in progcache and \
        "st.detail = texture_detail::by_derivatives(spirv.data(), spirv.size());" in progcache, \
        "vk_progcache.cpp: a stage's textures are not noted on save and read"
    # The bias value is set with the size and the engine's step from wonder_upscaler.h (not a constant here).
    assert ("const float bias = size ? texture_detail::bias(size & 65535u, wc.ow, "
            "wu::detail_step(wc.renderer)) : 0.0f;") in temporal, \
        "vk_temporal.cpp: wonder_set_size does not compute texture_detail::bias with detail_step"
    assert "if (detailBias.exchange(bias) != bias) samplers_changed();" in temporal, \
        "vk_temporal.cpp: a changed detail bias does not move the samplers"
    assert "float wonder_detail_bias() { return detailBias.load(std::memory_order_relaxed); }" in temporal, \
        "vk_temporal.cpp: wonder_detail_bias is not the published bias"

    with tempfile.TemporaryDirectory(prefix="wonder-texture-detail-") as tmp:
        src = Path(tmp) / "detail.cpp"
        exe = Path(tmp) / "detail.exe"
        src.write_text((ROOT / "tests" / "test_wonder_texture_detail.cpp").read_text(encoding="utf-8"), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-I" + str(vk),
                        str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
