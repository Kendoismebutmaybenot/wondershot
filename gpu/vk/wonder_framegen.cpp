// Wonder's frame generation (wonder_framegen_run.h): which engine runs, what one game frame gives it, and the UI layer.
// Everything a generated frame shows comes from the game's own newest frames; nothing of it advances the game.
#include "wonder_framegen_run.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstring>
#include <mutex>

#include "dlss_math.h"
#include "vk_builtin_spv.h"
#include "vk_dlss.h"
#include "vk_draw.h"
#include "vk_ffx_fg.h"
#include "vk_fsr3fi.h"
#include "vk_menu.h"
#include "vk_streamline.h"
#include "vk_temporal.h"
#include "vk_texture.h"
#include "wonder_fsr_depth.h"

#include "shaders/wonder_depth_comp_spv.h"
#include "shaders/wonder_fg_motion_comp_spv.h"
#include "shaders/wonder_ui_comp_spv.h"
#include "shaders/wonder_ui_over_comp_spv.h"
#include "vk_work.h"   // (last: counts the commands that do GPU work, for full_barrier)

namespace mkwvk::wonder_fg {
namespace {

struct Img {
    VkImage image = VK_NULL_HANDLE;
    VmaAllocation memory = nullptr;
    VkImageView view = VK_NULL_HANDLE;     // (in the format a shader reads the encoded values in)
    VkImageView render = VK_NULL_HANDLE;   // (in the format the game's draw writes it through, when another)
    VkFormat format = VK_FORMAT_UNDEFINED, render_format = VK_FORMAT_UNDEFINED;
    uint32_t w = 0, h = 0;
};

void drop(Img& i) {
    if (!i.image) return;
    std::vector<VkImageView> views{i.view};
    if (i.render && i.render != i.view) views.push_back(i.render);
    destroy_image_later(i.image, i.memory, std::move(views));
    i = {};
}

/// The image made (again, at another size or format) and in GENERAL
bool make(VkCommandBuffer cmd, Img& i, uint32_t w, uint32_t h, VkFormat format, VkImageUsageFlags usage,
          VkFormat read_format = VK_FORMAT_UNDEFINED, VkFormat render_format = VK_FORMAT_UNDEFINED) {
    if (read_format == VK_FORMAT_UNDEFINED) read_format = format;
    if (render_format == VK_FORMAT_UNDEFINED) render_format = read_format;
    if (i.image && i.w == w && i.h == h && i.format == format && i.render_format == render_format) return true;
    drop(i);
    VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ci.imageType = VK_IMAGE_TYPE_2D;
    ci.format = format;
    ci.extent = {w, h, 1};
    ci.mipLevels = ci.arrayLayers = 1;
    ci.samples = VK_SAMPLE_COUNT_1_BIT;
    ci.usage = usage;
    if (read_format != format || render_format != format) ci.flags = VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT;
    Img made;
    if (!create_image(ci, made.image, made.memory)) return false;
    VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
    vi.image = made.image;
    vi.viewType = VK_IMAGE_VIEW_TYPE_2D;
    vi.format = read_format;
    vi.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    if (vkCreateImageView(dev.device, &vi, nullptr, &made.view) != VK_SUCCESS) {
        destroy_image(made.image, made.memory);
        return false;
    }
    made.render = made.view;
    if (render_format != read_format) {
        vi.format = render_format;
        if (vkCreateImageView(dev.device, &vi, nullptr, &made.render) != VK_SUCCESS) {
            vkDestroyImageView(dev.device, made.view, nullptr);
            destroy_image(made.image, made.memory);
            return false;
        }
    }
    made.format = format, made.render_format = render_format, made.w = w, made.h = h;
    VkImageMemoryBarrier2 b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
    b.srcStageMask = b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT;
    b.dstAccessMask = VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT;
    b.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED, b.newLayout = VK_IMAGE_LAYOUT_GENERAL;
    b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = made.image;
    b.subresourceRange = vi.subresourceRange;
    VkDependencyInfo di{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    di.imageMemoryBarrierCount = 1, di.pImageMemoryBarriers = &b;
    vkCmdPipelineBarrier2(cmd, &di);
    i = made;
    return true;
}

struct Pipe {
    VkDescriptorSetLayout set = VK_NULL_HANDLE;
    VkPipelineLayout layout = VK_NULL_HANDLE;
    VkPipeline pipe = VK_NULL_HANDLE;
    bool failed = false;
};

bool make_pipe(Pipe& p, const uint32_t* code, size_t bytes, std::initializer_list<VkDescriptorType> types, uint32_t push) {
    if (p.pipe) return true;
    if (p.failed || !dev.push_descriptor) return false;
    p.failed = true;
    std::vector<VkDescriptorSetLayoutBinding> b;
    for (VkDescriptorType t : types) b.push_back({(uint32_t)b.size(), t, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr});
    VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    li.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_PUSH_DESCRIPTOR_BIT_KHR;
    li.bindingCount = (uint32_t)b.size(), li.pBindings = b.data();
    if (vkCreateDescriptorSetLayout(dev.device, &li, nullptr, &p.set) != VK_SUCCESS) return false;
    const VkPushConstantRange pr{VK_SHADER_STAGE_COMPUTE_BIT, 0, push};
    VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pi.setLayoutCount = 1, pi.pSetLayouts = &p.set;
    pi.pushConstantRangeCount = 1, pi.pPushConstantRanges = &pr;
    if (vkCreatePipelineLayout(dev.device, &pi, nullptr, &p.layout) != VK_SUCCESS) return false;
    VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    mi.codeSize = bytes, mi.pCode = code;
    VkShaderModule m = VK_NULL_HANDLE;
    if (vkCreateShaderModule(dev.device, &mi, nullptr, &m) != VK_SUCCESS) return false;
    VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    ci.stage.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
    ci.stage.stage = VK_SHADER_STAGE_COMPUTE_BIT;
    ci.stage.module = m, ci.stage.pName = "main";
    ci.layout = p.layout;
    const VkResult r = vkCreateComputePipelines(dev.device, VK_NULL_HANDLE, 1, &ci, nullptr, &p.pipe);
    vkDestroyShaderModule(dev.device, m, nullptr);
    if (r != VK_SUCCESS) return p.pipe = VK_NULL_HANDLE, false;
    p.failed = false;
    return true;
}

/// Bindings in order: a sampler for a sampled image, none for a storage image
void dispatch(VkCommandBuffer cmd, const Pipe& p, std::initializer_list<std::pair<VkImageView, VkSampler>> bindings,
              uint32_t w, uint32_t h, const void* push, uint32_t push_bytes) {
    VkDescriptorImageInfo ii[8];
    VkWriteDescriptorSet ws[8];
    uint32_t n = 0;
    for (const auto& [view, sampler] : bindings) {
        ii[n] = {sampler, view, VK_IMAGE_LAYOUT_GENERAL};
        ws[n] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        ws[n].dstBinding = n, ws[n].descriptorCount = 1;
        ws[n].descriptorType = sampler ? VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER : VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
        ws[n].pImageInfo = &ii[n];
        n++;
    }
    full_barrier(cmd);
    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, p.pipe);
    vkCmdPushDescriptorSetKHR(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, p.layout, 0, n, ws);
    vkCmdPushConstants(cmd, p.layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, push_bytes, push);
    vkCmdDispatch(cmd, (w + 7) / 8, (h + 7) / 8, 1);
    full_barrier(cmd);
    descriptors_disturbed();
}

constexpr int kFrames = 3;   // (a frame's images stay as they are while the two after it are made)

struct Slot {
    Img depth, motion, mask, scene, hud, backup, before, back, output, ui, layer_hud;
    bool has_scene = false, toned = false, masked = false, has_hud = false, reset = false;
    const Texture* picture = nullptr;
    const Texture* window = nullptr;
    uint32_t render_width = 0, render_height = 0;
    float jitter[2]{};
    Camera camera;
    fsr3_math::Camera fsr{};
};

struct Core {
    Slot slots[kFrames];
    int cur = 0, taken = 0;
    Frame frame;
    Pipe depth, clean, ui, over;
    VkSampler point = VK_NULL_HANDLE, linear = VK_NULL_HANDLE;
    Use last = Use::off;
    uint32_t settings_key = 0;
    std::chrono::steady_clock::time_point taken_at{};
    // (the counts, any thread's)
    std::atomic<bool> cut{false}, dirty{false};
    std::atomic<int> running{Off}, failed[3]{};
    std::atomic<float> presented{0};
    std::mutex counts;
    int shown = 0;
    std::chrono::steady_clock::time_point window_at{}, made_at{};
};
Core& st() {
    static Core s;
    return s;
}

bool samplers() {
    Core& s = st();
    if (s.point && s.linear) return true;
    VkSamplerCreateInfo ci{VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};
    ci.addressModeU = ci.addressModeV = ci.addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
    if (!s.point && vkCreateSampler(dev.device, &ci, nullptr, &s.point) != VK_SUCCESS) return false;
    ci.magFilter = ci.minFilter = VK_FILTER_LINEAR;
    return s.linear || vkCreateSampler(dev.device, &ci, nullptr, &s.linear) == VK_SUCCESS;
}

/// Without a window (a test), only when asked: RX_VK_WONDER_FG_OFFSCREEN=1
bool window_ok() {
    if (!dev.offscreen) return true;
    static const bool asked = getenv("RX_VK_WONDER_FG_OFFSCREEN") && atoi(getenv("RX_VK_WONDER_FG_OFFSCREEN")) != 0;
    return asked;
}

bool focused() {
#ifdef _WIN32
    DWORD owner = 0;
    const HWND w = GetForegroundWindow();
    if (w) GetWindowThreadProcessId(w, &owner);
    return dev.offscreen || owner == GetCurrentProcessId();
#else
    return true;
#endif
}

/// The camera as the engines take it (Camera): column-vector rows, the clip depth the given depth image holds
bool camera_of(const Scene& in, const wonder_fsr::Depth& d, bool projective, bool dlss, Camera& out, bool& history) {
    const auto identity = [](float* m) {
        for (int i = 0; i < 16; i++) m[i] = i % 5 == 0 ? 1.0f : 0.0f;
    };
    const auto mul = [](const float* a, const float* b, float* o) {
        float r[16];
        for (int i = 0; i < 4; i++)
            for (int j = 0; j < 4; j++) {
                double sum = 0;
                for (int k = 0; k < 4; k++) sum += (double)a[i * 4 + k] * b[k * 4 + j];
                r[i * 4 + j] = (float)sum;
            }
        std::memcpy(o, r, sizeof r);
    };
    const auto inverse = [&](const float* m, float* o) {
        static const float unit[16] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1};
        return dlss_math::reprojection(m, unit, o);   // (m's inverse, then unit)
    };
    identity(out.view_to_clip), identity(out.clip_to_view), identity(out.to_prev), identity(out.from_prev);
    history = false;
    if (!in.camera.valid) return false;
    /// view = P^-1 * VP of the game's, and the clip space of the depth image: reversed perspective (projective), else the
    /// game's own with z in [0, w]
    const auto of = [&](const wonder_camera::Sample& s, float* view, float* clip) {
        float ip[16];
        if (!inverse(s.projection, ip)) return false;
        mul(ip, s.vp, view);
        std::memcpy(clip, s.projection, sizeof(float) * 16);
        if (projective && d.valid) {
            const float n = d.camera.near_plane, f = d.camera.far_plane;
            const float x = d.camera.tan_half_fov_x > 0 ? 1.0f / d.camera.tan_half_fov_x : 1.0f;
            const float y = d.camera.fov_y > 0 ? 1.0f / std::tan(d.camera.fov_y * 0.5f) : 1.0f;
            const bool infinite = !(f < 1e30f);
            const float m[16] = {x, 0, 0, 0, 0, y, 0, 0, 0, 0, infinite ? 0.0f : n / (f - n), infinite ? n : f * n / (f - n),
                                 0, 0, -1, 0};
            std::memcpy(clip, m, sizeof m);
        } else if (s.minus_w) {
            for (int j = 0; j < 4; j++) clip[8 + j] = 0.5f * clip[8 + j] + 0.5f * clip[12 + j];
        }
        return true;
    };
    float view[16], inv_view[16];
    if (!of(in.camera, view, out.view_to_clip) || !inverse(view, inv_view) ||
        !inverse(out.view_to_clip, out.clip_to_view))
        return false;
    for (int i = 0; i < 3; i++) {
        out.right[i] = inv_view[i * 4 + 0];
        out.up[i] = inv_view[i * 4 + 1];
        out.fwd[i] = -inv_view[i * 4 + 2];
        out.pos[i] = inv_view[i * 4 + 3];
    }
    out.ortho = !(projective && d.valid) && !wonder_camera::perspective(in.camera.projection);
    out.aspect = in.camera.projection[0] != 0 ? std::fabs(in.camera.projection[5] / in.camera.projection[0]) : 16.0f / 9.0f;
    if (d.valid) out.near_z = d.camera.near_plane, out.far_z = std::min(d.camera.far_plane, 1e9f), out.fov_y = d.camera.fov_y;
    float previous_view[16], previous_clip[16], t[16];
    if (dlss && projective && d.valid && !wonder_camera::perspective(in.camera.projection)) {
        // (a flat course for DLSS: its picture slides the same at every distance, which no perspective camera's matrices say.
        // Clip now to clip before is the slide itself, on the depth image's w; the field of view fits where the course is)
        float flat[16];
        if (in.previous.valid && wonder_camera::reprojection(in.camera, in.previous, flat)) {
            slide(flat, out.to_prev);
            history = inverse(out.to_prev, out.from_prev);
            if (!history) identity(out.to_prev);
        }
        const float course = out.pos[2] * -out.fwd[2];   // (the course's plane is at z 0)
        if (course > d.camera.near_plane && course < d.camera.far_plane) {
            const float x = in.camera.projection[0] * course, y = in.camera.projection[5] * course;
            out.view_to_clip[0] = x, out.view_to_clip[5] = y, out.clip_to_view[0] = 1.0f / x, out.clip_to_view[5] = 1.0f / y;
            out.fov_y = 2.0f * std::atan(1.0f / y);
        }
        return true;
    }
    if (in.previous.valid && of(in.previous, previous_view, previous_clip)) {
        // (clip now -> view now -> world -> view before -> clip before)
        mul(inv_view, out.clip_to_view, t);
        mul(previous_view, t, t);
        mul(previous_clip, t, out.to_prev);
        history = inverse(out.to_prev, out.from_prev);
        if (!history) identity(out.to_prev);
    }
    return true;
}

bool hdr_picture() { return dev.hdr; }

void copy_image(VkCommandBuffer cmd, VkImage from, VkImage to, uint32_t w, uint32_t h) {
    const VkImageCopy c{{VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0},
                        {w, h, 1}};
    vkCmdCopyImage(cmd, from, VK_IMAGE_LAYOUT_GENERAL, to, VK_IMAGE_LAYOUT_GENERAL, 1, &c);
}

/// The engine's state for this frame's images: a change of any of these starts a new history
uint32_t settings_key(const Slot& s) {
    return (uint32_t)path() | (uint32_t)wanted_multiplier() << 4 | (uint32_t)opts.wonder_fg_model << 8 |
           (uint32_t)hdr_picture() << 12 | (s.render_width & 0x3ff) << 13 | (s.render_height & 0x1ff) << 23;
}

}   // namespace

/// DLSS Frame Generation through NGX rather than Streamline: Linux, where Streamline has no build; on Windows only for a
/// headless check (RX_VK_WONDER_FG_NGX=1), never as the default
bool ngx_route() {
#ifdef _WIN32
    static const bool asked = getenv("RX_VK_WONDER_FG_NGX") && atoi(getenv("RX_VK_WONDER_FG_NGX")) != 0;
    return asked;
#else
    return true;
#endif
}

Path path() {
    const int engine = opts.wonder_fg;
    if (engine == Off || !window_ok() || st().failed[engine == Fsr ? 2 : 1].load(std::memory_order_relaxed)) return Path::None;
    if (engine == Fsr) return fsr3fi::capable() ? Path::Fsr : Path::None;
    if (engine != Dlss) return Path::None;
    if (ngx_route()) return dlss_built() && dlss_why() == DLSS_OK && !dlss_fg_unavailable() ? Path::Ngx : Path::None;
    return slfg::caps().state == State::ok ? Path::Streamline : Path::None;
}

bool capture_active() { return opts.wonder_fg != Off && path() != Path::None; }

int wanted_multiplier() { return multiplier(opts.wonder_fg_multiplier, caps((Engine)std::clamp(opts.wonder_fg, 1, 2))); }
Model wanted_model() { return (Model)model(opts.wonder_fg_model, caps(Dlss)); }

int display_framegen() {
    const Path p = path();
    if (p != Path::Fsr && p != Path::Ngx) return 0;
    const Engine e = p == Path::Fsr ? Fsr : Dlss;
    return display_multiplier(e, opts.wonder_fg_multiplier, caps(e));
}

Caps caps(Engine e) {
    Caps c;
    if (e == Fsr) {
        c.state = st().failed[2].load() ? (State)st().failed[2].load() : fsr3fi::capable() ? State::ok : State::no_gpu;
        if (c.state != State::ok) return c;
        c.max_multiplier = kMinMultiplier;   // (one made frame between two of the game's)
        c.vsync = true;
        const Caps ml = ffx_fg::caps();
        if (ml.state == State::ok && ml.ml) c.ml = true, std::memcpy(c.version, ml.version, sizeof c.version);
        else std::strcpy(c.version, "3.1");
        return c;
    }
    if (e != Dlss) return c.state = State::not_built, c;
    if (st().failed[1].load()) return c.state = (State)st().failed[1].load(), c;
    if (!ngx_route()) return slfg::caps();
    if (!dlss_built()) return c.state = State::not_built, c;
    switch (dlss_why()) {
    case DLSS_OK: break;
    case DLSS_NEEDS_DRIVER: return c.state = State::old_driver, c;
    case DLSS_NO_RUNTIME:
    case DLSS_RUNTIME_NOT_ASCII: return c.state = State::no_runtime, c;
    default: return c.state = State::no_gpu, c;
    }
    if (dlss_fg_unavailable()) return c.state = State::failed, c;
    if (const int most = dlss_fg_runtime_most()) {
        c.state = State::ok;
        c.max_multiplier = most + 1;
        c.models = 1u << PresetB | 1u << PresetA | 1u << PresetC;
        c.vsync = true;   // (the renderer's display thread paces)
    }
    return c;
}

Engine running() {
    Core& s = st();
    std::lock_guard lk(s.counts);
    if (std::chrono::steady_clock::now() - s.made_at > std::chrono::milliseconds(500)) return Off;
    return (Engine)s.running.load();
}

float presented_fps() { return running() == Off ? 0.0f : st().presented.load(); }

int reported_model() {
    // (kept while no frames are made: the menu that shows it stops them)
    if (opts.wonder_fg != Dlss) return -1;
    return ngx_route() ? dlss_fg_reported_model() : slfg::reported_model();
}

void settings() {
    st().dirty = true;
    dlss_fg_forget_model();
    st().failed[1] = 0, st().failed[2] = 0;   // (a row changed: tried again)
}

void cut() { st().cut = true; }

void fail(Engine e, State why) {
    if (e == Dlss || e == Fsr) st().failed[e == Fsr ? 2 : 1] = (int)why;
}

namespace {
void count(Engine e, int shown, bool generating) {
    Core& s = st();
    std::lock_guard lk(s.counts);
    const auto now = std::chrono::steady_clock::now();
    if (generating) s.running = e, s.made_at = now;
    s.shown += shown;
    const double span = std::chrono::duration<double>(now - s.window_at).count();
    if (span >= 0.5) {
        s.presented = span < 2.0 ? (float)(s.shown / span) : 0.0f;
        s.shown = 0, s.window_at = now;
    }
}
}   // namespace
void made(Engine e, int shown) { count(e, e == Dlss && slfg::routed() ? 0 : shown, shown > 1); }
void streamline_presented(int frames) { count(Dlss, frames, false); }

void scene_inputs(VkCommandBuffer cmd, const Scene& in) {
    Core& s = st();
    Slot& f = s.slots[s.cur];
    const Path p = path();
    if (p == Path::None || !in.depth_view || !in.motion || !in.width || !in.height || !samplers()) return;
    wonder_fsr::Depth d{};
    wonder_fsr::from_camera(in.camera, d);
    if (p == Path::Fsr && !d.valid) return;   // (AMD's passes need the camera: the game's own frame)
    // A flat course's depth is linear over a range of 10,000, so a character is a thousandth in front of what is behind it.
    // DLSS then takes the two for one surface, even told that the camera is orthographic, and leaves the character's outline
    // where it was: both engines get the reversed perspective depth.
    const bool projective = p == Path::Fsr || (d.valid && !wonder_camera::perspective(in.camera.projection));
    if (!make_pipe(s.depth, BUILTIN_SPV_ARGS(WONDER_DEPTH_COMP_SPV),
                   {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE}, 20))
        return;
    constexpr VkImageUsageFlags usage = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT |
                                        VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    if (!make(cmd, f.depth, in.width, in.height, VK_FORMAT_R32_SFLOAT, usage) ||
        !make(cmd, f.motion, in.width, in.height, VK_FORMAT_R16G16_SFLOAT, usage))
        return;
    const bool perspective = wonder_camera::perspective(in.camera.projection);
    struct {
        uint32_t w, h, mode, near_one;
        float r;
    } pc{in.width, in.height, 0u, d.raw_near_one ? 1u : 0u, d.near_over_span};
    if (projective) pc.mode = !perspective ? 2u : d.raw_near_one ? 0u : 1u;
    dispatch(cmd, s.depth, {{in.depth_view, s.point}, {f.depth.view, VK_NULL_HANDLE}}, in.width, in.height, &pc, sizeof pc);
    struct {
        float reproject[16], jitter[2];
        uint32_t w, h, minus_w, near_one;
    } clean{{}, {in.jitter[0], in.jitter[1]}, in.width, in.height, in.camera.minus_w ? 1u : 0u, d.raw_near_one ? 1u : 0u};
    if (in.exact && !in.reset && wonder_camera::reprojection(in.camera, in.previous, clean.reproject) &&
        make_pipe(s.clean, BUILTIN_SPV_ARGS(WONDER_FG_MOTION_COMP_SPV),
                  {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,
                   VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE}, sizeof clean)) {
        dispatch(cmd, s.clean, {{in.motion_view, s.point}, {in.exact, s.point}, {in.depth_view, s.point}, {f.motion.view, VK_NULL_HANDLE}},
                 in.width, in.height, &clean, sizeof clean);
    } else {
        copy_image(cmd, in.motion, f.motion.image, in.width, in.height);
        full_barrier(cmd);
    }
    bool history = false;
    const bool camera = camera_of(in, d, projective, p != Path::Fsr, f.camera, history);
    f.camera.depth_inverted = projective || d.raw_near_one;
    f.fsr = d.camera;
    f.render_width = in.width, f.render_height = in.height;
    f.jitter[0] = in.jitter[0], f.jitter[1] = in.jitter[1];
    f.reset = in.reset || !camera || !history;
    f.has_scene = true;
}

void tone_done(VkCommandBuffer cmd, Texture* picture) {
    Core& s = st();
    Slot& f = s.slots[s.cur];
    if (!picture || !picture->image || picture->samples != VK_SAMPLE_COUNT_1_BIT) return;
    const uint32_t w = picture->width, h = picture->height;
    if (!make(cmd, f.mask, w, h, VK_FORMAT_R8_UNORM,
              VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT) ||
        !make(cmd, f.scene, w, h, picture->format, VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT))
        return;
    full_barrier(cmd);
    const VkClearColorValue one{{1.0f, 1.0f, 1.0f, 1.0f}};
    const VkImageSubresourceRange range{VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    vkCmdClearColorImage(cmd, f.mask.image, VK_IMAGE_LAYOUT_GENERAL, &one, 1, &range);
    const VkImageCopy c{{VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0},
                        {w, h, 1}};
    vkCmdCopyImage(cmd, picture->image, VK_IMAGE_LAYOUT_GENERAL, f.scene.image, VK_IMAGE_LAYOUT_GENERAL, 1, &c);
    full_barrier(cmd);
    f.picture = picture;
    f.toned = true, f.masked = false, f.has_hud = false;
}

const Texture* toned_picture() {
    if (opts.wonder_fg == Off) return nullptr;
    const Slot& f = st().slots[st().cur];
    return f.toned ? f.picture : nullptr;
}

bool mask_target(VkImageView& view, VkFormat& format) {
    const Slot& f = st().slots[st().cur];
    if (!f.toned || !f.mask.image) return false;
    view = f.mask.view, format = f.mask.format;
    return true;
}
void mask_drawn() { st().slots[st().cur].masked = true; }

bool hudless_begin(VkCommandBuffer cmd, const Texture* window, VkFormat view_format, VkImageView& target) {
    Core& s = st();
    Slot& f = s.slots[s.cur];
    if (!f.toned || !f.picture || !window || !window->image || window->samples != VK_SAMPLE_COUNT_1_BIT) return false;
    const Texture& picture = *f.picture;
    // (the window texture's own format, so the present path reads this picture as it reads the game's)
    if (!make(cmd, f.hud, window->width, window->height, window->format,
              VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT |
                  VK_IMAGE_USAGE_TRANSFER_DST_BIT,
              unorm_of(window->format), view_format) ||
        !make(cmd, f.backup, picture.width, picture.height, picture.format,
              VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT))
        return false;
    full_barrier(cmd);
    copy_image(cmd, picture.image, f.backup.image, picture.width, picture.height);
    copy_image(cmd, window->image, f.hud.image, window->width, window->height);
    full_barrier(cmd);
    copy_image(cmd, f.scene.image, picture.image, picture.width, picture.height);
    full_barrier(cmd);
    target = f.hud.render;
    return true;
}
void hudless_end(VkCommandBuffer cmd, const Texture* window) {
    Slot& f = st().slots[st().cur];
    full_barrier(cmd);
    copy_image(cmd, f.backup.image, f.picture->image, f.picture->width, f.picture->height);
    full_barrier(cmd);
    f.window = window, f.has_hud = true;
}

/// Streamline is loaded only once the first ASTC texture has been decoded, a few frames ago. The decoder is the start's first
/// compute shader with scratch memory, and where that first dispatch met Streamline's own start, NVIDIA's driver sometimes lost
/// the device (SKEDCHECK05_LOCAL_MEMORY_TOTAL_SIZE, wonder-frame-generation.md). A start without such a texture waits 20 s of frames
static bool streamline_may_start() {
    static int presents = 0, since = 0;   // (the presents' own thread)
    if (texture_astc_decoded() && since < 30) since++;
    return since >= 30 || ++presents > 1200;
}

void present_begin(const Texture* window) {
    Core& s = st();
    Frame out;
    if (opts.wonder_fg == Off) {
        s.frame = out, s.last = Use::off;
        for (Slot& f : s.slots) f.has_scene = f.toned = f.has_hud = false;
        return;
    }
    if (opts.wonder_fg == Dlss && !ngx_route() && streamline_may_start()) slfg::request();
    if (opts.wonder_fg == Fsr) ffx_fg::prepare();
    Slot& f = s.slots[s.cur];
    const bool complete = f.has_scene && f.toned && f.has_hud && f.window == window && window && path() != Path::None;
    const uint32_t key = complete ? settings_key(f) : s.settings_key;
    Moment m;
    m.gameplay = complete;
    m.menu = menu_is_open();
    m.window = focused();
    m.cut = f.reset || s.cut.exchange(false) || s.dirty.exchange(false) || key != s.settings_key || s.last == Use::off;
    out.use = use(m);
    s.last = out.use;
    s.settings_key = key;
    if (complete) {
        out.depth = f.depth.image, out.depth_view = f.depth.view;
        out.motion = f.motion.image, out.motion_view = f.motion.view;
        out.mask = f.masked ? f.mask.image : VK_NULL_HANDLE, out.mask_view = f.masked ? f.mask.view : VK_NULL_HANDLE;
        out.hudless = f.hud.image, out.hudless_view = f.hud.view, out.hudless_format = f.hud.format;
        out.hudless_source = f.hud.render;
        out.window_width = f.hud.w, out.window_height = f.hud.h;
        out.render_width = f.render_width, out.render_height = f.render_height;
        out.jitter[0] = f.jitter[0], out.jitter[1] = f.jitter[1];
        out.camera = f.camera;
        out.fsr = f.fsr;
    }
    const auto now = std::chrono::steady_clock::now();
    const float ms = std::chrono::duration<float, std::milli>(now - s.taken_at).count();
    out.frame_ms = ms > 1.0f && ms < 100.0f ? ms : 16.667f;
    s.taken_at = now;
    s.frame = out;
    s.taken = s.cur;
    if (complete) s.cur = (s.cur + 1) % kFrames;
    Slot& next = s.slots[s.cur];
    next.has_scene = next.toned = next.masked = next.has_hud = next.reset = false;
}
const Frame& frame() { return st().frame; }

bool make_layers(VkCommandBuffer cmd, const Frame& frame, VkImageView back, uint32_t w, uint32_t h, const int* mask_crop,
                 const int* hud_crop, VkImageView hudless, VkImageView before_overlays, Layers& out, const VkRect2D* content, VkFormat hud_format) {
    Core& s = st();
    Slot& f = s.slots[s.taken];
    if (!back || !hudless || !samplers() ||
        !make_pipe(s.ui, BUILTIN_SPV_ARGS(WONDER_UI_COMP_SPV),
                   {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,
                    VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,
                    VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE},
                   64))
        return false;
    constexpr VkImageUsageFlags usage = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT |
                                        VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    const VkFormat ui_format = hdr_picture() ? VK_FORMAT_R16G16B16A16_SFLOAT : VK_FORMAT_R8G8B8A8_UNORM;
    if (!make(cmd, f.ui, w, h, ui_format, usage) || !make(cmd, f.layer_hud, w, h, hud_format, usage)) return false;
    struct Push {
        float back_map[4], hud_map[4], mask_map[4];
        uint32_t w, h, flags, pad;
    } pc{{0, 0, 1, 1}, {0, 0, 1, 1}, {0, 0, 1, 1}, w, h, 0u, 0u};
    static_assert(sizeof(Push) == 64);
    const auto crop_map = [&](const int* crop, float* map) {
        if (!crop || !frame.window_width || !frame.window_height || crop[2] <= 0 || crop[3] <= 0) return;
        map[0] = (float)crop[0] / frame.window_width, map[1] = (float)crop[1] / frame.window_height;
        map[2] = (float)crop[2] / frame.window_width, map[3] = (float)crop[3] / frame.window_height;
    };
    crop_map(hud_crop, pc.hud_map);
    crop_map(mask_crop, pc.mask_map);
    if (content && content->extent.width && content->extent.height) {   // (the mask is of the picture alone, without the bars)
        const float sx = (float)w / content->extent.width, sy = (float)h / content->extent.height;
        pc.mask_map[0] -= content->offset.x * pc.mask_map[2] / content->extent.width;
        pc.mask_map[1] -= content->offset.y * pc.mask_map[3] / content->extent.height;
        pc.mask_map[2] *= sx, pc.mask_map[3] *= sy;
    }
    if (frame.mask_view) pc.flags |= 1u;
    if (before_overlays) pc.flags |= 2u;
    dispatch(cmd, s.ui,
             {{back, s.linear}, {hudless, s.linear}, {frame.mask_view ? frame.mask_view : hudless, s.linear},
              {before_overlays ? before_overlays : back, s.linear}, {f.ui.view, VK_NULL_HANDLE},
              {f.layer_hud.view, VK_NULL_HANDLE}},
             w, h, &pc, sizeof pc);
    out.ui = f.ui.image, out.ui_view = f.ui.view, out.ui_format = f.ui.format;
    out.hud = f.layer_hud.image, out.hud_view = f.layer_hud.view, out.hud_format = f.layer_hud.format;
    return true;
}

void composite_ui(VkCommandBuffer cmd, const Layers& layers, VkImageView made_frame, uint32_t w, uint32_t h) {
    Core& s = st();
    if (!layers.ui_view || !make_pipe(s.over, BUILTIN_SPV_ARGS(WONDER_UI_OVER_COMP_SPV),
                                      {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE}, 8))
        return;
    const uint32_t pc[2] = {w, h};
    dispatch(cmd, s.over, {{layers.ui_view, s.point}, {made_frame, VK_NULL_HANDLE}}, w, h, pc, sizeof pc);
}

bool window_images(VkCommandBuffer cmd, uint32_t w, uint32_t h, VkFormat format, VkFormat view_format, WindowImages& out) {
    Core& s = st();
    Slot& f = s.slots[s.taken];
    constexpr VkImageUsageFlags usage = VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT |
                                        VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;
    const VkFormat read = unorm_of(format);
    if (!make(cmd, f.before, w, h, format, usage, read) || !make(cmd, f.back, w, h, format, usage, read) ||
        !make(cmd, f.output, w, h, format, usage, read, view_format))
        return false;
    out.before = f.before.image, out.before_view = f.before.view;
    out.back = f.back.image, out.back_view = f.back.view;
    out.hudless = f.output.image, out.hudless_view = f.output.view, out.hudless_render = f.output.render;
    return true;
}

}   // namespace mkwvk::wonder_fg
