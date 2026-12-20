"""Compile and run Wonder's real shape, layer and palette safety checks with no GPU or game files."""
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
    calls = set(re.findall(r"\b(vkCmd\w+)\s*\(", (gpu / "wonder_shape_backend.inc").read_text(encoding="utf-8")))
    ordered = set(re.findall(r"^#define\s+(vkCmd\w+)\s*\(", (gpu / "vk_work.h").read_text(encoding="utf-8"), re.M))
    assert calls and not calls - ordered, "Motion pass bypasses the ordered command recorder: " + str(sorted(calls - ordered))
    # GPU-owned or recycled submissions are not evidence of an object's previous geometry.
    # Guard the source of every read, including uniforms used to calculate further addresses.
    draw = (gpu / "wonder_shape_draw.inc").read_text(encoding="utf-8")
    preflight, guarded = draw.split("if(!wonder_motion_cpu_sources(inputs,input_count))return;", 1)
    assert "memory_read_as_submitted" not in preflight and "snapshot_once(" not in preflight
    for binding in ("{shape.addr,shape.size}", "{layerTable.addr,layerTable.size}", "{skel.addr,skel.size}"):
        assert binding in preflight
    assert guarded.index("memory_read_as_submitted") < guarded.index("snapshot_once(")
    # All five cleared targets need transfer-destination usage. Only two can receive mesh replay.
    temporal = (gpu / "vk_temporal.cpp").read_text(encoding="utf-8")
    before, prewarm = temporal.split("void wonder_prewarm(VkCommandBuffer cmd)", 1)
    targets = re.findall(r"make_wonder_target\(cmd, (\w+\.\w+), [^)]*?, (true|false), cleared\)", prewarm)
    assert dict(targets) == {"s.color": "true", "s.motion": "true", "s.depth": "false",
                             "s.output": "false", "wc.bias": "false"}
    assert sorted(re.findall(r"make_wonder_target\(cmd, (\w+\.\w+), [^)]*?, true\)", before)) == ["s.color", "s.motion"]
    with tempfile.TemporaryDirectory(prefix="wonder-shape-") as folder:
        for case in ("wonder_shape_test", "wonder_host_reads", "wonder_motion_targets"):
            exe = Path(folder) / (case + (".exe" if os.name == "nt" else ""))
            subprocess.run([a.cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-I" + str(a.source),
                            str(ROOT / ("tests/" + case + ".cpp")), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True, timeout=20)
if __name__ == "__main__":
    main()
