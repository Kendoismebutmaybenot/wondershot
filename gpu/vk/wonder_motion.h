// Wonder's object motion: which draws are captured, and which of a frame's meshes are the same as the frame before's.
// No Vulkan and no guest memory here (tests/wonder_motion_test.cpp).
//
// Where a vertex ends up is not worked out by the renderer: the game's own vertex program writes it (rt_patch::patch_places),
// this frame and the frame before. Weights, bones, batches and programs that move vertices themselves are so all the same.
#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <map>
#include <tuple>
#include <unordered_map>
#include <vector>

namespace mkwvk::wonder_motion {
/// What makes two draws of two frames one mesh of one object. The span of vertices it names and the count of indices are
/// free to change from frame to frame (the places are matched by their guest vertex number). A batch has no token of its
/// own: its records buffer is shared and alternates between frames, so it is told apart by its mesh and nearest place.
struct Key {
    uint64_t program = 0, indices = 0, vertices = 0;
    uint32_t token = 0;
    int32_t base = 0;
    bool operator<(const Key& b) const {
        return std::tie(program, indices, vertices, token, base) <
               std::tie(b.program, b.indices, b.vertices, b.token, b.base);
    }
};
/// A capture of one frame: where its vertices' places are, and where the object stood
struct Capture {
    uint32_t at = 0, vertices = 0, first = 0;   // (its places' first vec4; vertices an instance; the lowest vertex its indices name)
    uint32_t instances = 1, stride = 0;         // (instances drawn; vec4s an instance: vertices + its poison slot)
    int32_t instance_base = 0;                  // (base instance the draw named: gl_InstanceIndex starts here)
    float place[3]{};
    bool placed = false;                        // (place is known)
};
enum class Refusal : uint8_t { none, unseen, twice, shape, jumped };
/// Further than this between two frames is a warp, a respawn or a reused block: image motion, never a vector across the screen
constexpr float kJump = 4.0f;

inline Refusal compare(const Capture& now, const Capture& before) {
    if (now.placed != before.placed) return Refusal::shape;
    if (now.placed) {
        float d = 0;
        for (int i = 0; i < 3; i++) d += (now.place[i] - before.place[i]) * (now.place[i] - before.place[i]);
        if (!(d <= kJump * kJump)) return Refusal::jumped;   // (a NaN refuses too)
    }
    return Refusal::none;
}

/// Whether a draw writes the scene's depth or a known layer of the same camera: the map's player layer is another target
/// of the same size and view-projection as the scene's draws. A mirror, portrait or second view has another camera (or
/// size), and is left to the camera's motion.
struct LayerTarget {
    uint64_t depth = 0;
    uint32_t width = 0, height = 0;
    uint64_t camera = 0;
};
inline bool same_scene_layer(const LayerTarget& t, uint64_t scene_depth, uint32_t w, uint32_t h, uint64_t scene_camera,
                             bool have_scene_camera) {
    if (t.depth == scene_depth) return true;
    return have_scene_camera && scene_camera && t.camera && t.camera == scene_camera && t.width == w && t.height == h;
}

/// This frame's captures and the frame before's. A gap of a frame or a new generation (the game threw textures away: a scene
/// change, a course loading) forgets what was. Two objects can share one mesh (two players of one character): same key
/// and token (part of Key), distinct captures, paired one to one only by a clearly unique nearest place.
template <class Item> struct Tracker {
    struct Held { Item item; };
    struct Match { const Item* before = nullptr; Refusal why = Refusal::unseen; };
    std::map<Key, std::vector<Held>> now, before;
    uint64_t frame = ~uint64_t(0), generation = 0;
    bool history = false;   // (before is the frame before this one, of the same generation)

    void begin(uint64_t f, uint64_t g) {
        if (f == frame && g == generation) return;
        history = f == frame + 1 && g == generation;
        if (history) before.swap(now);
        else before.clear();
        now.clear(), frame = f, generation = g;
    }
    bool add(const Key& k, const Item& item) {
        auto& v = now[k];
        const bool fresh = v.empty();
        v.push_back(Held{item});
        return fresh;
    }
    /// One match a now item of k. cost(a, b): nearest place distance (plus small shape-identity penalties).
    /// Duplicates of one key pair only by a clearly unique nearest candidate: the second compatible one must be at least
    /// twice as far, and no two now items may share the same best. Otherwise they are refused (twice), as before.
    template <class Cmp, class Cost>
    std::vector<Match> match(const Key& k, Cmp&& cmp, Cost&& cost) const {
        const auto ni = now.find(k);
        if (ni == now.end()) return {};
        const auto& ns = ni->second;
        std::vector<Match> out(ns.size());
        const auto bi = before.find(k);
        if (!history || bi == before.end()) {
            for (auto& m : out) m.why = Refusal::unseen;
            return out;
        }
        const auto& bs = bi->second;
        struct Edge { float cost; size_t b; };
        std::vector<std::vector<Edge>> edges(ns.size());
        std::vector<Refusal> bad(ns.size(), Refusal::unseen);
        for (size_t i = 0; i < ns.size(); i++) {
            for (size_t j = 0; j < bs.size(); j++) {
                const Refusal why = cmp(ns[i].item, bs[j].item);
                if (why == Refusal::none) {
                    const float d = cost(ns[i].item, bs[j].item);
                    if (d == d) edges[i].push_back({d, j});
                } else if (why != Refusal::unseen && bad[i] == Refusal::unseen) {
                    bad[i] = why;
                }
                if (bad[i] == Refusal::none) bad[i] = Refusal::unseen;
            }
            std::sort(edges[i].begin(), edges[i].end(), [](const Edge& a, const Edge& b) {
                return a.cost != b.cost ? a.cost < b.cost : a.b < b.b;
            });
        }
        std::vector<size_t> best(ns.size(), ~size_t(0));
        std::vector<Refusal> why(ns.size(), Refusal::none);
        for (size_t i = 0; i < ns.size(); i++) {
            if (edges[i].empty()) { why[i] = bad[i] != Refusal::unseen ? bad[i] : Refusal::unseen; continue; }
            if (edges[i].size() >= 2) {
                const float a = edges[i][0].cost, b = edges[i][1].cost;
                // (at least twice as far; zero distances must not tie either)
                if (!(b >= 2.0f * a) || !(b > a + 1e-6f)) { why[i] = Refusal::twice; continue; }
            }
            best[i] = edges[i][0].b;
        }
        // (one earlier capture cannot be paired with two now; both are refused rather than guessing)
        for (size_t i = 0; i < ns.size(); i++) {
            if (best[i] == ~size_t(0)) continue;
            for (size_t j = i + 1; j < ns.size(); j++)
                if (best[j] == best[i]) {
                    why[i] = why[j] = Refusal::twice;
                    best[i] = best[j] = ~size_t(0);
                }
        }
        for (size_t i = 0; i < ns.size(); i++) {
            if (best[i] != ~size_t(0)) out[i] = {&bs[best[i]].item, Refusal::none};
            else out[i].why = why[i] != Refusal::none ? why[i] : Refusal::twice;
        }
        return out;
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

/// A batch is one mesh of many small pieces (a course's ground is one: a square a tile), and each vertex names its piece's
/// record. The game lists the records anew as the view moves, so that a tile's number changes when a column leaves the
/// picture: a piece is found again by what its record says, never by its number.
struct Record { float v[8]; };   // (place, draw order, picture, layer, two more)
static_assert(sizeof(Record) == 32);
struct Pieces { uint32_t each = 0, first = 0, count = 0; };   // (vertices a piece, its first record, pieces; each 0: none known)
constexpr uint32_t kMostPieces = 2048, kNoPiece = ~0u;
/// The pieces of a run of vertices. names and places: three floats a vertex, a stride apart. false: not the same shape again
/// and again with the records counted up, and then no vertex of one piece stands for the same corner of another
inline bool pieces_of(const uint8_t* names, size_t name_step, const uint8_t* places, size_t place_step, uint32_t vertices, Pieces& out) {
    const auto name = [&](uint32_t v) { float z; return std::memcpy(&z, names + v * name_step + 8, 4), z; };
    out = {};
    if (!vertices) return false;
    const float from = name(0);
    if (!(from >= 0 && from < (float)kMostPieces) || from != std::floor(from)) return false;
    uint32_t each = 1;
    while (each < vertices && name(each) == from) each++;
    if (vertices % each || vertices / each > kMostPieces) return false;
    for (uint32_t v = 0; v < vertices; v++)
        if (name(v) != from + (float)(v / each) || std::memcmp(places + v * place_step, places + v % each * place_step, 12)) return false;
    out = {each, (uint32_t)from, vertices / each};
    return true;
}
/// Which piece of the frame before each piece is (kNoPiece: new). One that stands still on its layer has the same record; one
/// that moves has the nearest of its picture and layer, closer than half a tile. true: every piece kept its number
inline bool link_pieces(const Record* now, uint32_t n, const Record* before, uint32_t m, std::vector<uint32_t>& out) {
    out.resize(n);
    for (uint32_t i = 0; i < n; i++) out[i] = i;
    if (n <= m && !std::memcmp(now, before, n * sizeof(Record))) return true;
    // (all but the draw order, which counts for the depth alone)
    const auto same = [](const Record& a, const Record& b) { return !std::memcmp(a.v, b.v, 12) && !std::memcmp(a.v + 4, b.v + 4, 16); };
    const auto hash = [](const Record& r) {
        uint64_t h = 0x9e3779b97f4a7c15ull;
        for (int k : {0, 1, 2, 4, 5}) {
            uint32_t w;
            std::memcpy(&w, &r.v[k], 4), h = (h ^ w) * 0xff51afd7ed558ccdull, h ^= h >> 32;
        }
        return h;
    };
    static thread_local std::unordered_multimap<uint64_t, uint32_t> at;
    static thread_local std::vector<uint8_t> taken;
    at.clear(), taken.assign(m, 0);
    for (uint32_t j = 0; j < m; j++) at.emplace(hash(before[j]), j);
    uint32_t left = 0;
    for (uint32_t i = 0; i < n; i++) {
        out[i] = kNoPiece;
        if (i < m && same(now[i], before[i])) out[i] = i;
        const auto [a, b] = at.equal_range(hash(now[i]));
        for (auto it = a; it != b && out[i] == kNoPiece; ++it)   // (two in one place came from one place: either will do)
            if (same(now[i], before[it->second])) out[i] = it->second;
        if (out[i] != kNoPiece) taken[out[i]] = 1;
        else left++;
    }
    if (left && left <= 256)
        for (uint32_t i = 0; i < n; i++) {
            if (out[i] != kNoPiece) continue;
            float best = 0.25f;   // (half a tile, squared)
            for (uint32_t j = 0; j < m; j++) {
                if (taken[j] || std::memcmp(now[i].v + 4, before[j].v + 4, 16)) continue;
                float d = 0;
                for (int k = 0; k < 3; k++) d += (now[i].v[k] - before[j].v[k]) * (now[i].v[k] - before[j].v[k]);
                if (d < best) best = d, out[i] = j;
            }
            if (out[i] != kNoPiece) taken[out[i]] = 1;
        }
    bool kept = true;
    for (uint32_t i = 0; i < n; i++) kept &= out[i] == i;
    return kept;
}

/// What a draw must be for its motion to be captured: a solid draw of triangles that writes the scene's depth. Its vertices
/// may be indexed or not, its triangles a list, strip or fan. Several instances are an effect's squares (puffs, sparks), listed
/// anew every frame with nothing to know one by: they keep the camera's motion.
struct Facts {
    bool scene_target = false;   // (the scene's colour and depth, D24S8 or, on AMD, D32S8, one sample, unblended, depth tested)
    bool depth_write = false, triangles = false, indexed = false, indirect = false, mesh = false, fallback = false;
    uint32_t instances = 1, count = 0, index_type = 0;   // (index_type: NVN's, 0 8-bit, 1 16-bit, 2 32-bit)
};
constexpr uint32_t kMostIndices = 1u << 17;
inline bool eligible(const Facts& f) {
    return f.scene_target && f.depth_write && f.triangles && !f.indirect && !f.mesh && !f.fallback &&
           f.instances == 1 && f.count >= 3 && f.count <= kMostIndices &&
           (!f.indexed || f.index_type <= 2);
}
/// Who stores a draw's places. The ray tracer may already have swapped the draw's program: its "bent" copy (a mesh the game's
/// program moves itself, a face among them) stores them for it too and is used; its lit copy does not, and the draw is left
/// out. No copy of a copy is asked for: a copy has no code to patch, and the draw would lose its motion with ray tracing on
enum class Places : uint8_t { none, ray_tracer, own };
inline Places places_from(bool rt_program, bool rt_bent) { return rt_bent ? Places::ray_tracer : rt_program ? Places::none : Places::own; }
/// The lowest and highest vertex a draw's indices name. false: too many apart for one capture
inline bool span(const uint8_t* raw, uint32_t count, uint32_t size, uint32_t most, uint32_t& lo, uint32_t& vertices) {
    if (!raw || !count || (size != 1 && size != 2 && size != 4)) return false;
    uint32_t a = ~0u, b = 0;
    for (uint32_t i = 0; i < count; i++) {
        const uint8_t* p = raw + (size_t)i * size;
        uint32_t v = p[0];
        if (size == 2) v |= (uint32_t)p[1] << 8;
        if (size == 4) v |= (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
        a = v < a ? v : a, b = v > b ? v : b;
    }
    if (b - a >= most) return false;
    lo = a, vertices = b - a + 1;
    return true;
}
/// One indirect draw record as Vulkan reads it (indexed has five words, non-indexed four). false: an empty or absurd draw
struct Indirect { uint32_t count = 0, instances = 1, first = 0, base_instance = 0; int32_t base = 0; };
inline bool indirect_frame(const uint32_t* w, bool indexed, Indirect& out) {
    if (!w) return false;
    out = {};
    out.count = w[0], out.instances = w[1];
    if (indexed) {
        out.first = w[2], out.base = (int32_t)w[3], out.base_instance = w[4];
    } else {
        out.first = w[2], out.base_instance = w[3];
    }
    return out.instances >= 1 && out.count <= kMostIndices * 16u;
}
} // namespace mkwvk::wonder_motion
