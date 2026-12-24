"""A draw that meets a pipeline the load at create left to it, on AMD's proprietary driver with dynamic blending, asks the
caches once more with the noted blend equation (Longshot #3979): that driver can key on the equation of a target whose
blending is off, which the draw sets itself. The retry (vk_draw.cpp deferred_from_note, vk_programs.cpp
programs_deferred_note) over stand-ins: taken only from a note that is this key's and differs, and only from the caches."""
import argparse
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def block(text, marker):
    start = text.index(marker)
    end = text.index("{", start) + 1
    depth = 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[start:end]


HEAD = r"""
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <memory>
#include <string>
#include <unordered_map>
#include <vector>
typedef int VkPipeline;
typedef int VkPrimitiveTopology;
#define VK_NULL_HANDLE 0
struct NvnState { uint64_t blend[8]; uint64_t kind; };
struct PipeNote { uint64_t key, prog, variant; uint32_t n; NvnState s; };
struct Program { uint64_t key, variant; };
struct Targets { int n; };
struct NoteAt { int64_t at; uint64_t variant, key; };
static std::atomic<bool> index_ready{true};
static std::unordered_map<uint64_t, std::vector<NoteAt>> index_notes;
static PipeNote on_disk;
static int reads, asked;
static uint64_t asked_blend;
static FILE* own_handle(const std::string&, int) { return nullptr; }
static std::string pipe_notes_file() { return {}; }
static bool pipe_note_at(FILE*, int64_t at, PipeNote* out) { return reads++, *out = on_disk, at == 64; }
static Targets note_targets(const PipeNote& n) { return {(int)n.n}; }
static uint64_t pipeline_key(const Program& p, const NvnState& s, const Targets& at, VkPrimitiveTopology) {
    return p.key * 1000 + s.kind * 10 + (uint64_t)at.n;
}
static VkPipeline pipeline_from_caches(const Program&, const PipeNote& n, bool*) { return asked++, asked_blend = n.s.blend[0], 7; }
"""

TAIL = r"""
static int failed;
static void expect(bool ok, const char* what) {
    if (!ok) std::printf("FAIL: %s\n", what), failed++;
}
int main() {
    const Program p{5, 9};
    NvnState live{};
    live.blend[0] = 123;
    const uint64_t key = pipeline_key(p, live, {1}, 0);
    auto fresh = [&] {
        on_disk = {key, p.key, p.variant, 1, {}};
        index_notes = {{p.key, {{64, p.variant, key}}}};
        reads = asked = 0;
        index_ready = true;
    };
    fresh();
    expect(deferred_from_note(p, key, live, 0) == 7 && asked == 1 && asked_blend == 0, "not asked with the noted equation");
    fresh(), on_disk.s = live;
    expect(!deferred_from_note(p, key, live, 0) && !asked, "asked again with the equation the draw already tried");
    fresh(), on_disk.variant++;
    expect(!deferred_from_note(p, key, live, 0) && !asked, "a note since replaced by another variant was used");
    fresh(), on_disk.n = 2;
    expect(!deferred_from_note(p, key, live, 0) && !asked, "a note whose state no longer makes its key was used");
    fresh(), index_notes[p.key][0].at = 65;
    expect(!deferred_from_note(p, key, live, 0) && !asked, "an unreadable note was used");
    fresh(), index_ready = false;
    expect(!deferred_from_note(p, key, live, 0) && !reads, "the index was read before it was published");
    return failed != 0;
}
"""


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--cxx", default="g++")
    a.add_argument("--source", default=str(ROOT), type=Path)
    args = a.parse_args()
    draw = (args.source / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    programs = (args.source / "gpu/vk/vk_programs.cpp").read_text(encoding="utf-8")
    for needle in ("if (!pl && cold && !gate_busy && dev.eds3_blend && dev.driver_id == VK_DRIVER_ID_AMD_PROPRIETARY)",
                   "pl = deferred_from_note(p, key, s, topo);"):
        if needle not in block(draw, "PipeEntry* graphics_pipeline("):
            raise SystemExit("FAIL: graphics_pipeline() does not retry a deferred pipeline with its note: " + needle)
    cut = block(programs, "bool programs_deferred_note(") + "\n" + block(draw, "static VkPipeline deferred_from_note(")
    with tempfile.TemporaryDirectory(prefix="deferred-blend-") as tmp:
        src = Path(tmp) / "t.cpp"
        src.write_text(HEAD + cut + TAIL, encoding="utf-8")
        exe = Path(tmp) / "t"
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print("ok: a deferred pipeline is asked for again with its noted blend equation, from the caches alone")


if __name__ == "__main__":
    main()
