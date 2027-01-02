"""Compile and run Wonder's object motion rules (which draws, which pair, which refuse) with no GPU or game files."""
import argparse
import re
import os
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, default=ROOT)
    p.add_argument("--cxx", default="c++")
    a = p.parse_args()
    # Mixing immediate Vulkan recording with the renderer's deferred scene state once
    # made every real mesh disappear even though geometry, transforms and SwiftShader were correct.
    gpu = a.source / "gpu/vk"
    backend = (gpu / "wonder_motion_backend.inc").read_text(encoding="utf-8")
    calls = set(re.findall(r"\b(vkCmd\w+)\s*\(", backend))
    ordered = set(re.findall(r"^#define\s+(vkCmd\w+)\s*\(", (gpu / "vk_work.h").read_text(encoding="utf-8"), re.M))
    assert calls and not calls - ordered, "Motion pass bypasses the ordered command recorder: " + str(sorted(calls - ordered))
    draw = (gpu / "wonder_motion_draw.inc").read_text(encoding="utf-8")
    # Nothing without an upscaler or frame generation, and frame generation alone is enough (no upscaler needed).
    assert "return !off && dev.features.vertexPipelineStoresAndAtomics && (wonder_active() || wonder_fg::capture_active());" in draw
    assert "if (!s.ds.dw || !wonder_motion_wanted()) return use;" in draw
    # Any scene the ray tracer takes, D32S8 on AMD included; no gate on a material, a layout or a render size.
    assert "facts.scene_target = rt_scene_target(s, at);" in draw
    rt = (gpu / "wonder_rt_draw.inc").read_text(encoding="utf-8")
    assert "VK_FORMAT_D24_UNORM_S8_UINT" in rt and "VK_FORMAT_D32_SFLOAT_S8_UINT" in rt
    assert "wonder_render_size" not in draw and "classify(" not in draw and "s.vattr[4]" not in draw and "s.vattr[6]" not in draw
    # Where a vertex comes to is the game's own vertex program's answer, so 1, 2, 4 or 8 weights are the same to the renderer.
    assert "rt::places_of(p)" in draw and "patch_places(code, 1, patched)" in (gpu / "vk_rt_lit.cpp").read_text(encoding="utf-8")
    # A program the ray tracer swapped in is a copy with no code: it is never copied again.
    assert "if (from == Places::own) {" in draw and draw.index("if (from == Places::own) {") < draw.index("rt::places_of(p)")
    # Index memory is read only after the CPU-authored check.
    assert draw.index("wonder_motion_cpu_sources(&range, 1)") < draw.index("memory_read_as_submitted(d.ibuf, raw.data(), bytes)")
    # Only the surface the picture shows takes a vector, on the scene's own depth quantization.
    frag = (gpu / "shaders/wonder_motion.frag").read_text(encoding="utf-8")
    assert "off > 4.0 / 16777215.0" in frag and "discard" in frag
    # A scene change or a cut starts over: both motion paths hand it their history flag.
    temporal = (gpu / "vk_temporal.cpp").read_text(encoding="utf-8")
    assert "wonder_motion_overlay(cmd, depth, dv, w, h, none, have_cam && !reset, false);" in temporal
    assert "wonder_motion_overlay(cmd, depth, dv, w, h, f.jitter, have_cam && !f.reset, wc.debug);" in temporal
    assert "texture_destroy_generation()" in draw
    # Instanced, base-instanced, 8-bit-indexed, non-indexed striped and fan draws, and a readable indirect record, are all
    # taken: the places are indexed by absolute vertex and instance number, so changed counts and sliding base instances
    # keep pairing.
    assert "|| d.base_instance" not in draw
    # (a batch's pieces are paired by their records, and a batch whose pieces cannot be told apart is left to the camera)
    assert "if (item.batch && !wonder_motion_pieces(st, f, s, extra, extra_size, item)) return use;" in draw
    assert draw.index("!wonder_motion_pieces(") < draw.index("f.used += room") and "link_pieces(" in backend
    assert "indirect_frame(rec, d.indexed && d.ibuf, ind)" in draw
    assert "NVN_DRAW_PRIMITIVE_TRIANGLE_STRIP" in draw and "NVN_DRAW_PRIMITIVE_TRIANGLE_FAN" in draw
    assert "widen" in draw and "index_size == 4 ? VK_INDEX_TYPE_UINT32 : VK_INDEX_TYPE_UINT16" in (gpu / "wonder_motion_backend.inc").read_text(encoding="utf-8")
    black = (gpu / "wonder_motion.h").read_text(encoding="utf-8")
    assert "std::map<Key, std::vector<Held>> now, before;" in black and "std::vector<Match> match(" in black
    assert "b >= 2.0f * a" in black and "best[j] == best[i]" in black
    # The map's player layer is another target of the same size and camera: its depth is the scene's where the fragment
    # test meets it, and another camera/size (a mirror, portrait or second view) is rejected.
    backend = (gpu / "wonder_motion_backend.inc").read_text(encoding="utf-8")
    assert "i.depth != depth->image" not in backend and "same_scene_layer(target" in backend and "layer_cam" in backend
    assert "camera_hash" in draw and "0x30" in draw
    assert "p.beforeFirst" in (gpu / "shaders/wonder_motion.vert").read_text(encoding="utf-8")
    assert "p.beforeStride" in (gpu / "shaders/wonder_motion.vert").read_text(encoding="utf-8")
    # A vertex stage moved by its own uniform blocks (water, flags, grass, clouds) is not skipped as still: only the
    # constant-buffer words its gl_Position depends on (backward SPIR-V slice, done once per program), never the camera's.
    assert "vstage->motion_deps" in draw and "used_cbufs" not in draw
    # A large shared block (a batch record table) is hashed once a frame, not once per draw, with no heap allocation.
    assert "mix_into" in draw and "digests[digest_n++]" in draw
    progcache = (gpu / "vk_progcache.cpp").read_text(encoding="utf-8")
    assert "note_motion_deps(p, k, spirv[k])" in progcache and "note_motion_deps(*p, p->stages.size() - 1, spirv)" in progcache
    assert "motion_deps" in (gpu / "vk_shader.h").read_text(encoding="utf-8")
    # The players' mask pass (R32G32F colour) cannot enter the scene-depth capture: only B10G11R11 scene targets do.
    rt_draw = (gpu / "wonder_rt_draw.inc").read_text(encoding="utf-8")
    assert "at.color_format[0] == VK_FORMAT_B10G11R11_UFLOAT_PACK32" in rt_draw
    # patch_places stores by the span's stride and base instance, and reads the instance builtin.
    patch = (gpu / "rt_lit_patch.h").read_text(encoding="utf-8")
    assert "a[3] == 43" in patch and "g.op(30, span, u32, u32, u32, u32)" in patch and "names.op(72, span, 3, 35, 12)" in patch
    # All four cleared targets need transfer-destination usage. Only two can receive mesh replay.
    before, prewarm = temporal.split("void wonder_prewarm(VkCommandBuffer cmd)", 1)
    targets = re.findall(r"make_wonder_target\(cmd, (\w+\.\w+), [^)]*?, (true|false), cleared\)", prewarm)
    assert dict(targets) == {"s.color": "true", "s.motion": "true", "s.depth": "false", "s.output": "false"}
    assert sorted(set(re.findall(r"make_wonder_target\(cmd, (\w+\.\w+), \w+, w, h, true[,)]", before))) == ["s.color", "s.motion"]
    with tempfile.TemporaryDirectory(prefix="wonder-motion-") as folder:
        for case in ("wonder_motion_test", "wonder_host_reads", "wonder_motion_targets"):
            exe = Path(folder) / (case + (".exe" if os.name == "nt" else ""))
            subprocess.run([a.cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-I" + str(a.source),
                            str(ROOT / ("tests/" + case + ".cpp")), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True, timeout=20)
if __name__ == "__main__":
    main()
