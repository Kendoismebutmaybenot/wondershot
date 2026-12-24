"""The preparation on AMD's proprietary driver builds the mesh fallback's compute stages (Longshot #3986): such a program is
listed as graphics and its note builds only the graphics pipeline, so every first draw of one compiled its compute stages in
play. program_cache_add_fallback_keys (vk_progcache.cpp) over stand-ins, and precompile_warm's use of it."""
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


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--cxx", default="g++")
    a.add_argument("--source", default=str(ROOT), type=Path)
    args = a.parse_args()
    warm = block((args.source / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8"), "void precompile_warm(")
    for needle in ('if (env_on("LONGSHOT_PREPARE_ONLY") && dev.driver_id == VK_DRIVER_ID_AMD_PROPRIETARY && dev.uses_mesh_fallback(true)',
                   "program_cache_add_fallback_keys(computes);", "!fallback_compute_pipelines(p)",
                   "vkDestroyPipeline(dev.device, made, nullptr), mesh_stages++;"):
        if needle not in warm:
            raise SystemExit("FAIL: precompile_warm() does not build the mesh fallback's compute stages: " + needle)
    cache = (args.source / "gpu/vk/vk_progcache.cpp").read_text(encoding="utf-8")
    cut = block(cache, "void program_cache_add_fallback_keys(")
    source = r"""
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <mutex>
#include <unordered_map>
#include <unordered_set>
#include <vector>
struct DiskRecord { int at, size; uint8_t kind; };
static std::unordered_map<uint64_t, std::vector<DiskRecord>> disk_records, disk_taken;
static bool disk_on = true;
static std::mutex disk_mu;
static void disk_init() {}
""" + cut + r"""
int main() {
    // kind: 1 compute, 2 mesh, 4 mesh fallback
    disk_records = {{1, {{0, 0, 1}}}, {2, {{0, 0, 2}}}, {3, {{0, 0, 6}}}, {4, {{0, 0, 6}}}, {5, {}}};
    disk_taken = {{3, {{0, 0, 6}}}, {6, {{0, 0, 6}}}};
    std::vector<uint64_t> keys{99};
    program_cache_add_fallback_keys(keys);
    std::sort(keys.begin() + 1, keys.end());
    if (keys != std::vector<uint64_t>{99, 3, 4, 6}) return std::puts("FAIL: not each fallback key once, after the compute ones"), 1;
    disk_on = false, keys.clear();
    program_cache_add_fallback_keys(keys);
    if (!keys.empty()) return std::puts("FAIL: keys with no program cache"), 1;
    return 0;
}
"""
    with tempfile.TemporaryDirectory(prefix="fallback-prepare-") as tmp:
        src = Path(tmp) / "t.cpp"
        src.write_text(source, encoding="utf-8")
        exe = Path(tmp) / "t"
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print("ok: the preparation asks for every mesh fallback key once")


if __name__ == "__main__":
    main()
