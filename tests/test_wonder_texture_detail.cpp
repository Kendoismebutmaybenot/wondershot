#include "texture_detail.h"

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <initializer_list>
#include <vector>

using texture_detail::Bindings;

static int failures = 0;
static void check(bool ok, const char* what) {
    if (!ok) std::fprintf(stderr, "FAIL: %s\n", what), ++failures;
}
static bool near(float a, float b, float eps = 1e-5f) { return std::fabs(a - b) <= eps; }

struct Module {
    std::vector<uint32_t> w{0x07230203u, 0x00010400u, 0u, 100u, 0u};

    void add(uint32_t op, std::initializer_list<uint32_t> ops) {
        w.push_back(op | (uint32_t(ops.size() + 1) << 16));
        w.insert(w.end(), ops.begin(), ops.end());
    }
    void bind(uint32_t id, uint32_t binding) { add(71, {id, 33, binding}); }   // OpDecorate id Binding binding
    void copy(uint32_t op, uint32_t result, uint32_t source) { add(op, {0, result, source, 0}); }
    void access(uint32_t result, uint32_t base) { add(65, {0, result, base, 0}); }   // OpAccessChain into an array
    void sampled(uint32_t result, uint32_t image) { add(86, {0, result, image, 0}); }
    void image(uint32_t result, uint32_t sampled_image) { add(100, {0, result, sampled_image}); }
    void lookup(uint32_t op, uint32_t result_type, uint32_t result, uint32_t sampled_image, uint32_t coord,
                bool explicit_lod, uint32_t operands) {
        if (explicit_lod) add(op, {result_type, result, sampled_image, coord, operands});
        else add(op, {result_type, result, sampled_image, coord});
    }
    Bindings scan() const { return texture_detail::by_derivatives(w.data(), w.size()); }
    bool has(uint32_t b) const { return scan().has(b); }
};

static Module single(uint32_t op, uint32_t binding, bool explicit_lod = false, uint32_t operands = 0) {
    Module m;
    m.bind(1, binding);
    m.lookup(op, 0, 2, 1, 3, explicit_lod, operands);
    return m;
}

int main() {
    // Implicit lookups take their mip from derivatives: found.
    check(single(87, 0).scan().has(0), "OpImageSampleImplicitLod is a derivative lookup");
    check(single(91, 4).scan().has(4), "OpImageSampleProjImplicitLod is a derivative lookup");
    // An explicit mip is not; explicit gradients are.
    check(!single(88, 0, true, 2).scan().any(), "OpImageSampleExplicitLod with Lod is not biased");
    check(!single(92, 0, true, 2).scan().any(), "OpImageSampleProjExplicitLod with Lod is not biased");
    check(single(88, 2, true, 4).scan().has(2), "OpImageSampleExplicitLod with Grad is biased");
    check(single(92, 6, true, 4).scan().has(6), "OpImageSampleProjExplicitLod with Grad is biased");
    // One explicit Lod lookup on a binding takes the whole binding out, even with an implicit lookup too.
    {
        Module m;
        m.bind(1, 9);
        m.lookup(87, 0, 2, 1, 3, false, 0);
        m.lookup(88, 0, 4, 1, 3, true, 2);
        check(!m.scan().any(), "an implicit and an explicit Lod lookup on one binding cancel");
        Module r;
        r.bind(1, 9);
        r.lookup(88, 0, 2, 1, 3, true, 2);
        r.lookup(87, 0, 4, 1, 3, false, 0);
        check(!r.scan().any(), "the order of the two lookups does not matter");
    }
    // Depth comparisons never take the derivative bias.
    check(!single(89, 0).scan().any(), "OpImageSampleDrefImplicitLod is a depth compare");
    check(!single(90, 0, true, 2).scan().any(), "OpImageSampleDrefExplicitLod is a depth compare");
    check(!single(90, 0, true, 4).scan().any(), "a Dref lookup with Grad is still a depth compare");
    check(!single(93, 0).scan().any(), "OpImageSampleProjDrefImplicitLod is a depth compare");
    check(!single(94, 0, true, 2).scan().any(), "OpImageSampleProjDrefExplicitLod is a depth compare");
    check(!single(94, 0, true, 4).scan().any(), "a projected Dref lookup with Grad is still a depth compare");
    // The binding is followed through an array access, a load, a copy, a sampled image and an image.
    {
        Module m;
        m.bind(10, 7);
        m.access(11, 10);                  // an element of a descriptor array
        m.copy(61, 12, 11);                // OpLoad
        m.copy(83, 13, 12);                // OpCopyObject
        m.sampled(14, 13);                 // OpSampledImage
        m.image(15, 14);                   // OpImage
        m.lookup(87, 0, 16, 15, 17, false, 0);
        check(m.scan().has(7), "lookup through AccessChain/Load/CopyObject/SampledImage/Image");
        for (uint32_t stop : {11u, 12u, 13u, 14u, 15u}) {
            Module m2;
            m2.bind(10, 7);
            m2.access(11, 10);
            m2.copy(61, 12, 11);
            m2.copy(83, 13, 12);
            m2.sampled(14, 13);
            m2.image(15, 14);
            m2.lookup(87, 0, 16, stop, 17, false, 0);
            check(m2.scan().has(7), "lookup follows every intermediate id");
        }
    }
    // Sparse lookup opcodes 305-312 are the same lookups 87-94 with 218 added.
    for (uint32_t base = 87; base <= 94; ++base) {
        const uint32_t sparse = base + 218;
        const bool explicit_lod = base == 88 || base == 90 || base == 92 || base == 94;
        const bool proj = base >= 91;
        (void)proj;
        for (uint32_t mask : (explicit_lod ? std::vector<uint32_t>{2u, 4u} : std::vector<uint32_t>{0u})) {
            Module a = single(base, 3, explicit_lod, mask);
            Module b = single(sparse, 3, explicit_lod, mask);
            const Bindings ra = a.scan(), rb = b.scan();
            check(ra.any() == rb.any() && ra.has(3) == rb.has(3), "a sparse lookup opcode matches its ordinary one");
        }
    }
    // A module cut short, bad magic or an empty module yields nothing; a zero-length instruction does not crash.
    {
        Module m = single(87, 2);
        check(!texture_detail::by_derivatives(m.w.data(), 4).any(), "fewer than five words");
        check(!texture_detail::by_derivatives(nullptr, 0).any(), "no words");
        std::vector<uint32_t> bad = m.w;
        bad[0] = 0xdeadbeefu;
        check(!texture_detail::by_derivatives(bad.data(), bad.size()).any(), "bad magic");
        check(!texture_detail::by_derivatives(m.w.data(), m.w.size() - 1).any(), "truncated instruction");
        Module cut = m;
        cut.add(87, {0, 0, 1, 3, 4});
        check(!texture_detail::by_derivatives(cut.w.data(), cut.w.size() - 1).any(), "cut in the lookup");
        Module zero;
        zero.bind(1, 2);
        zero.w.push_back(0u);   // an instruction whose length is zero
        check(!texture_detail::by_derivatives(zero.w.data(), zero.w.size()).any(), "zero-length instruction");
        Module zero_first;
        zero_first.w.push_back(0u);
        check(!texture_detail::by_derivatives(zero_first.w.data(), zero_first.w.size()).any(),
              "zero-length instruction first");
    }
    // Bindings 0..255 only; 256 and above are ignored.
    check(single(87, 255).scan().has(255) && !single(87, 255).scan().has(256), "binding 255 is the last one");
    check(!single(87, 256).scan().any(), "binding 256 is ignored");
    check(!single(87, 300).scan().any(), "binding 300 is ignored");
    check(!single(87, 0xffffffffu).scan().has(0), "a huge binding is ignored");
    {
        Bindings b;
        check(!b.has(256) && !b.has(0xffffffffu), "Bindings::has bounds-checks");
    }

    // bias(): log2(render / output) + extra, capped at 0; zero sizes are 0.
    using texture_detail::bias;
    check(near(bias(2560, 3840, 0.0f), -0.5849625f, 2e-5f), "2560 -> 3840 with extra 0 is -0.585");
    check(bias(3840, 3840, 0.0f) == 0.0f, "equal sizes have no bias");
    check(bias(2560, 2560, 0.0f) == 0.0f && bias(1280, 1280, 0.0f) == 0.0f, "equal sizes at other shares");
    check(bias(3840, 2560, 0.0f) <= 0.0f && bias(2560, 1280, 0.0f) <= 0.0f, "never above 0");
    for (uint32_t r : {1u, 640u, 1280u, 1920u, 2560u, 3840u})
        for (uint32_t o : {1u, 640u, 1280u, 1920u, 2560u, 3840u})
            for (float extra : {-2.0f, -1.0f, -0.5f, 0.0f, 0.5f, 1.0f})
                check(bias(r, o, extra) <= 0.0f, "bias never above 0");
    check(bias(0, 3840, 0.0f) == 0.0f && bias(3840, 0, 0.0f) == 0.0f && bias(0, 0, -3.0f) == 0.0f,
          "zero sizes give no bias");
    check(near(bias(2560, 3840, -1.0f), -1.5849625f, 2e-5f), "extra adds to log2(render / output)");

    if (failures) return 1;
    std::puts("PASS: texture detail SPIR-V scan and bias");
    return 0;
}
