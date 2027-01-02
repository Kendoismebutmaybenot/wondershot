#include "gpu/vk/wonder_motion.h"
#include <cassert>
#include <cstdio>
#include <limits>
using namespace mkwvk::wonder_motion;

static Capture at(float x, uint32_t vertices = 100, uint32_t first = 0, uint32_t instances = 1, int32_t instance_base = 0) {
    Capture c;
    c.vertices = vertices, c.first = first, c.instances = instances, c.instance_base = instance_base;
    c.stride = vertices + 1;
    c.place[0] = x, c.placed = true;
    return c;
}
static const auto same = [](const Capture& a, const Capture& b) { return compare(a, b); };
static const auto zero = [](const Capture&, const Capture&) { return 0.0f; };
static const auto nearness = [](const Capture& a, const Capture& b) {
    float d = 0;
    for (int i = 0; i < 3; i++) {
        const float e = a.place[i] - b.place[i];
        d += e * e;
    }
    return std::sqrt(d);
};

/// A course's ground as the game lists it: the tiles the picture holds, row by row, four vertices each (seen in the game: a
/// column left the picture every ten frames of a run, and then no tile kept its number)
static std::vector<Record> ground(int from, int to, int rows = 11, float layer = 2) {
    std::vector<Record> r;
    for (int y = 0; y < rows; y++)
        for (int x = from; x < to; x++) r.push_back({{x + .5f, y - 4.5f, 0, -918, (float)(x * 7 % 5), layer, 1, 1}});
    return r;
}
static void batches() {
    std::vector<uint32_t> link;
    const auto now = ground(1, 36), before = ground(0, 35);
    const auto run = [&](const std::vector<Record>& a, const std::vector<Record>& b) {
        return link_pieces(a.data(), (uint32_t)a.size(), b.data(), (uint32_t)b.size(), link);
    };
    // the view stands still: nothing to look up
    assert(run(before, before) && link[7] == 7);
    // it moved a tile on: each tile is the same tile, not the one that had its number; the new column has no frame before
    assert(!run(now, before));
    for (size_t i = 0; i < now.size(); i++) {
        if (now[i].v[0] > 35) assert(link[i] == kNoPiece);
        else assert(link[i] != i && !std::memcmp(&now[i], &before[link[i]], sizeof(Record)));
    }
    // a column less, as many as before, a layer's draw order changed, back again
    auto fewer = ground(1, 35);
    for (auto& r : fewer) r.v[3] = -900;
    assert(!run(fewer, before));
    for (size_t i = 0; i < fewer.size(); i++) assert(link[i] == i + i / 34 + 1);
    // the same place on another layer is another tile
    assert(!run(ground(0, 35, 11, 3), before) && link[0] == kNoPiece && link[40] == kNoPiece);
    // a lift of three tiles goes up a little while the view moves on: still itself; a jump of a tile is not followed
    auto lift = now, was = before;
    for (int k = 0; k < 3; k++) lift.push_back({{50.f + k, 3.1f, 0, 0, 9, 2, 1, 1}}), was.push_back({{50.f + k, 3.0f, 0, 0, 9, 2, 1, 1}});
    assert(!run(lift, was));
    for (size_t k = 0; k < 3; k++) assert(link[now.size() + k] == before.size() + k);
    for (int k = 0; k < 3; k++) lift[now.size() + k].v[1] = 4.f;
    assert(!run(lift, was) && link[now.size()] == kNoPiece);
    // two in one place: its own number when that is the same one, else either
    std::vector<Record> two = {before[3], before[3], before[4]}, twins = {before[4], before[3], before[3]};
    assert(!run(two, {before[3], before[3], before[9]}) && link[0] == 0 && link[1] == 1 && link[2] == kNoPiece);
    assert(!run(two, twins) && link[0] && link[1] == 1 && link[2] == 0);
    assert(!run(now, {}) && link[0] == kNoPiece);

    // the pieces of a batch's vertices: three floats a corner, the piece's number where a normal's z would be
    std::vector<float> names, places;
    for (int p = 0; p < 6; p++)
        for (int c = 0; c < 4; c++) names.insert(names.end(), {0, 0, 605.f + p}), places.insert(places.end(), {(float)(c & 1), (float)(c >> 1), 0});
    const auto pieces = [&](uint32_t vertices, Pieces& out) {
        return pieces_of((const uint8_t*)names.data(), 12, (const uint8_t*)places.data(), 12, vertices, out);
    };
    Pieces p;
    assert(pieces(24, p) && p.each == 4 && p.first == 605 && p.count == 6);
    assert(pieces(4, p) && p.each == 4 && p.count == 1);
    assert(!pieces(22, p) && !p.each && !pieces(0, p));
    places[12 * 3] = 9;   // (a piece of another shape)
    assert(!pieces(24, p));
    places[12 * 3] = 0, names[12 * 3 + 2] = 700;
    assert(!pieces(24, p));
    names[12 * 3 + 2] = std::numeric_limits<float>::quiet_NaN();
    assert(!pieces(24, p));
    names[2] = -1;
    assert(!pieces(24, p));
}

int main() {
    batches();
    Tracker<Capture> t;
    const Key mario{1, 0x1000, 0x2000, 7, 0}, goomba{1, 0x3000, 0x4000, 8, 0}, twin{1, 0x3000, 0x4000, 9, 0};

    // spawn: a first sight has no vector
    t.begin(10, 1), t.add(mario, at(0));
    assert(!t.match(mario, same, zero)[0].before && t.match(mario, same, zero)[0].why == Refusal::unseen);
    // the next frame pairs, several identical enemies each with their own token
    t.begin(11, 1), t.add(mario, at(0.3f)), t.add(goomba, at(5)), t.add(twin, at(6));
    assert(t.match(mario, same, zero)[0].before);
    assert(!t.match(goomba, same, zero)[0].before && t.match(goomba, same, zero)[0].why == Refusal::unseen);
    t.begin(12, 1), t.add(goomba, at(5.1f)), t.add(twin, at(6.1f));
    assert(t.match(goomba, same, zero)[0].before && t.match(twin, same, zero)[0].before);
    assert(t.match(goomba, same, zero)[0].before->place[0] == 5);
    // a gap (death, warp, loading) forgets
    t.begin(14, 1), t.add(goomba, at(5.2f));
    assert(!t.match(goomba, same, zero)[0].before && t.match(goomba, same, zero)[0].why == Refusal::unseen);
    // a new generation (textures thrown away: a scene change) forgets
    t.begin(15, 2), t.add(goomba, at(5.3f));
    assert(!t.match(goomba, same, zero)[0].before && t.match(goomba, same, zero)[0].why == Refusal::unseen);
    // two players sharing one mesh: same key, paired one to one by the nearer place
    t.begin(16, 2), t.add(goomba, at(1)), t.add(goomba, at(3));
    t.begin(17, 2), t.add(goomba, at(1.1f)), t.add(goomba, at(2.9f));
    {
        const auto m = t.match(goomba, same, nearness);
        assert(m.size() == 2 && m[0].before && m[1].before);
        assert(m[0].before->place[0] == 1 && m[1].before->place[0] == 3);
    }
    // a third copy with only two before it: two pair, one is refused rather than reusing a capture
    t.begin(18, 2), t.add(goomba, at(1.0f)), t.add(goomba, at(3.0f)), t.add(goomba, at(2.0f));
    {
        const auto m = t.match(goomba, same, nearness);
        int drawn = 0, refused = 0;
        for (const auto& x : m) {
            assert(x.before || x.why != Refusal::none);
            if (x.before) drawn++;
            else if (x.why == Refusal::twice) refused++;
        }
        assert(drawn == 2 && refused == 1);
    }
    // crossing same-mesh objects: the nearest candidate is not clearly unique (second less than twice as far), so
    // neither is paired rather than crossing their vectors
    t.begin(180, 2), t.add(goomba, at(0.0f)), t.add(goomba, at(3.0f));
    t.begin(181, 2), t.add(goomba, at(1.4f)), t.add(goomba, at(1.6f));
    {
        const auto m = t.match(goomba, same, nearness);
        assert(m.size() == 2 && !m[0].before && !m[1].before);
        assert(m[0].why == Refusal::twice && m[1].why == Refusal::twice);
    }
    // far enough apart, the nearest is clearly unique (second more than twice as far): both pair to their own
    t.begin(182, 2), t.add(goomba, at(0.0f)), t.add(goomba, at(3.0f));
    t.begin(183, 2), t.add(goomba, at(0.2f)), t.add(goomba, at(2.8f));
    {
        const auto m = t.match(goomba, same, nearness);
        assert(m.size() == 2 && m[0].before && m[1].before);
        assert(m[0].before->place[0] == 0.0f && m[1].before->place[0] == 3.0f);
    }
    // two now copies claiming one earlier capture: both refused (no reusing a capture and no guessing)
    t.begin(184, 2), t.add(goomba, at(5.0f));
    t.begin(185, 2), t.add(goomba, at(5.1f)), t.add(goomba, at(5.2f));
    {
        const auto m = t.match(goomba, same, nearness);
        assert(m.size() == 2 && !m[0].before && !m[1].before);
        assert(m[0].why == Refusal::twice && m[1].why == Refusal::twice);
    }
    // a token decides first: the same mesh at the same place with another object token never pairs
    t.begin(186, 2), t.add(goomba, at(7.0f));
    t.begin(187, 2), t.add(twin, at(7.0f));
    assert(!t.match(twin, same, nearness)[0].before && t.match(twin, same, nearness)[0].why == Refusal::unseen);
    // warp or respawn with the same memory and token: too far for one frame
    t.begin(19, 2), t.add(twin, at(20));
    assert(!t.match(twin, same, zero)[0].before && t.match(twin, same, zero)[0].why == Refusal::unseen);
    t.begin(20, 2), t.add(twin, at(200));
    t.begin(21, 2), t.add(twin, at(24.5f));
    assert(!t.match(twin, same, zero)[0].before && t.match(twin, same, zero)[0].why == Refusal::jumped);
    // a limb's or a run's ordinary step, and a turn by any angle, pair
    t.begin(22, 2), t.add(twin, at(260.0f));
    t.begin(23, 2), t.add(twin, at(261.0f));
    assert(t.match(twin, same, zero)[0].before);
    // a changed vertex count or span of the same mesh is still the same mesh (the shader maps by vertex number)
    t.begin(24, 2), t.add(twin, at(261.5f, 200, 4, 3, 2));
    {
        const auto mm = t.match(twin, same, zero);
        assert(mm.size() == 1 && mm[0].before && mm[0].before->vertices == 100 && mm[0].before->instances == 1);
    }
    t.begin(25, 2), t.add(twin, at(261.6f));
    t.begin(26, 2), t.add(twin, at(std::numeric_limits<float>::quiet_NaN()));
    assert(!t.match(twin, same, zero)[0].before && t.match(twin, same, zero)[0].why == Refusal::jumped);
    // a matrix that stops being placed is another shape
    t.begin(27, 2), t.add(twin, at(261.7f));
    t.begin(28, 2), t.add(twin, Capture{});
    assert(!t.match(twin, same, zero)[0].before && t.match(twin, same, zero)[0].why == Refusal::shape);
    t.forget(), t.begin(29, 2), t.add(twin, at(1));
    assert(!t.match(twin, same, zero)[0].before);

    // scenery at rest is left to the camera's motion; a move captures it for a while
    Movement m;
    assert(!m.moved(mario, 1, 1) && !m.moved(mario, 1, 2));
    assert(m.moved(mario, 2, 3) && m.moved(mario, 2, 4));
    assert(m.moved(mario, 2, 2 + Movement::kLately) && !m.moved(mario, 2, 4 + Movement::kLately));
    assert(!m.moved(goomba, 5, 100) && m.known.size() == 2);
    assert(!m.moved(goomba, 5, 2000) && m.known.size() == 1);   // (what is gone is let go)

    // which draws: the depth format is the caller's scene_target (D24S8, or D32S8 on AMD)
    Facts f{true, true, true, true, false, false, false, 1, 3000, 1};
    assert(eligible(f));
    for (auto spoil : {+[](Facts& x) { x.scene_target = false; }, +[](Facts& x) { x.depth_write = false; },
                       +[](Facts& x) { x.triangles = false; }, +[](Facts& x) { x.indirect = true; },
                       +[](Facts& x) { x.mesh = true; }, +[](Facts& x) { x.fallback = true; }, +[](Facts& x) { x.instances = 0; },
                       +[](Facts& x) { x.instances = 2; }, +[](Facts& x) { x.count = kMostIndices + 3; },
                       +[](Facts& x) { x.index_type = 3; }}) {
        Facts g = f;
        spoil(g);
        assert(!eligible(g));
    }
    // non-indexed strips/fans and instanced draws are taken; 8-bit indices are legal
    for (auto allow : {+[](Facts& x) { x.indexed = false; x.index_type = 0; },
                       +[](Facts& x) { x.index_type = 0; }, +[](Facts& x) { x.index_type = 2; }}) {
        Facts g = f;
        allow(g);
        assert(eligible(g));
    }

    // with ray tracing on, a mesh the tracer's copy bends keeps its motion: its capture is used, no copy of the copy
    assert(places_from(false, false) == Places::own && places_from(true, true) == Places::ray_tracer &&
           places_from(true, false) == Places::none);

    // which targets take part: the scene's own depth, or another target of the same size and camera (the map's player
    // layer); a mirror or second view (another camera, or another size) does not
    assert(same_scene_layer({100, 2560, 1440, 77}, 100, 2560, 1440, 0, false));
    assert(same_scene_layer({200, 2560, 1440, 77}, 100, 2560, 1440, 77, true));
    assert(!same_scene_layer({200, 2560, 1440, 78}, 100, 2560, 1440, 77, true));
    assert(!same_scene_layer({200, 1280, 720, 77}, 100, 2560, 1440, 77, true));
    assert(!same_scene_layer({200, 2560, 1440, 77}, 100, 2560, 1440, 77, false));
    assert(!same_scene_layer({200, 2560, 1440, 0}, 100, 2560, 1440, 0, true));

    // the vertices a draw's indices name, 8, 16 and 32 bit
    const uint8_t two[] = {5, 0, 3, 0, 9, 0}, four[] = {0, 1, 0, 0, 2, 1, 0, 0}, one[] = {2, 255};
    uint32_t lo, n;
    assert(span(two, 3, 2, 65535, lo, n) && lo == 3 && n == 7);
    assert(span(four, 2, 4, 65535, lo, n) && lo == 256 && n == 3);
    assert(span(one, 2, 1, 65535, lo, n) && lo == 2 && n == 254);
    assert(!span(two, 3, 2, 6, lo, n) && !span(two, 0, 2, 100, lo, n) && !span(two, 3, 3, 100, lo, n));

    // an indirect draw's record: indexed five words, non-indexed four
    const uint32_t ri[] = {108, 3, 5, 0xfffffffcu, 2}, rn[] = {4, 124, 6, 7};
    Indirect in{};
    assert(indirect_frame(ri, true, in) && in.count == 108 && in.instances == 3 && in.first == 5 && in.base == -4 && in.base_instance == 2);
    assert(indirect_frame(rn, false, in) && in.count == 4 && in.instances == 124 && in.first == 6 && in.base == 0 && in.base_instance == 7);
    assert(!indirect_frame(nullptr, true, in));
    const uint32_t bad[] = {4, 0, 0, 0, 0};
    assert(!indirect_frame(bad, true, in));
    std::puts("PASS: Wonder object motion: pairing and its refusals, duplicates, movement, which draws, index spans, indirect records");
}
