#include "gpu/vk/wonder_motion_target.h"
#include <cassert>
#include <vector>

namespace {
struct Image { int id = 0, width = 0, usage = 0; };
constexpr int color = 1, transfer = 2;
struct Fixture {
    mkwvk::wonder_shape::MotionTargets policy;
    Image live;
    std::vector<int> tried, retired;
    bool reject_color = false, reject_base = false;
    int next = 100;
    bool prepare(bool want, int width, int extra) {
        auto flags = [extra](bool overlay) { return extra | (overlay ? color : 0); };
        return policy.prepare(want, live,
            [&](const Image& i, bool ov) { return i.id && i.width == width && !(flags(ov) & ~i.usage); },
            [&](Image& made, bool ov) {
                assert(made.id == 0);
                tried.push_back(flags(ov));
                if (ov ? reject_color : reject_base) return false;
                made = {next++, width, flags(ov)};
                return true;
            },
            [&](Image& old) {
                if (old.id) {
                    assert(live.id && live.id != old.id);
                    retired.push_back(old.id);
                }
            });
    }
};
}

int main() {
    Fixture ok;
    assert(ok.prepare(true, 320, transfer) && ok.policy.supported());
    const int first = ok.live.id;
    assert(ok.prepare(true, 320, 0) && ok.live.id == first && ok.tried.size() == 1);
    assert(ok.prepare(true, 640, 0) && ok.live.id != first && ok.retired == std::vector<int>{first});

    Fixture fallback;
    fallback.live = {77, 320, transfer};
    fallback.reject_color = true;
    assert(fallback.prepare(true, 320, transfer) && fallback.live.id == 77);
    assert(!fallback.policy.supported() && fallback.tried == std::vector<int>{color | transfer});
    assert(fallback.prepare(true, 320, 0) && fallback.tried.size() == 1 && fallback.retired.empty());
    assert(fallback.prepare(true, 640, transfer) && fallback.live.id != 77);
    assert(fallback.tried.back() == transfer && fallback.retired == std::vector<int>{77});

    Fixture initial;
    initial.reject_color = true;
    assert(initial.prepare(true, 640, 0));
    assert((initial.tried == std::vector<int>{color, 0}) && initial.live.id && !initial.policy.supported());
    const int old = initial.live.id;
    assert(initial.prepare(true, 640, transfer) && initial.live.id != old && initial.live.usage == transfer);
    assert(initial.retired == std::vector<int>{old});

    Fixture fail;
    fail.live = {45, 320, 0};
    fail.reject_color = fail.reject_base = true;
    assert(!fail.prepare(true, 640, transfer) && fail.live.id == 45 && fail.retired.empty());
    assert((fail.tried == std::vector<int>{color | transfer, transfer}));
    assert(!fail.prepare(true, 640, transfer) && fail.tried.back() == transfer);
    assert(fail.live.width == 320 && fail.retired.empty());  // Caller gets false, never a stale target.

    Fixture off;
    assert(off.prepare(false, 320, transfer) && off.policy.supported());
    assert(off.tried == std::vector<int>{transfer} && off.retired.empty());
}
