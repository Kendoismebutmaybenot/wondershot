#ifndef WONDERSHOT_GPU_VK_PART_FEEDBACK_H
#define WONDERSHOT_GPU_VK_PART_FEEDBACK_H
// (Longshot #3903, adapted) A submission's later parts sized by the GPU work still outstanding (RX_VK_PART_ADAPTIVE=feedback).
// Wondershot ends a submission's first part at RX_VK_PART_FIRST (32) draws and every later one at RX_VK_PART_MIN (120), with
// RX_VK_PART_MAX (512) as the ceiling: that stays the default. With feedback, from a recording's third part on, the recordings
// submitted and not yet done choose 120, 240 or 512: a GPU with little queued gets small parts sooner, one with a backlog gets
// fewer, larger submits. Pure C++ with standard headers alone: tests/test_part_feedback.py compiles it.
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>

namespace mkwvk::part_feedback {

/// RX_VK_PART_ADAPTIVE: "5" or "feedback" (trimmed, any case) -> 5; unset, blank or anything else -> 0 (the fixed thresholds)
inline int parse_mode(const char* s) noexcept {
    if (!s) return 0;
    size_t lo = 0, hi = std::strlen(s);
    const auto space = [](char c) { return c == ' ' || c == '\t' || c == '\r' || c == '\n' || c == '\v' || c == '\f'; };
    while (lo < hi && space(s[lo])) ++lo;
    while (hi > lo && space(s[hi - 1])) --hi;
    const auto is = [&](const char* lit) {
        const size_t n = std::strlen(lit);
        if (hi - lo != n) return false;
        for (size_t i = 0; i < n; i++) {
            char c = s[lo + i];
            if (c >= 'A' && c <= 'Z') c = (char)(c + ('a' - 'A'));
            if (c != lit[i]) return false;
        }
        return true;
    };
    return is("5") || is("feedback") ? 5 : 0;
}

/// The draws a part is long at feedback level 1, 2 or 3: RX_VK_PART_MIN, twice it, RX_VK_PART_MAX (Longshot's ramp's steps)
inline int64_t threshold(int level, int64_t min, int64_t max) noexcept {
    if (level <= 1) return std::min(min, max);
    if (level == 2) return std::min<int64_t>(max, min > max / 2 ? max : min * 2);
    return max;
}

/// One choice per recording, from its third part on (parts: the parts it has ended so far, 2 or more). The caller samples only
/// once the part has enough work to end. A recording can complete during the sample, so a counter ahead of the last reported
/// submit reads as an empty queue. read(sent, done) false (no timeline, a refused submit, a failed query): level 2, the
/// conservative middle
struct PartFeedback {
    uint64_t last_part = 0;
    int level = 1;

    template <class Read>
    int choose(uint64_t part, int parts, Read read) {
        if (parts < 2) return parts;
        if (part == last_part) return level;
        const int prior = parts == 2 || last_part + 1 != part ? 1 : level;
        last_part = part;
        uint64_t sent = 0, done = 0;
        if (!read(sent, done)) return level = std::min(parts, 2);
        const uint64_t pending = sent > done ? sent - done : 0;
        // Grow at 3 and 5 outstanding recordings. Shrink below 2 and 4.
        if (pending < 2 || (pending == 2 && prior == 1)) return level = 1;
        if (pending < 4 || (pending == 4 && prior <= 2)) return level = 2;
        return level = std::min(parts, 3);
    }
};

}  // namespace mkwvk::part_feedback

#endif
