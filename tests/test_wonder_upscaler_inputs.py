"""Wonder's temporal input contract (gpu/vk/vk_temporal.cpp, vk_dlss.cpp, vk_fsr3.cpp, vk_fsr4.cpp, dlss_math.h):
applied and submitted jitter are the same dlss_jitter_pixels call with the same phase count; the 4K mode phase
counts' offsets are bounded, distinct and centred (with v0.7.5's coverage sequence as the negative control); XeSS's
count is its guide's at-least 8 * (output / render width)^2 rounded up while DLSS keeps dlss_jitter_phases; DLSS gets
no bias mask while FSR keeps its reactive mask; nothing writes s.output after engine->evaluate; the history reset
predicate; and the render size passed to NGX. No game, SDK or GPU.

    python -I -B tests/test_wonder_upscaler_inputs.py [--cxx g++] [--source ROOT]
"""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))   # (python -I leaves this folder off the path)
from srccut import between, block   # noqa: E402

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
    temporal = (vk / "vk_temporal.cpp").read_text(encoding="utf-8")
    draw = (vk / "vk_draw.cpp").read_text(encoding="utf-8")
    dlss = (vk / "vk_dlss.cpp").read_text(encoding="utf-8")
    fsr3 = (vk / "vk_fsr3.cpp").read_text(encoding="utf-8")
    fsr4 = (vk / "vk_fsr4.cpp").read_text(encoding="utf-8")
    shader = (vk / "shaders" / "wonder_flow.comp").read_text(encoding="utf-8")

    # ---- jitter: applied and submitted are the same call with the same phase count ----
    assert "wonder_coverage_jitter" not in temporal, "vk_temporal.cpp still uses the coverage-jitter sequence"
    assert not (vk / "wonder_coverage_jitter.h").exists(), "wonder_coverage_jitter.h still exists"
    applied = block(temporal, "void wonder_jitter(VkViewport& vp, uint32_t w, uint32_t h)")
    assert "dlss_jitter_pixels((unsigned)texture_frame_no(), phases.load(), j);" in applied, \
        "wonder_jitter does not use dlss_jitter_pixels for the applied viewport jitter"
    assert "vp.x += j[0];" in applied and "vp.y += j[1];" in applied, "wonder_jitter no longer offsets the viewport"
    resolve = block(temporal, "VkImageView wonder_resolve(")
    assert "const auto now = texture_frame_no();" in resolve, "wonder_resolve's now is not the texture frame"
    assert "dlss_jitter_pixels((unsigned)now, f.jitter_phases, f.jitter);" in resolve, \
        "wonder_resolve does not use dlss_jitter_pixels for the submitted jitter"
    assert ("f.jitter_phases = wonder_rr::jitter_phases(wc.renderer == wu::Xess ? wu::xess_jitter_phases(w, wc.ow) "
            ": dlss_jitter_phases(w, h, wc.ow, wc.oh), wc.rr);") in flat(resolve), \
        "wonder_resolve's phase count is not XeSS's own or the render/output dlss_jitter_phases"
    present = block(temporal, "void wonder_present(uint32_t w, uint32_t h)")
    assert ("phases = wonder_rr::jitter_phases(wc.renderer == wu::Xess ? wu::xess_jitter_phases(m.width, w) "
            ": dlss_jitter_phases(m.width, m.height, w, h), wc.rr);") in flat(present), \
        "wonder_present's applied phase count is not XeSS's own or the mode/output dlss_jitter_phases"
    assert "wonder_set_size(m.width | (m.height << 16));" in present, \
        "wonder_present does not set the render size from the mode's size"
    assert temporal.count("dlss_jitter_pixels(") == 2, \
        "dlss_jitter_pixels is not the one jitter source for applied and submitted offsets"

    # ---- bias mask: only the non-DLSS engines get f.bias; FSR consumes it ----
    assert "const bool ngx = wu::is_dlss(wc.renderer);" in resolve, "wonder_resolve does not identify DLSS"
    assert "if (!ngx) f.bias = wc.bias.shown();" in resolve, \
        "wonder_resolve does not give the flow bias mask only to the non-DLSS engines"
    assert resolve.count("f.bias") == 1, "wonder_resolve assigns or reads f.bias besides the !ngx line"
    assert "if (f.wonder_depth.valid) ai.reactive = f.bias.view;" in fsr3, \
        "FSR 3.1 no longer receives the flow bias mask"
    assert "const bool use_mask = wonder_linear && f.bias.image;" in fsr4 and \
        "if (use_mask) d.reactive = resource(f.bias," in fsr4, "FSR 4 no longer receives the flow bias mask"
    # The flow's mask is not written for DLSS: bit 65536 is set from ngx alone.
    assert "(have_cam ? 1u | 32768u : 0u) | (ngx ? 65536u : 0u)" in flat(resolve), \
        "wonder_resolve does not set cameraFlags bit 65536 exactly for ngx"
    assert temporal.count("65536u") == 1, "vk_temporal.cpp sets 65536 somewhere besides ngx's flag"

    # ---- nothing writes s.output after engine->evaluate ----
    at = resolve.find("!engine->evaluate(cmd, f)")
    assert at >= 0, "wonder_resolve has no engine->evaluate(cmd, f)"
    tail = resolve[at:]
    assert "return wc.debug ? s.color.view : s.output.view;" in tail, "wonder_resolve does not return s.output"
    assert "s.output" not in tail.replace("return wc.debug ? s.color.view : s.output.view;", ""), \
        "wonder_resolve touches s.output after engine->evaluate"
    for gone in ("edgePass", "edgeAverage", "edgeValid", "convergeEdge"):
        assert gone not in temporal, "vk_temporal.cpp still has the removed edge stabilisation: " + gone
    for gone in ("stride==-11", "stride == -11", "stride==-12", "stride == -12", "edgeLuma", "convergeEdge"):
        assert gone not in shader, "wonder_flow.comp still has the removed edge stabilisation: " + gone
    for sink in ("vkCmdBindPipeline(", "vkCmdDispatch(", "vkCmdCopyImage(", "vkCmdClearColorImage("):
        assert sink not in tail, "something records " + sink + " after engine->evaluate"
    assert "dlssd_evaluate(" not in tail and "wonder_motion_overlay(" not in tail, \
        "a pass runs after engine->evaluate"

    # ---- the history reset predicate ----
    base = re.search(r"f\.reset = !wc\.valid \|\| ready == 2 \|\| wc\.last \+ 1 != now \|\| "
                     r"generation != wc\.generation;\s*\n\s*if \(!ngx && !wonder_fsr::same_projection\(current_cam, "
                     r"wc\.previous_camera\)\) f\.reset = true;", resolve)
    assert base, "wonder_resolve: the reset predicate changed"
    jitter = re.search(r"f\.jitter_phases = wonder_rr::jitter_phases\(wc\.renderer == wu::Xess \? "
                       r"wu::xess_jitter_phases\(w, wc\.ow\)\s*\n\s*: dlss_jitter_phases\(w, h, wc\.ow, wc\.oh\), "
                       r"wc\.rr\);\s*\n\s*dlss_jitter_pixels\(\(unsigned\)now, f\.jitter_phases, f\.jitter\);", resolve)
    assert jitter, "wonder_resolve: the submitted jitter lines changed"
    after = re.search(r"if \(noisy != wc\.last_rr\) f\.reset = true;[^\n]*\n\s*float project\[16\]\{\};\s*\n"
                      r"\s*const bool consecutive = !f\.reset;\s*\n"
                      r"\s*const bool have_cam = consecutive && wonder_camera::reprojection\(current_cam, "
                      r"wc\.previous_camera, project\);\s*\n"
                      r"\s*if \(consecutive && \(current_cam\.valid != wc\.previous_camera\.valid \|\|\s*\n"
                      r"\s*\(current_cam\.valid && !have_cam\)\)\)\s*\n\s*f\.reset = true;", resolve)
    assert after, "wonder_resolve: the camera/noisy reset lines changed"
    assert re.search(r"if \(made\) rr_failed = true[^\n]*\n\s*f\.reset = true;", resolve), \
        "wonder_resolve: a failed Ray Reconstruction no longer resets history"
    assert "rr.reset = f.reset;" in resolve, "Ray Reconstruction no longer receives f.reset"
    assert "wc.history.view, f.reset);" in flat(resolve), \
        "the flow passes no longer receive f.reset"
    assert "ep.InReset = f.reset ? 1 : 0;" in dlss, "DLSS no longer receives f.reset"

    # ---- render size passed to NGX is Wonder's render size ----
    assert "f.render_w = w;\n    f.render_h = h;" in resolve or "f.render_w = w; f.render_h = h;" in flat(resolve), \
        "wonder_resolve does not pass the scene's w x h as the render size"
    assert "engine->prepare(cmd, w, h, wc.ow, wc.oh, wc.quality == 5, &iw, &ih, &why);" in resolve, \
        "wonder_resolve does not prepare at the scene's sizes"
    assert "ep.InRenderSubrectDimensions = {f.render_w, f.render_h};" in dlss, \
        "DLSS evaluate does not pass f.render_w x f.render_h as the render size"
    assert "ep.InJitterOffsetX = f.jitter[0], ep.InJitterOffsetY = f.jitter[1];" in dlss, \
        "DLSS evaluate does not pass f.jitter"
    warm = block(temporal, "void wonder_prewarm(VkCommandBuffer cmd)")
    assert "const uint32_t w = size & 65535u, h = size >> 16;" in warm, \
        "wonder_prewarm does not take the render size from renderSize"
    assert "engine->prepare(cmd, w, h, wc.ow, wc.oh, wc.quality == 5, &iw, &ih, &why);" in warm, \
        "wonder_prewarm does not prepare at its render size"
    assert "warm.render_w = w, warm.render_h = h;" in warm, "wonder_prewarm does not pass its render size to NGX"
    assert "if (wonder && wonder->width && (rw != wonder->width || rh != wonder->height))" in dlss, \
        "DLSS prepare no longer refuses a frame that is not Wonder's input size"

    # ---- the viewport-jitter draw condition in vk_draw.cpp ----
    jitter_condition = between(draw, "if (at.depth && d.dt && at.n", "\n    if (dev.vrs) {")
    assert "wonder_jitter(d.vp, at.width, at.height);" in jitter_condition, \
        "vk_draw.cpp: the viewport jitter condition/call changed shape"
    cond = flat(jitter_condition)
    for required in ("at.depth", "d.dt", "at.n", "at.depth_format == scene_depth_format()", "wonder_active()",
                     "at.color_format[0] == VK_FORMAT_B10G11R11_UFLOAT_PACK32", "VK_FORMAT_R16G16_SFLOAT",
                     "VK_FORMAT_R32G32_SFLOAT", "d.dw"):
        assert required in cond, "vk_draw.cpp: the viewport jitter condition lost " + required
    assert ("at.color_format[0] == VK_FORMAT_B10G11R11_UFLOAT_PACK32 || (d.dw && "
            "(at.color_format[0] == VK_FORMAT_R16G16_SFLOAT || "
            "at.color_format[0] == VK_FORMAT_R32G32_SFLOAT))") in cond, \
        "vk_draw.cpp: the jitter condition does not cover B10G11R11 and both mask formats with depth write"

    # Compile and run the C++ fixture: jitter sequence properties, the cut reset predicate and
    # the cut viewport-jitter condition over the format/state table.
    fixture = (ROOT / "tests" / "test_wonder_upscaler_inputs.cpp").read_text(encoding="utf-8")
    fixture = fixture.replace("// RESET_BASE", base.group(0))
    fixture = fixture.replace("// RESET_JITTER", jitter.group(0))
    fixture = fixture.replace("// RESET_AFTER", after.group(0))
    fixture = fixture.replace("// JITTER_CONDITION", jitter_condition.strip())
    with tempfile.TemporaryDirectory(prefix="wonder-upscaler-inputs-") as tmp:
        src, exe = Path(tmp) / "inputs.cpp", Path(tmp) / "inputs.exe"
        src.write_text(fixture, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-missing-field-initializers",
                        "-I" + str(vk), str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
