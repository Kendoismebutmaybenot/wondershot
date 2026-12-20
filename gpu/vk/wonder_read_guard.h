#pragma once
#include <cstddef>
#include <cstdint>
namespace mkwvk::wonder_read {
// Only direct native guest addresses have been validated for these Wonder programs.
// Virtual aliases, absurd sizes and overflow are never read speculatively.
struct Range { uint64_t gpu, bytes; };
inline bool valid(Range r) {
    constexpr uint64_t end = 1ull << 40;
    return r.gpu && r.gpu < end && r.bytes && r.bytes <= (256u << 10) && r.bytes <= end-r.gpu;
}
template<class Map,class Beyond> bool covered_cpu_only(const Map& imports,Range r,Beyond beyond) {
    if (!valid(r)) return false;
    const uint64_t hi=r.gpu+r.bytes;
    bool covered=false;
    // Inspect all overlapping imports: a read-only child can alias storage written via a parent.
    for (auto it=imports.lower_bound(hi); it!=imports.begin();) {
        const auto& p=(--it)->second;
        if (p.hi<=r.gpu) { if (beyond(p.lo,r.gpu)) break; continue; }
        if (p.gpu_only || p.gpu_written || p.direct_write_epoch || p.inherit_pending || p.inherit_lost) return false;
        covered |= p.lo<=r.gpu && p.hi>=hi;
    }
    return covered; // no import, partial coverage, or ambiguous inheritance: use image motion
}
} // namespace mkwvk::wonder_read

namespace mkwvk { bool wonder_motion_cpu_sources(const wonder_read::Range*,std::size_t); }
