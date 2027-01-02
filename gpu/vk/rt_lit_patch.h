// The ray traced light handed to Wonder's own lit programs (docs/dev/reference/wonder-ray-tracing.md): a copy of a fragment
// stage's SPIR-V that reads three images of our own at the pixel and puts them where the game's light equation has the term.
// The game's equation stays whole: its normal maps, fresnel, coloured occlusion, fog and grading apply to the traced light as
// to its own. The idea (a lit program's variant with the traced light in it) is Longshot's, vk_rt_lit.cpp / rt_gi_apply; what is
// found in the program is Wonder's.
// Pure: words in, words out (tests/test_wonder_rt_patch.py).
//
//   image 0  r the sun's visibility (times the game's own shadow map's), g ambient occlusion, b the local lights' visibility, a 1: g stands for the game's own AO, or goes on the light from around in a program with none
//   image 1  rgb light bounced onto the surface (radiance: as the irradiance cube's), a not read
//   image 2  rgb what the surface mirrors, a how much of it (0: the game's reflection cubes)
//
// `guides`: a second copy, for DLSS Ray Reconstruction's frames (wonder_rr.h). The game's main becomes a function that reads
// the three texels from variables of ours, and a new main asks it what the surface is before it draws. With nothing in shade,
// no bounce and nothing mirrored it says the surface's colour under the game's own light (every picture of it, and its glow);
// what a white mirrored colour adds to that is its specular reflectance, the equation being linear in it. Both are written,
// noise free and 0 to 1, to
//   image 3  storage, rgba16f: diffuse albedo, a 1 (0 where no such copy drew)
//   image 4  storage, rgba16f: specular albedo, a 1
// and the last call draws with the real light. Depth and stencil are then tested first, as a stage that writes images needs
// (a lit draw writes no depth: the prepass did)
#pragma once
#include <cstdint>
#include <cstring>
#include <unordered_map>
#include <vector>

namespace mkwvk::rt_patch {

constexpr uint32_t kNone = ~0u;
/// Where the program has its light: descriptor bindings of set 0 (kNone: it has none)
struct Where {
    uint32_t environment = kNone;    // the constant block of the sun's colour (words 20 to 22)
    uint32_t lights = kNone;         // the constant block of the local lights (64-byte records, colour first)
    uint32_t irradiance = kNone;     // the irradiance cube
    uint32_t glossy = kNone;         // the cube looked up by normal and roughness
    uint32_t mirror = kNone;         // the reflection cube array

    /// The driver's own pictures of a lit program, in the order of its bank (offset): the reflections, an array of cubes, then
    /// the irradiance cube and the soft reflections' after it. Some programs, most of the maps' among them, have a picture
    /// before them: they are known by their kinds, not by where they are.
    enum class Kind { Cube, CubeArray, Other };
    void bank(Kind kind, uint32_t offset, uint32_t binding) {
        if (kind == Kind::CubeArray && mirror == kNone) mirror = binding, first_ = offset;
        if (kind != Kind::Cube || mirror == kNone) return;
        if (offset == first_ + 8) irradiance = binding;
        if (offset == first_ + 16) glossy = binding;
    }

private:
    uint32_t first_ = 0;
};
struct Found {
    int sun = 0, shadow = 0, occlusion = 0, local = 0, irradiance = 0, glossy = 0, mirror = 0, around = 0;   // (around: occlusion put on the light from around, for want of the game's own)
    bool lit() const { return irradiance && (sun || shadow); }
};

namespace detail {
enum Op : uint32_t {
    kEntryPoint = 15, kTypeInt = 21, kTypeFloat = 22, kTypeVector = 23, kTypeImage = 25, kTypeSampledImage = 27, kTypePointer = 32,
    kConstant = 43, kConstantComposite = 44, kFunction = 54, kVariable = 59, kLoad = 61, kAccessChain = 65, kDecorate = 71,
    kConstruct = 80, kExtract = 81, kSampledImage = 86, kSampleImplicit = 87, kSampleExplicit = 88, kDrefImplicit = 89,
    kDrefExplicit = 90, kFetch = 95, kConvertFToS = 110, kBitcast = 124, kIAdd = 128, kFAdd = 129, kISub = 130, kFSub = 131,
    kIMul = 132, kFMul = 133, kShiftRight = 194, kShiftLeft = 196, kLabel = 248, kShuffle = 79,
};
struct Out {
    std::vector<uint32_t> w;
    uint32_t next;
    template <class... A> void op(uint32_t code, A... a) {
        const uint32_t v[] = {(uint32_t)a...};
        w.push_back((uint32_t)(sizeof...(a) + 1) << 16 | code);
        w.insert(w.end(), v, v + sizeof...(a));
    }
    template <class... A> uint32_t val(uint32_t code, uint32_t type, A... a) {
        const uint32_t id = next++;
        op(code, type, id, a...);
        return id;
    }
};
}   // namespace detail

/// set: the descriptor set the three images are bound in (bindings 0 to 2, sampled images). guides: the copy above, its two
/// images at bindings 3 and 4; false too for a program that cannot be run three times (it writes memory, its depth, or has no
/// colour of four floats at location 0)
inline bool patch(const std::vector<uint32_t>& in, const Where& where, uint32_t set, std::vector<uint32_t>& out, Found& found,
                  bool guides = false) {
    using namespace detail;
    found = {};
    if (in.size() < 6 || in[0] != 0x07230203u) return false;
    struct Ins { size_t at; uint32_t op, n; };
    std::vector<Ins> code;
    for (size_t i = 5; i < in.size();) {
        const uint32_t n = in[i] >> 16;
        if (!n || i + n > in.size()) return false;
        code.push_back({i, in[i] & 0xffff, n});
        i += n;
    }
    uint32_t f32 = 0, v2 = 0, v3 = 0, v4 = 0, i32 = 0, i2 = 0, u32 = 0, u2 = 0, img = 0, img_ptr = 0, frag_coord = 0, entry = 0;
    std::unordered_map<uint32_t, uint32_t> constant, binding, var_type, pointee, type_of;   // (by id)
    std::unordered_map<uint32_t, size_t> def;                                              // (a result's instruction)
    std::unordered_map<uint32_t, uint32_t> glossary;
    size_t globals_end = 0;
    // (for the guides' copy: what it needs found, and what refuses it)
    uint32_t boolean = 0, store_img = 0, out0 = 0, void_type = 0, main_type = 0;
    std::unordered_map<uint32_t, bool> at_zero, memory;   // (ids at location 0; pointers into storage buffers)
    std::vector<std::pair<uint32_t, uint32_t>> inits;     // (the program's own variables that start at a value)
    std::vector<uint32_t> privates;
    bool refused = false, early = false;
    for (size_t k = 0; k < code.size(); k++) {
        const Ins& c = code[k];
        const uint32_t* a = &in[c.at];
        if (c.op == 20) boolean = a[1];
        else if (c.op == kTypeImage && c.n == 9 && a[2] == f32 && a[3] == 1 && !a[4] && !a[5] && !a[6] && a[7] == 2 && a[8] == 2) store_img = a[1];
        else if (c.op == kDecorate && c.n == 4 && a[2] == 30 && !a[3]) at_zero[a[1]] = true;
        else if (c.op == 16 /* OpExecutionMode */) early |= a[2] == 9, refused |= a[2] == 12;   // (it writes its own depth)
        // (a uniform block is only written where it is an older storage buffer: either counts)
        else if (c.op == kVariable && (a[3] == 2 || a[3] == 12)) memory[a[2]] = true;
        else if (c.op == kVariable && a[3] == 6) {
            privates.push_back(a[2]);
            if (c.n == 5) inits.push_back({a[2], a[4]});
        } else if (c.op == kVariable && a[3] == 3 && at_zero.count(a[2])) out0 = a[2];
        else if ((c.op == kAccessChain || c.op == 66) && memory.count(a[3])) memory[a[2]] = memory[a[3]];
        else if (c.op == 62 /* OpStore */) refused |= memory.count(a[1]) != 0;
        else if (c.op == 99 /* OpImageWrite */ || (c.op >= 228 && c.op <= 242)) refused = true;   // (atomics)
        else if (c.op == kFunction && a[2] == entry) void_type = a[1], main_type = a[4];
        if (c.op == kEntryPoint && c.n > 3) {
            if (a[1] != 4) return false;   // (a fragment stage)
            entry = a[2];
        } else if (c.op == kDecorate && c.n == 4 && a[2] == 33) binding[a[1]] = a[3];
        else if (c.op == kDecorate && c.n == 4 && a[2] == 11 && a[3] == 15) frag_coord = a[1];
        else if (c.op == kTypeFloat && a[2] == 32) f32 = a[1];
        else if (c.op == kTypeInt && a[2] == 32) (a[3] ? i32 : u32) = a[1];
        else if (c.op == kTypeVector) {
            if (a[2] == f32) (a[3] == 2 ? v2 : a[3] == 3 ? v3 : v4) = a[1];
            else if (a[2] == i32 && a[3] == 2) i2 = a[1];
            else if (a[2] == u32 && a[3] == 2) u2 = a[1];
        } else if (c.op == kTypeImage && c.n == 9 && a[2] == f32 && a[3] == 1 && !a[4] && !a[5] && !a[6] && a[7] == 1 && !a[8]) img = a[1];
        else if (c.op == kTypePointer) {
            pointee[a[1]] = a[3];
            if (img && a[2] == 0 && a[3] == img) img_ptr = a[1];
        } else if (c.op == kConstant && c.n == 4) constant[a[2]] = a[3], type_of[a[2]] = a[1];
        else if (c.op == kVariable) var_type[a[2]] = a[1];
        else if (c.op == kFunction && !globals_end) globals_end = k;
        // (every result this looks back through has its type second and its id third)
        if (c.n >= 3 && (c.op == kLoad || c.op == kAccessChain || c.op == kShiftLeft || c.op == kShiftRight || c.op == kIAdd ||
                         c.op == kSampledImage || c.op == kConstant || c.op == kSampleImplicit || c.op == kSampleExplicit))
            def[a[2]] = k;
    }
    if (!f32 || !v2 || !v4 || !entry || !frag_coord || !globals_end) return false;
    if (guides) {
        // (its colour: a variable of four floats of its own at location 0)
        bool colour = false;
        for (const Ins& c : code)
            if (c.op == kVariable && in[c.at + 2] == out0) colour = pointee[in[c.at + 1]] == v4;
        if (refused || !colour || !main_type) return false;
    }
    const auto is_const = [&](uint32_t id, uint32_t v) {
        const auto it = constant.find(id);
        return it != constant.end() && it->second == v;
    };
    const auto ins_of = [&](uint32_t id) -> const Ins* {
        const auto it = def.find(id);
        return it == def.end() ? nullptr : &code[it->second];
    };
    const auto variable_of = [&](uint32_t loaded) -> uint32_t {   // (a sampled image's: its load's variable)
        const Ins* c = ins_of(loaded);
        return c && c->op == kLoad ? in[c->at + 3] : 0;
    };
    const auto bound_at = [&](uint32_t var, uint32_t b) {
        const auto it = binding.find(var);
        return b != kNone && it != binding.end() && it->second == b;
    };
    /// The game's screen-space occlusion: the one 2D picture read at a level fixed at 1
    const uint32_t flat_image = img;
    const auto occlusion_at = [&](const Ins& c) {
        const uint32_t* a = &in[c.at];
        if (c.op != kSampleExplicit || c.n != 7 || a[1] != v4 || a[5] != 2 || !is_const(a[6], 0x3f800000u) || !flat_image) return false;
        const auto vt = var_type.find(variable_of(a[3]));
        if (vt == var_type.end()) return false;
        const uint32_t si = pointee[vt->second];
        for (const Ins& t : code)
            if (t.op == kTypeSampledImage && in[t.at + 1] == si) return in[t.at + 2] == flat_image;
        return false;
    };
    /// A light record's offset: the light's number shifted by 6, plus add; which bytes of its colour a chain reads
    const auto record_word = [&](uint32_t index, uint32_t shift, uint32_t* add) {
        const Ins* s = ins_of(index);
        if (!s || s->op != kShiftRight || !is_const(in[s->at + 4], shift)) return false;
        uint32_t base = in[s->at + 3];
        *add = 0;
        const Ins* p = ins_of(base);
        if (p && p->op == kIAdd) {
            const auto it = constant.find(in[p->at + 4]);
            if (it == constant.end()) return false;
            *add = it->second, base = in[p->at + 3], p = ins_of(base);
        }
        return p && p->op == kShiftLeft && is_const(in[p->at + 4], 6);
    };

    Out o;
    o.next = in[3];
    o.w.assign(in.begin(), in.begin() + 5);
    o.w.reserve(in.size() + 1200);
    // the ids of what is added before the first function
    Out g;
    g.next = o.next;
    if (!i32) i32 = g.next++, g.op(kTypeInt, i32, 32, 1);
    if (!i2) i2 = g.next++, g.op(kTypeVector, i2, i32, 2);
    if (!v3) v3 = g.next++, g.op(kTypeVector, v3, f32, 3);
    if (!img) img = g.next++, img_ptr = 0, g.op(kTypeImage, img, f32, 1, 0, 0, 0, 1, 0);
    if (!img_ptr) img_ptr = g.next++, g.op(kTypePointer, img_ptr, 0, img);
    uint32_t vars[3];
    for (uint32_t& v : vars) v = g.next++, g.op(kVariable, img_ptr, v, 0);
    const uint32_t lod0 = g.next++;
    g.op(kConstant, i32, lod0, 0);
    const uint32_t one = g.next++;
    g.op(kConstant, f32, one, 0x3f800000u);
    uint32_t inner = 0, priv[3]{}, images[2]{}, nil = 0, huge = 0;
    if (guides) {
        inner = g.next++, nil = g.next++, huge = g.next++;
        g.op(kConstant, f32, nil, 0u), g.op(kConstant, f32, huge, 0x7149f2cau);   // (1e30: over it is no colour)
        if (!boolean) boolean = g.next++, g.op(20, boolean);
        const uint32_t private_ptr = g.next++;
        g.op(kTypePointer, private_ptr, 6, v4);
        for (uint32_t& v : priv) v = g.next++, g.op(kVariable, private_ptr, v, 6);
        if (!store_img) store_img = g.next++, g.op(kTypeImage, store_img, f32, 1, 0, 0, 0, 2, 2 /* Rgba16f */);
        const uint32_t store_ptr = g.next++;
        g.op(kTypePointer, store_ptr, 0, store_img);
        for (uint32_t& v : images) v = g.next++, g.op(kVariable, store_ptr, v, 0);
    }
    o.next = g.next;

    uint32_t light[3]{}, sun = 0, ao = 0, local = 0, ao_ours = 0, bounced = 0, mirrored = 0, mirror_much = 0, mirror_rest = 0;
    bool in_main = false, begun = false, has_shadow = false;
    // (about half the lit programs have no occlusion of their own: there it goes to the light from around, term by term)
    bool has_ao = false;
    uint32_t around = 0;
    for (const Ins& c : code) has_shadow |= c.op == kDrefImplicit || c.op == kDrefExplicit, has_ao = has_ao || occlusion_at(c);
    const auto mix = [&](uint32_t type, uint32_t a, uint32_t b, uint32_t t) {   // a + (b - a) * t, scalars
        const uint32_t d = o.val(kFSub, type, b, a), m = o.val(kFMul, type, d, t);
        return m;
    };
    for (size_t k = 0; k < code.size(); k++) {
        const Ins& c = code[k];
        const uint32_t* a = &in[c.at];
        if (k == globals_end) o.w.insert(o.w.end(), g.w.begin(), g.w.end());
        if (c.op == kFunction) in_main = a[2] == entry;
        // the interface lists every global from SPIR-V 1.4 on
        if (c.op == kEntryPoint && in[1] >= 0x00010400u) {
            std::vector<uint32_t> more(vars, vars + 3);
            if (guides) more.insert(more.end(), priv, priv + 3), more.insert(more.end(), images, images + 2);
            o.w.push_back((c.n + (uint32_t)more.size()) << 16 | kEntryPoint);
            o.w.insert(o.w.end(), a + 1, a + c.n);
            o.w.insert(o.w.end(), more.begin(), more.end());
            if (guides && !early) o.op(16, entry, 9 /* EarlyFragmentTests */);
            continue;
        }
        if (c.op == kEntryPoint && guides && !early) {
            o.w.insert(o.w.end(), a, a + c.n);
            o.op(16, entry, 9);
            continue;
        }
        // our variables' decorations go before the first type (the annotations come right before the types)
        if (!glossary.count(0) && (c.op == 19 || c.op == 20 || c.op == kTypeInt || c.op == kTypeFloat)) {
            glossary[0] = 1;
            for (uint32_t i = 0; i < 3; i++) o.op(kDecorate, vars[i], 34, set), o.op(kDecorate, vars[i], 33, i);
            for (uint32_t i = 0; i < 2 && guides; i++) o.op(kDecorate, images[i], 34, set), o.op(kDecorate, images[i], 33, 3 + i);
        }
        if (in_main && !begun && c.op != kFunction && c.op != kLabel && c.op != kVariable) {   // the images' texels, first in main
            begun = true;
            const uint32_t fc = o.val(kLoad, v4, frag_coord), xy = o.val(kShuffle, v2, fc, fc, 0, 1), at = o.val(kConvertFToS, i2, xy);
            for (int i = 0; i < 3; i++) {
                if (guides) {   // (the new main puts them there)
                    light[i] = o.val(kLoad, v4, priv[i]);
                    continue;
                }
                const uint32_t im = o.val(kLoad, img, vars[i]);
                light[i] = o.val(kFetch, v4, im, at, 2, lod0);
            }
            sun = o.val(kExtract, f32, light[0], 0), ao = o.val(kExtract, f32, light[0], 1), local = o.val(kExtract, f32, light[0], 2);
            ao_ours = o.val(kExtract, f32, light[0], 3);
            const uint32_t zero = o.val(kFSub, f32, one, one);
            if (!has_ao) around = o.val(kFAdd, f32, one, mix(f32, one, ao, ao_ours));
            mirror_much = o.val(kExtract, f32, light[2], 3), mirror_rest = o.val(kFSub, f32, one, mirror_much);
            bounced = o.val(kShuffle, v3, light[1], light[1], 0, 1, 2);
            const uint32_t mc = o.val(kShuffle, v3, light[2], light[2], 0, 1, 2);
            bounced = o.val(kConstruct, v4, bounced, zero);
            const uint32_t scaled = o.val(142 /* OpVectorTimesScalar */, v3, mc, mirror_much);
            mirrored = o.val(kConstruct, v4, scaled, zero);
        }
        if (!in_main || !begun) {
            o.w.insert(o.w.end(), a, a + c.n);
            if (guides && c.op == kFunction && in_main) o.w[o.w.size() - c.n + 2] = inner;   // (its name is the new main's)
            continue;
        }
        // (the instruction as it is, its result under another id; then the old id from it)
        const auto renamed = [&](uint32_t id) {
            const size_t at = o.w.size();
            o.w.insert(o.w.end(), a, a + c.n);
            o.w[at + 2] = id;
            return id;
        };
        if (c.op == kLoad && c.n >= 4) {
            const Ins* ch = ins_of(a[3]);
            const uint32_t var = ch && ch->op == kAccessChain && ch->n == 6 ? in[ch->at + 3] : 0;
            const uint32_t index = var ? in[ch->at + 5] : 0;
            uint32_t scale[2]{};   // (what each component is multiplied by, 0: nothing)
            const bool pair = a[1] == u2 && u2, whole = a[1] == f32 || a[1] == u32;
            if (var && (pair || whole)) {
                if (bound_at(var, where.environment)) {
                    const auto it = constant.find(index);
                    if (it != constant.end())
                        for (uint32_t i = 0; i < (pair ? 2u : 1u); i++) {
                            const uint32_t word = it->second * (pair ? 2 : 1) + i;
                            if (word >= 20 && word <= 22 && !has_shadow) scale[i] = sun, found.sun++;
                            // (the light from the sky and from the ground)
                            if (around && ((word >= 4 && word <= 6) || (word >= 8 && word <= 10))) scale[i] = around, found.around++;
                        }
                } else if (bound_at(var, where.lights)) {
                    uint32_t add = 0;
                    if (record_word(index, pair ? 3 : 2, &add))
                        for (uint32_t i = 0; i < (pair ? 2u : 1u); i++)
                            if (add + i * 4 < 12) scale[i] = local, found.local++;
                }
            }
            if (scale[0] || scale[1]) {
                const uint32_t raw = renamed(o.next++);
                if (a[1] == f32) o.op(kFMul, f32, a[2], raw, scale[0]);
                else if (whole) {
                    const uint32_t f = o.val(kBitcast, f32, raw), m = o.val(kFMul, f32, f, scale[0]);
                    o.op(kBitcast, u32, a[2], m);
                } else {
                    uint32_t part[2];
                    for (uint32_t i = 0; i < 2; i++) {
                        part[i] = o.val(kExtract, u32, raw, i);
                        if (!scale[i]) continue;
                        const uint32_t f = o.val(kBitcast, f32, part[i]), m = o.val(kFMul, f32, f, scale[i]);
                        part[i] = o.val(kBitcast, u32, m);
                    }
                    o.op(kConstruct, u2, a[2], part[0], part[1]);
                }
                continue;
            }
        }
        if (c.op == kDrefImplicit || c.op == kDrefExplicit) {   // (1 lit)
            const uint32_t raw = renamed(o.next++);
            o.op(kFMul, f32, a[2], raw, sun);   // (its own shadows stay: they fall nearly along the view, on backdrops far behind)
            found.shadow++;
            continue;
        }
        if ((c.op == kSampleImplicit || c.op == kSampleExplicit) && a[1] == v4) {
            const uint32_t var = variable_of(a[3]);
            if (occlusion_at(c)) {
                const uint32_t raw = renamed(o.next++);
                const uint32_t x = o.val(kExtract, f32, raw, 0), m = mix(f32, x, ao, ao_ours), n = o.val(kFAdd, f32, x, m);
                o.op(82 /* OpCompositeInsert */, v4, a[2], n, raw, 0);
                found.occlusion++;
                continue;
            }
            if (bound_at(var, where.irradiance)) {
                const uint32_t raw = renamed(o.next++);
                o.op(kFAdd, v4, a[2], around ? o.val(142, v4, raw, around) : raw, bounced);
                if (around) found.around++;
                found.irradiance++;
                continue;
            }
            if (bound_at(var, where.glossy)) {
                const uint32_t raw = renamed(o.next++), part = around ? o.val(142, v4, raw, around) : raw, rest = o.val(142, v4, part, mirror_rest);
                if (around) found.around++;
                o.op(kFAdd, v4, a[2], rest, mirrored);
                found.glossy++;
                continue;
            }
            if (bound_at(var, where.mirror)) {
                const uint32_t raw = renamed(o.next++);
                o.op(142, v4, a[2], raw, mirror_rest);
                found.mirror++;
                continue;
            }
        }
        o.w.insert(o.w.end(), a, a + c.n);
    }
    if (guides && begun) {   // the new main
        o.op(kFunction, void_type, entry, 0, main_type);
        o.op(kLabel, o.next++);
        const uint32_t fc = o.val(kLoad, v4, frag_coord), xy = o.val(kShuffle, v2, fc, fc, 0, 1), at = o.val(kConvertFToS, i2, xy);
        uint32_t real[3];
        for (int i = 0; i < 3; i++) real[i] = o.val(kFetch, v4, o.val(kLoad, img, vars[i]), at, 2, lod0);
        const auto put = [&](int i, uint32_t v) { o.op(62 /* OpStore */, priv[i], v); };
        const auto call = [&] {
            for (const auto& [var, value] : inits) o.op(62, var, value);
            o.val(57 /* OpFunctionCall */, void_type, inner);
        };
        // (every light full but none bounced; the game's reflections off, then ours white)
        put(0, o.val(kConstruct, v4, one, one, one, o.val(kExtract, f32, real[0], 3)));
        put(1, o.val(kConstruct, v4, nil, nil, nil, nil));
        put(2, o.val(kConstruct, v4, nil, nil, nil, one));
        call();
        const uint32_t dark = o.val(kLoad, v4, out0);
        put(2, o.val(kConstruct, v4, one, one, one, one));
        call();
        const uint32_t white = o.val(kLoad, v4, out0);
        const auto pick = [&](uint32_t test, uint32_t a, uint32_t b) { return o.val(169 /* OpSelect */, f32, test, a, b); };
        const auto over = [&](uint32_t a, uint32_t b) { return o.val(186 /* OpFOrdGreaterThan */, boolean, a, b); };
        // (0 to 1: nothing under 0 or no number, and the whole colour down by its largest channel where that is over 1)
        const auto guide = [&](uint32_t image, const uint32_t (&value)[3]) {
            uint32_t x[3];
            for (int k = 0; k < 3; k++) {
                const uint32_t under = o.val(184 /* OpFOrdLessThan */, boolean, value[k], huge);
                x[k] = pick(o.val(167 /* OpLogicalAnd */, boolean, over(value[k], nil), under), value[k], nil);
            }
            uint32_t most = one;
            for (int k = 0; k < 3; k++) most = pick(over(x[k], most), x[k], most);
            for (uint32_t& v : x) v = o.val(136 /* OpFDiv */, f32, v, most);
            const uint32_t texel = o.val(kConstruct, v4, x[0], x[1], x[2], one);
            o.op(99 /* OpImageWrite */, o.val(kLoad, store_img, image), at, texel);
        };
        uint32_t diffuse[3], specular[3];
        for (int k = 0; k < 3; k++) {
            diffuse[k] = o.val(kExtract, f32, dark, k);
            specular[k] = o.val(kFSub, f32, o.val(kExtract, f32, white, k), diffuse[k]);
        }
        guide(images[0], diffuse), guide(images[1], specular);
        for (int i = 0; i < 3; i++) put(i, real[i]);
        call();
        o.w.push_back(1u << 16 | 253 /* OpReturn */), o.w.push_back(1u << 16 | 56 /* OpFunctionEnd */);
    }
    o.w[3] = o.next;
    out = std::move(o.w);
    return begun && found.lit();
}

/// What a lit program makes its glow of. Its last sum adds the material's gain (word 108) times a term; the leaves that term is
/// computed from say which kind it is: the material's plain colour (words 48 to 50), a colour from its middle to its edge (56 to
/// 58, 52 to 54), a picture's colour (by a second picture's w), by the material's and the frame's own gains.
struct Glow {
    bool any = false, colour = false, ramp = false, by_w = false;
    uint32_t material_gain = 0, frame_gain = 0;   // (words of the two blocks, 0: none)
    std::vector<uint32_t> pictures;               // (descriptor bindings, the normal map among them)
};
inline Glow glow_of(const std::vector<uint32_t>& in, uint32_t material, uint32_t environment) {
    using namespace detail;
    Glow g;
    std::unordered_map<uint32_t, uint32_t> constant, binding, pointee, by_pair;
    std::unordered_map<uint32_t, size_t> def;
    std::vector<size_t> sums;
    for (size_t i = 5; i < in.size();) {
        const uint32_t n = in[i] >> 16, op = in[i] & 0xffff;
        if (!n || i + n > in.size()) return {};
        const uint32_t* a = &in[i];
        if (op == kDecorate && n == 4 && a[2] == 33) binding[a[1]] = a[3];
        else if (op == kConstant && n == 4) constant[a[2]] = a[3];
        else if (op == kTypeVector) by_pair[a[1]] = a[3] == 2;
        else if (op == kTypePointer) pointee[a[1]] = a[3];
        else if (op == 12 && n == 8 && a[4] == 50) sums.push_back(i), def[a[2]] = i;   // (Fma)
        else if (n >= 3 && (op == 12 || op == kLoad || op == kAccessChain || (op >= 79 && op <= 96) || (op >= 109 && op <= 215) || op == 245))
            def[a[2]] = i;
        i += n;
    }
    /// The word of a block a load reads, by the block's binding; ~0u: another load
    const auto word_of = [&](uint32_t id, uint32_t block) {
        const auto l = def.find(id);
        if (l == def.end() || (in[l->second] & 0xffff) != kLoad) return kNone;
        const auto c = def.find(in[l->second + 3]);
        if (c == def.end() || (in[c->second] & 0xffff) != kAccessChain || in[c->second] >> 16 != 6) return kNone;
        const uint32_t* a = &in[c->second];
        const auto b = binding.find(a[3]);
        const auto k = constant.find(a[5]);
        if (b == binding.end() || b->second != block || k == constant.end()) return kNone;
        return k->second * (by_pair[pointee[a[1]]] ? 2 : 1);
    };
    std::unordered_map<uint32_t, bool> seen;
    std::unordered_map<uint32_t, bool> words;
    const auto walk = [&](auto&& self, uint32_t id, int depth) -> void {
        if (depth > 24 || seen[id]) return;
        seen[id] = true;
        const auto it = def.find(id);
        if (it == def.end()) return;
        const uint32_t* a = &in[it->second];
        const uint32_t op = a[0] & 0xffff, n = a[0] >> 16;
        if (op == kLoad) {
            if (const uint32_t w = word_of(id, material); w != kNone) words[w] = true;
            else if (const uint32_t e = word_of(id, environment); e == 164 || e == 188) g.frame_gain = e;
            return;
        }
        if (op == kSampleImplicit || op == kSampleExplicit) {
            const auto l = def.find(a[3]);
            if (l == def.end() || (in[l->second] & 0xffff) != kLoad) return;
            const auto b = binding.find(in[l->second + 3]);
            if (b == binding.end()) return;
            for (const uint32_t p : g.pictures)
                if (p == b->second) return;
            g.pictures.push_back(b->second);
            return;
        }
        if (op == kExtract) {
            const auto s = def.find(a[3]);
            if (n == 5 && a[4] == 3 && s != def.end() && ((in[s->second] & 0xffff) == kSampleImplicit || (in[s->second] & 0xffff) == kSampleExplicit))
                g.by_w = true;
            return self(self, a[3], depth + 1);
        }
        if (op == 245) {   // (OpPhi: a value and the block it comes from)
            for (uint32_t k = 3; k + 1 < n; k += 2) self(self, a[k], depth + 1);
            return;
        }
        for (uint32_t k = op == 12 ? 5 : 3; k < n; k++) self(self, a[k], depth + 1);
    };
    for (const size_t s : sums)
        for (int k = 0; k < 2; k++)
            if (word_of(in[s + 5 + k], material) == 108) g.any = true, walk(walk, in[s + 6 - k], 0);
    if (!g.any) return g;
    g.colour = words[48] || words[49];
    g.ramp = words[56] || words[57];
    g.material_gain = words[107] ? 107 : words[104] ? 104 : 0;
    return g;
}

/// A copy of a vertex stage that also writes each vertex's clip place (as the program leaves it) to a buffer of ours: what a
/// program does to a mesh beyond its matrices (wind, a pushed or widened skin, a batch's own depth) needs no copy in the rays'
/// code. set: binding 0 a uniform block {uint first, count, stride, baseInstance}, binding 1 the places. Each instance's
/// places are `stride` vec4s apart; a vertex outside the span writes that instance's poison slot (place `count`, there for
/// that).
inline bool patch_places(const std::vector<uint32_t>& in, uint32_t set, std::vector<uint32_t>& out) {
    using namespace detail;
    if (in.size() < 6 || in[0] != 0x07230203u || in[1] < 0x00010300u) return false;
    struct Ins { size_t at; uint32_t op, n; };
    std::vector<Ins> code;
    for (size_t i = 5; i < in.size();) {
        const uint32_t n = in[i] >> 16;
        if (!n || i + n > in.size()) return false;
        code.push_back({i, in[i] & 0xffff, n});
        i += n;
    }
    uint32_t f32 = 0, v4 = 0, u32 = 0, boolean = 0, entry = 0, position = 0, vertex = 0, vertex_type = 0;
    uint32_t instance = 0, instance_type = 0;
    std::unordered_map<uint32_t, uint32_t> pointee;
    size_t globals_end = 0, main_at = 0;
    for (size_t k = 0; k < code.size(); k++) {
        const Ins& c = code[k];
        const uint32_t* a = &in[c.at];
        if (c.op == kEntryPoint && c.n > 3) {
            if (a[1] != 0) return false;   // (a vertex stage)
            entry = a[2];
        } else if (c.op == kDecorate && c.n == 4 && a[2] == 11 && a[3] == 0) position = a[1];
        else if (c.op == kDecorate && c.n == 4 && a[2] == 11 && a[3] == 42) vertex = a[1];
        else if (c.op == kDecorate && c.n == 4 && a[2] == 11 && a[3] == 43) instance = a[1];
        else if (c.op == kTypeFloat && a[2] == 32) f32 = a[1];
        else if (c.op == kTypeInt && a[2] == 32 && !a[3]) u32 = a[1];
        else if (c.op == 20) boolean = a[1];
        else if (c.op == kTypeVector && a[2] == f32 && a[3] == 4) v4 = a[1];
        else if (c.op == kTypePointer) pointee[a[1]] = a[3];
        else if (c.op == kVariable && a[2] == position && pointee[a[1]] != v4) return false;
        else if (c.op == kVariable && a[2] == vertex) vertex_type = pointee[a[1]];
        else if (c.op == kVariable && instance && a[2] == instance) instance_type = pointee[a[1]];
        else if (c.op == kFunction) {
            if (!globals_end) globals_end = k;
            if (a[2] == entry) main_at = k;
        }
    }
    if (!f32 || !v4 || !u32 || !entry || !position || !globals_end || !main_at) return false;
    Out g, names, o;
    uint32_t next = in[3];
    const auto id = [&] { return next++; };
    const uint32_t span = id(), span_ptr = id(), span_var = id(), u_ptr = id(), places = id(), places_t = id(), places_ptr = id(),
                   places_var = id(), v4_ptr = id(), zero = id(), first_one = id(), second = id(), third = id();
    if (!boolean) boolean = id(), g.op(20, boolean);
    const bool had_vertex = vertex != 0;
    if (!had_vertex) {
        const uint32_t p = id();
        vertex = id(), vertex_type = u32;
        g.op(kTypePointer, p, 1, u32), g.op(kVariable, p, vertex, 1);
        names.op(kDecorate, vertex, 11, 42);
    }
    const bool had_instance = instance != 0;
    if (!had_instance) {
        const uint32_t p = id();
        instance = id(), instance_type = u32;
        g.op(kTypePointer, p, 1, u32), g.op(kVariable, p, instance, 1);
        names.op(kDecorate, instance, 11, 43);
    }
    g.op(30, span, u32, u32, u32, u32), g.op(kTypePointer, span_ptr, 2, span), g.op(kVariable, span_ptr, span_var, 2),
        g.op(kTypePointer, u_ptr, 2, u32);
    g.op(29, places, v4), g.op(30, places_t, places), g.op(kTypePointer, places_ptr, 12, places_t);
    g.op(kVariable, places_ptr, places_var, 12), g.op(kTypePointer, v4_ptr, 12, v4);
    g.op(kConstant, u32, zero, 0), g.op(kConstant, u32, first_one, 1), g.op(kConstant, u32, second, 2), g.op(kConstant, u32, third, 3);
    names.op(kDecorate, span, 2), names.op(72, span, 0, 35, 0), names.op(72, span, 1, 35, 4), names.op(72, span, 2, 35, 8),
        names.op(72, span, 3, 35, 12);
    names.op(kDecorate, places, 6, 16), names.op(kDecorate, places_t, 2), names.op(72, places_t, 0, 35, 0);
    names.op(kDecorate, span_var, 34, set), names.op(kDecorate, span_var, 33, 0);
    names.op(kDecorate, places_var, 34, set), names.op(kDecorate, places_var, 33, 1);
    o.next = next;
    o.w.assign(in.begin(), in.begin() + 5);
    o.w.reserve(in.size() + 420);
    bool named = false, in_main = false, wrote = false;
    for (size_t k = 0; k < code.size(); k++) {
        const Ins& c = code[k];
        const uint32_t* a = &in[c.at];
        if (k == globals_end) o.w.insert(o.w.end(), g.w.begin(), g.w.end());
        if (c.op == kFunction) in_main = k == main_at;
        if (c.op == kEntryPoint) {
            std::vector<uint32_t> more;
            if (!had_vertex) more.push_back(vertex);
            if (!had_instance) more.push_back(instance);
            if (in[1] >= 0x00010400u) more.push_back(span_var), more.push_back(places_var);
            o.w.push_back((c.n + (uint32_t)more.size()) << 16 | kEntryPoint);
            o.w.insert(o.w.end(), a + 1, a + c.n);
            o.w.insert(o.w.end(), more.begin(), more.end());
            continue;
        }
        if (!named && (c.op == 19 || c.op == 20 || c.op == kTypeInt || c.op == kTypeFloat)) {
            named = true;
            o.w.insert(o.w.end(), names.w.begin(), names.w.end());
        }
        if (in_main && c.op == 253 /* OpReturn */) {
            uint32_t v = o.val(kLoad, vertex_type, vertex);
            if (vertex_type != u32) v = o.val(kBitcast, u32, v);
            uint32_t inst = o.val(kLoad, instance_type, instance);
            if (instance_type != u32) inst = o.val(kBitcast, u32, inst);
            const uint32_t first = o.val(kLoad, u32, o.val(kAccessChain, u_ptr, span_var, zero));
            const uint32_t count = o.val(kLoad, u32, o.val(kAccessChain, u_ptr, span_var, first_one));
            const uint32_t stride = o.val(kLoad, u32, o.val(kAccessChain, u_ptr, span_var, second));
            const uint32_t ibase = o.val(kLoad, u32, o.val(kAccessChain, u_ptr, span_var, third));
            const uint32_t local = o.val(kISub, u32, inst, ibase), inst_at = o.val(kIMul, u32, local, stride);
            const uint32_t n = o.val(kISub, u32, v, first), inside = o.val(176 /* OpULessThan */, boolean, n, count);
            const uint32_t at = o.val(kIAdd, u32, inst_at, o.val(169 /* OpSelect */, u32, inside, n, count));
            const uint32_t to = o.val(kAccessChain, v4_ptr, places_var, zero, at);
            o.op(62 /* OpStore */, to, o.val(kLoad, v4, position));
            wrote = true;
        }
        o.w.insert(o.w.end(), a, a + c.n);
    }
    o.w[3] = o.next;
    out = std::move(o.w);
    return named && wrote;
}

/// Whether a vertex stage does more to a mesh's places than its matrices: it samples a texture or takes a sine
/// (wind), or reads one of the words
/// the game's programs widen, push or raise a mesh by. object, shape: those blocks' descriptor bindings (kNone: none)
inline bool bends(const std::vector<uint32_t>& in, uint32_t object, uint32_t shape) {
    using namespace detail;
    std::unordered_map<uint32_t, uint32_t> constant, binding, pointee;
    std::unordered_map<uint32_t, bool> pair;
    for (size_t i = 5; i < in.size();) {
        const uint32_t n = in[i] >> 16, op = in[i] & 0xffff;
        if (!n || i + n > in.size()) return false;
        const uint32_t* a = &in[i];
        if (op == kDecorate && n == 4 && a[2] == 33) binding[a[1]] = a[3];
        else if (op == kConstant && n == 4) constant[a[2]] = a[3];
        else if (op == kTypeVector) pair[a[1]] = a[3] == 2;
        else if (op == kTypePointer) pointee[a[1]] = a[3];
        else if (op == kSampleExplicit || op == kFetch) return true;
        else if (op == 12 /* OpExtInst */ && n == 6 && (a[4] == 13 || a[4] == 14)) return true;   // (a sine or cosine: it sways)
        else if (op == kAccessChain && n == 6) {
            const auto b = binding.find(a[3]);
            const auto c = constant.find(a[5]);
            if (b != binding.end() && c != constant.end()) {
                const bool two = pair[pointee[a[1]]];
                for (uint32_t k = 0; k < (two ? 2u : 1u); k++) {
                    const uint32_t w = c->second * (two ? 2 : 1) + k;
                    if ((b->second == object && w == 138) || (b->second == shape && (w == 139 || w == 141))) return true;
                }
            }
        }
        i += n;
    }
    return false;
}

}   // namespace mkwvk::rt_patch
