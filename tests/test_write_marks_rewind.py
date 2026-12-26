"""The soft write watch's marks between the renderer and the rewind (host/rx_backend.c, host/wonder_rewind.c; Longshot #4499,
commit 36be0a4c, adds the renderer's "may be older" mark and announces long host writes and thread stacks).

A mark is 1 (a store), HOS_MARK_SEEN (the rewind has kept the page, the renderer has not looked) or HOS_MARK_OLDER beside one (the
renderer's own write). The collection, the rewind's written() and unmark(), hos_mark_seen and the two mark functions the renderer
calls are taken from the source as they are. Then, by the source's text: every host write that can be longer than a page is
announced before its first byte (hos_writing), and a stack is marked when the game hands it over and when a go back puts it back.

python -I -B tests/test_write_marks_rewind.py [--cxx g++]
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))   # (tests/srccut.py: python -I leaves this folder off the path)
from srccut import block   # noqa: E402

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]

FIXTURE = r'''
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#define CHECK(ok) do { if (!(ok)) { std::fprintf(stderr, "failed line %d: %s\n", __LINE__, #ok); std::exit(1); } } while (0)
#define A64_WRITE_TRACK 1
#define HOS_MARKS_VECTOR 0
constexpr uint64_t kPages = 1024;
#define A64_DIRTY_PAGES kPages
#define HOS_GUEST_SPACE (kPages * 4096)
uint8_t memory[kPages * 4096];
#define A64_MEM memory
enum { HOS_MARK_SEEN = 2 };
enum { HOS_MARK_OLDER = 4 };
uint8_t a64_dirty[kPages], hos_rewind_marks[kPages];
int hos_rewind_on = 1;
void hos_rewind_marks_lock(int) {}
int hos_ab_value(const char*, int v) { return v; }
uint64_t hos_guest_size() { return sizeof memory; }
bool gpu = true;
static int gpu_page(uint64_t) { return gpu; }
@SOURCE@
static int64_t collect(uint32_t** pages) {
    static const uint64_t all[1][2] = {{0, kPages * 4096}};
    return collect_in(all, 1, pages);
}
static void reset() { std::memset(a64_dirty, 0, sizeof a64_dirty), std::memset(hos_rewind_marks, 0, sizeof hos_rewind_marks); }
int main() {
    uint32_t* p;
    // a store's mark: the renderer takes it as one, and the rewind hears of it
    reset();
    a64_dirty[3] = 1;
    CHECK(written(3) && host_page_written(3) == 1);
    CHECK(collect(&p) == 1 && p[0] == 3 && hos_rewind_marks[3] == 1 && written(3));
    // the renderer's own write: the rewind keeps the page all the same, the renderer is told it may be older
    reset();
    host_mark_older(memory + 4 * 4096);
    CHECK(a64_dirty[4] == HOS_MARK_OLDER && written(4) && host_page_written(4) == 2);
    CHECK(collect(&p) == 1 && p[0] == (4u | 1u << 31) && hos_rewind_marks[4] == 1);
    // the rewind has seen it: not written to the rewind again, a store's to the renderer
    reset();
    a64_dirty[5] = 1;
    unmark(5);
    CHECK(a64_dirty[5] == HOS_MARK_SEEN && !written(5) && host_page_written(5) == 1);
    CHECK(collect(&p) == 1 && p[0] == 5 && !hos_rewind_marks[5]);
    // ... and the renderer's own write on a page seen is the rewind's to keep again
    reset();
    a64_dirty[6] = HOS_MARK_SEEN;
    host_mark_older(memory + 6 * 4096);
    CHECK(written(6) && host_page_written(6) == 3);
    CHECK(collect(&p) == 1 && p[0] == 6 && hos_rewind_marks[6] == 1);
    // a stack handed over: the renderer's mark alone, and never over a store's
    reset();
    a64_dirty[8] = 1;
    hos_mark_seen(memory + 7 * 4096 + 100, 2 * 4096);
    CHECK(a64_dirty[7] == HOS_MARK_SEEN && a64_dirty[8] == 1 && a64_dirty[9] == HOS_MARK_SEEN && !a64_dirty[10]);
    CHECK(!written(7) && written(8) && !written(9) && host_page_written(7) == 1);
    CHECK(collect(&p) == 3 && !hos_rewind_marks[7] && hos_rewind_marks[8] && !hos_rewind_marks[9]);
    CHECK(host_page_written(kPages) == -1);
    std::puts("PASS: the write marks between the renderer and the rewind");
}
'''

# (file, the line that announces, the write it stands before)
ANNOUNCED = [
    ("host/hos.h", "hos_writing(p, (size_t)n);\n    memset(", None),
    ("host/hos.h", "hos_writing(p, (size_t)n);\n    memcpy(", None),
    ("host/hos_mem.c", "hos_writing(GP(a), size);\n    memset(GP(a), 0, size);", None),
    ("host/hos_mem.c", "hos_writing(GP(HOS_HEAP_BASE + size), hos_heap_size - size);\n        memset(", None),
    ("host/hos_mem.c", "hos_writing(GP(a), n);\n        memset(GP(a), 0, n);", None),
    ("host/hos_mem.c", "hos_writing(GP(runs[i][0]), runs[i][1] - runs[i][0]);\n            memset(", None),
    ("host/hos_zstd.c", "hos_writing(GP(dst), room);\n    const size_t r =", None),
    ("host/nn_fs.c", "hos_writing(GP(buf), (size_t)size);\n    if (fh->morph) {", None),
    ("host/nn_libc.c", "hos_writing(d, (size_t)n);\n    memmove(d, s, (size_t)n);", None),
    ("host/nn_libc.c", "hos_writing(d, (size_t)n);\n        memset(", None),
    ("host/nn_libc.c", "hos_writing(d + at, (size_t)k);\n        memset(d + at, v, (size_t)k);", None),
    ("host/nn_video.c", "hos_writing(to, need);\n            memcpy(", None),
    ("host/nvn_native.c", "hos_writing(d, (size_t)k);\n        memcpy(d, s, k);", None),
    ("host/nvn_native.c", "if (data) hos_writing(data, (size_t)extent);\n        rx_nvn_read_texels(", None),
    ("host/hos_thread.c", "    stack_given(stack, stack_size);\n", None),
    ("host/hos_thread.c", "    stack_given(f->stack, f->size);\n", None),
    ("host/hos_thread.c", "stack_given(k->th[i].ctx.x[31], k->th[i].stack_size);", None),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cxx', default='g++')
    args = parser.parse_args()
    read = lambda path: (ROOT / path).read_text(encoding='utf-8')
    host, rewind = read('host/rx_backend.c'), read('host/wonder_rewind.c')
    source = '\n'.join([
        block(host, 'static inline int marks_clear_256(const uint8_t *m) {'),
        block(host, 'static int64_t collect_in(').replace('malloc(cap * sizeof *out)', '(uint32_t*)malloc(cap * sizeof *out)')
            .replace('realloc(out,', '(uint32_t*)realloc(out,'),
        block(host, 'static int host_page_written(uint64_t page) {'),
        block(host, 'static void host_mark_older(const void *p) {'),
        block(rewind, 'static int written(uint64_t q) {'),
        block(rewind, 'static void unmark(uint32_t p) {'),
        block(host, 'void hos_mark_seen(const void *p, size_t n) {')])
    with tempfile.TemporaryDirectory() as d:
        src, exe = Path(d) / 'marks.cpp', Path(d) / 'marks.exe'
        src.write_text(FIXTURE.replace('@SOURCE@', source), encoding='utf-8')
        subprocess.run([args.cxx, '-std=c++20', '-O1', '-w', '-o', str(exe), str(src)], check=True)
        subprocess.run([str(exe)], check=True)
    missing = [(path, text) for path, text, _ in ANNOUNCED if text not in read(path)]
    for path, text in missing:
        print("not announced: %s: %r" % (path, text))
    if missing:
        raise SystemExit(1)
    print("PASS: %d long writes and stacks announced" % len(ANNOUNCED))


if __name__ == '__main__':
    main()
