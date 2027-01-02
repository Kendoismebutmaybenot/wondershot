// Hardware ray tracing over Wonder's own frame (docs/dev/reference/wonder-ray-tracing.md). Adapted from Longshot's ray tracing
// (MagicBeanDev, GPL-3.0: #2966 and its fixes #3387, #3418, #3419, #3544, #3896, #4138): the device rules, the builds'
// layout and the passes' shape are its; what is read of the game's frame is Wonder's own.
//   vk_rt_device.cpp  the extensions, the features and their functions; the rows as the renderer takes them
//   vk_rt_scene.cpp   the game's meshes as bottom levels, the frame's instances and materials, its top level
//   vk_rt_passes.cpp  the rays' passes and the three pictures they leave
//   vk_rt_lit.cpp     the game's lit programs, copied to read those pictures (rt_lit_patch.h)
//   wonder_rt_draw.inc  what a draw of the game's is to all this (in vk_draw.cpp)
// Off unless a row or RX_VK_RT turns a part on: mode() is one load, and nothing else here runs then.
#pragma once
#include <atomic>
#include <cstring>
#include <functional>
#include <memory>
#include <vector>

#include "rt_lit_patch.h"
#include "spirv_pack.h"
#include "vk_internal.h"
#include "vk_shader.h"
#include "vk_texture.h"
#include "wonder_camera.h"
#include "wonder_rt_light.h"

namespace mkwvk {
struct RrFrame;        // (vk_temporal.h)
struct TemporalImage;
}
namespace mkwvk::rt {

enum Part : unsigned { kAO = 1, kSun = 2, kLocal = 4, kGI = 8, kReflections = 16, kEmissive = 32 };

/// The device functions, there once supported() is true
struct Api {
    PFN_vkCreateAccelerationStructureKHR create = nullptr;
    PFN_vkDestroyAccelerationStructureKHR destroy = nullptr;
    PFN_vkGetAccelerationStructureBuildSizesKHR sizes = nullptr;
    PFN_vkCmdBuildAccelerationStructuresKHR build = nullptr;
    PFN_vkGetAccelerationStructureDeviceAddressKHR address = nullptr;
    uint32_t scratch_align = 256;
    bool position_fetch = false;
};
const Api& api();

// ---- create_device (vk_main.cpp), in this order ----
void device_extensions(std::vector<const char*>& want, const std::vector<VkExtensionProperties>& all);
void device_features(void**& tail);
void device_features_checked();
void device_made();

/// The device traces: ray queries and acceleration structures, with hardware for them
bool supported();
/// The parts on now (Part bits), 0 on a device that does not trace
unsigned mode();
/// Goes up when a row changes: histories start again
unsigned settings_epoch();

/// The game cut to another camera: the histories start again
void camera_cut();
unsigned camera_cuts();

// ---- the scene (vk_rt_scene.cpp) ----
/// A float word as the integer it holds
inline uint32_t word(float f) { uint32_t w; std::memcpy(&w, &f, 4); return w; }
struct Attribute { uint64_t at = 0; uint32_t stride = 0; VkFormat format = VK_FORMAT_UNDEFINED; };
/// A draw's geometry, as the draw has it bound
struct Mesh {
    Attribute place, normal, tangent, uv, weight, joint;
    uint64_t index = 0;
    uint32_t index_size = 2, count = 0;
    int base_vertex = 0, base_instance = 0;
    bool batch = false;
    bool two_sided = false, turned = false;   // (as it is drawn: both its sides; else, whether its front is the clockwise one)
    uint64_t bent = 0;                     // (where its program writes its places this frame, + 1: Bend; 0: placed by its matrices)
    float object[36]{};                    // (its object block's first words; a batch has none)
    uint64_t layers = 0;                   // (the layer table)
    uint64_t extra = 0, extra_size = 0;    // (the bones, or a batch's records)
    uint64_t shape() const;                // (what the mesh is, whoever draws it)
    uint64_t owner() const;                // (and the object's: its token)
    uint64_t kin() const;                  // (the object without the range of its indices it draws)
};
struct Picture {
    Texture* texture = nullptr;
    VkImage image = VK_NULL_HANDLE;
    uint64_t gpu = 0;
    VkImageView view = VK_NULL_HANDLE;
};
struct Material {
    float tint[3]{0.5f, 0.5f, 0.5f}, glow[3]{};
    float roughness = 1, cut_at = 0;
    uint32_t alpha_channel = 3;
    float uv[6]{1, 0, 0, 1, 0, 0};         // (its uv's turn and place: columns)
    Picture albedo, alpha, surface, glow_map, relief;
    bool glow_by_w = false;                // (its glow is as strong as the surface texture's w)
    Picture sky;                           // (the light its group of the scene stands in: its irradiance cube, its sun's colour,
    float sun[3]{}, above[3]{}, below[3]{};   // and the light from the sky and from the ground)
    bool grouped = false;                  // (those colours are known)
};
/// A draw of the depth prepass into target: what the rays meet this frame
void scene_draw(const Texture* target, const Mesh& m);
/// A draw of the sun's shadow map: what is out of the picture and still casts into it
void scene_caster(const Mesh& m);
/// Room for the places a bent mesh's own program writes this frame (m.bent), and the set it writes them through
bool scene_bent(Mesh& m, VkDescriptorSet& set, uint32_t offsets[2]);
VkDescriptorSetLayout bent_layout();
/// What a lit draw says of its mesh, for the frames after it
void scene_material(const Mesh& m, const Material& x);
/// The scene of target built (outside a pass). false: nothing to trace
struct Built { VkAccelerationStructureKHR top = VK_NULL_HANDLE; VkDescriptorSet textures = VK_NULL_HANDLE; uint64_t scene = 0; };
/// Makes what scene_build runs, once, on any thread (scene_textures_layout first): false when it cannot be had
bool scene_make();
bool scene_build(VkCommandBuffer cmd, const Texture* target, struct SceneBlock& block, const uint8_t* lights, size_t lights_size,
                 const Picture& sky, Built& out);
VkDescriptorSetLayout scene_textures_layout();
void scene_stats(char* line, size_t n);

/// The passes' constant block (shaders/wrt_common.glsl Scene, the same layout)
struct SceneBlock {
    float world_of_clip[16], clip_of_world[16], clip_before[16];
    uint64_t instances, lights;
    uint32_t width, height, low_width, low_height;
    uint32_t scale, frame, parts, reset;
    float jitter[2], jitter_before[2];
    uint32_t ao_rays, gi_rays, refl_rays, light_rays;
    float ao_reach, gi_reach, sun_spread, sun_reach;
    float bounce, strength, layers, whole;
    float sun_to[3]; uint32_t sky;     // (sky: the first cube is there)
    float sun[3]; uint32_t rr;         // (1: rays left noisy for DLSS Ray Reconstruction)
    float above[3]; uint32_t spare4;
    float below[3]; uint32_t spare5;
};
static_assert(sizeof(SceneBlock) == 368);

// ---- the passes (vk_rt_passes.cpp) ----
struct FrameInput {
    Texture* depth = nullptr;
    uint32_t width = 0, height = 0;
    wonder_camera::Sample camera;
    float jitter[2]{};
    float environment[96]{};               // (the lit programs' environment block's first words)
    const uint8_t* lights = nullptr;       // (their local lights' block, whole; null: none)
    size_t lights_size = 0;
    Picture sky;                           // (their irradiance cube)
    bool rr = false;                       // (leave the rays noisy, with guides, for DLSS Ray Reconstruction: wonder_rr_choose)
};
/// The frame's light traced, once a frame (outside a pass). false: not this frame
bool trace(VkCommandBuffer cmd, const FrameInput& in);
/// Whether the light was traced this frame over this depth
bool traced(const Texture* depth);
/// ... and left noisy for Ray Reconstruction; then its guides and matrices are put into f
bool traced_rr(const Texture* depth);
bool rr_frame(const Texture* depth, RrFrame& f);
/// The surfaces' own motion into the motion picture, wherever depth (now) is still the one they were seen at; and guides where
/// no lit program's copy wrote them (what is not lit by us is free of noise): the colour from before anything see-through,
/// else color, as diffuse, no specular (outside a pass)
void rr_motion(VkCommandBuffer cmd, const TemporalImage& depth, const TemporalImage& motion, const TemporalImage& color);
/// Before the first blended draw into a noisy frame's scene: whether its colour is still to be kept, and keeping it (outside a pass)
bool opaque_wanted(const Texture* depth, const Texture* color);
void keep_opaque(VkCommandBuffer cmd, const Texture* color);
/// The irradiance cube of the frame's first lit draw, whose light stands for what has no known material
inline rt_light::FirstOf<Picture> sky_picture;
/// (RX_VK_RT_VIEW) Which picture of the traced light to show in the scene's place, 0 none; and it drawn over the scene, once a frame
int view();
void show(VkCommandBuffer cmd, Texture* scene);
/// The set the lit programs' copies read the three pictures from (set 1)
VkDescriptorSetLayout light_layout();
VkDescriptorSet light_set();
/// ... and the set of their copies for a noisy frame: the same three, and the two guides they write (bindings 3 and 4)
VkDescriptorSetLayout guide_layout();
VkDescriptorSet guide_set();
/// Destroyed once no recording made so far can use it
void later(std::function<void()> f);
/// With every part off: what the parts held given back (the pictures, the meshes), once the GPU is past it
void rest();
void scene_drop();
VkDeviceAddress buffer_address(VkBuffer b);

// ---- the lit programs (vk_rt_lit.cpp) ----
/// Where a lit program has what the rays take from it
struct Lit {
    std::unique_ptr<Program> program;      // (its copy; null while it is made, or when it is not lit)
    std::atomic<int> state{0};             // 0 being made, 1 ready, 2 not lit
    int environment = -1, lights = -1, material = -1;   // (the fragment stage's NVN uniform bindings)
    uint32_t sky = ~0u, first_texture = 0; // (descriptor bindings)
    bool cuts = false;                     // (it discards)
    rt_patch::Glow glow;                   // (these two there once state is 1)
    rt_patch::Where where;                 // (what its copies are patched by)
    std::unique_ptr<Program> guided;       // (its copy for Ray Reconstruction's frames, which writes its material's guides)
    std::atomic<int> guided_state{0};      // 0 not asked for, 1 ready, 2 not to be had, 3 being made
};
/// p's copy, asked for at its first draw and made on a worker
Lit* lit_of(const Program& p);
/// ... and its guides' copy (rt_patch::patch, guides), asked for in the first noisy frame: null until it is ready, if ever
Program* lit_guided(Lit& l, const Program& p);
/// Code the program cache cannot give back by itself (another copy of the game holds it, it is off, or the record is compressed
/// with its code inside), kept in memory for these copies; nothing without a GPU that traces
void code_keep(const spirv_pack::Hash& h, const std::vector<uint32_t>& spirv);
void code_keep_all(const Program& p, const std::vector<std::vector<uint32_t>>& spirv);
bool code_kept(const spirv_pack::Hash& h, std::vector<uint32_t>& spirv);
/// A depth prepass program that moves its vertices by more than their matrices: its copy says where it put them
struct Bend {
    std::unique_ptr<Program> program;
    std::atomic<int> state{0};             // 0 being looked at, 1 bends and its copy is ready, 2 its matrices say it all
    std::atomic<bool> sways{false};        // (places_of: the program moves vertices itself)
};
Bend* bend_of(const Program& p);
/// The same copy for any vertex program, whether it bends or not: Wonder's object motion (wonder_motion_draw.inc), with
/// ray tracing on or off. state 2: it cannot be had
Bend* places_of(const Program& p);
/// Where the frame's bent places are (scene_bent's offsets[1] into it), or none
VkBuffer bent_buffer();

}   // namespace mkwvk::rt
