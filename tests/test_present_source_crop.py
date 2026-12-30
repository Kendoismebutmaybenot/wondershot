"""Execute production presentation/capture blits and interpolation recording with CPU API spies."""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}", "--headers", "{vulkan_headers}"]

ROOT = Path(__file__).resolve().parents[1]


def block(source, signature):
    start = source.index(signature)
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="g++")
    p.add_argument("--headers", type=Path, required=True)
    p.add_argument("--source", type=Path, default=ROOT)
    a = p.parse_args()
    replay = (a.source / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    fg = (a.source / "gpu/vk/vk_framegen.cpp").read_text(encoding="utf-8")
    structs = fg[fg.index("struct Img {"):fg.index("int64_t now_ns()")]
    functions = "\n".join([block(replay, "void blit_crop_to_rect("), block(replay, "void blit_crop("),
                           block(fg, "void fixed_dues("), block(fg, "int64_t pace_lead("),
                           block(fg, "bool framegen_record("),
                           block(fg, "VkImage framegen_hdr(")])
    template = (ROOT / "tests/present_source_crop_test.cpp").read_text(encoding="utf-8")
    hdr = block(fg, "VkImage framegen_hdr(")
    # (the Colour vision correction row's mode, #1832: its default is in vk_framegen.h, not the definition; Off here)
    if "int colour_vision" in hdr[:hdr.index("{")]:
        call = "framegen_hdr(nullptr, 1, sw, sh, crop, 1920, 1080, false)"
        assert call in template
        template = template.replace(call, call[:-1] + ", 0)")
    if "HdrScene world" in hdr[:hdr.index("{")]:   # (Wonder's picture before its menus: the header's, none here)
        header = (a.source / "gpu/vk/vk_framegen.h").read_text(encoding="utf-8")
        structs = header[header.index("struct HdrScene {"):header.index("VkImage framegen_hdr(")] + structs
        assert ", false, 0)" in template
        template = template.replace(", false, 0)", ", false, 0, {})")
    fixture = template.replace("/* ACTUAL_STATE */", structs).replace("/* ACTUAL_FUNCTIONS */", "namespace wonder_fg { enum class Path { None, Streamline, Ngx, Fsr }; enum Engine { Off, Dlss, Fsr };\n"
        "inline int display_framegen() { return 0; } inline Path path() { return Path::None; } inline void made(Engine, int) {} }\n"
        "template <class... T> int wonder_frames(T&&...) { return 0; }\n"
        "template <class... T> bool encode_pq(T&&...) { return false; }   // (Wonder frame generation in HDR: never here)\n" + functions)
    with tempfile.TemporaryDirectory(prefix="present-source-crop-") as temp:
        cpp, exe = Path(temp) / "fixture.cpp", Path(temp) / "fixture.exe"
        cpp.write_text(fixture, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-missing-field-initializers",
                        "-pthread", "-I" + str(a.headers), "-I" + str(a.source / "gpu/vk"),
                        str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True, timeout=30)


if __name__ == "__main__":
    main()
