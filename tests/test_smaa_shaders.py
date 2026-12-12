"""Check the embedded SMAA 1x shaders and guard the scene-colour output against 8-bit quantization."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHADERS = ROOT / "gpu" / "vk" / "shaders"


def main():
    subprocess.run([sys.executable, "-I", "-B", str(ROOT / "scripts/shaders.py"), "smaa", "--check", *sys.argv[1:]],
                   check=True)
    blend = (SHADERS / "smaa_blend.comp").read_text(encoding="utf-8")
    assert re.search(r"layout\(\s*binding\s*=\s*2\s*,\s*rgba16f\s*\)\s*uniform writeonly image2D", blend)
    renderer = (ROOT / "gpu" / "vk" / "vk_framegen.cpp").read_text(encoding="utf-8")
    assert "make_img(next.colour, w, h, VK_FORMAT_R16G16B16A16_SFLOAT, usage)" in renderer


if __name__ == "__main__":
    main()
