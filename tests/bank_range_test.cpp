// uniform_range's c2 bank reuse (vk_draw.cpp), with the renderer's real BankCache, reuse checks and driver_bank_fill, cut by
// tests/test_bank_range.py (Longshot #3875). A narrower read whose bytes match confirms only those bytes: a wider read after it
// must compare again, or a texture rebound past the narrow range comes back stale.
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>

namespace {
using VkBuffer = unsigned;
constexpr VkBuffer VK_NULL_HANDLE = 0;
struct Program;
#include "bank_cache.inc"

constexpr int kNvnStages = 8;
struct nvn_p_bind_buf { uint64_t addr, size; };
struct NvnState {
    uint64_t tex[kNvnStages][128]{}, img[kNvnStages][32]{}, samp[kNvnStages][128]{};
    uint64_t tex_gen[kNvnStages]{}, ssbo_gen[kNvnStages]{}, bind_gen{};
    uint32_t grid[3]{};
};
#include "bank_texture_fill.inc"
    (void)entry;
}

struct Stage { int nvn_stage; };
struct Range { VkBuffer buf; uint64_t at, size; };
struct Recording { VkBuffer stream = 1; uint8_t mapped[256]{}; uint64_t used = 0; };
int desc_reuse_level() { return 1; }
bool env_on(const char*) { return false; }
uint32_t driver_bank_word(const NvnState&, int, int, uint32_t) { return 0; }
#define FINE_N(...) ((void)0)
#define logf(...) ((void)0)
Range range(Recording* cur, BankCache& c, const NvnState& s, uint32_t n) {
    constexpr uint32_t index = 2, align = 16;
    const Stage st{0};
    const Range bi{};
    auto stream_alloc = [&](uint32_t len, uint32_t) {
        const auto at = cur->used;
        if (at + len > sizeof(cur->mapped)) return UINT64_MAX;
        cur->used += len;
        return at;
    };
    (void)align;
#include "bank_cache_range.inc"
}
#undef logf
#undef FINE_N

int failures = 0;
void expect(bool ok, const char* what) {
    if (!ok) std::printf("FAIL: %s\n", what), failures++;
}
}   // namespace

int main() {
    {   // wide read, rebind a slot outside the narrow range, narrow read, wide read again
        NvnState s;
        Recording rec;
        BankCache cache;
        cache.at = UINT64_MAX;
        s.tex[0][2] = 17;   // (slot 2's handle is at byte 48)
        const auto old = range(&rec, cache, s, 64);
        expect(old.size == 64, "the first read is 64 bytes");
        s.tex[0][2] = 41;
        s.tex_gen[0] = ++s.bind_gen;
        const auto prefix = range(&rec, cache, s, 48);
        expect(prefix.at == old.at && prefix.size == 48, "the narrow read's matching prefix reuses the upload");
        ++s.bind_gen;   // (another program, still the same stage's texture bindings)
        const auto longer = range(&rec, cache, s, 64);
        uint32_t handle = 0;
        std::memcpy(&handle, rec.mapped + longer.at + 48, sizeof handle);
        expect(longer.size == 64 && handle == 41, "the wider range returned a stale texture handle");
        expect(range(&rec, cache, s, 64).at == longer.at, "the fresh wide upload is reused while nothing changes");
    }
    {   // a slot outside both reads changes: the wider read compares and keeps the identical upload
        NvnState s;
        Recording rec;
        BankCache cache;
        cache.at = UINT64_MAX;
        s.tex[0][2] = 17;
        const auto old = range(&rec, cache, s, 64);
        s.tex[0][4] = 41;   // (slot 4 is at byte 64)
        s.tex_gen[0] = ++s.bind_gen;
        expect(range(&rec, cache, s, 48).at == old.at, "the narrow read reuses");
        ++s.bind_gen;
        const auto wider = range(&rec, cache, s, 64);
        expect(wider.size == 64 && wider.at == old.at && rec.used == 64, "the wider read uploaded identical bytes again");
    }
    if (failures) return std::printf("%d checks failed\n", failures), 1;
    std::puts("bank range: ok");
    return 0;
}
