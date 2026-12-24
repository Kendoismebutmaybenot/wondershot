"""A failed upload of what the CPU wrote over a texture the GPU wrote is tried again, with the same pages.

The bug this guards (random missing or garbled letters when memory runs out): texture_touch moved upload_gen on even
when that upload failed, so the pages were never found dirty again. A virtual texture's pages mapped anew are reported
only once, so the retry also has to keep the ranges.

The real branch of gpu/vk/vk_texture.cpp is compiled with a stand-in upload and dirty scan.

python -I -B tests/test_texture_retry_dirty.py [--cxx clang++] [--source gpu/vk/vk_texture.cpp]
"""
import argparse
import importlib.util
from pathlib import Path
import shutil
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "clang++"]

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="clang++")
    parser.add_argument("--source", default=str(ROOT / "gpu" / "vk" / "vk_texture.cpp"), type=Path)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("null_pool_fixture", ROOT / "tests/test_nvn_null_pool.py")
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    text = args.source.resolve().read_text(encoding="utf-8")
    branch = helpers.block(text, "    if (tex->gpu_written && !tex->released) {")

    fixture = r'''#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <utility>
#include <vector>
using Ranges = std::vector<std::pair<uint64_t, uint64_t>>;
struct Texture {
    bool gpu_written = true, released = false, only_cleared = true;
    uint64_t checked_epoch = 0, upload_gen = 1, gpu_gen = 1, retry_frame = 0, gpu = 0x10000, guest_size = 0x8000;
    uint32_t width = 64, height = 64, layers = 1;
    int nvn_format = 0;
    Ranges retry_dirty;
};
static uint64_t frame_no = 100, epoch = 1, generation = 2;
static bool env_on(const char*) { return false; }
static uint64_t memory_generation() { return generation; }
static void logf(const char*, ...) {}
static int scans;
// the pages a mapping change reports: once, whatever generation is asked about
static bool texture_dirty(Texture&, uint64_t, Ranges& r) {
    r.clear();
    if (!scans++) r.push_back({0x1000, 0x3000});
    return !r.empty();
}
static bool upload_fails = true;
static Ranges uploaded;
static int uploads;
static bool upload(Texture&, const Ranges* r) {
    uploads++;
    if (upload_fails) return false;
    uploaded = *r;
    return true;
}
static bool upload_never(const Texture&) { return false; }
static Texture* touch(Texture* tex) {
''' + branch + r'''
    return tex;
}
int main() {
    Texture t;
    touch(&t);
    if (uploads != 1) return puts("FAIL: the written pages were not uploaded"), 1;
    upload_fails = false;
    frame_no += 30, epoch++, generation++;
    touch(&t);
    if (uploaded.size() != 1 || uploaded[0].first != 0x1000 || uploaded[0].second != 0x3000)
        return puts("FAIL: the failed upload's pages were lost (not tried again)"), 1;
    frame_no += 30, epoch++;
    const int before = uploads;
    touch(&t);
    if (uploads != before) return puts("FAIL: uploaded again after it went through"), 1;
    puts("PASS: a failed upload over GPU texels is tried again with the same pages");
}
'''
    cxx = shutil.which(args.cxx)
    if not cxx:
        raise SystemExit("test_texture_retry_dirty: no C++ compiler %r (pass --cxx)" % args.cxx)
    with tempfile.TemporaryDirectory(prefix="tex-retry-") as temp:
        d = Path(temp)
        (d / "fixture.cpp").write_text(fixture, encoding="utf-8")
        exe = d / "fixture.exe"
        subprocess.run([cxx, "-std=c++20", "-w", str(d / "fixture.cpp"), "-o", str(exe)], check=True)
        result = subprocess.run([str(exe)], capture_output=True, text=True)
        print(result.stdout, end="")
        if result.returncode:
            raise SystemExit("test_texture_retry_dirty: failed (exit %d)" % result.returncode)


if __name__ == "__main__":
    main()
