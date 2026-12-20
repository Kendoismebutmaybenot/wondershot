// Optional graphics writes to the Wonder temporal targets must never be required for DLSS.
#pragma once
#include <atomic>
#include <utility>

namespace mkwvk::wonder_shape {
class MotionTargets {
public:
    bool supported() const { return supported_.load(std::memory_order_relaxed); }

    // Match includes the requested extent, format, and all required usage (including prewarm transfer).
    // Create starts with an empty candidate and owns cleanup of any partial failure. Only a successful
    // replacement can retire the old image; Vulkan callers defer that retirement past in-flight commands.
    template<class Image, class Match, class Create, class Retire>
    bool prepare(bool want_overlay, Image& live, Match matches, Create create, Retire retire) {
        auto attempt = [&](bool with_overlay) {
            if (matches(live, with_overlay)) return true;
            Image made{};
            if (!create(made, with_overlay)) return false;
            std::swap(live, made);
            retire(made);
            return true;
        };
        if (want_overlay && supported()) {
            if (attempt(true)) return true;
            // Optional usage may not work with the requested storage format/extent on this device.
            // Do not reallocate again every frame or record a graphics pass into a baseline target.
            supported_.store(false, std::memory_order_relaxed);
        }
        return attempt(false);
    }
private:
    std::atomic<bool> supported_{true};
};

inline MotionTargets& targets() { static MotionTargets state; return state; }
} // namespace mkwvk::wonder_shape
