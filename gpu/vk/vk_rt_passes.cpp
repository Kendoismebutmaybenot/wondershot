// The ray tracer's passes (vk_rt.h): the surface at every pixel, the rays from it, their answers gathered over frames and
// smoothed, and the three pictures the game's lit programs read (rt_lit_patch.h). After the game's depth prepass, before its
// lit draws. The chain's shape is Longshot's (vk_rt_ao.cpp, vk_rt_gi.cpp, MagicBeanDev, GPL-3.0).
#include "vk_rt.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstring>

#include "vk_builtin_spv.h"
#include "vk_draw.h"
#include "vk_gprof.h"
#include "vk_jobs.h"
#include "vk_menu.h"
#include "shaders/wrt_accumulate_comp_spv.h"
#include "shaders/wrt_filter_comp_spv.h"
#include "shaders/wrt_surface_comp_spv.h"
#include "shaders/wrt_trace_comp_spv.h"
#include "vk_work.h"   // (after the others: counts the commands that do GPU work, for full_barrier)

namespace mkwvk::rt {
namespace {
constexpr VkDescriptorType S = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, I = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,
                           T = VK_DESCRIPTOR_TYPE_ACCELERATION_STRUCTURE_KHR;

struct Image {
    VkImage image = VK_NULL_HANDLE;
    VmaAllocation memory = nullptr;
    VkImageView view = VK_NULL_HANDLE;
    VkFormat format = VK_FORMAT_UNDEFINED;
    uint32_t width = 0, height = 0;
};
struct Pass {
    VkDescriptorSetLayout set = VK_NULL_HANDLE;
    VkPipelineLayout layout = VK_NULL_HANDLE;
    VkPipeline pipeline = VK_NULL_HANDLE;
};
struct Slot { VkDescriptorType type; uint32_t count; };

struct State {
    Pass surface, trace, gather, smooth;
    VkSampler point = VK_NULL_HANDLE;
    Image place, normal, motion, raw[3], kept[2][3], guide[2], quick[2], between[3], light[3];
    VkDescriptorSetLayout light_layout = VK_NULL_HANDLE;
    VkDescriptorPool pool = VK_NULL_HANDLE;
    VkDescriptorSet set = VK_NULL_HANDLE;
    uint32_t cur = 0, width = 0, height = 0, scale = 0, parts = 0, turn = 0;
    unsigned epoch = 0, cuts = 0;
    uint64_t last = 0;
    const Texture* over = nullptr;
    bool last_ok = false;
    wonder_camera::Sample camera;
    float jitter[2]{};
    struct Dead { uint64_t frame, value; std::function<void()> free; };
    std::vector<Dead> dead;
};
State& st() {
    static State s;
    return s;
}

void drop(Image& im) {
    if (im.image)
        later([old = im] {
            vkDestroyImageView(dev.device, old.view, nullptr);
            destroy_image(old.image, old.memory);
        });
    im = {};
}
/// fresh: set when the image is a new one
bool make(VkCommandBuffer cmd, Image& im, VkFormat format, uint32_t w, uint32_t h, bool& fresh) {
    if (im.image && im.format == format && im.width == w && im.height == h) return true;
    drop(im);
    VkImageCreateInfo ic{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ic.imageType = VK_IMAGE_TYPE_2D, ic.format = format, ic.extent = {w, h, 1}, ic.mipLevels = 1, ic.arrayLayers = 1;
    ic.samples = VK_SAMPLE_COUNT_1_BIT, ic.tiling = VK_IMAGE_TILING_OPTIMAL;
    ic.usage = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT | (view() ? VK_IMAGE_USAGE_TRANSFER_SRC_BIT : 0);
    if (!create_image(ic, im.image, im.memory)) return im = {}, false;
    VkImageViewCreateInfo vc{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
    vc.image = im.image, vc.viewType = VK_IMAGE_VIEW_TYPE_2D, vc.format = format;
    vc.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    if (vkCreateImageView(dev.device, &vc, nullptr, &im.view) != VK_SUCCESS) {
        destroy_image(im.image, im.memory);
        return im = {}, false;
    }
    im.format = format, im.width = w, im.height = h;
    VkImageMemoryBarrier2 b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
    b.srcStageMask = VK_PIPELINE_STAGE_2_NONE, b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT;
    b.dstAccessMask = VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT;
    b.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED, b.newLayout = VK_IMAGE_LAYOUT_GENERAL;
    b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = im.image, b.subresourceRange = vc.subresourceRange;
    VkDependencyInfo di{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    di.imageMemoryBarrierCount = 1, di.pImageMemoryBarriers = &b;
    vkCmdPipelineBarrier2(cmd, &di);
    return fresh = true;
}

bool make(Pass& p, BuiltinSpv spv, std::initializer_list<Slot> slots, bool scene_textures) {
    std::vector<VkDescriptorSetLayoutBinding> b;
    for (const Slot& x : slots) b.push_back({(uint32_t)b.size(), x.type, x.count, VK_SHADER_STAGE_COMPUTE_BIT, nullptr});
    VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    li.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_PUSH_DESCRIPTOR_BIT_KHR;
    li.bindingCount = (uint32_t)b.size(), li.pBindings = b.data();
    if (vkCreateDescriptorSetLayout(dev.device, &li, nullptr, &p.set) != VK_SUCCESS) return false;
    const VkDescriptorSetLayout sets[2] = {p.set, scene_textures ? scene_textures_layout() : VK_NULL_HANDLE};
    if (scene_textures && !sets[1]) return false;
    const VkPushConstantRange pr{VK_SHADER_STAGE_COMPUTE_BIT, 0, 16};
    VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pi.setLayoutCount = scene_textures ? 2 : 1, pi.pSetLayouts = sets, pi.pushConstantRangeCount = 1, pi.pPushConstantRanges = &pr;
    if (vkCreatePipelineLayout(dev.device, &pi, nullptr, &p.layout) != VK_SUCCESS) return false;
    VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    mi.codeSize = spv.size, mi.pCode = spv.code;
    VkShaderModule m{};
    IntelDriverGate gate;
    if (extern_guarded_shader_module(&mi, &m) != VK_SUCCESS) return false;
    VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    ci.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_COMPUTE_BIT, m, "main", nullptr};
    ci.layout = p.layout;
    const bool ok = extern_guarded_compute(VK_NULL_HANDLE, &ci, &p.pipeline) == VK_SUCCESS;
    vkDestroyShaderModule(dev.device, m, nullptr);
    return ok;
}

/// The passes, made on a worker at the first frame that wants them (a driver takes up to some seconds): the game's own light
/// until they are there
bool make_once() {
    State& s = st();
    static std::atomic<int> state{0};   // (1 being made, 2 there, 3 not to be had)
    if (const int is = state.load(std::memory_order_acquire)) return is == 2;
    if (!light_layout() || !scene_textures_layout()) return state = 3, false;   // (made here: both threads ask for them)
    state = 1;
    jobs_push([&s] {
        VkSamplerCreateInfo si{VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};
        si.magFilter = si.minFilter = VK_FILTER_NEAREST;
        si.addressModeU = si.addressModeV = si.addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
        const bool ok = scene_make() && vkCreateSampler(dev.device, &si, nullptr, &s.point) == VK_SUCCESS &&
                        make(s.surface, BUILTIN_SPV(WRT_SURFACE_COMP_SPV), {{T, 1}, {S, 1}, {I, 1}, {I, 1}, {I, 1}}, true) &&
                        make(s.trace, BUILTIN_SPV(WRT_TRACE_COMP_SPV), {{T, 1}, {S, 1}, {S, 1}, {I, 1}, {I, 1}, {I, 1}}, true) &&
                        make(s.gather, BUILTIN_SPV(WRT_ACCUMULATE_COMP_SPV), {{S, 1}, {S, 1}, {S, 1}, {S, 3}, {S, 3}, {S, 1}, {I, 3}, {I, 1}, {S, 1}, {I, 1}}, false) &&
                        make(s.smooth, BUILTIN_SPV(WRT_FILTER_COMP_SPV), {{S, 1}, {S, 1}, {S, 3}, {S, 1}, {I, 3}}, false);
        logf("vk: rt: the passes %s", ok ? "are made" : "could not be made: no ray tracing in this run");
        state.store(ok ? 2 : 3, std::memory_order_release);
    }, false, nullptr, []() noexcept { state.store(3, std::memory_order_release); });
    return false;
}

/// A view of a depth texture's depth alone, one per image
VkImageView depth_of(Texture* t) {
    static VkImage image = VK_NULL_HANDLE;
    static VkImageView view = VK_NULL_HANDLE;
    static uint64_t gen = 0;
    if (view && image == t->image && gen == texture_destroy_generation()) return view;
    if (view) later([v = view] { vkDestroyImageView(dev.device, v, nullptr); });
    VkImageViewCreateInfo vc{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
    vc.image = t->image, vc.viewType = VK_IMAGE_VIEW_TYPE_2D, vc.format = t->format;
    vc.subresourceRange = {VK_IMAGE_ASPECT_DEPTH_BIT, 0, 1, 0, 1};
    if (vkCreateImageView(dev.device, &vc, nullptr, &view) != VK_SUCCESS) view = VK_NULL_HANDLE;
    image = t->image, gen = texture_destroy_generation();
    return view;
}

bool inverse(const double m[16], double out[16]) {   // (Gauss and Jordan, with pivots)
    double a[4][8];
    for (int r = 0; r < 4; r++)
        for (int c = 0; c < 8; c++) a[r][c] = c < 4 ? m[r * 4 + c] : c - 4 == r ? 1.0 : 0.0;
    for (int c = 0; c < 4; c++) {
        int p = c;
        for (int r = c + 1; r < 4; r++)
            if (std::fabs(a[r][c]) > std::fabs(a[p][c])) p = r;
        if (!(std::fabs(a[p][c]) > 1e-14)) return false;
        for (int k = 0; k < 8; k++) std::swap(a[c][k], a[p][k]);
        const double d = a[c][c];
        for (int k = 0; k < 8; k++) a[c][k] /= d;
        for (int r = 0; r < 4; r++) {
            if (r == c) continue;
            const double f = a[r][c];
            for (int k = 0; k < 8; k++) a[r][k] -= f * a[c][k];
        }
    }
    for (int r = 0; r < 4; r++)
        for (int c = 0; c < 4; c++) out[r * 4 + c] = a[r][c + 4];
    return true;
}
/// The camera's rows with z as the depth buffer holds it
void clip_rows(const wonder_camera::Sample& c, double m[16]) {
    for (int i = 0; i < 16; i++) m[i] = c.vp[i];
    if (c.minus_w)
        for (int i = 0; i < 4; i++) m[8 + i] = (m[8 + i] + m[12 + i]) * 0.5;
}
void columns(const double m[16], float out[16]) {
    for (int r = 0; r < 4; r++)
        for (int c = 0; c < 4; c++) out[c * 4 + r] = (float)m[r * 4 + c];
}

struct Writer {   // one pass's descriptors, in its bindings' order
    VkDescriptorImageInfo images[24];
    VkWriteDescriptorSet writes[10];
    VkWriteDescriptorSetAccelerationStructureKHR level{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET_ACCELERATION_STRUCTURE_KHR};
    uint32_t n = 0, k = 0;
    VkWriteDescriptorSet& next(VkDescriptorType t, uint32_t count) {
        VkWriteDescriptorSet& w = writes[n] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        w.dstBinding = n++, w.descriptorType = t, w.descriptorCount = count;
        return w;
    }
    Writer& top(const VkAccelerationStructureKHR& a) {
        level.accelerationStructureCount = 1, level.pAccelerationStructures = &a;
        next(T, 1).pNext = &level;
        return *this;
    }
    Writer& read(VkImageView v) { return images[k] = {st().point, v, VK_IMAGE_LAYOUT_GENERAL}, next(S, 1).pImageInfo = &images[k], k++, *this; }
    Writer& write(const Image& i) { return images[k] = {VK_NULL_HANDLE, i.view, VK_IMAGE_LAYOUT_GENERAL}, next(I, 1).pImageInfo = &images[k], k++, *this; }
    Writer& read3(const Image i[3]) {
        next(S, 3).pImageInfo = &images[k];
        for (int j = 0; j < 3; j++) images[k++] = {st().point, i[j].view, VK_IMAGE_LAYOUT_GENERAL};
        return *this;
    }
    Writer& write3(const Image i[3]) {
        next(I, 3).pImageInfo = &images[k];
        for (int j = 0; j < 3; j++) images[k++] = {VK_NULL_HANDLE, i[j].view, VK_IMAGE_LAYOUT_GENERAL};
        return *this;
    }
};
void run(VkCommandBuffer cmd, const char* name, const Pass& p, const Writer& w, const Built& scene, bool textures, uint32_t width, uint32_t height,
         uint32_t stride = 0, uint32_t last = 0) {
    GprofSpan gp(cmd, name);
    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, p.pipeline);
    vkCmdPushDescriptorSetKHR(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, p.layout, 0, w.n, w.writes);
    if (textures) vkCmdBindDescriptorSets(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, p.layout, 1, 1, &scene.textures, 0, nullptr);
    const struct { uint64_t scene; uint32_t stride, last; } pc{scene.scene, stride, last};
    vkCmdPushConstants(cmd, p.layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof pc, &pc);
    vkCmdDispatch(cmd, (width + 7) / 8, (height + 7) / 8, 1);
    full_barrier(cmd);
}
}   // namespace

void later(std::function<void()> f) { st().dead.push_back({texture_frame_no(), vk_retirement_value(), std::move(f)}); }

VkDescriptorSetLayout light_layout() {
    State& s = st();
    if (s.light_layout) return s.light_layout;
    VkDescriptorSetLayoutBinding b[3];
    for (uint32_t i = 0; i < 3; i++) b[i] = {i, VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, 1, VK_SHADER_STAGE_FRAGMENT_BIT, nullptr};
    VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    li.bindingCount = 3, li.pBindings = b;
    if (vkCreateDescriptorSetLayout(dev.device, &li, nullptr, &s.light_layout) != VK_SUCCESS) s.light_layout = VK_NULL_HANDLE;
    return s.light_layout;
}
VkDescriptorSet light_set() { return st().set; }
namespace {
void free_dead() {
    const uint64_t done = vk_timeline_completed(), now = texture_frame_no();
    // (moved out first: what is freed may ask for more to be)
    std::vector<State::Dead> due;
    std::erase_if(st().dead, [&](State::Dead& d) { return now - d.frame > 4 && d.value && d.value <= done ? (due.push_back(std::move(d)), true) : false; });
    for (State::Dead& d : due) d.free();
}
}   // namespace
void rest() {
    State& s = st();
    if (s.place.image) {
        for (Image* im : {&s.place, &s.normal, &s.motion, &s.guide[0], &s.guide[1], &s.quick[0], &s.quick[1]}) drop(*im);
        for (int i = 0; i < 3; i++)
            for (Image* im : {&s.raw[i], &s.kept[0][i], &s.kept[1][i], &s.between[i], &s.light[i]}) drop(*im);
        s.last_ok = false;
        scene_drop();
    }
    if (!s.dead.empty()) free_dead();
}
int view() {
    static const char* const e = getenv("RX_VK_RT_VIEW");
    if (!e || !*e) return 0;
    static const int v = atoi(e);
    return v;
}
void show(VkCommandBuffer cmd, Texture* scene) {
    State& s = st();
    static uint64_t shown = ~0ull;
    if (shown == texture_frame_no()) return;
    shown = texture_frame_no();
    const Image* of[] = {nullptr, &s.light[0], &s.light[1], &s.light[2], &s.place};
    const int v = view();
    if (v < 1 || v > 4 || !of[v]->image) return;
    full_barrier(cmd);
    VkImageBlit r{};
    r.srcSubresource = r.dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
    r.srcOffsets[1] = {(int32_t)of[v]->width, (int32_t)of[v]->height, 1};
    r.dstOffsets[1] = {(int32_t)s.width, (int32_t)s.height, 1};
    vkCmdBlitImage(cmd, of[v]->image, VK_IMAGE_LAYOUT_GENERAL, scene->image, VK_IMAGE_LAYOUT_GENERAL, 1, &r, VK_FILTER_NEAREST);
    full_barrier(cmd);
}
bool traced(const Texture* depth) {
    const State& s = st();
    return s.last_ok && s.last == texture_frame_no() && s.over == depth;
}

bool trace(VkCommandBuffer cmd, const FrameInput& in) {
    State& s = st();
    const auto began = std::chrono::steady_clock::now();
    const uint64_t now = texture_frame_no();
    if (s.last == now) return s.last_ok;   // (once a frame: the other views' lit draws keep the game's light)
    const uint64_t before = s.last;
    const bool before_ok = s.last_ok;
    s.last = now, s.last_ok = false;
    free_dead();
    if (!make_once() || !in.camera.valid || !in.depth) return false;
    const VkImageView depth = depth_of(in.depth);
    if (!depth) return false;

    const unsigned parts = mode();
    static const int env_quality = getenv("RX_VK_RT_QUALITY") ? atoi(getenv("RX_VK_RT_QUALITY")) : 0;   // (1 to 3, with RX_VK_RT)
    static const int env_full = getenv("RX_VK_RT_FULL") ? atoi(getenv("RX_VK_RT_FULL")) : -1;
    const auto level = [&](int row) { return (uint32_t)std::clamp(env_quality ? env_quality : row ? row : 2, 1, 3); };
    const uint32_t scale = (env_full >= 0 ? env_full : opts.rt_resolution) ? 1 : 2;
    const uint32_t w = in.width, h = in.height, lw = (w + scale - 1) / scale, lh = (h + scale - 1) / scale;
    bool fresh = false, light_fresh = false;
    constexpr VkFormat F16 = VK_FORMAT_R16G16B16A16_SFLOAT;
    constexpr VkFormat U32 = VK_FORMAT_R32G32_UINT, steps[3] = {VK_FORMAT_R8G8B8A8_UNORM, VK_FORMAT_B10G11R11_UFLOAT_PACK32, F16};
    bool ok = make(cmd, s.place, VK_FORMAT_R32G32B32A32_SFLOAT, w, h, fresh) && make(cmd, s.normal, U32, w, h, fresh) &&
              make(cmd, s.motion, U32, w, h, fresh);
    const bool wanted[3] = {(parts & (kSun | kAO | kLocal)) != 0, (parts & (kGI | kEmissive)) != 0, (parts & kReflections) != 0};
    for (int i = 0; i < 3 && ok; i++) {   // (the answers no part asks for: a texel, never read)
        const uint32_t iw = wanted[i] ? lw : 1, ih = wanted[i] ? lh : 1;
        ok = make(cmd, s.raw[i], steps[i], iw, ih, fresh) && make(cmd, s.between[i], steps[i], iw, ih, fresh) &&
             make(cmd, s.kept[0][i], F16, iw, ih, fresh) && make(cmd, s.kept[1][i], F16, iw, ih, fresh) &&
             make(cmd, s.light[i], F16, w, h, light_fresh);
    }
    for (int i = 0; i < 2 && ok; i++) ok = make(cmd, s.guide[i], U32, lw, lh, fresh) && make(cmd, s.quick[i], F16, lw, lh, fresh);
    if (!ok) {
        static std::atomic<int> told{0};
        if (told++ < 5) logf("vk: rt: no memory for the pictures at %ux%u: the game's own light", w, h);
        return false;
    }
    if (light_fresh || !s.set) {
        // (a pool a set: the old one's may still be bound in a recording)
        if (s.pool) later([pool = s.pool] { vkDestroyDescriptorPool(dev.device, pool, nullptr); });
        s.pool = VK_NULL_HANDLE, s.set = VK_NULL_HANDLE;
        VkDescriptorPoolSize ps{VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, 3};
        VkDescriptorPoolCreateInfo pi{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
        pi.maxSets = 1, pi.poolSizeCount = 1, pi.pPoolSizes = &ps;
        if (vkCreateDescriptorPool(dev.device, &pi, nullptr, &s.pool) != VK_SUCCESS) return s.pool = VK_NULL_HANDLE, false;
        VkDescriptorSetAllocateInfo ai{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
        ai.descriptorPool = s.pool, ai.descriptorSetCount = 1, ai.pSetLayouts = &s.light_layout;
        if (vkAllocateDescriptorSets(dev.device, &ai, &s.set) != VK_SUCCESS) return s.set = VK_NULL_HANDLE, false;
        VkDescriptorImageInfo info[3];
        VkWriteDescriptorSet wr[3];
        for (uint32_t i = 0; i < 3; i++) {
            info[i] = {VK_NULL_HANDLE, s.light[i].view, VK_IMAGE_LAYOUT_GENERAL};
            wr[i] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
            wr[i].dstSet = s.set, wr[i].dstBinding = i, wr[i].descriptorCount = 1;
            wr[i].descriptorType = VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, wr[i].pImageInfo = &info[i];
        }
        vkUpdateDescriptorSets(dev.device, 3, wr, 0, nullptr);
    }

    float reproject[16];
    SceneBlock b{};
    b.reset = fresh || !before_ok || now - before > 2 || s.scale != scale || s.parts != parts || s.epoch != settings_epoch() ||
              s.cuts != camera_cuts() || !wonder_camera::reprojection(in.camera, s.camera, reproject);
    double clip[16], world[16], then[16];
    clip_rows(in.camera, clip), clip_rows(b.reset ? in.camera : s.camera, then);
    if (!inverse(clip, world)) return false;
    columns(clip, b.clip_of_world), columns(world, b.world_of_clip), columns(then, b.clip_before);
    b.width = w, b.height = h, b.low_width = lw, b.low_height = lh, b.scale = scale, b.frame = s.turn++, b.parts = parts;
    std::memcpy(b.jitter, in.jitter, sizeof b.jitter), std::memcpy(b.jitter_before, b.reset ? in.jitter : s.jitter, sizeof b.jitter);
    constexpr uint32_t ao_rays[4] = {1, 1, 2, 4}, gi_rays[4] = {1, 1, 1, 2}, refl_rays[4] = {1, 1, 1, 2};
    b.ao_rays = ao_rays[level(opts.rt_ao)], b.gi_rays = gi_rays[level(opts.rt_gi)], b.refl_rays = refl_rays[level(opts.rt_reflections)];
    b.light_rays = 1;
    // (even at its least a little more light is bounced than there is: the levels are flat layers, with little to bounce it)
    static const int env_strength = getenv("RX_VK_RT_STRENGTH") ? atoi(getenv("RX_VK_RT_STRENGTH")) : -1;
    constexpr struct { float strength, ao_reach, sun_reach, bounce, layers; } looks[3] = {{1, 2.5f, 12, 1.6f, 0}, {1.6f, 3.5f, 13, 3.2f, 3}, {2.3f, 5, 15, 5.5f, 2}};
    const auto& look = looks[std::clamp(env_strength >= 0 ? env_strength : opts.rt_strength, 0, 2)];
    b.strength = look.strength, b.ao_reach = look.ao_reach, b.sun_reach = look.sun_reach, b.bounce = look.bounce, b.layers = look.layers;
    // (what stands in for a course's flatness goes as the camera turns from it: a course is faced squarely, the maps are whole
    // places seen from above, by 22 to 25 degrees)
    const double across = std::sqrt(clip[8] * clip[8] + clip[9] * clip[9] + clip[10] * clip[10]);
    const float side_on = across > 0 ? std::clamp(((float)(std::fabs(clip[10]) / across) - 0.95f) / 0.03f, 0.f, 1.f) : 1.f;
    b.bounce = std::lerp(1.f, look.bounce, side_on), b.layers = side_on > 0.5f ? look.layers : 0;
    b.whole = side_on > 0.5f ? 0.f : 1.f, b.sun_reach = std::lerp(40.f, look.sun_reach, side_on);
    b.gi_reach = 12, b.sun_spread = 0.02f;
    const float* e = in.environment;
    const float l = std::sqrt(e[92] * e[92] + e[93] * e[93] + e[94] * e[94]);
    for (int i = 0; i < 3; i++) {
        b.sun[i] = e[20 + i];
        b.above[i] = e[4 + i], b.below[i] = e[8 + i];
    }
    // The game's sun runs nearly along the playfield, over scenery that is flat cards a little apart: at its own slant a card's
    // shadow would land blocks away from it, a stray strip. Its rays take the same way across, with depth enough to stay near
    // (in some courses it even comes from behind them, as a rim light: its shadows fall from the front all the same)
    if (l > 1e-4f) {
        const float x = -e[92] / l, y = -e[93] / l, z = -e[94] / l, flat = std::sqrt(x * x + y * y);
        const float deep = std::lerp(z, std::max(z, 0.7f * flat), side_on), n = 1 / std::sqrt(flat * flat + deep * deep);
        b.sun_to[0] = x * n, b.sun_to[1] = y * n, b.sun_to[2] = deep * n;
    }
    Built scene;
    if (!scene_build(cmd, in.depth, b, in.lights, in.lights_size, in.sky, scene)) return false;

    full_barrier(cmd);   // (the prepass's depth, before it is read)
    const uint32_t was = s.cur, to = s.cur ^ 1;
    s.cur = to;
    run(cmd, "rt: surface", s.surface, Writer().top(scene.top).read(depth).write(s.place).write(s.normal).write(s.motion), scene, true, w, h);
    run(cmd, "rt: rays", s.trace, Writer().top(scene.top).read(s.place.view).read(s.normal.view).write(s.raw[0]).write(s.raw[1]).write(s.raw[2]),
        scene, true, lw, lh);
    run(cmd, "rt: gathering", s.gather, Writer().read(s.place.view).read(s.normal.view).read(s.motion.view).read3(s.raw).read3(s.kept[was])
                           .read(s.guide[was].view).write3(s.kept[to]).write(s.guide[to]).read(s.quick[was].view).write(s.quick[to]), scene, false, lw, lh);
    const Image *from = s.kept[to], *into = s.between;
    for (const uint32_t stride : {1u, 2u, 4u, 8u}) {
        run(cmd, "rt: smoothing", s.smooth, Writer().read(s.place.view).read(s.normal.view).read3(from).read(s.guide[to].view).write3(into), scene, false,
            lw, lh, stride);
        from = into, into = into == s.between ? s.raw : s.between;
    }
    run(cmd, "rt: smoothing", s.smooth, Writer().read(s.place.view).read(s.normal.view).read3(from).read(s.guide[to].view).write3(s.light), scene, false,
        w, h, 0, 1);
    s.camera = in.camera, std::memcpy(s.jitter, in.jitter, sizeof s.jitter);
    s.width = w, s.height = h, s.scale = scale, s.parts = parts, s.epoch = settings_epoch(), s.cuts = camera_cuts();
    s.last_ok = true, s.over = in.depth;
    static const bool log = env_on("RX_VK_RT_LOG");
    static uint64_t frames = 0;
    static double spent = 0, most = 0;
    const double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - began).count();
    spent += ms, most = std::max(most, ms);
    if (frames++ == 0 || (log && frames % 120 == 0)) {
        char line[400];
        scene_stats(line, sizeof line);
        logf("vk: rt: frame %llu at %ux%u, rays at %ux%u, parts %#x, reset %u: %s", (unsigned long long)now, w, h, lw, lh, parts, b.reset, line);
        logf("vk: rt: recording it %.3f ms a frame, the longest %.3f ms", spent / (frames > 1 ? 120 : 1), most);
        spent = most = 0;
        logf("vk: rt: sun (%.3f %.3f %.3f) from (%.3f %.3f %.3f), sky (%.3f %.3f %.3f), ground (%.3f %.3f %.3f), lights' block %zu bytes",
             b.sun[0], b.sun[1], b.sun[2], b.sun_to[0], b.sun_to[1], b.sun_to[2], b.above[0], b.above[1], b.above[2], b.below[0],
             b.below[1], b.below[2], in.lights_size);
    }
    return true;
}

}   // namespace mkwvk::rt
