// tests/test_gpu_write_history_overlap.py compiles and runs this: gpu/vk/gpu_write_history.h on its own.
// A GPU write must be found by a read that overlaps any part of it, also past shorter writes that start later (upstream
// Longshot #3679 lost such a write in its B-tree; this history is a std::map of disjoint spans, split by publish()).
#include <cstdio>
#include <cstdlib>
#include <vector>
#include "../gpu/vk/gpu_write_history.h"

#define CHECK(x) do { if (!(x)) { std::printf("FAIL: line %d: %s\n", __LINE__, #x); std::exit(1); } } while (0)

int main() {
    {
        mkwvk::GpuWriteHistory h;
        h.record(0x1000, 0x9000, 1);   // the long one first
        for (uint64_t a = 0x1100; a < 0x3000; a += 0x200) h.record(a, a + 0x100, 2);   // shorter ones inside it, later
        h.complete(2);
        CHECK(h.newest(0x8000, 0x8100) == 1);   // past every short write: only the long one reaches it
        CHECK(h.newest(0x0f00, 0x1001) == 1);
        CHECK(h.newest(0x1100, 0x1101) == 2);
        CHECK(h.newest(0x9000, 0x9100) == 0);
    }
    {   // a short earlier write, then a longer one over it
        mkwvk::GpuWriteHistory h;
        h.record(0x2000, 0x2100, 1);
        h.record(0x1000, 0x4000, 2);
        h.complete(2);
        CHECK(h.newest(0x2000, 0x2100) == 2 && h.newest(0x3f00, 0x5000) == 2);
    }
    {   // a drawn image: a write that starts before it and ends inside it
        mkwvk::GpuWriteHistory h;
        h.watch(7, 0x20000, 0x30000);
        h.drew(7, 0x20000, 0x30000, 1);
        h.record(0x1000, 0x20100, 2);
        h.complete(2);
        CHECK(h.newest(0x20000, 0x30000, 7) == 2);
    }
    // random writes against a byte per address
    std::srand(1);
    mkwvk::GpuWriteHistory h;
    std::vector<uint64_t> byte(4096);
    for (uint64_t v = 1; v <= 3000; v++) {
        const uint64_t lo = std::rand() % 4000, hi = lo + 1 + std::rand() % (std::rand() % 8 ? 16 : 600);
        const uint64_t end = hi < 4096 ? hi : 4096;
        h.record(lo, end, v);
        h.complete(v);
        for (uint64_t a = lo; a < end; a++) byte[a] = v;
        const uint64_t q = std::rand() % 4000, r = q + 1 + std::rand() % 90;
        uint64_t want = 0;
        for (uint64_t a = q; a < r && a < 4096; a++) want = byte[a] > want ? byte[a] : want;
        CHECK(h.newest(q, r) == want);
    }
    std::puts("PASS: every overlapping GPU write is found");
}
