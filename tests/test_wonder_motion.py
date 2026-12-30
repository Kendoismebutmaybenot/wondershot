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
    # All five cleared targets need transfer-destination usage. Only two can receive mesh replay.
    before, prewarm = temporal.split("void wonder_prewarm(VkCommandBuffer cmd)", 1)
    targets = re.findall(r"make_wonder_target\(cmd, (\w+\.\w+), [^)]*?, (true|false), cleared\)", prewarm)
    assert dict(targets) == {"s.color": "true", "s.motion": "true", "s.depth": "false",
                             "s.output": "false", "wc.bias": "false"}
    assert sorted(set(re.findall(r"make_wonder_target\(cmd, (\w+\.\w+), \w+, w, h, true[,)]", before))) == ["s.color", "s.motion"]
    with tempfile.TemporaryDirectory(prefix="wonder-motion-") as folder:
        for case in ("wonder_motion_test", "wonder_host_reads", "wonder_motion_targets"):
            exe = Path(folder) / (case + (".exe" if os.name == "nt" else ""))
            subprocess.run([a.cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-I" + str(a.source),
                            str(ROOT / ("tests/" + case + ".cpp")), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True, timeout=20)
if __name__ == "__main__":
    main()
