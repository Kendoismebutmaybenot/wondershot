"""What keeps edges at rest from shimmering after every upscaler (gpu/vk/vk_draw.cpp, vk_temporal.cpp): each of them is given the
scene's camera, the maps' perspective one too, and a still camera's reprojection is the identity (there is no pass after the
upscaler: the camera's own reprojection carries the vectors). And a row changed while a frame is drawn does not turn Ray
Reconstruction off. No game or GPU.

    python -I -B tests/test_wonder_scene_steady.py [--cxx g++]
"""

import argparse
from pathlib import Path
import re
import subprocess
import tempfile

VK = Path(__file__).resolve().parents[1] / "gpu" / "vk"
RUN_ALL_ARGS = ["--cxx", "{cxx}"]

CHECKS = r"""
#include "wonder_camera.h"
#include <cstdio>
#include <cstdlib>
using namespace mkwvk::wonder_camera;
static void need(bool ok, const char* what) { if (!ok) { std::printf("FAIL: %s\n", what); std::exit(1); } }

// The scene's block as a draw binds it: the view, its product with the projection, the projection, the picture's size
static void block(float* b, bool perspective, float turn) {
    for (unsigned k = 0; k < sample_bytes / 4; k++) b[k] = 0;
    const float c = std::cos(turn), s = std::sin(turn);
    const float v[12] = {1, 0, 0, -3, 0, c, -s, -2, 0, s, c, -40};
    const float ortho[16] = {.02f, 0, 0, 0, 0, .04f, 0, 0, 0, 0, -.01f, -1, 0, 0, 0, 1};
    const float maps[16] = {1.3f, 0, 0, 0, 0, 2.3f, 0, 0, 0, 0, -1.002f, -2.f, 0, 0, -1, 0};
    const float* p = perspective ? maps : ortho;
    for (int k = 0; k < 12; k++) b[k] = v[k];
    for (int k = 0; k < 16; k++) b[0x70 / 4 + k] = p[k];
    for (int row = 0; row < 4; row++)
        for (int col = 0; col < 4; col++) {
            float x = col == 3 ? p[4 * row + 3] : 0;
            for (int k = 0; k < 3; k++) x += p[4 * row + k] * v[4 * k + col];
            b[0x30 / 4 + 4 * row + col] = x;
        }
    b[0x120 / 4] = 2560, b[0x124 / 4] = 1440, b[0x128 / 4] = 1.f / 2560, b[0x12c / 4] = 1.f / 1440;
}

int main() {
    for (bool perspective : {false, true}) {
        float b[sample_bytes / 4], project[16];
        Sample was, now;
        block(b, perspective, .4f);
        need(read(b, 2560, 1440, true, was, ALLOWED) && read(b, 2560, 1440, true, now, ALLOWED),
             perspective ? "a map's camera is read for a scene draw" : "a course's camera is read for a scene draw");
        need(reprojection(now, was, project), "two frames of one camera are told apart");
        for (int k = 0; k < 16; k++) need(std::fabs(project[k] - (k % 5 == 0)) < 1e-4f, "a still camera is a still one");
        need(!read(b, 1280, 720, true, now, ALLOWED), "another target's size is not the scene's camera");
    }
    std::puts("PASS: every upscaler has the scene's camera and a still camera's reprojection is the identity");
}
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    a = ap.parse_args()
    draw = (VK / "vk_draw.cpp").read_text(encoding="utf-8")
    temporal = (VK / "vk_temporal.cpp").read_text(encoding="utf-8")
    allowed = re.search(r"wonder_camera::read\(block, at\.width, at\.height, host->depth_minus_w\(\)!=0, candidate, (\w+)\)", draw)
    assert allowed and allowed[1] in ("true", "false"), "a scene draw's camera is read the same way for each upscaler"
    writer = draw.index("scene_pairs.write(frame")
    assert "matched_scene" not in draw[draw.rindex("SceneCamera* track = nullptr;", 0, writer):writer], "whichever upscaler runs"
    # The edge-stabilisation pass after the upscaler is gone: nothing runs after engine->evaluate.
    for gone in ("edgePass", "edgeAverage", "edgeValid", "convergeEdge"):
        assert gone not in temporal, "the removed edge stabilisation is still in vk_temporal.cpp: " + gone
    assert "bool still = have_cam" not in temporal, "a post-upscaler still-edge pass is still in vk_temporal.cpp"
    resolve = temporal[temporal.index("const bool made = "):temporal.index("wc.last_rr = reconstructed;")]
    assert "reconstructed = made && dlssd_evaluate(cmd, rr);" in resolve and resolve.count("rr_failed = true") == 1
    assert "if (made) rr_failed = true" in resolve, "a row changed within a frame is no failure of Ray Reconstruction"
    with tempfile.TemporaryDirectory() as d:
        source, exe = Path(d) / "t.cpp", Path(d) / "t.exe"
        source.write_text(CHECKS.replace("ALLOWED", allowed[1]), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-I", str(VK), "-o", str(exe), str(source)], check=True)
        return subprocess.run([str(exe)]).returncode


if __name__ == "__main__":
    raise SystemExit(main())
