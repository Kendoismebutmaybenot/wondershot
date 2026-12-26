"""A texture's write-back leaves what the game has written in its memory since (gpu/vk/vk_memory.cpp memory_publish; Longshot
#4499, commit 36be0a4c, whose check is gpu/vk/tests/writeback/texture_guest.cpp). The game gives a drawn picture's memory to
something else, and an eviction's write-back comes milliseconds after the new owner's first stores: their marks are set and
their pages not stamped yet, since that waits for the capture's take or the next collection.

flush_finish, guest_swap, memory_publish with what it asks (the captures' pages, the marks), WrittenBack and the host's two
mark functions (host/rx_backend.c) are taken from the source as they are; guest memory, the textures (linear ones) and the
host's lookups are the test's own. Also run against the source before the fix, where it fails at the first kept page.

python -I -B tests/test_wb_texture_guest.py [--cxx g++] [--root <checkout>]
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))   # (tests/srccut.py: python -I leaves this folder off the path)
from srccut import between, block   # noqa: E402

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]

PRELUDE = r'''
#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <memory>
#include <mutex>
#include <span>
#include <utility>
#include <vector>
#define CHECK(ok) do { if (!(ok)) { std::fprintf(stderr, "failed line %d: %s\n", __LINE__, #ok); std::exit(1); } } while (0)
using u32 = uint32_t;
constexpr uint64_t kPageShift = 12, kPages = 64;
constexpr uint64_t kGpu = 0x40000000;   // (the GPU address of guest address 0: not the same, as a virtual pool's)
alignas(4096) uint8_t memory[kPages * 4096];
// ---- the host: its marks (rx_backend.c's own functions) and lookups ----
#define A64_WRITE_TRACK 1
#define A64_DIRTY_PAGES kPages
#define A64_MEM memory
enum { HOS_MARK_SEEN = 2, HOS_MARK_OLDER = 4 };
uint8_t a64_dirty[kPages];
uint64_t hos_guest_size() { return sizeof memory; }
@HOSTFNS@
// (a hook on a page's mark being asked: a store of the game's made in the middle of the write-back)
int (*on_ask)(uint64_t page, int call) = nullptr;
int asks[kPages];
struct Nvn { uint64_t stride; };
struct Host {
    static uint8_t* gpu_ptr(uint64_t gpu, uint64_t* avail) {
        if (gpu < kGpu || gpu >= kGpu + sizeof memory) return nullptr;
        *avail = kGpu + sizeof memory - gpu;
        return memory + (gpu - kGpu);
    }
    static uint64_t gpu_guest(uint64_t gpu) { return gpu - kGpu; }
    static int gpu_read(uint64_t gpu, void* dst, uint64_t n) {
        if (gpu < kGpu || gpu + n > kGpu + sizeof memory) return 0;
        std::memcpy(dst, memory + (gpu - kGpu), n);
        return 1;
    }
    static int gpu_write(uint64_t gpu, const void* src, uint64_t n) {
        std::memcpy(memory + (gpu - kGpu), src, n);
        for (uint64_t p = (gpu - kGpu) >> 12; p <= (gpu - kGpu + n - 1) >> 12; p++) a64_dirty[p] = 1;
        return 1;
    }
    static void mark_written(const void* p, uint64_t n) {
        for (uint64_t a = (const uint8_t*)p - memory, q = a >> 12; q <= (a + n - 1) >> 12; q++) a64_dirty[q] = 1;
    }
    static int page_written(uint64_t page) {
        if (on_ask) {
            const int r = on_ask(page, asks[page]++);
            if (r >= 0) return r;
        }
        return host_page_written(page);
    }
    static void mark_older(const void* p) { host_mark_older(p); }
    static uint64_t tex_linear_stride(const Nvn*) { return 0; }
};
Host the_host;
Host* host = &the_host;
// ---- the renderer around the write-back ----
uint64_t gens[kPages];
uint64_t page_gen(uint64_t p) { return gens[p]; }
struct Capture { std::vector<uint32_t> pages; };
std::mutex collect_mu, cap_mu;
std::deque<std::unique_ptr<Capture>> captures;
int captures_taking = 0;
void guest_cpu_wrote(uint64_t, uint64_t) {}
int guest_cpu_write(uint64_t gpu, const void* src, uint64_t n) { return host->gpu_write(gpu, src, n); }
void logf(const char*, ...) {}
bool env_on(const char*) { return false; }
void memory_written_runs(uint64_t gpu, uint64_t size, uint64_t gen, std::vector<std::pair<uint64_t, uint64_t>>& out) {
    for (uint64_t at = 0; at < size; at += 4096)
        if (gens[(gpu - kGpu + at) >> 12] > gen) out.push_back({at, std::min(at + 4096, size)});
}
using VkBuffer = uintptr_t;
using VmaAllocation = void*;
constexpr uintptr_t VK_NULL_HANDLE = 0;
void invalidate_mapped(VmaAllocation, uint64_t) {}
void destroy_buffer(VkBuffer, VmaAllocation) {}
bool nvn_tex_is_linear(const Nvn*) { return true; }
namespace Tegra::Texture {
inline void SwizzleTexture(std::span<uint8_t>, std::span<const uint8_t>, u32, u32, u32, u32, u32, u32, u32) {}
}
namespace drawn_writeback_ns {}
@DRAWN@
struct LevelGeo { uint32_t w, h, d, tw, th, td, tile_h, tile_d; uint64_t offset, swizzled; };
struct Texture {
    uint32_t id = 1;
    uint64_t gpu = 0, guest_size = 0, gpu_gen = 10, written_back_hash = 0;
    uint32_t nvn_format = 0;
    int bpb = 4;
    Nvn d{1024};
    struct { uint64_t layer_size = 0; } L;
};
@RENDERER@
@TEXTURE@
// ---- the cases: a linear texture of four pages, 1 KB rows, its texels 0xAB in the staging buffer ----
constexpr uint64_t kFirst = 8;   // (its first guest page)
std::vector<uint8_t> staging(4 * 4096, 0xAB);
void reset(uint8_t fill = 0x11) {
    std::memset(memory, fill, sizeof memory);
    std::memset(a64_dirty, 0, sizeof a64_dirty);
    std::memset(gens, 0, sizeof gens);
    std::memset(asks, 0, sizeof asks);
    captures.clear(), captures_taking = 0, on_ask = nullptr;
    @RESET@
}
Texture texture(uint64_t at = kFirst * 4096) {
    Texture t;
    t.gpu = kGpu + at, t.guest_size = 4 * 4096, t.L.layer_size = t.guest_size;
    return t;
}
bool write_back(Texture& t, bool eviction, bool only_untouched = false) {
    Flush f{&t, t.gpu, t.gpu + t.guest_size};
    f.parts.push_back({0, 0, 0, t.guest_size, LevelGeo{256, 16, 1, 256, 16, 1, 0, 0, 0, t.guest_size}});
    f.total = t.guest_size, f.map = staging.data(), f.ok = true, f.only_untouched = only_untouched;
    @FINISH@
}
bool all(uint64_t at, uint64_t n, uint8_t v) {
    for (uint64_t i = 0; i < n; i++)
        if (memory[at + i] != v) return false;
    return true;
}
bool page_is(int i, uint8_t v) { return all((kFirst + i) * 4096, 4096, v); }
'''

CASES = r'''
int main() {
    Texture t = texture();
    // nothing written since: the texels, and nothing beside them
    reset();
    write_back(t, true);
    for (int i = 0; i < 4; i++) CHECK(page_is(i, 0xAB));
    CHECK(page_is(-1, 0x11) && page_is(4, 0x11));
    // a page the game has written, its mark set and no stamp yet: kept by an eviction, and by a read
    for (bool eviction : {true, false}) {
        reset();
        a64_dirty[kFirst + 1] = 1;
        write_back(t, eviction);
        CHECK(page_is(0, 0xAB) && page_is(1, 0x11) && page_is(2, 0xAB));
        // the same for one the rewind has seen and the renderer not (HOS_MARK_SEEN: after a go back)
        reset();
        a64_dirty[kFirst + 2] = HOS_MARK_SEEN;
        write_back(t, eviction);
        CHECK(page_is(2, 0x11) && page_is(1, 0xAB));
    }
    // a page stamped after the texture's last drawing
    reset();
    gens[kFirst + 3] = 11;
    write_back(t, true);
    CHECK(page_is(3, 0x11) && page_is(2, 0xAB));
    @FIXED_CASES@
    std::puts("PASS: a texture's write-back leaves what the game has written since");
}
'''

FIXED_CASES = r'''
    // the mark taken by a capture's scan: the capture not queued, queued, and being taken (no stamp in any of them)
    for (int where = 0; where < 3; where++) {
        reset();
        if (where == 0) scanned_unqueued.emplace_back(1, std::vector<uint32_t>{kFirst + 2});
        else if (where == 1) captures.push_back(std::make_unique<Capture>(Capture{{kFirst + 2}}));
        else captures_taking = 1;
        write_back(t, true);
        CHECK(page_is(2, 0x11));
        if (where < 2) CHECK(page_is(1, 0xAB));
    }
    // a store between the read and the write of a page, its mark not there yet: the swap fails, the game's bytes stay
    reset();
    on_ask = [](uint64_t page, int call) {
        if (page == kFirst + 1 && call == 0) std::memset(memory + page * 4096, 0x77, 4096);
        return -1;
    };
    write_back(t, true);
    CHECK(page_is(1, 0x77) && page_is(0, 0xAB) && page_is(2, 0xAB));
    // a store of what was there already, seen in the second look: the texels come out again
    reset();
    on_ask = [](uint64_t page, int call) { return page == kFirst + 1 && call == 1 ? 1 : -1; };
    write_back(t, true);
    CHECK(page_is(1, 0x11) && page_is(2, 0xAB));
    // a mark that may be older than the drawing (the renderer's own write) keeps a page from an eviction, not from a read,
    // unless it was found after the drawing
    reset();
    a64_dirty[kFirst] = HOS_MARK_OLDER;
    write_back(t, true);
    CHECK(page_is(0, 0x11));
    reset();
    a64_dirty[kFirst] = HOS_MARK_OLDER;
    write_back(t, false);
    CHECK(page_is(0, 0xAB));
    reset();
    older_found.push_back({kFirst, 11});
    write_back(t, false);
    CHECK(page_is(0, 0x11) && page_is(1, 0xAB));
    // two textures on a page, written back in one pass: the first's mark does not keep the second out
    reset();
    {
        Texture a = texture(), b = texture(kFirst * 4096 + 2048);
        WrittenBack back;
        uint64_t kept = 0;
        std::vector<uint8_t> was(2048, 0x11), to(2048, 0xAB);
        memory_publish(a.gpu, was.data(), to.data(), 2048, 10, 0, UINT64_MAX, false, kept, back);
        memory_publish(b.gpu, was.data(), to.data(), 2048, 10, 0, UINT64_MAX, false, kept, back);
        CHECK(!kept && all(kFirst * 4096, 4096, 0xAB) && !a64_dirty[kFirst]);
    }
    CHECK(a64_dirty[kFirst] == HOS_MARK_OLDER);   // (marked when the pass's WrittenBack goes)
    // (the drawn write-back, only into untouched memory) zeros take the texels; a marked page leaves all of it
    reset(0);
    CHECK(write_back(t, false, true) && page_is(0, 0xAB) && page_is(3, 0xAB));
    CHECK(a64_dirty[kFirst + 3] == HOS_MARK_OLDER);
    reset(0);
    a64_dirty[kFirst + 2] = 1;
    CHECK(!write_back(t, false, true) && page_is(0, 0) && page_is(2, 0));
'''


def cut(root, path):
    return (root / path).read_text(encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cxx', default='g++')
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    root = args.root.resolve()
    mem, tex = cut(root, 'gpu/vk/vk_memory.cpp'), cut(root, 'gpu/vk/vk_texture.cpp')
    fixed = 'enum class FlushFor' in tex
    host = cut(root, 'host/rx_backend.c')
    hostfns = renderer = ''
    reset = ''
    drawn = '#include "%s"' % (root / 'gpu/vk/drawn_writeback.h').as_posix()
    if fixed:
        internal = cut(root, 'gpu/vk/vk_internal.h')
        hostfns = '\n'.join(block(host, m) for m in ('static int host_page_written(uint64_t page) {',
                                                     'static void host_mark_older(const void *p) {'))
        renderer = '\n'.join([
            '#include "%s"' % (root / 'gpu/vk/guarded_write.h').as_posix(),
            between(internal, 'using GuestRanges', 'bool memory_publish('),
            between(mem, 'std::mutex scanned_mu;', '// (longshot; collect_mu) The ranges the last capture scanned'),
            'std::vector<std::pair<uint32_t, uint64_t>> older_found;',
            block(mem, 'template <class F> void pages_unstamped('),
            block(mem, 'template <class F> bool guest_chunks('),
            block(mem, 'bool memory_publish('),
            block(mem, 'bool memory_marked('),
            block(mem, 'WrittenBack::~WrittenBack() {')])
        reset = 'scanned_unqueued.clear(), older_found.clear();'
        finish = 'WrittenBack back;\n    return flush_finish(f, true, eviction ? FlushFor::Eviction : FlushFor::Read, back);'
        kinds = 'enum class FlushFor { Eviction, Read };'
    else:
        hostfns = ('static int host_page_written(uint64_t page) { return a64_dirty[page] ? 1 : 0; }\n'
                   'static void host_mark_older(const void*) {}')
        finish = '(void)eviction;\n    return flush_finish(f, true);'
        kinds = ''
    texture = '\n'.join([kinds, block(tex, 'struct Flush {') + ';', block(tex, 'bool guest_swap('), block(tex, 'bool flush_finish(')])
    source = PRELUDE + CASES.replace('@FIXED_CASES@', FIXED_CASES if fixed else '')
    for key, value in (('@HOSTFNS@', hostfns), ('@DRAWN@', drawn), ('@RENDERER@', renderer), ('@TEXTURE@', texture),
                       ('@RESET@', reset), ('@FINISH@', finish)):
        source = source.replace(key, value)
    with tempfile.TemporaryDirectory() as d:
        src, exe = Path(d) / 'texture_guest.cpp', Path(d) / 'texture_guest.exe'
        src.write_text(source, encoding='utf-8')
        subprocess.run([args.cxx, '-std=c++20', '-O1', '-w', '-mcx16', '-o', str(exe), str(src)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == '__main__':
    main()
