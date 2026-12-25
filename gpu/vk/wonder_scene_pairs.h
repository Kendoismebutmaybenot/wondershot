// Track the depth-writing attachments of one Wonder frame. An intermediate target
// or an unrelated texture eviction must not discard the scene's camera. The caller
// keys identities by texture instance (not merely its address) and checks their lifetime
// before use; the global destruction generation is not itself an attachment identity.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

namespace mkwvk::wonder_fsr {
template<class Identity, class State, std::size_t Capacity=16>
class ScenePairs {
    static_assert(Capacity > 0);
public:
    struct Entry {
        Identity color{}, depth{};
        State state{};
        uint64_t generation=0, ordinal=0;
    };

    // Call only for depth-writing draws within the actual frame. Only new texture
    // pairs consume slots; the most recent writer determines the pair for a color.
    State* write(uint64_t frame, const Identity& color, const Identity& depth, uint64_t generation) {
        if (!started || frame > frame_no) {
            started=true; frame_no=frame; count=0; writes=0; overflow=false;
        }
        if (frame != frame_no || overflow) return nullptr;
        for (std::size_t i=0; i<count; ++i) {
            auto& e=entries[i];
            if (e.color==color && e.depth==depth) {
                e.generation=generation; e.ordinal=++writes;
                return &e.state;
            }
        }
        if (count==Capacity) {
            overflow=true;
            return nullptr;
        }
        auto& e=entries[count++];
        e=Entry{color,depth,State{},generation,++writes};
        return &e.state;
    }

    // No fallback to an earlier depth writer merely because it has a usable camera.
    // If the latest writer lacks a verified camera, the projection is unavailable.
    const Entry* latest(uint64_t frame,const Identity& color) const {
        if (!started || frame!=frame_no || overflow) return nullptr;
        const Entry* result=nullptr;
        for (std::size_t i=0; i<count; ++i) {
            const auto& e=entries[i];
            if (e.color==color && (!result || e.ordinal>result->ordinal))
                result=&e;
        }
        return result;
    }

private:
    std::array<Entry, Capacity> entries{};
    uint64_t frame_no=0, writes=0;
    std::size_t count=0;
    bool started=false, overflow=false;
};
} // namespace mkwvk::wonder_fsr
