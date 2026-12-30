// The game's lit programs copied to read the traced light (vk_rt.h, rt_lit_patch.h). A copy has a key of its own and is kept
// out of the program cache and the pipeline notes, which stay the game's; its pipelines are in the driver's cache as any.
#include "vk_rt.h"

#include <cstring>
#include <mutex>
#include <unordered_map>

#include "rt_lit_patch.h"
#include "vk_jobs.h"
#include "vk_progcache.h"
#include "zstd.h"

namespace mkwvk::rt {
namespace {
/// Whether the fragment stage cuts holes (OpKill, OpTerminateInvocation, OpDemoteToHelperInvocation)
bool discards(const std::vector<uint32_t>& in) {
    for (size_t i = 5; i < in.size();) {
        const uint32_t n = in[i] >> 16, op = in[i] & 0xffff;
        if (!n) break;
        if (op == 252 || op == 4416 || op == 5380) return true;
        i += n;
    }
    return false;
}
std::unordered_map<const Program*, std::unique_ptr<Lit>>& lits() {
    static std::unordered_map<const Program*, std::unique_ptr<Lit>> m;
    return m;
}
std::unordered_map<const Program*, std::unique_ptr<Bend>>& bend_map() {
    static std::unordered_map<const Program*, std::unique_ptr<Bend>> m;
    return m;
}
std::unordered_map<const Program*, std::unique_ptr<Bend>>& places_map() {
    static std::unordered_map<const Program*, std::unique_ptr<Bend>> m;
    return m;
}
/// p's fields for a copy (salt: which copy), its stages' code still the game's
std::unique_ptr<Program> copy_of(const Program& p, uint64_t salt) {
    auto v = std::make_unique<Program>();
    v->key = (code_key(p) ^ salt) * 0x9e3779b97f4a7c15ull ^ p.key;
    v->key_base = code_key(p), v->variant = p.variant, v->answers = p.answers, v->questions = p.questions;
    for (int i = 0; i < 4; i++) v->codes[i] = p.codes[i];
    v->stages = p.stages;
    return v;
}
/// The copy's modules, `change` done to the code of one stage. false: none left behind
template <class F> bool make_modules(Program& c, VkShaderStageFlagBits stage, F&& change) {
    bool ok = true;
    for (Stage& st : c.stages) {
        std::vector<uint32_t> code;
        ok = ok && program_stage_code(st, code);
        st.module = VK_NULL_HANDLE;
        st.code_at = 0, st.code_words = 0, st.record_at = 0, st.record_size = 0;
        if (ok && st.vk_stage == stage) ok = change(code);
        if (!ok) continue;
        st.code_hash_a = st.code_hash_b = 0;
        st.module = make_module(code, c.key);
        ok = st.module != VK_NULL_HANDLE;
    }
    if (!ok)
        for (Stage& st : c.stages)
            if (st.module) vkDestroyShaderModule(dev.device, st.module, nullptr), st.module = VK_NULL_HANDLE;
    return ok;
}
}   // namespace

namespace {
std::mutex code_mu;
std::unordered_map<spirv_pack::Hash, std::vector<uint8_t>, spirv_pack::HashHash> codes;   // (its words' number, then zstd)
}   // namespace
void code_keep(const spirv_pack::Hash& h, const std::vector<uint32_t>& spirv) {
    // (Wonder's object motion patches vertex programs as the ray tracer's copies do, without needing ray tracing)
    if ((!supported() && !dev.features.vertexPipelineStoresAndAtomics) || spirv.empty()) return;
    {
        std::lock_guard lk(code_mu);
        if (codes.count(h)) return;
    }
    std::vector<uint8_t> small(8 + ZSTD_compressBound(spirv.size() * 4));
    const uint64_t words = spirv.size();
    std::memcpy(small.data(), &words, 8);
    const size_t n = ZSTD_compress(small.data() + 8, small.size() - 8, spirv.data(), spirv.size() * 4, 1);
    if (ZSTD_isError(n)) return;
    small.resize(8 + n), small.shrink_to_fit();
    std::lock_guard lk(code_mu);
    codes.emplace(h, std::move(small));
}
void code_keep_all(const Program& p, const std::vector<std::vector<uint32_t>>& spirv) {
    for (size_t k = 0; (supported() || dev.features.vertexPipelineStoresAndAtomics) && k < p.stages.size(); k++) {
        const spirv_pack::Hash h = spirv_pack::hash_words(spirv[k].data(), spirv[k].size());
        p.stages[k].code_hash_a = h.a, p.stages[k].code_hash_b = h.b;
        code_keep(h, spirv[k]);
    }
}
bool code_kept(const spirv_pack::Hash& h, std::vector<uint32_t>& spirv) {
    std::lock_guard lk(code_mu);
    const auto it = codes.find(h);
    if (it == codes.end()) return false;
    uint64_t words = 0;
    std::memcpy(&words, it->second.data(), 8);
    spirv.resize((size_t)words);
    return ZSTD_decompress(spirv.data(), spirv.size() * 4, it->second.data() + 8, it->second.size() - 8) == words * 4;
}

namespace {
Bend* places_copy(const Program& p, std::unordered_map<const Program*, std::unique_ptr<Bend>>& map, bool any) {
    auto& slot = map[&p];
    if (slot) return slot.get();
    slot = std::make_unique<Bend>();
    Bend* l = slot.get();
    uint32_t binding = 0, object = rt_patch::kNone, shape = rt_patch::kNone;
    bool vertex = false;
    for (const Stage& st : p.stages) {
        const bool v = st.vk_stage == VK_SHADER_STAGE_VERTEX_BIT;
        vertex |= v;
        for (const auto& d : st.info.constant_buffer_descriptors) {
            if (v && d.index == 4) object = binding;
            if (v && d.index == 5) shape = binding;
            binding++;
        }
        binding += (uint32_t)(st.info.storage_buffers_descriptors.size() + st.info.texture_buffer_descriptors.size() +
                              st.info.image_buffer_descriptors.size() + st.info.texture_descriptors.size() + st.info.image_descriptors.size());
    }
    if (!vertex || !dev.features.vertexPipelineStoresAndAtomics) {
        l->state.store(2, std::memory_order_release);
        return l;
    }
    auto v = std::make_shared<std::unique_ptr<Program>>(copy_of(p, any ? 0x776f6e646d6f766eull : 0x776f6e6462656e64ull));
    jobs_push([l, v, object, shape, any] {
        Program& c = **v;
        bool bent = false;
        const bool ok = make_modules(c, VK_SHADER_STAGE_VERTEX_BIT, [&](std::vector<uint32_t>& code) {
            std::vector<uint32_t> patched;
            bent = rt_patch::bends(code, object, shape);
            if ((!bent && !any) || !rt_patch::patch_places(code, 1, patched)) return false;
            code = std::move(patched);
            return true;
        });
        if (any) l->sways.store(bent, std::memory_order_relaxed);
        if (bent && !any)
            logf("vk: rt: vertex program %016llx bends its meshes: %s", (unsigned long long)c.key_base,
                 ok ? "traced as it draws them" : "traced at rest");
        if (ok) l->program = std::move(*v), l->program->ready.store(true, std::memory_order_release);
        l->state.store(ok ? 1 : 2, std::memory_order_release);
    });
    return l;
}
}   // namespace

Bend* bend_of(const Program& p) { return places_copy(p, bend_map(), false); }
Bend* places_of(const Program& p) { return places_copy(p, places_map(), true); }

Lit* lit_of(const Program& p) {
    auto& slot = lits()[&p];
    if (slot) return slot.get();
    slot = std::make_unique<Lit>();
    Lit* l = slot.get();
    // (the copy's fields here, on the thread that draws; its code and modules on a worker)
    auto v = std::make_shared<std::unique_ptr<Program>>(copy_of(p, 0x776f6e6465727274ull));
    const Program& c = **v;
    using Kind = rt_patch::Where::Kind;
    rt_patch::Where where;
    uint32_t binding = 0, material = ~0u;
    bool fragment = false;
    for (const Stage& st : c.stages) {
        const bool f = st.vk_stage == VK_SHADER_STAGE_FRAGMENT_BIT;
        fragment |= f;
        for (const auto& d : st.info.constant_buffer_descriptors) {
            if (f && d.index == 4) material = binding, l->material = 1;
            if (f && d.index == 5) where.environment = binding, l->environment = 2;
            if (f && d.index == 7) where.lights = binding, l->lights = 4;
            binding++;
        }
        binding += (uint32_t)(st.info.storage_buffers_descriptors.size() + st.info.texture_buffer_descriptors.size() +
                              st.info.image_buffer_descriptors.size());
        if (f) l->first_texture = binding;
        for (const auto& d : st.info.texture_descriptors) {
            if (f && d.cbuf_index == 2)   // (the driver's texture bank)
                where.bank(d.type == Shader::TextureType::ColorArrayCube ? Kind::CubeArray : d.type == Shader::TextureType::ColorCube ? Kind::Cube : Kind::Other,
                           d.cbuf_offset, binding);
            binding++;
        }
        binding += (uint32_t)st.info.image_descriptors.size();
    }
    if (where.irradiance != rt_patch::kNone) l->sky = where.irradiance;
    l->where = where;
    if (!fragment || p.compute || p.mesh || p.fallback || where.irradiance == rt_patch::kNone || where.environment == rt_patch::kNone) {
        l->state.store(2, std::memory_order_release);
        return l;
    }
    jobs_push([l, v, where, material] {
        Program& c = **v;
        rt_patch::Found found;
        const bool ok = make_modules(c, VK_SHADER_STAGE_FRAGMENT_BIT, [&](std::vector<uint32_t>& code) {
            std::vector<uint32_t> patched;
            l->cuts = discards(code), l->glow = rt_patch::glow_of(code, material, where.environment);
            if (!rt_patch::patch(code, where, 1, patched, found)) return false;
            code = std::move(patched);
            return true;
        });
        static std::atomic<int> told{0};
        if (told++ < 80)
            logf("vk: rt: lit program %016llx: %s (sun %d, shadow map %d, occlusion %d + %d, lamps %d, irradiance %d, reflections %d + %d%s%s)",
                 (unsigned long long)c.key_base, ok ? "takes the traced light" : "stays the game's", found.sun, found.shadow, found.occlusion, found.around,
                 found.local, found.irradiance, found.glossy, found.mirror, l->cuts ? ", cuts holes" : "", !l->glow.any ? "" : l->glow.ramp ? ", glows by its edge" : l->glow.colour ? ", glows in its colour" : ", glows by a picture");
        if (ok) l->program = std::move(*v), l->program->ready.store(true, std::memory_order_release);
        l->state.store(ok ? 1 : 2, std::memory_order_release);
    });
    return l;
}

Program* lit_guided(Lit& l, const Program& p) {
    const int state = l.guided_state.load(std::memory_order_acquire);
    if (state) return state == 1 ? l.guided.get() : nullptr;
    // (a stage that writes images, in a fragment stage)
    if (!dev.features.fragmentStoresAndAtomics) return l.guided_state.store(2), nullptr;
    l.guided_state.store(3);
    auto v = std::make_shared<std::unique_ptr<Program>>(copy_of(p, 0x776f6e6467756964ull));
    jobs_push([&l, v] {
        Program& c = **v;
        const bool ok = make_modules(c, VK_SHADER_STAGE_FRAGMENT_BIT, [&](std::vector<uint32_t>& code) {
            std::vector<uint32_t> patched;
            rt_patch::Found found;
            if (!rt_patch::patch(code, l.where, 1, patched, found, true)) return false;
            code = std::move(patched);
            return true;
        });
        static std::atomic<int> told{0};
        if (!ok && told++ < 40)
            logf("vk: rt: lit program %016llx writes no guides: they come from the picture", (unsigned long long)c.key_base);
        if (ok) l.guided = std::move(*v), l.guided->ready.store(true, std::memory_order_release);
        l.guided_state.store(ok ? 1 : 2, std::memory_order_release);
    });
    return nullptr;
}

}   // namespace mkwvk::rt
