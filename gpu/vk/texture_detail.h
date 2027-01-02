// Which of a stage's textures choose their mip from the screen's own derivatives (tests/test_wonder_texture_detail.py).
//
// Drawn with fewer pixels, such a lookup lands on a softer mip than the output's size would have: an upscaler is then given
// less texture detail than the picture it makes has room for. A sampler LOD bias puts that back. But a sampler's bias is
// added to *every* lookup made through it, the ones that name their mip too (a reflection's blur, a shadow's, a table kept in
// mips), and those do not depend on how many pixels are drawn: biased, the light and colours change. So the bias is for the
// textures here alone, by what the stage's SPIR-V does with each.
#pragma once
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <unordered_map>

namespace texture_detail {
constexpr uint32_t kBindings = 256;
struct Bindings {
    std::array<uint64_t, kBindings / 64> bits{};
    bool has(uint32_t b) const { return b < kBindings && (bits[b / 64] >> (b % 64) & 1); }
    bool any() const {
        for (uint64_t w : bits)
            if (w) return true;
        return false;
    }
};

/// The bindings every lookup of which takes its mip from derivatives: implicit ones, and explicit ones with gradients. One
/// lookup with a mip of its own, or a depth comparison, takes the binding out. Nothing for a module that is cut short.
inline Bindings by_derivatives(const uint32_t* words, size_t count) {
    Bindings found, out;
    if (count < 5 || words[0] != 0x07230203u) return {};
    std::unordered_map<uint32_t, uint32_t> binding;   // (an id to the binding it was made from)
    const auto from = [&](uint32_t result, uint32_t source) {
        if (const auto it = binding.find(source); it != binding.end()) binding[result] = it->second;
    };
    for (size_t at = 5; at < count;) {
        const uint32_t* w = words + at;
        uint32_t op = w[0] & 0xFFFFu;
        const uint32_t length = w[0] >> 16;
        if (length == 0 || length > count - at) return {};
        if (op >= 305 && op <= 312) op -= 218;   // (the sparse lookups, in the order of the others)
        switch (op) {
        case 71:   // OpDecorate <id> Binding n
            if (length >= 4 && w[2] == 33) binding[w[1]] = w[3];
            break;
        case 61: case 65: case 66: case 83: case 86: case 100:   // a load, a place in an array, a copy, an image and its sampler
            if (length >= 4) from(w[2], w[3]);
            break;
        case 87: case 88: case 89: case 90: case 91: case 92: case 93: case 94: {   // OpImageSample*
            const auto it = length >= 5 ? binding.find(w[3]) : binding.end();
            if (it == binding.end() || it->second >= kBindings) break;
            const bool depth = op == 89 || op == 90 || op == 93 || op == 94, names_mip = op == 88 || op == 92;
            const bool gradients = names_mip && length >= 6 && (w[5] & 4u);   // (Image Operands: Grad)
            (!depth && (!names_mip || gradients) ? found : out).bits[it->second / 64] |= 1ull << (it->second % 64);
            break;
        }
        default: break;
        }
        at += length;
    }
    for (size_t i = 0; i < found.bits.size(); i++) found.bits[i] &= ~out.bits[i];
    return found;
}

/// The bias that gives such a lookup the mip the output's size would take: log2(render / output), 0 or below. `extra`: how
/// much further an upscaler is asked to go (NVIDIA's guide 3.5 and AMD's: -1)
inline float bias(uint32_t render_w, uint32_t output_w, float extra) {
    if (!render_w || !output_w) return 0.0f;
    return std::fmin(0.0f, std::log2((float)render_w / (float)output_w) + extra);
}
}   // namespace texture_detail
