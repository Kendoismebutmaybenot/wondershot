// The ray tracer's scene (vk_rt.h): the game's own meshes, taken from the draws of its depth prepass as they stand bound. A
// mesh is copied once into a buffer of its own (skinned ones and batches every frame, by wrt_geometry.comp) with the bottom
// level built over it; the frame's instances, materials and top level go with it. The build's order and the refits are
// Longshot's (vk_rt_scene.cpp, MagicBeanDev, GPL-3.0); how a Wonder draw places its vertices is Wonder's.
#include "vk_rt.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <unordered_map>
#include <unordered_set>

#include "vk_builtin_spv.h"
#include "vk_draw.h"
#include "vk_gprof.h"
#include "shaders/wrt_geometry_comp_spv.h"
#include "vk_work.h"   // (after the others: counts the commands that do GPU work, for full_barrier)

namespace mkwvk::rt {
namespace {

constexpr VkBufferUsageFlags kMeshUsage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT |
                                          VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR |
                                          VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_STORAGE_BIT_KHR;
constexpr uint32_t kTextures = 1024, kSkies = 16, kMostDraws = 4096;
constexpr uint32_t kNewIndices = 1'500'000;   // (new meshes' a frame: a level's first frames spread their builds)
constexpr uint32_t kFullEvery = 24;           // (a refitted level is built anew this often: refits alone loosen it)

uint64_t mix(uint64_t h, uint64_t v) {
    h = (h ^ v) * 0x9e3779b97f4a7c15ull;
    return h ^ h >> 32;
}
uint64_t up(uint64_t v, uint64_t a) { return (v + a - 1) / a * a; }

struct Buffer {
    VkBuffer buffer = VK_NULL_HANDLE;
    VmaAllocation memory = nullptr;
    VkDeviceAddress at = 0;
    uint64_t size = 0;
    bool make(uint64_t n, VkBufferUsageFlags usage) {
        drop();
        if (!create_device_buffer(n, usage | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT, buffer, memory)) return *this = {}, false;
        size = n, at = buffer_address(buffer);
        return at != 0;
    }
    void drop() {
        if (buffer) later([b = buffer, m = memory] { destroy_buffer(b, m); });
        *this = {};
    }
};

/// A frame's own upload memory: taken again once the GPU is past it
struct Upload {
    VkBuffer buffer = VK_NULL_HANDLE;
    VmaAllocation memory = nullptr;
    uint8_t* map = nullptr;
    VkDeviceAddress at = 0;
    uint64_t size = 0, value = 0;
    VkDescriptorSet textures = VK_NULL_HANDLE;
    VkDescriptorPool pool = VK_NULL_HANDLE;
};

bool indices_span(const Mesh& m, uint32_t& first, uint32_t& vertices);
uint64_t contents_of(const Mesh& m, uint32_t first, uint32_t vertices);

struct Held {   // a mesh kept
    Buffer data;
    VkAccelerationStructureKHR level = VK_NULL_HANDLE;
    VkDeviceAddress address = 0;
    uint64_t points[2]{}, extra = 0, indices = 0;   // (addresses)
    uint64_t build_scratch = 0, update_scratch = 0;
    uint64_t contents = 0, pose = 0;
    uint64_t seen = 0, failed_until = 0, moved = 0;   // (frames)
    uint32_t vertices = 0, count = 0, first = 0, refits = 0, now = 0;
    float push = 0;                                    // (a batch's or a bent mesh's: its draw order, in depth)
    bool moving = false, built = false, dressed = false;   // (dressed: its normals and uvs are known)
    uint64_t asked = 0;                                    // (the frame its level was last asked to be built in)
};
struct Before { float to[12], push; uint64_t frame; };
struct Taken { Mesh mesh; uint64_t shape, owner, kin; bool unseen = false; };

/// (shaders/wrt_geometry.comp Job, wrt_common.glsl Instance: the same layouts)
struct Job {
    uint64_t place, normal, uv, weight, joint, bones, index, points, extra, indices;
    uint32_t place_stride, normal_stride, uv_stride, weight_stride, joint_stride;
    uint32_t place_format, normal_format, uv_format, weight_format, joint_format;
    uint32_t first, count, index_size, index_count, influences;
    uint32_t tangent_stride;
    uint64_t records, layers;
    uint64_t bent, world_of_clip, tangent;
    uint32_t tangent_format;
    float push;
    uint32_t pieces, pad;
};
static_assert(sizeof(Job) == 200);
struct Instance {
    uint64_t points, before, extra, indices;
    float now[12], then[12];
    float tint[3]; uint32_t albedo;
    float glow[3]; uint32_t glow_map;
    uint32_t flags, alpha;
    float roughness, cut_at, push, metal;
    uint32_t surface, relief;
    float uv[6];
    uint32_t history_tag; float before_push;
    float sun[3]; uint32_t sky;
    float above[3], below[3];
};
static_assert(sizeof(Instance) == 264);
enum : uint32_t { kCut = 1, kLitOnce = 2, kGlowByW = 4 };

struct State {
    // (by the depth picture they are drawn into: a map's frame has the prepass of a small second view after its own)
    struct View { const Texture* target = nullptr; uint64_t frame = 0; std::vector<Taken> draws; } views[4];
    std::vector<Taken> casters;                         // (the sun's shadow map's own draws)
    uint64_t casters_frame = 0;
    struct Span { uint32_t first = 0, count = 0; uint64_t contents = 0; };
    std::unordered_map<uint64_t, Span> spans;           // (by shape: the vertices a bent mesh's indices reach)
    Buffer bent;                                        // (their places, as this frame's prepass writes them)
    uint64_t bent_frame = 0;
    uint32_t bent_used = 0;
    std::unordered_map<uint64_t, Held> held;            // (by shape; a moving one by its owner)
    std::unordered_map<uint64_t, Before> before;        // (by owner)
    std::unordered_map<uint64_t, Material> materials;   // (by owner, by shape and by kin)
    std::unordered_map<uint64_t, rt_light::Pieces<Material>> pieces;   // (by the buffers it is drawn from)
    struct Dress { Attribute normal, tangent, uv; };
    std::unordered_map<uint64_t, Dress> dresses;        // (by shape: the depth prepass binds places alone)
    std::vector<Upload> uploads;
    Buffer top, scratch;
    VkAccelerationStructureKHR top_level = VK_NULL_HANDLE;
    uint32_t top_room = 0;
    VkPipelineLayout layout = VK_NULL_HANDLE;
    VkPipeline geometry = VK_NULL_HANDLE;
    VkDescriptorSetLayout textures = VK_NULL_HANDLE;
    VkSampler sampler = VK_NULL_HANDLE;
    uint32_t n_draws = 0, n_casters = 0, n_bent = 0, n_instances = 0, n_new = 0, n_refit = 0, n_left = 0, n_lit = 0, n_maps = 0;
    uint64_t triangles = 0, bytes = 0, n_flat = 0;   // (n_flat: draws of no size, since the start)
};
State& st() {
    static State s;
    return s;
}

}   // namespace

bool scene_make() {
    State& s = st();
    const VkPushConstantRange pr{VK_SHADER_STAGE_COMPUTE_BIT, 0, 16};
    VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pi.pushConstantRangeCount = 1, pi.pPushConstantRanges = &pr;
    if (vkCreatePipelineLayout(dev.device, &pi, nullptr, &s.layout) != VK_SUCCESS) return false;
    const auto spv = BUILTIN_SPV(WRT_GEOMETRY_COMP_SPV);
    VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    mi.codeSize = spv.size, mi.pCode = spv.code;
    VkShaderModule m{};
    IntelDriverGate gate;
    if (extern_guarded_shader_module(&mi, &m) != VK_SUCCESS) return false;
    VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    ci.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_COMPUTE_BIT, m, "main", nullptr};
    ci.layout = s.layout;
    if (extern_guarded_compute(VK_NULL_HANDLE, &ci, &s.geometry) != VK_SUCCESS) s.geometry = VK_NULL_HANDLE;
    vkDestroyShaderModule(dev.device, m, nullptr);
    VkSamplerCreateInfo si{VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};
    si.magFilter = si.minFilter = VK_FILTER_LINEAR, si.mipmapMode = VK_SAMPLER_MIPMAP_MODE_LINEAR;
    si.maxLod = VK_LOD_CLAMP_NONE;
    vkCreateSampler(dev.device, &si, nullptr, &s.sampler);
    return s.geometry && s.sampler;
}

namespace {

/// The address of a range of the game's memory, as the GPU reads it now; 0: none
uint64_t game_address(uint64_t gpu, uint64_t size) {
    if (!gpu || !size) return 0;
    const BufferRef r = gpu_buffer_bind(gpu, size, false);
    if (!r) return 0;
    return r.address ? r.address : buffer_address(r.buffer) + r.offset;
}

Upload* take_upload(uint64_t want) {
    State& s = st();
    const uint64_t done = vk_timeline_completed();
    Upload* u = nullptr;
    for (Upload& x : s.uploads)
        if (x.value <= done && (!u || (x.size >= want && u->size < want))) u = &x;
    if (!u) {
        if (s.uploads.size() >= 12) return nullptr;
        u = &s.uploads.emplace_back();
        VkDescriptorPoolSize ps{VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, kTextures + kSkies};
        VkDescriptorPoolCreateInfo pi{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
        pi.maxSets = 1, pi.poolSizeCount = 1, pi.pPoolSizes = &ps;
        VkDescriptorSetAllocateInfo ai{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
        if (vkCreateDescriptorPool(dev.device, &pi, nullptr, &u->pool) != VK_SUCCESS) return s.uploads.pop_back(), nullptr;
        ai.descriptorPool = u->pool, ai.descriptorSetCount = 1, ai.pSetLayouts = &s.textures;
        if (vkAllocateDescriptorSets(dev.device, &ai, &u->textures) != VK_SUCCESS) {
            vkDestroyDescriptorPool(dev.device, u->pool, nullptr);
            return s.uploads.pop_back(), nullptr;
        }
    }
    if (u->size < want) {
        if (u->buffer) destroy_buffer(u->buffer, u->memory);   // (the GPU is past it)
        u->buffer = VK_NULL_HANDLE, u->size = 0;
        const uint64_t n = up(want + want / 2, 1 << 20);
        void* map = nullptr;
        if (!create_buffer(n, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT |
                                  VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR,
                           true, u->buffer, u->memory, &map) || !map)
            return nullptr;
        u->map = (uint8_t*)map, u->size = n, u->at = buffer_address(u->buffer);
    }
    u->value = vk_retirement_value();
    return u;
}

/// What a mesh's memory holds, by samples of it: another mesh at the same address (a new level's) is a new mesh
uint64_t contents_of(const Mesh& m, uint32_t first, uint32_t vertices) {
    uint8_t b[64];
    uint64_t h = 0x57;
    const auto take = [&](uint64_t at, uint64_t n) {
        n = std::min<uint64_t>(n, sizeof b);
        if (!memory_read_as_submitted(at, b, n)) return;
        for (uint64_t i = 0; i + 8 <= n; i += 8) {
            uint64_t w;
            std::memcpy(&w, b + i, 8);
            h = mix(h, w);
        }
    };
    const uint64_t indices = (uint64_t)m.count * m.index_size;
    for (int k = 0; k < 4; k++) take(m.index + indices * k / 4 / 8 * 8, std::min<uint64_t>(64, indices - indices * k / 4 / 8 * 8));
    const uint64_t start = m.place.at + ((int64_t)m.base_vertex + first) * m.place.stride, all = (uint64_t)vertices * m.place.stride;
    for (int k = 0; k < 6; k++) take(start + all * k / 6 / 8 * 8, std::min<uint64_t>(64, all - all * k / 6 / 8 * 8));
    return h;
}

VkAccelerationStructureGeometryKHR triangles(const Held& h) {
    VkAccelerationStructureGeometryKHR g{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_KHR};
    g.geometryType = VK_GEOMETRY_TYPE_TRIANGLES_KHR;
    auto& t = g.geometry.triangles;
    t.sType = VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_TRIANGLES_DATA_KHR;
    t.vertexFormat = VK_FORMAT_R32G32B32_SFLOAT, t.vertexStride = 12, t.maxVertex = h.vertices - 1;
    t.vertexData.deviceAddress = h.points[h.now];
    t.indexType = VK_INDEX_TYPE_UINT32, t.indexData.deviceAddress = h.indices;
    return g;
}
VkBuildAccelerationStructureFlagsKHR flags_of(const Held& h) {
    VkBuildAccelerationStructureFlagsKHR f = h.moving ? VK_BUILD_ACCELERATION_STRUCTURE_PREFER_FAST_BUILD_BIT_KHR |
                                                            VK_BUILD_ACCELERATION_STRUCTURE_ALLOW_UPDATE_BIT_KHR
                                                      : VK_BUILD_ACCELERATION_STRUCTURE_PREFER_FAST_TRACE_BIT_KHR;
    return f;
}
/// The builds are recorded into the driver's own buffer: what was packed before them reaches it first (vk_recorder.h)
void build_levels(VkCommandBuffer cmd, uint32_t n, const VkAccelerationStructureBuildGeometryInfoKHR* b,
                  const VkAccelerationStructureBuildRangeInfoKHR* const* r) {
    ::mkwvk::rec::boundary(::mkwvk::rec::B_DIRECT);
    api().build(cmd, n, b, r);
    note_other_work();
}
void let_go(Held& h) {
    if (h.level) later([l = h.level] { api().destroy(dev.device, l, nullptr); });
    h.level = VK_NULL_HANDLE;
    h.data.drop();
}

/// The first vertex a mesh's indices name and how many from it they reach over
bool indices_span(const Mesh& m, uint32_t& first, uint32_t& vertices) {
    static std::vector<uint8_t> raw;
    raw.resize((size_t)m.count * m.index_size);
    if (!memory_read_as_submitted(m.index, raw.data(), raw.size())) return false;
    uint32_t lo = ~0u, hi = 0;
    for (uint32_t i = 0; i < m.count; i++) {
        const uint32_t v = m.index_size == 2 ? ((const uint16_t*)raw.data())[i] : m.index_size == 4 ? ((const uint32_t*)raw.data())[i] : raw[i];
        lo = std::min(lo, v), hi = std::max(hi, v);
    }
    if (hi - lo >= 1u << 22) return false;
    first = lo, vertices = hi - lo + 1;
    return true;
}

/// The memory of a new mesh, sized from its indices
bool make(Held& h, const Mesh& m) {
    if (!indices_span(m, h.first, h.vertices)) return false;
    h.moving = m.batch || m.bent || word(m.object[12]) != 0;
    h.count = m.count;
    const uint64_t points = (uint64_t)h.vertices * 12, n_points = up(points, 16) * (h.moving ? 2 : 1);
    const uint64_t extra = (uint64_t)h.vertices * 12, indices = (uint64_t)h.count * 4;
    VkAccelerationStructureBuildSizesInfoKHR z{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_SIZES_INFO_KHR};
    const auto g = triangles(h);
    VkAccelerationStructureBuildGeometryInfoKHR b{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_GEOMETRY_INFO_KHR};
    b.type = VK_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL_KHR, b.flags = flags_of(h), b.geometryCount = 1, b.pGeometries = &g;
    const uint32_t n = h.count / 3;
    api().sizes(dev.device, VK_ACCELERATION_STRUCTURE_BUILD_TYPE_DEVICE_KHR, &b, &n, &z);
    const uint64_t level_at = up(n_points + extra + indices, 256);
    if (!h.data.make(level_at + z.accelerationStructureSize, kMeshUsage)) return false;
    h.points[0] = h.data.at, h.points[1] = h.data.at + (h.moving ? up(points, 16) : 0);
    h.extra = h.data.at + n_points, h.indices = h.extra + extra;
    VkAccelerationStructureCreateInfoKHR ci{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_CREATE_INFO_KHR};
    ci.buffer = h.data.buffer, ci.offset = level_at, ci.size = z.accelerationStructureSize;
    ci.type = VK_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL_KHR;
    if (api().create(dev.device, &ci, nullptr, &h.level) != VK_SUCCESS) return h.level = VK_NULL_HANDLE, h.data.drop(), false;
    VkAccelerationStructureDeviceAddressInfoKHR ai{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_DEVICE_ADDRESS_INFO_KHR};
    ai.accelerationStructure = h.level;
    h.address = api().address(dev.device, &ai);
    h.build_scratch = z.buildScratchSize, h.update_scratch = z.updateScratchSize;
    h.contents = contents_of(m, h.first, h.vertices);
    return true;
}

/// The frame's textures, each once
struct Maps {
    std::vector<VkDescriptorImageInfo> infos;
    std::unordered_map<VkImageView, uint32_t> at;
    static bool usable(const Picture& p) {
        if (!p.view || !texture_alive(p.gpu, p.texture, p.image)) return false;
        bool there = false;
        for (const auto& [k, v] : p.texture->views) there |= v == p.view;
        if (!there) return false;
        return texture_touch_quick(p.texture, true) || (texture_touch(p.texture, true) == p.texture && p.texture->image == p.image);
    }
    uint32_t of(const Picture& p) {
        if (!p.view) return ~0u;
        if (const auto it = at.find(p.view); it != at.end()) return it->second;
        uint32_t n = ~0u;
        if (infos.size() < kTextures && usable(p)) {
            n = (uint32_t)infos.size();
            infos.push_back({st().sampler, p.view, VK_IMAGE_LAYOUT_GENERAL});
        }
        return at[p.view] = n;
    }
};

/// An object's place, its layer's scale and place over it: rows
void placed(const float m[12], const float s[3], const float o[3], float out[12]) {
    for (int r = 0; r < 3; r++) {
        for (int c = 0; c < 4; c++) out[r * 4 + c] = m[r * 4 + c] * s[r];
        out[r * 4 + 3] += o[r];
    }
}
}   // namespace

uint64_t Mesh::shape() const {
    return mix(mix(mix(index, count), place.at), (uint64_t)(uint32_t)base_vertex << 32 | place.stride << 8 | index_size);
}
uint64_t Mesh::owner() const { return batch ? mix(shape(), extra) : mix(shape(), (uint64_t)word(object[19]) + 1); }
// (the game culls its terrain by drawing the same mesh with another range of its indices, every few frames as the camera pans:
// what it is without the range, so that its material and its gathered history stay its own)
uint64_t Mesh::kin() const {
    return mix(mix(place.at, (uint64_t)(uint32_t)base_vertex << 32 | place.stride), batch ? extra : (uint64_t)word(object[19]) + 1);
}

VkDeviceAddress buffer_address(VkBuffer b) {
    VkBufferDeviceAddressInfo i{VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO};
    i.buffer = b;
    return vkGetBufferDeviceAddress(dev.device, &i);
}

VkDescriptorSetLayout scene_textures_layout() {
    State& s = st();
    if (s.textures) return s.textures;
    const VkDescriptorSetLayoutBinding b[2] = {
        {0, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, kTextures, VK_SHADER_STAGE_COMPUTE_BIT, nullptr},
        {1, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, kSkies, VK_SHADER_STAGE_COMPUTE_BIT, nullptr}};
    const VkDescriptorBindingFlags f[2] = {VK_DESCRIPTOR_BINDING_PARTIALLY_BOUND_BIT, VK_DESCRIPTOR_BINDING_PARTIALLY_BOUND_BIT};
    VkDescriptorSetLayoutBindingFlagsCreateInfo fi{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_BINDING_FLAGS_CREATE_INFO};
    fi.bindingCount = 2, fi.pBindingFlags = f;
    VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, &fi};
    li.bindingCount = 2, li.pBindings = b;
    if (vkCreateDescriptorSetLayout(dev.device, &li, nullptr, &s.textures) != VK_SUCCESS) s.textures = VK_NULL_HANDLE;
    return s.textures;
}

void scene_draw(const Texture* target, const Mesh& m) {
    State& s = st();
    const uint64_t frame = texture_frame_no();
    State::View* v = nullptr;
    for (State::View& o : s.views)
        if (o.target == target && o.frame == frame) v = &o;
    for (State::View& o : s.views)   // (its first draw this frame: in place of one of an older frame)
        if (!v && o.frame != frame) v = &o, o.draws.clear(), o.target = target, o.frame = frame;
    if (v && v->draws.size() < kMostDraws) v->draws.push_back({m, m.shape(), m.owner(), m.kin()});
}

namespace {
uint64_t drawn_from(const Mesh& m) { return mix(m.place.at, (uint64_t)(uint32_t)m.base_vertex << 32 | m.place.stride << 8 | m.index_size); }
}   // namespace
void scene_material(const Mesh& m, const Material& x) {
    State& s = st();
    if (s.materials.size() > 8192) s.materials.clear(), s.dresses.clear(), s.pieces.clear();
    s.dresses[m.shape()] = {m.normal, m.tangent, m.uv};
    s.materials[m.owner()] = x;
    s.materials[m.shape()] = x;
    s.materials[m.kin()] = x;
    s.pieces[drawn_from(m)].put(m.index, m.index + (uint64_t)m.count * m.index_size, x);
}

void scene_caster(const Mesh& m) {
    State& s = st();
    const uint64_t frame = texture_frame_no();
    if (s.casters_frame != frame) s.casters.clear(), s.casters_frame = frame;
    if (s.casters.size() < kMostDraws) s.casters.push_back({m, m.shape(), m.owner(), m.kin()});
}

VkDescriptorSetLayout bent_layout() {
    static VkDescriptorSetLayout l = VK_NULL_HANDLE;
    if (l) return l;
    const VkDescriptorSetLayoutBinding b[2] = {
        {0, VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC, 1, VK_SHADER_STAGE_VERTEX_BIT, nullptr},
        {1, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER_DYNAMIC, 1, VK_SHADER_STAGE_VERTEX_BIT, nullptr}};
    VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    li.bindingCount = 2, li.pBindings = b;
    if (vkCreateDescriptorSetLayout(dev.device, &li, nullptr, &l) != VK_SUCCESS) l = VK_NULL_HANDLE;
    return l;
}

namespace {
constexpr uint32_t kBentRoom = 4 << 20, kBentMesh = 1 << 20;   // (bytes: 262144 vertices a frame, 65535 a mesh)
constexpr uint32_t kSpanStep = 256, kSpans = 256;              // (a frame's draws; the step: the largest alignment there is)
/// The spans a frame's draws tell their programs: each frame its own, taken again once the GPU is past it
struct BentFrame {
    VkBuffer buffer = VK_NULL_HANDLE;
    VmaAllocation memory = nullptr;
    uint8_t* map = nullptr;
    VkDescriptorPool pool = VK_NULL_HANDLE;
    VkDescriptorSet set = VK_NULL_HANDLE;
    uint64_t value = 0;
    uint32_t used = 0;
};
std::vector<BentFrame> bent_frames;
BentFrame* bent_now = nullptr;

BentFrame* take_bent() {
    State& s = st();
    if (!s.bent.buffer && !s.bent.make(kBentRoom + kBentMesh, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_SRC_BIT)) return nullptr;
    const uint64_t done = vk_timeline_completed();
    for (BentFrame& f : bent_frames)
        if (f.value <= done) return f.used = 0, &f;
    if (bent_frames.size() >= 12) return nullptr;
    if (bent_frames.empty()) bent_frames.reserve(12);
    BentFrame f;
    void* map = nullptr;
    if (!create_buffer(kSpanStep * kSpans, VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT, true, f.buffer, f.memory, &map) || !map) return nullptr;
    f.map = (uint8_t*)map;
    const VkDescriptorPoolSize ps[2] = {{VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC, 1}, {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER_DYNAMIC, 1}};
    VkDescriptorPoolCreateInfo pi{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
    pi.maxSets = 1, pi.poolSizeCount = 2, pi.pPoolSizes = ps;
    VkDescriptorSetAllocateInfo ai{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
    const VkDescriptorSetLayout l = bent_layout();
    ai.descriptorSetCount = 1, ai.pSetLayouts = &l;
    bool ok = l && vkCreateDescriptorPool(dev.device, &pi, nullptr, &f.pool) == VK_SUCCESS;
    ai.descriptorPool = f.pool;
    ok = ok && vkAllocateDescriptorSets(dev.device, &ai, &f.set) == VK_SUCCESS;
    if (!ok) {
        if (f.pool) vkDestroyDescriptorPool(dev.device, f.pool, nullptr);
        destroy_buffer(f.buffer, f.memory);
        return nullptr;
    }
    const VkDescriptorBufferInfo bi[2] = {{f.buffer, 0, 16}, {s.bent.buffer, 0, kBentMesh}};
    VkWriteDescriptorSet w[2]{{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}, {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}};
    for (int i = 0; i < 2; i++) w[i].dstSet = f.set, w[i].dstBinding = i, w[i].descriptorCount = 1, w[i].pBufferInfo = &bi[i];
    w[0].descriptorType = VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC, w[1].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER_DYNAMIC;
    vkUpdateDescriptorSets(dev.device, 2, w, 0, nullptr);
    return &bent_frames.emplace_back(f);
}
void drop_bent() {
    for (BentFrame& f : bent_frames)
        later([b = f.buffer, m = f.memory, p = f.pool] { destroy_buffer(b, m), vkDestroyDescriptorPool(dev.device, p, nullptr); });
    bent_frames.clear(), bent_now = nullptr;
    st().bent.drop(), st().bent_frame = 0;
}
}   // namespace

VkBuffer bent_buffer() { return st().bent.buffer; }

bool scene_bent(Mesh& m, VkDescriptorSet& set, uint32_t offsets[2]) {
    State& s = st();
    const uint64_t frame = texture_frame_no();
    if (s.bent_frame != frame) s.bent_frame = frame, s.bent_used = 0, bent_now = take_bent();
    if (!bent_now || bent_now->used >= kSpans) return false;
    if (s.spans.size() > 4096) s.spans.clear();
    State::Span& span = s.spans[m.shape()];
    const uint64_t contents = contents_of(m, 0, 1);
    if (!span.count || span.contents != contents) {
        span.contents = contents;
        if (!indices_span(m, span.first, span.count)) return span.count = 0, false;
    }
    const uint32_t size = (span.count + 1) * 16;
    if (size > kBentMesh || s.bent_used + size > kBentRoom) return false;
    offsets[0] = bent_now->used++ * kSpanStep, offsets[1] = s.bent_used;
    const uint32_t say[4] = {(uint32_t)((int64_t)m.base_vertex + span.first), span.count, span.count + 1,
                             (uint32_t)m.base_instance};
    std::memcpy(bent_now->map + offsets[0], say, sizeof say);
    flush_mapped(bent_now->memory, bent_now->used * kSpanStep);
    bent_now->value = vk_retirement_value();
    set = bent_now->set, m.bent = (uint64_t)s.bent_used + 1;
    s.bent_used = (uint32_t)up(s.bent_used + size, 256);
    return true;
}

bool scene_build(VkCommandBuffer cmd, const Texture* target, SceneBlock& block, const uint8_t* lights, size_t lights_size,
                 const Picture& sky, Built& out) {
    State& s = st();
    const uint64_t frame = texture_frame_no();
    State::View* const of = std::find_if(std::begin(s.views), std::end(s.views), [&](const State::View& v) { return v.target == target && v.frame == frame; });
    if (of == std::end(s.views) || of->draws.empty()) return false;
    std::vector<Taken>& draws = of->draws;

    struct Work { Held* held; Job job; uint64_t bones_at = ~0ull, records_at = ~0ull, layers_at = ~0ull; bool fresh; };
    static std::vector<Work> work;
    static std::vector<Instance> instances;
    static std::vector<VkAccelerationStructureInstanceKHR> placed_levels;
    static std::vector<uint8_t> arena;   // (bones, records, layers: read as submitted)
    static std::unordered_map<uint64_t, uint32_t> twins;
    static std::unordered_map<uint64_t, std::array<float, 256>> layer_tables;
    work.clear(), instances.clear(), placed_levels.clear(), arena.clear(), twins.clear(), layer_tables.clear();
    Maps maps;
    maps.infos.clear();
    rt_light::Cubes<VkImageView, kSkies> skies;
    const auto cube_of = [&](const Picture& p) { return skies.of(p.view, [&] { return Maps::usable(p); }); };
    block.sky = cube_of(sky) != rt_light::kNone;
    s.n_draws = (uint32_t)draws.size(), s.n_new = s.n_refit = s.n_left = s.n_lit = 0, s.triangles = 0;
    uint32_t new_indices = 0;
    s.n_casters = s.n_bent = 0;
    if (s.casters_frame == frame && !s.casters.empty()) {   // (the shadow map's own: what the prepass left out, once each)
        static std::unordered_set<uint64_t> drawn;
        drawn.clear();
        for (const Taken& d : draws) drawn.insert(d.owner);
        for (const Taken& d : s.casters)
            if (drawn.insert(d.owner).second) draws.push_back(d), draws.back().unseen = true, s.n_casters++;
        s.casters.clear();
    }
    const auto to_arena = [&](uint64_t at, uint64_t n) -> uint64_t {
        const uint64_t o = up(arena.size(), 16);
        arena.resize(o + n);
        if (memory_read_as_submitted(at, arena.data() + o, n)) return o;
        arena.resize(o);
        return ~0ull;
    };
    static std::unordered_map<uint64_t, State::Dress> dressed_now;   // (what one draw of a shape knows of it, for its other draws)
    dressed_now.clear();
    for (const Taken& d : draws)
        if (d.mesh.uv.at) dressed_now.try_emplace(d.shape, State::Dress{d.mesh.normal, d.mesh.tangent, d.mesh.uv});
    for (Taken& d : draws) {
        Mesh& m = d.mesh;
        if (!m.uv.at)
            if (const auto it = dressed_now.find(d.shape); it != dressed_now.end()) {
                m.uv = it->second.uv;
                if (!m.normal.at) m.normal = it->second.normal;
                if (!m.tangent.at) m.tangent = it->second.tangent;
            }
        if (const auto it = s.dresses.find(d.shape); it != s.dresses.end()) {
            if (it->second.normal.at) m.normal = it->second.normal;
            if (it->second.uv.at) m.uv = it->second.uv;
            if (it->second.tangent.at) m.tangent = it->second.tangent;
        }
        const uint32_t influences = m.batch ? 16 : word(m.object[12]);
        // (one object drawn twice in a frame: each its own copy, in the order drawn)
        const uint32_t twin = twins[d.owner]++;
        const uint64_t owner = mix(d.owner, twin);
        // (a bent mesh has a level of its own, as a skinned one: what is at rest elsewhere may share its shape)
        const uint64_t key = m.bent ? mix(owner, 0xbe47) : influences ? owner : d.shape;
        s.n_bent += m.bent != 0;
        auto table = layer_tables.find(m.layers);
        if (table == layer_tables.end()) {
            table = layer_tables.emplace(m.layers, std::array<float, 256>{}).first;
            if (!memory_read_as_submitted(m.layers + 1152, table->second.data(), 1024)) table->second.fill(NAN);
        }
        const float* layers = table->second.data();
        Held& h = s.held[key];
        const bool returned = h.seen + 1 < frame;
        if (h.failed_until > frame) { s.n_left++; continue; }
        if (h.level && h.seen != frame && (returned || ((frame + key) & 7) == 0) && contents_of(m, h.first, h.vertices) != h.contents) {
            let_go(h);
            h = {};
        }
        // (its lit draw came: made again whole. Not in a frame that has placed it already: that place would name a level let go
        // before it was ever built. The frame's draws of one shape are dressed alike, above)
        if (h.level && h.seen != frame && !h.moving && !h.dressed && m.uv.at) let_go(h), h = {};
        // (nor is a level taken for ready that a frame made and then had no use for)
        if (h.level && !h.built && h.asked != frame) let_go(h), h = {};
        bool fresh = false;
        if (!h.level) {
            if (new_indices && new_indices + m.count > kNewIndices) { s.n_left++; continue; }
            if (!make(h, m)) {
                h.failed_until = frame + 120;
                s.n_left++;
                continue;
            }
            new_indices += m.count, s.n_new++, fresh = true;
            h.dressed = m.uv.at != 0;
        }
        if (fresh || (h.moving && h.seen != frame)) {
            Work w{&h, {}, ~0ull, ~0ull, ~0ull, fresh};
            Job& j = w.job;
            bool same = !fresh;
            const auto leave = [&] {
                if (fresh) let_go(h), h = {}, h.failed_until = frame + 30;
                s.n_left++;
            };
            if (!m.batch) h.push = m.object[32];
            if (m.bent) {
                j.bent = s.bent.at + m.bent - 1, same = false;
                if (!influences) {
                    w.bones_at = up(arena.size(), 16);
                    arena.resize(w.bones_at + 48), std::memcpy(arena.data() + w.bones_at, m.object, 48);
                }
            }
            if (m.batch) {
                w.records_at = to_arena(m.extra + 64, m.extra_size - 64), w.layers_at = to_arena(m.layers + 1152, 1024);
                if (w.records_at == ~0ull || w.layers_at == ~0ull) { leave(); continue; }
                std::memcpy(&h.push, arena.data() + w.records_at + 12, 4);
            } else if (influences) {
                w.bones_at = to_arena(m.extra, m.extra_size);
                if (w.bones_at == ~0ull) { leave(); continue; }
            }
            if (h.moving && !m.bent) {
                uint64_t pose = 1;
                const uint64_t from = m.batch ? w.records_at : w.bones_at;
                for (uint64_t i = from; i + 8 <= arena.size(); i += 8) {
                    uint64_t v;
                    std::memcpy(&v, arena.data() + i, 8);
                    pose = mix(pose, v);
                }
                same = same && pose == h.pose;
                h.pose = pose;
            }
            if (!same) {
                const auto source = [&](const Attribute& a, uint64_t& at, uint32_t& stride, uint32_t& format) {
                    if (!a.at) return;
                    // (the last vertex's own bytes alone past its start: a stream's end may be the pool's. No format read here is
                    // over 16 bytes)
                    const uint32_t bytes = a.format == VK_FORMAT_R32G32B32A32_SFLOAT ? 16 : a.format == VK_FORMAT_R32G32B32_SFLOAT ? 12 :
                                           a.format == VK_FORMAT_R32G32_SFLOAT || a.format == VK_FORMAT_R16G16B16A16_SFLOAT ||
                                           a.format == VK_FORMAT_R16G16B16A16_UNORM || a.format == VK_FORMAT_R16G16B16A16_SNORM ? 8 : 4;
                    const uint64_t start = a.at + ((int64_t)m.base_vertex + h.first) * a.stride;
                    const uint64_t g = game_address(start, (uint64_t)(h.vertices - 1) * a.stride + bytes);
                    at = g ? g - (uint64_t)h.first * a.stride : 0, stride = a.stride, format = (uint32_t)a.format;
                };
                source(m.place, j.place, j.place_stride, j.place_format);
                source(m.normal, j.normal, j.normal_stride, j.normal_format);
                source(m.uv, j.uv, j.uv_stride, j.uv_format);
                if (!m.batch) source(m.tangent, j.tangent, j.tangent_stride, j.tangent_format);
                if (influences && !m.batch) {
                    source(m.weight, j.weight, j.weight_stride, j.weight_format);
                    source(m.joint, j.joint, j.joint_stride, j.joint_format);
                }
                j.index = fresh ? game_address(m.index, (uint64_t)m.count * m.index_size) : 0;
                if (!j.place || (fresh && !j.index)) {
                    leave();
                    continue;
                }
                if (h.moving && !fresh) h.now ^= 1, h.moved = frame;
                j.points = h.points[h.now], j.extra = h.extra, j.indices = h.indices;
                j.first = h.first, j.count = h.vertices, j.index_size = m.index_size, j.index_count = m.count;
                j.influences = influences, j.push = h.push;
                j.pieces = (uint32_t)(m.batch ? (m.extra_size - 64) / 32 : influences ? m.extra_size / 48 : 0);
                work.push_back(w), h.asked = frame;
            }
        }
        h.seen = frame;

        float now[12], identity[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
        if (m.batch || m.bent) {
            std::memcpy(now, identity, sizeof now);
        } else {
            const int layer = std::clamp((int)m.object[35], 0, 31);
            placed(influences ? identity : m.object, layers + layer * 4, layers + 128 + layer * 4, now);
        }
        bool sane = std::isfinite(m.batch ? h.push : m.object[32]);
        for (const float v : now) sane &= std::isfinite(v) && std::fabs(v) < 1e7f;
        // (an object that grows out of nothing is no size at first: a matrix without an inverse has no place in a level, and a
        // ray that meets one may never end)
        const float mirrored = now[0] * (now[5] * now[10] - now[6] * now[9]) - now[1] * (now[4] * now[10] - now[6] * now[8]) +
                               now[2] * (now[4] * now[9] - now[5] * now[8]);
        const bool sized = std::fabs(mirrored) > 1e-9f;
        s.n_flat += sane && !sized;
        if (!sane || !sized) { s.n_left++; continue; }
        Instance i{};
        i.points = h.points[h.now], i.before = h.moving && h.moved == frame ? h.points[h.now ^ 1] : i.points;
        i.extra = h.extra, i.indices = h.indices;
        std::memcpy(i.now, now, sizeof now);
        Before& b = s.before[owner];
        i.push = m.batch ? h.push : m.object[32];
        const bool tracked = !fresh && b.frame + 1 == frame;
        std::memcpy(i.then, tracked ? b.to : now, sizeof now);
        i.before_push = tracked ? b.push : i.push;
        if (!tracked) i.before = i.points;  // never reproject from a prior visit's animated pose
        // Frame-local TLAS slots change as draws scroll on and off screen.
        // (from its kin: another range of its indices is the same surface. A second drawing of one object keeps its own)
        const uint64_t stable = mix(twin ? owner : d.kin, 0x77d0ae47u);
        i.history_tag = uint32_t(stable ^ (stable >> 32)) & 4095u;
        std::memcpy(b.to, now, sizeof now), b.frame = frame, b.push = i.push;
        const auto known = [&](uint64_t key) { const auto it = s.materials.find(key); return it == s.materials.end() ? nullptr : &it->second; };
        const Material* x = known(d.owner);
        if (!x) x = known(d.shape);
        // (a range of its indices not lit yet: the piece it lies over. All the terrain's pieces are kin to each other)
        if (const auto it = s.pieces.find(drawn_from(m)); !x && it != s.pieces.end()) x = it->second.find(m.index, m.index + (uint64_t)m.count * m.index_size);
        if (!x) x = known(d.kin);
        std::memcpy(i.sun, block.sun, sizeof i.sun), std::memcpy(i.above, block.above, sizeof i.above);
        std::memcpy(i.below, block.below, sizeof i.below), i.sky = block.sky ? 0 : rt_light::kNone;
        i.albedo = i.alpha = i.surface = i.glow_map = i.relief = ~0u, i.uv[0] = i.uv[3] = 1;
        i.roughness = 1, i.tint[0] = i.tint[1] = i.tint[2] = 0.5f;
        if (x) {
            const Material& t = *x;
            if (t.grouped) std::memcpy(i.sun, t.sun, sizeof i.sun), std::memcpy(i.above, t.above, sizeof i.above), std::memcpy(i.below, t.below, sizeof i.below);
            i.sky = cube_of(t.sky);
            std::memcpy(i.tint, t.tint, sizeof i.tint), std::memcpy(i.glow, t.glow, sizeof i.glow);
            i.roughness = t.roughness, i.cut_at = t.cut_at, i.flags = kLitOnce;
            i.albedo = maps.of(t.albedo), i.surface = maps.of(t.surface), i.glow_map = maps.of(t.glow_map);
            i.relief = m.batch ? ~0u : maps.of(t.relief), std::memcpy(i.uv, t.uv, sizeof i.uv);
            if (t.glow_by_w && i.surface != ~0u) i.flags |= kGlowByW;
            if (t.cut_at > 0)
                if (const uint32_t a = maps.of(t.alpha); a != ~0u) i.alpha = a | t.alpha_channel << 24, i.flags |= kCut;
            s.n_lit++;
        }
        VkAccelerationStructureInstanceKHR v{};
        std::memcpy(v.transform.matrix, now, sizeof now);
        v.instanceCustomIndex = (uint32_t)instances.size() & 0xffffff;
        v.flags = i.flags & kCut ? VK_GEOMETRY_INSTANCE_FORCE_NO_OPAQUE_BIT_KHR : VK_GEOMETRY_INSTANCE_FORCE_OPAQUE_BIT_KHR;
        // (a surface drawn on one side is there for the rays on that side alone: much of the scenery stands inside another piece and
        // is only drawn over it. Ray queries tell the sides in the mesh's own space, the game on the screen: a mirrored one turns)
        if (m.two_sided) v.flags |= VK_GEOMETRY_INSTANCE_TRIANGLE_FACING_CULL_DISABLE_BIT_KHR;
        else if (m.turned != (mirrored < 0)) v.flags |= VK_GEOMETRY_INSTANCE_TRIANGLE_FLIP_FACING_BIT_KHR;
        v.accelerationStructureReference = h.address;
        v.mask = i.push == 0 && !d.unseen ? 3 : 1;
        placed_levels.push_back(v);
        if (i.push != 0 && !d.unseen) v.mask = 2, v.transform.matrix[2][3] += i.push, placed_levels.push_back(v);
        instances.push_back(i);
        s.triangles += m.count / 3;
    }
    if (instances.empty()) return false;
    s.n_instances = (uint32_t)instances.size();

    // the frame's own memory: the block, the instances, the levels' places, the lights, what the jobs read, the jobs
    uint64_t at = up(sizeof(SceneBlock), 16);
    const uint64_t instances_at = at;
    at = up(at + instances.size() * sizeof(Instance), 16);
    const uint64_t levels_at = at;
    at = up(at + placed_levels.size() * sizeof(VkAccelerationStructureInstanceKHR), 16);
    const uint64_t lights_at = at;
    at = up(at + lights_size, 16);
    const uint64_t arena_at = at;
    at = up(at + arena.size(), 16);
    const uint64_t jobs_at = at;
    at += work.size() * sizeof(Job);
    Upload* u = take_upload(at);
    if (!u) {   // (what was to be built is not: those meshes are made again)
        for (Work& w : work) let_go(*w.held), *w.held = {};
        return false;
    }
    block.instances = u->at + instances_at, block.lights = lights_size ? u->at + lights_at : 0;
    std::memcpy(u->map, &block, sizeof block);
    std::memcpy(u->map + instances_at, instances.data(), instances.size() * sizeof(Instance));
    std::memcpy(u->map + levels_at, placed_levels.data(), placed_levels.size() * sizeof(VkAccelerationStructureInstanceKHR));
    if (lights_size) std::memcpy(u->map + lights_at, lights, lights_size);
    if (!arena.empty()) std::memcpy(u->map + arena_at, arena.data(), arena.size());
    for (size_t i = 0; i < work.size(); i++) {
        Work& w = work[i];
        if (w.bones_at != ~0ull) w.job.bones = u->at + arena_at + w.bones_at;
        if (w.records_at != ~0ull) w.job.records = u->at + arena_at + w.records_at;
        if (w.layers_at != ~0ull) w.job.layers = u->at + arena_at + w.layers_at;
        if (w.job.bent) w.job.world_of_clip = u->at;   // (the block's first matrix)
        std::memcpy(u->map + jobs_at + i * sizeof(Job), &w.job, sizeof(Job));
    }
    flush_mapped(u->memory, at);

    // the geometry
    if (!work.empty()) {
        GprofSpan gp(cmd, "rt: geometry");
        if (s.n_bent) full_barrier(cmd);   // (what the prepass's own programs wrote)
        vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, s.geometry);
        for (size_t i = 0; i < work.size(); i++) {
            struct { uint64_t job; uint32_t mode, pad; } pc{u->at + jobs_at + i * sizeof(Job), 0, 0};
            vkCmdPushConstants(cmd, s.layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, 16, &pc);
            vkCmdDispatch(cmd, (work[i].held->vertices + 63) / 64, 1, 1);
            if (!work[i].fresh) continue;
            pc.mode = 1;
            vkCmdPushConstants(cmd, s.layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, 16, &pc);
            // (at most 65535 groups a dimension: over four million indices are not one of the game's meshes)
            vkCmdDispatch(cmd, std::min((work[i].held->count + 63) / 64, 65535u), 1, 1);
        }
        full_barrier(cmd);
    }

    // the levels
    GprofSpan gp(cmd, "rt: levels");
    const uint64_t align = api().scratch_align;
    uint64_t scratch = 0;
    static std::vector<VkAccelerationStructureGeometryKHR> geometry;
    static std::vector<VkAccelerationStructureBuildGeometryInfoKHR> builds;
    static std::vector<VkAccelerationStructureBuildRangeInfoKHR> ranges;
    static std::vector<const VkAccelerationStructureBuildRangeInfoKHR*> range_of;
    geometry.assign(work.size(), {}), builds.assign(work.size(), {}), ranges.assign(work.size(), {}), range_of.clear();
    for (size_t i = 0; i < work.size(); i++) {
        Held& h = *work[i].held;
        geometry[i] = triangles(h);
        auto& b = builds[i];
        b = {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_GEOMETRY_INFO_KHR};
        b.type = VK_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL_KHR, b.flags = flags_of(h);
        // (a new one is built anew at first: what it was built over may have been folded up yet, a tree no refit mends)
        h.refits += h.built;
        const bool refit = h.built && h.refits % kFullEvery && h.refits != 1 && h.refits != 2 && h.refits != 4 && h.refits != 8;
        b.mode = refit ? VK_BUILD_ACCELERATION_STRUCTURE_MODE_UPDATE_KHR : VK_BUILD_ACCELERATION_STRUCTURE_MODE_BUILD_KHR;
        b.srcAccelerationStructure = refit ? h.level : VK_NULL_HANDLE, b.dstAccelerationStructure = h.level;
        b.geometryCount = 1, b.pGeometries = &geometry[i];
        b.scratchData.deviceAddress = scratch;   // (its place, the buffer's own address added below)
        scratch = up(scratch + (refit ? h.update_scratch : h.build_scratch), align);
        ranges[i].primitiveCount = h.count / 3;
        range_of.push_back(&ranges[i]);
        s.n_refit += refit;
        h.built = true;
    }
    VkAccelerationStructureGeometryKHR tg{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_KHR};
    tg.geometryType = VK_GEOMETRY_TYPE_INSTANCES_KHR;
    tg.geometry.instances.sType = VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_INSTANCES_DATA_KHR;
    tg.geometry.instances.data.deviceAddress = u->at + levels_at;
    VkAccelerationStructureBuildGeometryInfoKHR tb{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_GEOMETRY_INFO_KHR};
    tb.type = VK_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL_KHR, tb.flags = VK_BUILD_ACCELERATION_STRUCTURE_PREFER_FAST_TRACE_BIT_KHR;
    tb.geometryCount = 1, tb.pGeometries = &tg;
    const uint32_t n_levels = (uint32_t)placed_levels.size();
    const uint32_t room = std::max(s.top_room, (uint32_t)up(n_levels + n_levels / 2, 256));
    VkAccelerationStructureBuildSizesInfoKHR tz{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_SIZES_INFO_KHR};
    api().sizes(dev.device, VK_ACCELERATION_STRUCTURE_BUILD_TYPE_DEVICE_KHR, &tb, &room, &tz);
    bool ok = true;
    if (!s.top_level || s.top_room < n_levels) {
        if (s.top_level) later([l = s.top_level] { api().destroy(dev.device, l, nullptr); });
        s.top_level = VK_NULL_HANDLE, s.top_room = 0;
        ok = s.top.make(tz.accelerationStructureSize, VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_STORAGE_BIT_KHR);
        VkAccelerationStructureCreateInfoKHR ci{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_CREATE_INFO_KHR};
        ci.buffer = s.top.buffer, ci.size = tz.accelerationStructureSize, ci.type = VK_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL_KHR;
        ok = ok && api().create(dev.device, &ci, nullptr, &s.top_level) == VK_SUCCESS;
        if (ok) s.top_room = room;
        else s.top_level = VK_NULL_HANDLE;
    }
    const uint64_t scratch_size = std::max(scratch, up(tz.buildScratchSize, align)) + align;
    if (ok && s.scratch.size < scratch_size) ok = s.scratch.make(scratch_size + scratch_size / 2, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);
    if (!ok) {
        for (Work& w : work) let_go(*w.held), *w.held = {};
        return false;
    }
    const uint64_t scratch_at = up(s.scratch.at, align);
    if (!builds.empty()) {
        for (auto& b : builds) b.scratchData.deviceAddress += scratch_at;
        build_levels(cmd, (uint32_t)builds.size(), builds.data(), range_of.data());
        full_barrier(cmd);
    }
    tb.mode = VK_BUILD_ACCELERATION_STRUCTURE_MODE_BUILD_KHR, tb.dstAccelerationStructure = s.top_level;
    tb.scratchData.deviceAddress = scratch_at;
    VkAccelerationStructureBuildRangeInfoKHR tr{n_levels, 0, 0, 0};
    const VkAccelerationStructureBuildRangeInfoKHR* tr_at = &tr;
    build_levels(cmd, 1, &tb, &tr_at);
    full_barrier(cmd);

    // the textures
    VkWriteDescriptorSet w[2]{{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}, {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}};
    VkDescriptorImageInfo sky_info[kSkies];
    for (uint32_t i = 0; i < skies.n; i++) sky_info[i] = {s.sampler, skies.views[i], VK_IMAGE_LAYOUT_GENERAL};
    uint32_t n = 0;
    if (!maps.infos.empty())
        w[n].dstSet = u->textures, w[n].dstBinding = 0, w[n].descriptorCount = (uint32_t)maps.infos.size(),
        w[n].descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, w[n].pImageInfo = maps.infos.data(), n++;
    if (skies.n)
        w[n].dstSet = u->textures, w[n].dstBinding = 1, w[n].descriptorCount = skies.n,
        w[n].descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, w[n].pImageInfo = sky_info, n++;
    if (n) vkUpdateDescriptorSets(dev.device, n, w, 0, nullptr);
    s.n_maps = (uint32_t)maps.infos.size();

    if (frame % 64 == 0) {   // (what was not drawn for a while goes)
        s.bytes = 0;
        for (auto it = s.held.begin(); it != s.held.end();) {
            if (it->second.seen + 600 < frame) let_go(it->second), it = s.held.erase(it);
            else s.bytes += it->second.data.size, ++it;
        }
        std::erase_if(s.before, [&](const auto& b) { return b.second.frame + 600 < frame; });
    }
    out.top = s.top_level, out.textures = u->textures, out.scene = u->at;
    return true;
}

void scene_drop() {
    State& s = st();
    for (auto& [k, h] : s.held) let_go(h);
    s.held.clear(), s.before.clear(), s.materials.clear(), s.dresses.clear(), s.pieces.clear();
    for (State::View& v : s.views) v = {};
    if (s.top_level) later([l = s.top_level] { api().destroy(dev.device, l, nullptr); });
    s.top_level = VK_NULL_HANDLE, s.top_room = 0;
    s.top.drop(), s.scratch.drop();
    for (Upload& u : s.uploads)
        later([b = u.buffer, m = u.memory, p = u.pool] {
            if (b) destroy_buffer(b, m);
            vkDestroyDescriptorPool(dev.device, p, nullptr);
        });
    s.uploads.clear();
    s.spans.clear(), s.casters.clear();
    drop_bent();
}

void scene_stats(char* line, size_t n) {
    const State& s = st();
    snprintf(line, n, "%u draws + %u casters, %u bent, %u instances (%u with a material), %llu triangles, %u new, %u refitted, %u left out (%llu of no size so far), %u textures, %zu meshes kept, %.1f MB",
             s.n_draws, s.n_casters, s.n_bent, s.n_instances, s.n_lit, (unsigned long long)s.triangles, s.n_new, s.n_refit, s.n_left, (unsigned long long)s.n_flat, s.n_maps, s.held.size(),
             s.bytes / 1048576.0);
}

}   // namespace mkwvk::rt
