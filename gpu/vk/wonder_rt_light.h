// Which of the game's light an object of the ray traced scene stands in, and which material a piece of it has
// (docs/dev/reference/wonder-ray-tracing.md). The game lights its scene in groups, terrain, characters, objects and backdrops,
// each with a sun colour and an irradiance cube of its own. No Vulkan here: tests/test_wonder_rt_light.py.
#pragma once
#include <algorithm>
#include <cstdint>
#include <vector>

namespace mkwvk::rt_light {
/// What stands for all that is not known better: the frame's first. Never its last: that changes as things scroll out of view
template <class P> struct FirstOf {
    uint64_t frame = ~0ull;
    P value{};
    void note(uint64_t now, const P& p) {
        if (frame != now) frame = now, value = p;
    }
};

/// The frame's irradiance cubes, each once. The first is what an object takes whose own has no room or is not there any more
constexpr uint32_t kNone = ~0u;
template <class View, uint32_t kMost> struct Cubes {
    View views[kMost]{};
    uint32_t n = 0;
    template <class Usable> uint32_t of(View v, Usable&& usable) {
        if (v == View{}) return n ? 0 : kNone;
        for (uint32_t i = 0; i < n; i++)
            if (views[i] == v) return i;
        if (n == kMost || !usable()) return n ? 0 : kNone;
        views[n] = v;
        return n++;
    }
};

/// What is known of the pieces of one index buffer. The game culls its terrain by drawing each piece with another range as the
/// camera pans: a range never seen before is the piece it lies over, not whichever piece of the terrain was drawn last
template <class T> struct Pieces {
    struct Piece { uint64_t first, end; T of; };
    std::vector<Piece> pieces;
    void put(uint64_t first, uint64_t end, const T& of) {
        const auto over = [&](const Piece& p) { return p.first < end && first < p.end; };
        const auto at = std::find_if(pieces.begin(), pieces.end(), over);
        if (at == pieces.end()) {
            if (pieces.size() >= 256) pieces.clear();
            pieces.push_back({first, end, of});
            return;
        }
        *at = {first, end, of};
        pieces.erase(std::remove_if(at + 1, pieces.end(), over), pieces.end());
    }
    const T* find(uint64_t first, uint64_t end) const {
        const Piece* best = nullptr;
        uint64_t most = 0;
        for (const Piece& p : pieces) {
            const uint64_t a = std::max(p.first, first), b = std::min(p.end, end);
            if (b > a && b - a > most) most = b - a, best = &p;
        }
        return best ? &best->of : nullptr;
    }
};
}   // namespace mkwvk::rt_light
