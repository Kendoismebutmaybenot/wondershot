// Wonder's object motion: which draws are captured, and which of a frame's meshes are the same as the frame before's.
// No Vulkan and no guest memory here (tests/wonder_motion_test.cpp).
//
// Where a vertex ends up is not worked out by the renderer: the game's own vertex program writes it (rt_patch::patch_places),
// this frame and the frame before. Weights, bones, batches and programs that move vertices themselves are so all the same.
#pragma once
#include <array>
#include <cmath>
#include <cstdint>
#include <map>
#include <tuple>
#include <vector>

namespace mkwvk::wonder_motion {
/// What makes two draws of two frames one mesh of one object. Every field must agree: a model swapped by a power-up has other
/// indices or vertices, a respawned actor another token or another block of memory.
struct Key {
    uint64_t program = 0, indices = 0, vertices = 0, extra = 0;   // (extra: a batch's records)
    uint32_t count = 0, token = 0;
    int32_t base = 0;
    bool operator<(const Key& b) const {
        return std::tie(program, indices, vertices, extra, count, token, base) <
               std::tie(b.program, b.indices, b.vertices, b.extra, b.count, b.token, b.base);
    }
};
/// A capture of one frame: where its vertices' places are, and where the object stood
struct Capture {
    uint32_t at = 0, vertices = 0, first = 0;   // (its places' first vec4; how many; the lowest vertex its indices name)
    float place[3]{};
    bool placed = false;                        // (place is known)
};
enum class Refusal : uint8_t { none, unseen, twice, shape, jumped };
/// Further than this between two frames is a warp, a respawn or a reused block: image motion, never a vector across the screen
constexpr float kJump = 4.0f;

inline Refusal compare(const Capture& now, const Capture& before) {
    if (now.vertices != before.vertices || now.first != before.first) return Refusal::shape;
    if (now.placed != before.placed) return Refusal::shape;
    if (now.placed) {
        float d = 0;
        for (int i = 0; i < 3; i++) d += (now.place[i] - before.place[i]) * (now.place[i] - before.place[i]);
        if (!(d <= kJump * kJump)) return Refusal::jumped;   // (a NaN refuses too)
    }
    return Refusal::none;
}

/// This frame's captures and the frame before's. A gap of a frame or a new generation (the game threw textures away: a scene
/// change, a course loading) forgets what was.
template <class Item> struct Tracker {
    struct Held { Item item; bool twice = false; };
    std::map<Key, Held> now, before;
    uint64_t frame = ~uint64_t(0), generation = 0;
    bool history = false;   // (before is the frame before this one, of the same generation)

    void begin(uint64_t f, uint64_t g) {
        if (f == frame && g == generation) return;
        history = f == frame + 1 && g == generation;
        if (history) before.swap(now);
        else before.clear();
        now.clear(), frame = f, generation = g;
    }
    /// false: the key was there already this frame. Both are then left out, this frame and the next
    bool add(const Key& k, const Item& item) {
        auto [it, fresh] = now.try_emplace(k, Held{item, false});
        if (!fresh) it->second.twice = true;
        return fresh;
    }
    template <class Cmp> const Held* pair(const Key& k, const Held& h, Refusal& why, Cmp&& cmp) const {
        why = Refusal::twice;
        if (h.twice) return nullptr;
        const auto it = before.find(k);
        why = Refusal::unseen;
        if (!history || it == before.end()) return nullptr;
        why = Refusal::twice;
        if (it->second.twice) return nullptr;
        why = cmp(h.item, it->second.item);
        return why == Refusal::none ? &it->second : nullptr;
    }
    void forget() { now.clear(), before.clear(), history = false, frame = ~uint64_t(0); }
};

/// Whether a mesh the game draws rigidly has moved lately: the scenery that stands still is the camera's motion alone, and is
/// not captured. A first sight is not a move.
struct Movement {
    static constexpr uint64_t kLately = 30;   // (frames a mesh stays captured after it last moved)
    struct Seen { uint64_t pose, moved, seen; };
    std::map<Key, Seen> known;
    uint64_t swept = 0;
    bool moved(const Key& k, uint64_t pose, uint64_t frame) {
        if (frame >= swept + 600) {   // (what is gone is forgotten)
            for (auto it = known.begin(); it != known.end();) it = it->second.seen + 600 < frame ? known.erase(it) : std::next(it);
            swept = frame;
        }
        auto [it, fresh] = known.try_emplace(k, Seen{pose, 0, frame});
        Seen& s = it->second;
        if (!fresh && s.pose != pose) s.pose = pose, s.moved = frame + 1;
        s.seen = frame;
        return s.moved && frame + 1 - s.moved <= kLately;
    }
    void forget() { known.clear(); }
};

/// What a draw must be for its motion to be captured: a solid, indexed draw of triangles that writes the scene's depth
struct Facts {
    bool scene_target = false;   // (the scene's colour and depth, D24S8 or, on AMD, D32S8, one sample, unblended, depth tested)
    bool depth_write = false, triangles = false, indexed = false, indirect = false, mesh = false, fallback = false;
    uint32_t instances = 1, count = 0, index_type = 0;   // (index_type: NVN's, 1 16-bit, 2 32-bit)
};
constexpr uint32_t kMostIndices = 1u << 17;
inline bool eligible(const Facts& f) {
    return f.scene_target && f.depth_write && f.triangles && f.indexed && !f.indirect && !f.mesh && !f.fallback && f.instances <= 1 &&
           f.count >= 3 && f.count <= kMostIndices && f.index_type >= 1 && f.index_type <= 2;
}
/// Who stores a draw's places. The ray tracer may already have swapped the draw's program: its "bent" copy (a mesh the game's
/// program moves itself, a face among them) stores them for it too and is used; its lit copy does not, and the draw is left
/// out. No copy of a copy is asked for: a copy has no code to patch, and the draw would lose its motion with ray tracing on
enum class Places : uint8_t { none, ray_tracer, own };
inline Places places_from(bool rt_program, bool rt_bent) { return rt_bent ? Places::ray_tracer : rt_program ? Places::none : Places::own; }
/// The lowest and highest vertex a draw's indices name. false: too many apart for one capture
inline bool span(const uint8_t* raw, uint32_t count, uint32_t size, uint32_t most, uint32_t& lo, uint32_t& vertices) {
    if (!raw || !count || (size != 2 && size != 4)) return false;
    uint32_t a = ~0u, b = 0;
    for (uint32_t i = 0; i < count; i++) {
        const uint8_t* p = raw + (size_t)i * size;
        uint32_t v = (uint32_t)p[0] | (uint32_t)p[1] << 8;
        if (size == 4) v |= (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
        a = v < a ? v : a, b = v > b ? v : b;
    }
    if (b - a >= most) return false;
    lo = a, vertices = b - a + 1;
    return true;
}
} // namespace mkwvk::wonder_motion
