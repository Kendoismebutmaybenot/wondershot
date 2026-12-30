#include "gpu/vk/wonder_motion.h"
#include <cassert>
#include <cstdio>
#include <limits>
using namespace mkwvk::wonder_motion;

static Capture at(float x, uint32_t vertices = 100, uint32_t first = 0) {
    Capture c;
    c.vertices = vertices, c.first = first, c.place[0] = x, c.placed = true;
    return c;
}
static const auto same = [](const Capture& a, const Capture& b) { return compare(a, b); };

int main() {
    Tracker<Capture> t;
    const Key mario{1, 0x1000, 0x2000, 0, 300, 7, 0}, goomba{1, 0x3000, 0x4000, 0, 90, 8, 0}, twin{1, 0x3000, 0x4000, 0, 90, 9, 0};
    Refusal why;
    const auto pair = [&](const Key& k) { return t.pair(k, t.now.at(k), why, same); };

    // spawn: a first sight has no vector
    t.begin(10, 1), t.add(mario, at(0));
    assert(!pair(mario) && why == Refusal::unseen);
    // the next frame pairs, several identical enemies each with their own token
    t.begin(11, 1), t.add(mario, at(0.3f)), t.add(goomba, at(5)), t.add(twin, at(6));
    assert(pair(mario) && why == Refusal::none);
    assert(!pair(goomba) && why == Refusal::unseen);
    t.begin(12, 1), t.add(goomba, at(5.1f)), t.add(twin, at(6.1f));
    assert(pair(goomba) && pair(twin) && pair(goomba)->item.place[0] == 5);
    // a gap (death, warp, loading) forgets
    t.begin(14, 1), t.add(goomba, at(5.2f));
    assert(!pair(goomba) && why == Refusal::unseen);
    // a new generation (textures thrown away: a scene change) forgets
    t.begin(15, 2), t.add(goomba, at(5.3f));
    assert(!pair(goomba) && why == Refusal::unseen);
    // one key twice in a frame (online ghosts, a second drawing): neither frame trusts it
    t.begin(16, 2), t.add(goomba, at(5.3f)), t.add(goomba, at(9));
    assert(!pair(goomba) && why == Refusal::twice);
    t.begin(17, 2), t.add(goomba, at(5.3f));
    assert(!pair(goomba) && why == Refusal::twice);
    // warp or respawn with the same memory and token: too far for one frame
    t.begin(18, 2), t.add(goomba, at(20));
    assert(!pair(goomba) && why == Refusal::jumped);
    // a limb's or a run's ordinary step, and a turn by any angle, pair
    t.begin(19, 2), t.add(goomba, at(21.9f));
    assert(pair(goomba));
    // power-up model swap: other vertex range or other indices
    t.begin(20, 2), t.add(goomba, at(21.9f, 200));
    assert(!pair(goomba) && why == Refusal::shape);
    t.begin(21, 2), t.add(goomba, at(std::numeric_limits<float>::quiet_NaN(), 200));
    assert(!pair(goomba) && why == Refusal::jumped);
    t.forget(), t.begin(22, 2), t.add(goomba, at(1));
    assert(!pair(goomba));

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
                       +[](Facts& x) { x.triangles = false; }, +[](Facts& x) { x.indexed = false; }, +[](Facts& x) { x.indirect = true; },
                       +[](Facts& x) { x.mesh = true; }, +[](Facts& x) { x.fallback = true; }, +[](Facts& x) { x.instances = 2; },
                       +[](Facts& x) { x.count = kMostIndices + 3; }, +[](Facts& x) { x.index_type = 0; }}) {
        Facts g = f;
        spoil(g);
        assert(!eligible(g));
    }

    // with ray tracing on, a mesh the tracer's copy bends keeps its motion: its capture is used, no copy of the copy
    assert(places_from(false, false) == Places::own && places_from(true, true) == Places::ray_tracer &&
           places_from(true, false) == Places::none);

    // the vertices a draw's indices name, 16 and 32 bit
    const uint8_t two[] = {5, 0, 3, 0, 9, 0}, four[] = {0, 1, 0, 0, 2, 1, 0, 0};
    uint32_t lo, n;
    assert(span(two, 3, 2, 65535, lo, n) && lo == 3 && n == 7);
    assert(span(four, 2, 4, 65535, lo, n) && lo == 256 && n == 3);
    assert(!span(two, 3, 2, 6, lo, n) && !span(two, 3, 1, 100, lo, n) && !span(two, 0, 2, 100, lo, n));
    std::puts("PASS: Wonder object motion: pairing and its refusals, movement, which draws, index spans");
}
