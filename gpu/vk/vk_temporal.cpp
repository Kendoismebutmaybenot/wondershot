// (longshot) A temporal upscaler in place of OoT's gameplay upscale network: the frame chain (vk_temporal.h), shared by the
// engines that draw with it, NVIDIA DLSS (vk_dlss.cpp), AMD FSR 4 (vk_fsr4.cpp) and Intel XeSS (vk_xess.cpp).
// The chain was NVIDIA DLSS's: the camera, the inputs pass, the actor motion and the jitter's state, here so that DLSS and
// FSR share them.
//
// OoT has no temporal upscaler of its own: its scene is drawn at a lower size and a network of its own (the program
// fd029a317a9a4b94 at 3/4, another for each other share; one dispatch, cooperative matrices) scales it up, from the
// square root of the scene's tonemapped colour, into the frame's B10G11R11 picture (before the HUD). Here that dispatch is replaced:
//  - the scene's camera is taken from the draws into the scene's colour target: their vertex stage's uniform buffer 3
//    holds the target's size at 0x120, this frame's view-projection at 0x30 (row major, clip = M * position; the projection's w row ends -1, 0 at 0xa8). The largest such target in a frame is
//    the scene (reflections and half-size passes have the same layout). The scene's depth is that draw's depth target.
//  - shaders/dlss_prep.comp makes the engine's inputs at the render size: the colour as the network samples it (LDR; with
//    the game's native HDR linear light past 1, for an engine made for that: TemporalEngine::hdr), the depth, and motion
//    vectors from the depth reprojected through the two cameras. The game has no motion vectors of its own (no velocity
//    target: the scene pass draws into one B10G11R11 target, and its upscale network samples the colour alone),
//    so that is the camera's motion, and what moves by itself would ghost. The scene camera's sub-pixel jitter
//    (nx2/oot_jitter.py, while an engine draws) is read back from its projection, given to the engine and taken off the motion.
//  - actor motion (actor_motion, shaders/dlss_actor.vert): the skinned draws into the scene (vk_draw.cpp's skin_check:
//    Link, the other characters, the animals, what the game animates with bones) are drawn again over that motion, each
//    vertex skinned with this frame's bones and the frame before's, so their pixels get their own motion. Their poses are
//    copied on the GPU from where the game has them into two buffers that take turns; a pixel is the draw's where its depth is
//    the scene's (within RX_VK_DLSS_ACTOR_TOL steps, default 64). What moves without bones (particles, water, foliage moved in
//    its vertex shader, mesh-shader draws) keeps the camera's motion.
//  - hidden meshes (vk_draw.cpp hidden_depth_draw, hidden_mesh.h): the game goes on drawing a skinned mesh into the
//    scene's depth after it stops showing it (Link, with the camera pushed into him), so those depth draws are left out:
//    the depth and the actor motion then have no invisible body in front of the room. RX_VK_DLSS_FADED=0: drawn.
//  - the engine scales them to the output's size; shaders/dlss_out.comp squares that back to linear colour into the
//    network's output.
//  - (longshot) NVIDIA DLAA, the scene at the output's size, runs before the game's bloom and tone map instead
//    (temporal_pre_bloom; pre_bloom.h has the frame's passes and how the place is learned): on the scene's linear colour, a
//    feature made for HDR colour with its own exposure, its picture written back into the scene. The bloom, the tone map and
//    the passes after them then take the anti-aliased scene, and the network's dispatch becomes a copy, as with the Upscaler's
//    Off at 100%. A frame with no learned place runs it at the network as before. Only with the Upscaler's DLAA before the
//    bloom row on (off by default; RX_VK_DLSS_PRE_BLOOM over it for a run).
// Anything unexpected (no camera this frame, other sizes, the engine not there or failing) leaves the network to run, the
// reason in the log when it changes.
// Unless RX_VK_PSYCHOV35_DLSS=0, also takes Native PsychoV35's RGBA16F input/output with the supported HDR engines
// (upscaler_rows.h takes_psychov35: the engines given linear light in an HDR context). The network's perceptual
// encoding is unchanged: the HDR prep still squares it to linear, and a typed RGBA16F output pass writes it back as is.
//
// The Insert menu's Upscaler row (opts.dlss, upscaler_rows.h) chooses the engine; RX_VK_DLSS=1 / 2 (DLSS, DLAA) or
// RX_VK_FSR4=1 / 2 (FSR 4, its native anti-aliasing) or RX_VK_XESS=1 / 2 (Intel XeSS, its Native AA) over it, and =0 takes
// that engine out for the run. AMD FSR 3.1
// (vk_fsr3.cpp, the row's value 3 or RX_VK_FSR=1) is an engine of this chain too (fsr3_engine, slot 2); with
// RX_VK_FSR3_CHAIN=0 it has inputs of its own (vk_fsr3_inputs.cpp), and while it upscales so, this chain stands aside.
// The row's Off (temporal_off) takes the same dispatches with no engine: the network's input, stretched to its output with
// a linear filter and squared back to linear colour (shaders/dlss_out.comp, at the same size a copy). No camera, depth, motion
// or jitter, nothing kept from frame to frame: the network's cost and its anti-aliasing both gone, the cheapest picture there is.
// RX_VK_DLSS_DEBUG=motion: the motion vectors shown instead of the picture (|x|, |y| over 16 px as red and green, the actors'
// in it); =alternate: every other frame the game's own upscale (a test's reference beside the engine's). (The names are
// DLSS's from before FSR came: they apply to every engine of the chain, FSR 3.1 on it too.)
#include "vk_gprof.h"
#include "vk_temporal.h"
#include "upscale_route.h"   // (the FPS counter footer's record of the gameplay upscale as drawn)

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <mutex>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include "dlss_actor.h"
#include "longshot_env.h"
#include "dlss_checks.h"
#include "dlss_math.h"
#include "wonder_coverage_jitter.h"
#include "vk_rt.h"
#include "wonder_upscaler.h"
#include "wonder_fsr_depth.h"
#include "hidden_mesh.h"
#include "pre_bloom.h"
#include "temporal_jitter.h"
#include "wonder_camera.h"
#include "wonder_framegen_run.h"
#include "wonder_rr.h"
#include "wonder_motion_vk.h"
#include "shaders/wonder_motion_vert_spv.h"
#include "shaders/wonder_motion_frag_spv.h"
#include "shaders/wonder_motion_debug_frag_spv.h"
#include "shaders/wonder_motion_count_frag_spv.h"
#include "shaders/wonder_motion_exact_frag_spv.h"
#include "upscaler_rows.h"
#include "vk_dlss.h"
#include "vk_draw.h"
#include "fsr3_math.h"   // (longshot: FSR 3.1's depth constants from the projection)
#include "vk_fsr3.h"   // (fsr3_wanted: AMD FSR 3.1 upscales with inputs of its own; fsr3_engine: on this chain)
#include "vk_fsr3_inputs.h"   // (longshot: take_motion, this chain's motion for FSR 3.1's frame interpolation)
#include "vk_fsr3fi.h"        // (frames_wanted: that interpolation is asked for)
#include "vk_fsr4.h"
#include "vram_pressure.h"   // (Wonder's DLSS feature let go at a loading screen only when VRAM is tight)
#include "vk_xess.h"
#include "xess_rules.h"
#include "vk_menu.h"
#include "vk_texture.h"

#include "vk_builtin_spv.h"   // (RX_VK_SHADER_DIR)
#include "shaders/dlss_actor_frag_spv.h"
#include "shaders/dlss_actor_vert_spv.h"
#include "shaders/dlss_out_comp_spv.h"
#include "shaders/dlss_out_rgba_comp_spv.h"
#include "shaders/dlss_prep_comp_spv.h"
#include "shaders/wonder_flow_comp_spv.h"
#include "vk_work.h"   // (after the others: counts the commands that do GPU work, for full_barrier)

namespace mkwvk {

namespace ur = upscaler_rows;
namespace wu = wonder_upscaler;

namespace {
int env_switch(const char* name) {   // (-1: unset)
    const char* e = getenv(name);
    return e && *e ? atoi(e) : -1;
}
}  // namespace

namespace {
std::atomic<bool> rr_failed{false};   // (Ray Reconstruction refused: conventional until a setting or the output changes)
int env_dlss() { static const int v = env_switch("RX_VK_DLSS"); return v; }   // (read at the first ask, as the others)
int env_fsr4() { static const int v = env_switch("RX_VK_FSR4"); return v; }
int env_xess() { static const int v = xess_rules::env_mode(getenv("RX_VK_XESS")); return v; }
}  // namespace

bool temporal_env_chosen() {
    // (only where the engine asked for runs: else a saved FSR 3.1 stays, not the game's own. DLSS before FSR 4 before XeSS,
    // as below)
    if (env_dlss() > 0) return dlss_why() == DLSS_OK;
    if (env_fsr4() > 0) return fsr4_why() == FSR_OK;
    return env_xess() > 0 && xess_why() == XESS_OK;
}

int temporal_mode() {
    const int dlss = env_dlss(), fsr4 = env_fsr4(), xess = env_xess();
    int v = opts.dlss;
    if (dlss > 0) v = dlss >= 2 ? ur::DLAA : ur::DLSS;   // (2 and up: DLAA, as RX_VK_DLSS was clamped before)
    else if (fsr4 > 0) v = fsr4 >= 2 ? ur::FSR4_AA : ur::FSR4;
    else if (xess > 0) v = xess >= 2 ? ur::XESS_AA : ur::XESS;
    // (longshot) FSR 3.1, the row's 3 or RX_VK_FSR=1, is an engine of this chain (vk_fsr3.h fsr3_on_chain): its inputs are the
    // chain's, the skinned draws' motion in them. A switch above goes over the row's FSR 3.1 (fsr3_chosen asks
    // temporal_env_chosen); RX_VK_FSR=1 goes over them
    if (fsr3_on_chain() && fsr3_chosen()) return ur::FSR3;
    // (with RX_VK_FSR3_CHAIN=0 FSR 3.1 upscales with its own inputs, vk_fsr3_inputs.cpp: the game's own as far as this chain is
    // concerned. Nor anything while it upscales: one upscaler at a time, and one camera jitter)
    if (!ur::is_dlss(v) && !ur::is_fsr4(v) && !ur::is_xess(v)) return ur::GAME;
    if (fsr3_wanted()) return ur::GAME;
    if (ur::is_dlss(v) && dlss_why() != DLSS_OK) return ur::GAME;
    if (ur::is_fsr4(v) && fsr4_why() != FSR_OK) return ur::GAME;
    if (ur::is_xess(v) && xess_why() != XESS_OK) return ur::GAME;
    return v;
}
bool temporal_wanted() { return temporal_mode() != ur::GAME; }
bool temporal_off() { return opts.dlss == ur::OFF && temporal_mode() == ur::GAME; }
bool temporal_full_scale() { return ur::full_scale(temporal_mode()); }

namespace {
/// (longshot) DLAA before the game's bloom and tone map (temporal_pre_bloom) now, the mode being DLAA: the Upscaler's DLAA
/// before the bloom row (opts.dlss_pre_bloom, off by default; RX_VK_DLSS_PRE_BLOOM over it for a run, vk_menu.cpp). Read at
/// each call, the row changing at once; a change is logged
bool pre_bloom_wanted(int mode) {
    const bool asked = opts.dlss_pre_bloom != 0;
    static std::atomic<int> told{-1};
    const int now = asked ? 1 : 0;
    if (told.exchange(now, std::memory_order_relaxed) != now)
        logf("vk: upscaler: NVIDIA DLAA %s", now == 0 ? "after the game's bloom and tone map (DLAA before the bloom: off)"
                                                      : "before the game's bloom and tone map (DLAA before the bloom: on)");
    return asked && mode == ur::DLAA;
}
}  // namespace

bool temporal_hdr_input() { return pre_bloom_wanted(temporal_mode()); }

namespace {

struct Image {
    VkImageUsageFlags extra = 0;
    VkImage image = VK_NULL_HANDLE;
    VmaAllocation memory = nullptr;
    VkImageView view = VK_NULL_HANDLE;
    VkFormat format = VK_FORMAT_UNDEFINED;
    uint32_t width = 0, height = 0;
    TemporalImage shown() const { return {image, view, format, width, height}; }
};

struct Camera {
    float current[16]{};      // (its view-projection)
    float projection[16]{};   // (its projection, jittered: FSR 3.1's depth constants, and DLSS Frame Generation's camera, vk_dlss.cpp dlss_fg_inputs)
    float jitter[2]{};        // (the projection's offset of the picture's centre, in clip space: nx2/oot_jitter.py)
    float near_z = 0, far_z = 0, fov_y = 0;   // (its projection's, 0 when it is not a plain perspective one)
    uint32_t width = 0, height = 0;
    Texture* depth = nullptr;
    uint64_t depth_gen = 0;   // (texture_destroy_generation when taken: a depth texture destroyed since is not used)
    uint64_t frame = 0;       // (texture_frame_no when taken)
    VkFormat scene_format = VK_FORMAT_UNDEFINED;
    const Texture* color = nullptr;   // (longshot: the scene's colour target, for DLAA before the bloom: temporal_pre_bloom)
    bool valid = false;
};

/// An engine as the chain keeps it: started once, failed for good once
struct Engine {
    const TemporalEngine* e = nullptr;
    bool started = false, ok = false;
    std::atomic<bool> failed{false};   // (atomic: temporal_jitter_size reads it on the game's thread, without the lock)
};

struct State {
    std::mutex mu;
    Engine engines[4];               // (DLSS, FSR 4, FSR 3.1, XeSS: engine_of)
    const TemporalEngine* drawing = nullptr;   // (the engine that drew last: another one starts a new history)
    int drawn_mode = ur::GAME;
    bool dlaa_waiting = false;
    uint64_t dlaa_wait_frame = 0;
    Image color, depth, motion, output;
    VkDescriptorSetLayout prep_set = VK_NULL_HANDLE, out_set = VK_NULL_HANDLE;
    VkPipelineLayout prep_layout = VK_NULL_HANDLE, out_layout = VK_NULL_HANDLE;
    VkPipeline prep = VK_NULL_HANDLE, out = VK_NULL_HANDLE;
    // (dlss_prep.comp and dlss_out.comp again for an engine that takes HDR colour (TemporalEngine::hdr): linear light in,
    // not clamped to 1, and its linear picture out as it is)
    VkDescriptorSetLayout prep_hdr_set = VK_NULL_HANDLE, out_hdr_set = VK_NULL_HANDLE;
    VkPipelineLayout prep_hdr_layout = VK_NULL_HANDLE, out_hdr_layout = VK_NULL_HANDLE;
    VkPipeline prep_hdr = VK_NULL_HANDLE, out_hdr = VK_NULL_HANDLE;
    // (longshot) dlss_prep.comp for the scene before its tone map (temporal_pre_bloom): linear light already, taken as it is
    VkDescriptorSetLayout prep_lin_set = VK_NULL_HANDLE;
    VkPipelineLayout prep_lin_layout = VK_NULL_HANDLE;
    VkPipeline prep_lin = VK_NULL_HANDLE;
    VkDescriptorSetLayout out_rgba_set = VK_NULL_HANDLE;
    VkPipelineLayout out_rgba_layout = VK_NULL_HANDLE;
    VkPipeline out_rgba = VK_NULL_HANDLE;
    VkDescriptorSetLayout stretch_rgba_set = VK_NULL_HANDLE;
    VkPipelineLayout stretch_rgba_layout = VK_NULL_HANDLE;
    VkPipeline stretch_rgba = VK_NULL_HANDLE;
    VkSampler point = VK_NULL_HANDLE, linear = VK_NULL_HANDLE;
    bool psycho_last = false; // A tone mapper or input encoding change discards temporal history.
    VkFormat history_input = VK_FORMAT_UNDEFINED;
    Camera cam;               // (this frame's, since the last upscale)
    // (the gameplay upscale's output, as last seen: the scene sizes the upscaler can take follow from it,
    // temporal_scene_size. Read on the game's draws without the lock)
    std::atomic<uint32_t> out_w{0}, out_h{0};
    std::atomic<uint64_t> last_frame{0};   // (the frame an engine last drew: read on the game's thread too)
    std::atomic<uint64_t> asked_frame{0};  // (longshot: the frame the game last asked for its gameplay upscale, temporal_scene_now)
    float last_jitter[2]{};   // (its camera's jitter: the frame before's, for the next one)
    float last_vp[16]{};      // (its camera's view-projection: the frame before's)
    TemporalJitter jitter;    // (one completed scene size, sequence and frame)
    std::unordered_map<VkImage, VkImageView> depth_views;
    uint64_t depth_views_gen = 0;
    // (longshot) DLAA before the bloom (temporal_pre_bloom, pre_bloom.h): this frame's passes, the place learned from the frame
    // before, the frame it last ran in (the network then copies), and the scene's colour views (sampled and stored in one)
    pre_bloom::Frame pre;
    uint64_t pre_frame = 0;            // (the frame `pre` lists)
    pre_bloom::Trigger pre_trigger;
    uint64_t pre_drawn = 0;
    bool pre_last = false;             // (the last evaluation was before the bloom: a change of place starts a new history)
    bool pre_last_told = false;        // (the place of the picture last logged: route_told)
    const char* pre_reason = nullptr;  // (why it ran at the network instead, as last logged)
    uint64_t status_pre = 0;           // (since the last status line: frames it drew before the bloom)
    std::unordered_map<VkImage, VkImageView> color_views;
    uint64_t color_views_gen = 0;
    // (read on every draw without the lock: the scene's colour target while DLAA before the bloom is wanted this frame)
    std::atomic<const Texture*> pre_scene{nullptr};
    std::atomic<uint64_t> pre_scene_frame{0};
    const char* reason = nullptr;
    int reason_repeats = 0;
    const TemporalEngine* told_first = nullptr;
    bool told_camera = false;
    // (longshot) frame generation's inputs with no engine drawing (fg_inputs, temporal_fg_inputs): their own camera history,
    // apart from the engine's, so neither takes the other's frame before for its own
    float fg_last_vp[16]{};
    float fg_last_jitter[2]{};
    uint64_t fg_last_frame = 0;
    bool fg_told = false;
    // (actor motion: the skinned draws into the scene since the last upscale; the poses the engine last drew, by draw: the
    // frame before's, where they were copied to in one of the two pose buffers (each frame's poses go to the other one))
    struct Skin {
        SkinnedDraw k;
        uint64_t key = 0;
        uint32_t nbones = 0;
        // (its pose as the draw saw it, read at the draw with ub_read: at this byte of pose_bytes, the origin (12 bytes, then
        // 4 of padding), then the nbones bones. kNoPose: not read, and the pose is copied from the game's memory at the upscale
        // as before)
        static constexpr uint32_t kNoPose = UINT32_MAX;
        uint32_t pose = kNoPose;
    };
    std::vector<Skin> skins;
    // (the poses of skins read at their draws, one after another: one buffer kept from frame to frame, its room reused, in
    // place of an allocation of up to 13 KB a draw. Emptied when the first of a frame's skins is noted)
    std::vector<uint8_t> pose_bytes;
    std::chrono::steady_clock::time_point poses_time{};   // (when poses (the frame before's, for the next) were taken)
    struct Pose {
        uint32_t at = 0, nbones = 0;   // (bytes into its buffer: the origin, then the bones from at + 16)
        uint64_t frame = 0;
        bool placed = false;           // (read at the draw: its place is known here, and the next frame pairs by place)
        float place[3]{};              // (dlss_actor::place_of)
    };
    std::unordered_map<uint64_t, Pose> poses;
    std::unordered_map<uint64_t, uint32_t> model_bones;   // (by model: the bones its vertices use, 0 when unreadable)
    struct PoseBuffer {
        VkBuffer buffer = VK_NULL_HANDLE;
        VmaAllocation memory = nullptr;
        uint64_t address = 0;
    } pose_buffers[2];
    int pose_at = 0;            // (this frame's)
    VkPipelineLayout actor_layout = VK_NULL_HANDLE;
    VkPipeline actor = VK_NULL_HANDLE;
    bool actor_tried = false;
    struct Upload {
        VkBuffer buffer = VK_NULL_HANDLE;
        VmaAllocation memory = nullptr;
        void* map = nullptr;
    } uploads[6];               // (the cameras: a ring, one in use stays so for a few frames, as what later() frees)
    int upload_at = 0;
    Upload pose_stages[6];      // (the poses read at the draws, staged for their copy into the pose buffer: a ring as the cameras')
    int pose_stage_at = 0;
    uint64_t actor_draws = 0, actor_frames = 0, actor_skipped = 0;
    // (since the last status line: the poses taken as their draws read them, and those copied from the game's memory at the
    // upscale instead (not read at the draw, or RX_VK_DLSS_ACTOR_LIVE=1))
    uint64_t poses_read = 0, poses_copied = 0;
    int64_t actor_ns = 0;       // (the CPU's time in it, since the last status line)
    uint64_t status_draws = 0, status_frames = 0;   // (actor_draws and _frames at the last status line: temporal_status)
    uint64_t status_drawn = 0, status_passed = 0;   // (since the last status line: frames an engine drew, and frames a network
                                                    // of the upscale's shape ran without it (its scene not this frame's))
    uint64_t engines_made = 0;  // (prepare's new histories: a feature or context made again, each a stall in play)
    float status_jitter[2]{};   // (the last evaluation's jitter, in render pixels, and whether it had motion)
    bool status_motion = false;
    // (value: vk_retirement_value when let go. The frames counted are the replay's: with no window (HOS_HEADLESS, as test runs
    // use) nothing waits for the present ring, and only the 48-slot recording ring bounds how far behind the GPU is, many frames
    // when a frame has few recordings, so 4 frames on did not prove the GPU done with it. Freed once both have passed; never at 0)
    struct Dead { uint64_t frame; uint64_t value; std::function<void()> free; };
    std::vector<Dead> dead;   // (what work in flight may still use: freed a few frames on)
    uint64_t asked = 0;       // (the frame an upscale last asked for an engine: temporal_idle)
    std::atomic<bool> holding{false};   // (an engine's state, images or frees still to do: temporal_idle has something to let go)
};
State& st() {
    // (never destroyed: Longshot leaves through ExitProcess / exit() with the device alive, and `dead` may still hold an
    // engine's state then (an FSR context), whose destructor would call into a library already gone)
    static State& s = *new State;
    return s;
}

/// The gameplay upscale's output size, as it is seen: the scene sizes the upscaler can take (temporal_scene_size). Until the
/// first one, none: that frame keeps the game's upscale
void note_output(const Texture* out, uint32_t level) {
    State& s = st();
    s.out_w.store(std::max(1u, out->width >> level), std::memory_order_relaxed);
    s.out_h.store(std::max(1u, out->height >> level), std::memory_order_relaxed);
}

/// The chain's slot of an Upscaler value's engine (DLSS and DLAA: DLSS's, 0; FSR 4 and its native AA: FSR 4's, 1; FSR 3.1, 2;
/// Intel XeSS and its Native AA: XeSS's, 3), which temporal_jitter_sample reads too
int slot_of(int mode) { return ur::is_fsr4(mode) ? 1 : mode == ur::FSR3 ? 2 : ur::is_xess(mode) ? 3 : 0; }
Engine& engine_of(int mode) {
    State& s = st();
    const int slot = slot_of(mode);
    Engine& k = s.engines[slot];
    if (!k.e) k.e = slot == 1 ? fsr4_engine() : slot == 2 ? fsr3_engine() : slot == 3 ? xess_engine() : dlss_engine();
    return k;
}
const char* name_of(int mode) {
    switch (mode) {
    case ur::DLSS: return "NVIDIA DLSS";
    case ur::DLAA: return "NVIDIA DLAA";
    case ur::FSR4: return "AMD FSR 4";
    case ur::FSR4_AA: return "AMD FSR 4 Native AA";
    case ur::FSR3: return "AMD FSR 3.1";
    case ur::XESS: return "Intel XeSS";
    case ur::XESS_AA: return "Intel XeSS Native AA";
    default: return "the game's own";
    }
}

bool fail(const char* why) {   // (the network runs: why, when it changes and every 600th time)
    State& s = st();
    if (why != s.reason || ++s.reason_repeats % 600 == 0)
        logf("vk: %s: the game's upscale runs (%s)", name_of(temporal_mode()), why);
    if (why != s.reason) s.reason = why, s.reason_repeats = 0;
    return false;
}

void later(std::function<void()> f) { st().dead.push_back({texture_frame_no(), vk_retirement_value(), std::move(f)}); }
void free_dead(bool all) {
    State& s = st();
    const uint64_t now = texture_frame_no(), done = vk_timeline_completed();
    for (size_t i = 0; i < s.dead.size();) {
        if (all || (now - s.dead[i].frame > 4 && s.dead[i].value && done >= s.dead[i].value)) {
            s.dead[i].free();
            s.dead[i] = std::move(s.dead.back());
            s.dead.pop_back();
        } else {
            i++;
        }
    }
}

void drop_image(Image& im) {
    if (!im.image) return;
    const Image old = im;
    later([old] {
        vkDestroyImageView(dev.device, old.view, nullptr);
        destroy_image(old.image, old.memory);
    });
    im = {};
}

bool make_image(VkCommandBuffer cmd, Image& im, VkFormat format, uint32_t w, uint32_t h, VkImageUsageFlags extra = 0) {
    if (im.image && im.format == format && im.width == w && im.height == h) return true;
    drop_image(im);
    VkImageCreateInfo ic{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ic.imageType = VK_IMAGE_TYPE_2D, ic.format = format, ic.extent = {w, h, 1}, ic.mipLevels = 1, ic.arrayLayers = 1;
    ic.samples = VK_SAMPLE_COUNT_1_BIT, ic.tiling = VK_IMAGE_TILING_OPTIMAL;
    ic.usage = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT | extra;
    if (!create_image(ic, im.image, im.memory)) return im = {}, false;
    VkImageViewCreateInfo vc{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
    vc.image = im.image, vc.viewType = VK_IMAGE_VIEW_TYPE_2D, vc.format = format;
    vc.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    if (vkCreateImageView(dev.device, &vc, nullptr, &im.view) != VK_SUCCESS) {
        destroy_image(im.image, im.memory);
        return im = {}, false;
    }
    im.format = format, im.width = w, im.height = h, im.extra = extra;
    VkImageMemoryBarrier2 b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};   // (UNDEFINED -> GENERAL, once)
    b.srcStageMask = VK_PIPELINE_STAGE_2_NONE, b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT;
    b.dstAccessMask = VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT;
    b.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED, b.newLayout = VK_IMAGE_LAYOUT_GENERAL;
    b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = im.image, b.subresourceRange = vc.subresourceRange;
    VkDependencyInfo di{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    di.imageMemoryBarrierCount = 1, di.pImageMemoryBarriers = &b;
    vkCmdPipelineBarrier2(cmd, &di);
    return true;
}

/// One compute pipeline with push descriptors (spec: its specialization constants, or none); what it made is destroyed
/// again when a step fails
bool make_pipeline(const uint32_t* code, size_t size, const VkDescriptorType* types, uint32_t n, uint32_t push,
                   VkDescriptorSetLayout& set, VkPipelineLayout& layout, VkPipeline& pipe,
                   const VkSpecializationInfo* spec = nullptr) {
    const auto undo = [&] {
        if (layout) vkDestroyPipelineLayout(dev.device, layout, nullptr);
        if (set) vkDestroyDescriptorSetLayout(dev.device, set, nullptr);
        set = VK_NULL_HANDLE, layout = VK_NULL_HANDLE, pipe = VK_NULL_HANDLE;
        return false;
    };
    VkDescriptorSetLayoutBinding b[9]{};
    if (n > 9) return false;
    for (uint32_t i = 0; i < n; i++) b[i] = {i, types[i], 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
    VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    li.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_PUSH_DESCRIPTOR_BIT_KHR;
    li.bindingCount = n, li.pBindings = b;
    if (vkCreateDescriptorSetLayout(dev.device, &li, nullptr, &set) != VK_SUCCESS) return set = VK_NULL_HANDLE, undo();
    const VkPushConstantRange pr{VK_SHADER_STAGE_COMPUTE_BIT, 0, push};
    VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pi.setLayoutCount = 1, pi.pSetLayouts = &set, pi.pushConstantRangeCount = 1, pi.pPushConstantRanges = &pr;
    if (vkCreatePipelineLayout(dev.device, &pi, nullptr, &layout) != VK_SUCCESS) return layout = VK_NULL_HANDLE, undo();
    VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    mi.codeSize = size, mi.pCode = code;
    VkShaderModule m{};
    IntelDriverGate gate;
    if (extern_guarded_shader_module(&mi, &m) != VK_SUCCESS) return undo();
    VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    ci.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_COMPUTE_BIT, m, "main", spec};
    ci.layout = layout;
    const bool ok = extern_guarded_compute(VK_NULL_HANDLE, &ci, &pipe) == VK_SUCCESS;
    vkDestroyShaderModule(dev.device, m, nullptr);
    return ok || undo();
}

/// The two passes' pipelines and the samplers, once (temporal_upscale stops trying when this fails)
bool make_pipelines() {
    State& s = st();
    if (s.prep && s.prep_hdr && s.prep_lin && s.out && s.out_hdr && s.point && s.linear) return true;
    if (!dev.push_descriptor || !vkCmdPushDescriptorSetKHR) return false;
    const VkDescriptorType S = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, I = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
    const VkDescriptorType prep_types[5] = {S, S, I, I, I}, out_types[2] = {S, I};
    if (!s.prep && !make_pipeline(BUILTIN_SPV_ARGS(DLSS_PREP_COMP_SPV), prep_types, 5, 84, s.prep_set, s.prep_layout, s.prep))
        return false;
    // (the HDR ones, for an engine that takes HDR colour. dlss_prep.comp squares the square-root encoded scene into linear
    // light (kSquare, its constant 1), what an HDR feature and its auto exposure are made for, and its ceiling (kColorMax,
    // constant 0) is 16384 in place of 1: the game's native HDR keeps its highlights, and a stray value stays well inside the
    // colour image's RGBA16F. dlss_out.comp then writes the engine's linear picture as it is (kSquare, its constant 0, off):
    // the same output as the LDR pair's)
    struct PrepSpec { float color_max; VkBool32 square; };
    static const PrepSpec prep_hdr_data{16384.0f, VK_TRUE};
    static const VkSpecializationMapEntry prep_hdr_entries[2] = {{0, 0, sizeof(float)}, {1, sizeof(float), sizeof(VkBool32)}};
    static const VkSpecializationInfo prep_hdr_spec{2, prep_hdr_entries, sizeof prep_hdr_data, &prep_hdr_data};
    static const VkBool32 out_hdr_square = VK_FALSE;
    static const VkSpecializationMapEntry out_hdr_entry{0, 0, sizeof(VkBool32)};
    static const VkSpecializationInfo out_hdr_spec{1, &out_hdr_entry, sizeof out_hdr_square, &out_hdr_square};
    static_assert(sizeof(PrepSpec) == sizeof(float) + sizeof(VkBool32), "dlss_prep.comp's constants, packed");
    if (!s.prep_hdr && !make_pipeline(BUILTIN_SPV_ARGS(DLSS_PREP_COMP_SPV), prep_types, 5, 84, s.prep_hdr_set,
                                      s.prep_hdr_layout, s.prep_hdr, &prep_hdr_spec))
        return false;
    if (!s.out && !make_pipeline(BUILTIN_SPV_ARGS(DLSS_OUT_COMP_SPV), out_types, 2, 8, s.out_set, s.out_layout, s.out))
        return false;
    if (!s.out_hdr && !make_pipeline(BUILTIN_SPV_ARGS(DLSS_OUT_COMP_SPV), out_types, 2, 8, s.out_hdr_set,
                                     s.out_hdr_layout, s.out_hdr, &out_hdr_spec))
        return false;
    // (longshot) the scene before its tone map (temporal_pre_bloom): linear light, not squared (kSquare off), with the HDR
    // ceiling, for a feature made for HDR colour; its picture goes back by out_hdr, as it is
    static const PrepSpec prep_lin_data{16384.0f, VK_FALSE};
    static const VkSpecializationInfo prep_lin_spec{2, prep_hdr_entries, sizeof prep_lin_data, &prep_lin_data};
    if (!s.prep_lin && !make_pipeline(BUILTIN_SPV_ARGS(DLSS_PREP_COMP_SPV), prep_types, 5, 84, s.prep_lin_set,
                                      s.prep_lin_layout, s.prep_lin, &prep_lin_spec))
        return false;
    VkSamplerCreateInfo si{VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};
    si.magFilter = si.minFilter = VK_FILTER_NEAREST;
    si.addressModeU = si.addressModeV = si.addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
    if (!s.point && vkCreateSampler(dev.device, &si, nullptr, &s.point) != VK_SUCCESS) return s.point = VK_NULL_HANDLE, false;
    si.magFilter = si.minFilter = VK_FILTER_LINEAR;
    if (!s.linear && vkCreateSampler(dev.device, &si, nullptr, &s.linear) != VK_SUCCESS) return s.linear = VK_NULL_HANDLE, false;
    return true;
}

// Made only when the compatible RGBA16F route actually draws; no extra pipeline for SDR or Vanilla.
bool make_rgba_output() {
    State& s = st();
    if (s.out_rgba) return true;
    const VkDescriptorType types[2] = {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE};
    static const VkBool32 square = VK_FALSE; // HDR prep already decoded the network colour to linear.
    static const VkSpecializationMapEntry entry{0, 0, sizeof square};
    static const VkSpecializationInfo spec{1, &entry, sizeof square, &square};
    return make_pipeline(BUILTIN_SPV_ARGS(DLSS_OUT_RGBA_COMP_SPV), types, 2, 8,
                         s.out_rgba_set, s.out_rgba_layout, s.out_rgba, &spec);
}

// Off samples the network input directly, before HDR prep. Keep the shader's default square
// to decode that perceptual colour, unlike out_rgba, which receives an engine's linear output.
bool make_rgba_stretch() {
    State& s = st();
    if (s.stretch_rgba) return true;
    const VkDescriptorType types[2] = {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE};
    return make_pipeline(BUILTIN_SPV_ARGS(DLSS_OUT_RGBA_COMP_SPV), types, 2, 8,
                         s.stretch_rgba_set, s.stretch_rgba_layout, s.stretch_rgba);
}

/// A view of a depth texture's depth alone, for sampling (made once per image)
VkImageView depth_view(Texture* t) {
    State& s = st();
    const uint64_t gen = texture_destroy_generation();
    if (gen != s.depth_views_gen) {   // (a texture was destroyed: its image's view may be stale)
        auto old = std::move(s.depth_views);
        s.depth_views.clear();
        later([old] {
            for (const auto& [image, view] : old) vkDestroyImageView(dev.device, view, nullptr);
        });
        s.depth_views_gen = gen;
    }
    if (auto it = s.depth_views.find(t->image); it != s.depth_views.end()) return it->second;
    VkImageViewCreateInfo vc{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
    vc.image = t->image, vc.viewType = VK_IMAGE_VIEW_TYPE_2D, vc.format = t->format;
    vc.subresourceRange = {VK_IMAGE_ASPECT_DEPTH_BIT, 0, 1, 0, 1};
    VkImageView v = VK_NULL_HANDLE;
    if (vkCreateImageView(dev.device, &vc, nullptr, &v) != VK_SUCCESS) v = VK_NULL_HANDLE;
    s.depth_views[t->image] = v;
    return v;
}

/// (longshot) A view of the scene's colour target in its own format, level 0, to sample and to store into (temporal_pre_bloom:
/// the engine's picture written back into it). Made once per image, as depth_view's
VkImageView color_view(const Texture* t) {
    State& s = st();
    const uint64_t gen = texture_destroy_generation();
    if (gen != s.color_views_gen) {   // (a texture was destroyed: its image's view may be stale)
        auto old = std::move(s.color_views);
        s.color_views.clear();
        later([old] {
            for (const auto& [image, view] : old) vkDestroyImageView(dev.device, view, nullptr);
        });
        s.color_views_gen = gen;
    }
    if (auto it = s.color_views.find(t->image); it != s.color_views.end()) return it->second;
    VkImageViewCreateInfo vc{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
    vc.image = t->image, vc.viewType = VK_IMAGE_VIEW_TYPE_2D, vc.format = t->format;
    vc.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    VkImageView v = VK_NULL_HANDLE;
    if (vkCreateImageView(dev.device, &vc, nullptr, &v) != VK_SUCCESS) v = VK_NULL_HANDLE;
    s.color_views[t->image] = v;
    return v;
}

// ---- actor motion: the skinned draws drawn again into the motion, each pixel they show moved by its own bones ----

using ActorPush = dlss_actor::Push;

/// Its pipeline, once (false: none, the motion stays the camera's)
bool make_actor_pipeline() {
    State& s = st();
    if (s.actor) return true;
    if (s.actor_tried) return false;
    s.actor_tried = true;
    VkPhysicalDeviceFeatures2 f{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2};
    vkGetPhysicalDeviceFeatures2(dev.physical, &f);
    if (!dev.vk12.bufferDeviceAddress || !f.features.shaderInt64) {   // (its shaders read the game's buffers by their addresses)
        logf("vk: upscaler: no buffer device addresses or 64-bit integers in shaders: camera motion alone");
        return false;
    }
    VkDescriptorSetLayoutBinding b[2]{};
    b[0] = {0, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT, nullptr};
    b[1] = {1, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, 1, VK_SHADER_STAGE_FRAGMENT_BIT, nullptr};
    VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    li.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_PUSH_DESCRIPTOR_BIT_KHR;
    li.bindingCount = 2, li.pBindings = b;
    VkDescriptorSetLayout set{};
    if (vkCreateDescriptorSetLayout(dev.device, &li, nullptr, &set) != VK_SUCCESS) return false;
    const VkPushConstantRange pr{VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof(ActorPush)};
    VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pi.setLayoutCount = 1, pi.pSetLayouts = &set, pi.pushConstantRangeCount = 1, pi.pPushConstantRanges = &pr;
    if (vkCreatePipelineLayout(dev.device, &pi, nullptr, &s.actor_layout) != VK_SUCCESS) return false;
    IntelDriverGate gate;
    VkShaderModule m[2]{};
    const auto vert = BUILTIN_SPV(DLSS_ACTOR_VERT_SPV), frag = BUILTIN_SPV(DLSS_ACTOR_FRAG_SPV);
    const uint32_t* code[2] = {vert.code, frag.code};
    const size_t size[2] = {vert.size, frag.size};
    for (int i = 0; i < 2; i++) {
        VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
        mi.codeSize = size[i], mi.pCode = code[i];
        if (extern_guarded_shader_module(&mi, &m[i]) != VK_SUCCESS) return false;
    }
    VkPipelineShaderStageCreateInfo stages[2]{};
    for (int i = 0; i < 2; i++) {
        stages[i] = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO};
        stages[i].stage = i ? VK_SHADER_STAGE_FRAGMENT_BIT : VK_SHADER_STAGE_VERTEX_BIT;
        stages[i].module = m[i], stages[i].pName = "main";
    }
    VkPipelineVertexInputStateCreateInfo vi{VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
    VkPipelineInputAssemblyStateCreateInfo ia{VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO};
    ia.topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST;
    VkPipelineViewportStateCreateInfo vp{VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO};
    vp.viewportCount = vp.scissorCount = 1;
    VkPipelineRasterizationStateCreateInfo rs{VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO};
    rs.polygonMode = VK_POLYGON_MODE_FILL, rs.cullMode = VK_CULL_MODE_NONE, rs.lineWidth = 1.0f;
    VkPipelineMultisampleStateCreateInfo ms{VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO};
    ms.rasterizationSamples = VK_SAMPLE_COUNT_1_BIT;
    VkPipelineColorBlendAttachmentState ba{};
    ba.colorWriteMask = VK_COLOR_COMPONENT_R_BIT | VK_COLOR_COMPONENT_G_BIT;
    VkPipelineColorBlendStateCreateInfo cb{VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO};
    cb.attachmentCount = 1, cb.pAttachments = &ba;
    const VkDynamicState dyn[2] = {VK_DYNAMIC_STATE_VIEWPORT, VK_DYNAMIC_STATE_SCISSOR};
    VkPipelineDynamicStateCreateInfo ds{VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO};
    ds.dynamicStateCount = 2, ds.pDynamicStates = dyn;
    const VkFormat format = VK_FORMAT_R16G16_SFLOAT;
    VkPipelineRenderingCreateInfo ri{VK_STRUCTURE_TYPE_PIPELINE_RENDERING_CREATE_INFO};
    ri.colorAttachmentCount = 1, ri.pColorAttachmentFormats = &format;
    VkGraphicsPipelineCreateInfo gi{VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO};
    gi.pNext = &ri;
    gi.stageCount = 2, gi.pStages = stages;
    gi.pVertexInputState = &vi, gi.pInputAssemblyState = &ia, gi.pViewportState = &vp, gi.pRasterizationState = &rs;
    gi.pMultisampleState = &ms, gi.pColorBlendState = &cb, gi.pDynamicState = &ds, gi.layout = s.actor_layout;
    const bool ok = extern_guarded_graphics(VK_NULL_HANDLE, &gi, &s.actor) == VK_SUCCESS;
    for (VkShaderModule x : m) vkDestroyShaderModule(dev.device, x, nullptr);
    if (!ok) s.actor = VK_NULL_HANDLE, logf("vk: upscaler: the actor motion's pipeline was not made: camera motion alone");
    return ok;
}

/// A range of guest memory as this recording binds it, by its device address (the pools and their mirrors have them)
uint64_t device_address(const BufferRef& r) {
    if (!r) return 0;
    VkBufferDeviceAddressInfo da{VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO};
    da.buffer = r.buffer;
    const VkDeviceAddress base = vkGetBufferDeviceAddress(dev.device, &da);
    return base ? base + r.offset : 0;
}

constexpr uint64_t kPoseBytes = 4 << 20;   // (a pose buffer: 280 bones of 48 bytes are 13 KB a draw, 300 of them)

/// The skinned draws into the scene (cam's depth) with a pose of the frame before (the engine's last), drawn into the motion
/// image over the camera's motion. Each one's pose (bones and origin), as its draw read it (temporal_note_skinned_draw),
/// else copied on the GPU from where the game has it, goes into this frame's pose buffer, for this frame and the next.
/// before: the frame before's camera without its jitter. history:
/// the engine has the frame before. last: the frame the poses to pair with were kept at (the engine's last frame, or frame
/// generation's inputs' last: fg_inputs), a pose of any other frame not paired. Returns the draws drawn
int actor_motion(VkCommandBuffer cmd, const Camera& cam, const float* before, uint32_t rw, uint32_t rh, VkImageView dview,
                 bool history, uint64_t last) {
    State& s = st();
    struct Timed {
        State& s;
        std::chrono::steady_clock::time_point t0 = std::chrono::steady_clock::now();
        ~Timed() { s.actor_ns += (std::chrono::steady_clock::now() - t0).count(); }
    } timed{s};
    std::vector<State::Skin> skins = std::move(s.skins);
    s.skins.clear();
    std::unordered_map<uint64_t, State::Pose> old = std::move(s.poses);
    s.poses.clear();
    if (skins.empty() || !make_actor_pipeline()) return 0;
    for (auto& b : s.pose_buffers)
        if (!b.buffer) {
            if (!create_device_buffer(kPoseBytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT,
                                      b.buffer, b.memory))
                return b = {}, 0;
            b.address = device_address({b.buffer, 0, kPoseBytes, 0});
        }
    const uint64_t now = texture_frame_no();
    const State::PoseBuffer& here = s.pose_buffers[s.pose_at];
    const State::PoseBuffer& there = s.pose_buffers[s.pose_at ^ 1];
    static const uint32_t tolerance = env_switch("RX_VK_DLSS_ACTOR_TOL") >= 0 ? (uint32_t)env_switch("RX_VK_DLSS_ACTOR_TOL") : 64;
    std::vector<ActorPush> draws;
    std::vector<uint32_t> counts;
    // (the poses read at the draws go through a host-visible stage, copied into the pose buffer in one go after the loop: the
    // GPU's order as the copies from the game's memory had it, and no write into a buffer a frame in flight still reads)
    State::Upload& stage = s.pose_stages[s.pose_stage_at];
    s.pose_stage_at = (s.pose_stage_at + 1) % (int)(sizeof s.pose_stages / sizeof s.pose_stages[0]);
    const bool any_read =
        std::any_of(skins.begin(), skins.end(), [](const State::Skin& k) { return k.pose != State::Skin::kNoPose; });
    if (any_read && !stage.buffer &&
        !create_buffer_cached(kPoseBytes, VK_BUFFER_USAGE_TRANSFER_SRC_BIT, stage.buffer, stage.memory, &stage.map))
        stage = {};
    std::vector<VkBufferCopy> staged;
    // (which of the frame before's draws each of this frame's is. A draw with its pose read at the draw pairs by place (its
    // origin plus its bones' mean translation: dlss_actor::place_of): all copies of its model at once, the nearest pairs
    // first, or by draw order where that is as good, never further apart than the reach: dlss_actor::pair_by_place. Else
    // the same n-th draw of the model as before.
    // The reach is a speed, RX_VK_DLSS_ACTOR_REACH world units a second (default 60), times the time between the two poses,
    // that time taken as 1/60 s at the least and 1/30 s at the most. It holds for a model drawn once (Link, Epona, a boss) too,
    // since a lone copy can be another one (a Gossip Stone drawn by the other model the frame before: this model's only
    // copy then is the next stone, 2.3 away), so it must not refuse an actor that really moved: as a distance a frame, a
    // hitch or a low base frame rate (frame generation from 30 fps) took actors past it and they lost their motion for that
    // frame, ghosting the ones that move most. 60 a second is 1 a frame at 60 fps, and some ten times a running Link (about
    // 6 a second). The 1/30 s keeps the reach (2 at the default) under the stones' 2.3 after any gap: past it, draw order,
    // which wins whenever it pairs more copies, pairs a whole row with its neighbours (each stone's frame before the next
    // one's, once a stone changes model), and a lone stone takes its neighbour. The cost: across a gap longer than 1/30 s (a
    // hitch, a base under 30 fps) an actor that moved more than 2 units keeps only the camera's motion for that frame)
    static const float speed = [] {
        const char* e = getenv("RX_VK_DLSS_ACTOR_REACH");
        if (!e || !*e) return 60.0f;
        char* end = nullptr;
        const float v = strtof(e, &end);
        const bool ok = end != e && !*end && std::isfinite(v) && v >= 0.0f;
        logf("vk: actor motion: copies of a model pair within %g world units a second (RX_VK_DLSS_ACTOR_REACH=%s%s)",
             ok ? (double)v : 60.0, e, ok ? "" : ": not a number of 0 or more, so the default");
        return ok ? v : 60.0f;
    }();
    const std::chrono::steady_clock::time_point taken = std::chrono::steady_clock::now();
    const double between = s.poses_time == std::chrono::steady_clock::time_point{}
                               ? 1.0 / 60.0
                               : std::chrono::duration<double>(taken - s.poses_time).count();
    s.poses_time = taken;
    const float reach = speed * (float)std::clamp(between, 1.0 / 60.0, 1.0 / 30.0);
    const auto read_at_draw = [&](const State::Skin& k) {
        return k.pose != State::Skin::kNoPose && stage.map && (size_t)k.pose + 16 + (size_t)k.nbones * 48 <= s.pose_bytes.size();
    };
    struct Copies {
        std::vector<dlss_actor::Placed> now, then;
        std::vector<size_t> skin;    // (now's: its index in skins)
        std::vector<uint64_t> key;   // (then's: its key)
    };
    std::unordered_map<uint64_t, Copies> models;
    for (const auto& [key, p] : old)
        if (p.placed) {
            Copies& c = models[key >> 8];
            c.then.push_back({{p.place[0], p.place[1], p.place[2]}, (int)(key & 0xff)});
            c.key.push_back(key);
        }
    std::vector<float> places(skins.size() * 3, 0.0f);
    for (size_t i = 0; i < skins.size(); i++) {
        const State::Skin& k = skins[i];
        if (k.k.depth != cam.depth || !read_at_draw(k)) continue;
        float* place = &places[i * 3];
        dlss_actor::place_of(s.pose_bytes.data() + k.pose, k.nbones, place);
        Copies& c = models[k.key >> 8];
        c.now.push_back({{place[0], place[1], place[2]}, (int)(k.key & 0xff)});
        c.skin.push_back(i);
    }
    std::vector<uint64_t> pair_key(skins.size(), 0);
    std::vector<char> paired(skins.size(), 0);
    std::unordered_set<uint64_t> taken_by_place;   // (the frame before's draws paired by place: not a fallback's by n-th too)
    for (const auto& [model, c] : models) {
        if (c.now.empty() || c.then.empty()) continue;
        const std::vector<int> pairs = dlss_actor::pair_by_place(c.now, c.then, reach);
        for (size_t a = 0; a < pairs.size(); a++)
            if (pairs[a] >= 0)
                pair_key[c.skin[a]] = c.key[pairs[a]], paired[c.skin[a]] = 1, taken_by_place.insert(c.key[pairs[a]]);
    }
    uint32_t at = 0;
    for (size_t i = 0; i < skins.size(); i++) {
        const State::Skin& k = skins[i];
        if (k.k.depth != cam.depth) continue;
        const uint32_t bytes = 16 + k.nbones * 48;
        if (at + bytes > kPoseBytes) break;
        const bool placed = read_at_draw(k);
        const float* place = &places[i * 3];
        if (placed) {
            std::memcpy((uint8_t*)stage.map + at, s.pose_bytes.data() + k.pose, bytes);
            staged.push_back({at, at, bytes});
            s.poses_read++;
        } else {
            // (this frame's pose, from where the game has it now: its bones, then its origin at the object's 0x40)
            const BufferRef bones = gpu_buffer_bind(k.k.bones, (uint64_t)k.nbones * 48, false);
            const BufferRef origin = gpu_buffer_bind(k.k.object + 0x40, 12, false);
            if (!bones || !origin) {
                s.actor_skipped++;
                continue;
            }
            const VkBufferCopy c0{origin.offset, at, 12}, c1{bones.offset, at + 16, (uint64_t)k.nbones * 48};
            vkCmdCopyBuffer(cmd, origin.buffer, here.buffer, 1, &c0);
            vkCmdCopyBuffer(cmd, bones.buffer, here.buffer, 1, &c1);
            s.poses_copied++;
        }
        State::Pose& kept = s.poses[k.key];
        kept = {at, k.nbones, now, placed, {place[0], place[1], place[2]}};
        const uint32_t mine = at;
        at += (bytes + 15) & ~15u;
        // (the frame before's draw it pairs with: by place (above) when that frame's copies of its model were read at their
        // draws too, else its n-th, as before, unless that one is already another draw's by place)
        auto it = old.end();
        const auto m = placed ? models.find(k.key >> 8) : models.end();
        if (m == models.end() || m->second.then.empty()) {
            if (!taken_by_place.count(k.key)) it = old.find(k.key);
        } else if (paired[i]) {
            it = old.find(pair_key[i]);
        }
        if (!history || it == old.end() || it->second.frame != last || it->second.nbones != k.nbones) {
            s.actor_skipped++;
            continue;
        }
        // (the vertices and indices where the game has them: its buffers as this recording binds them)
        const uint64_t va = device_address(gpu_buffer_bind(k.k.vbuf, k.k.vsize, false));
        const uint64_t ia = device_address(gpu_buffer_bind(k.k.ibuf, (uint64_t)k.k.count << k.k.itype, false));
        if (!va || !ia || va % 4 || k.k.count <= 0 || k.k.itype < 0 || k.k.itype > 2) {
            s.actor_skipped++;
            continue;
        }
        ActorPush a{};
        a.vertices = va, a.count = (uint32_t)std::min<uint64_t>(k.k.vsize / k.k.stride, UINT32_MAX);
        dlss_actor::index_start(ia, k.k.itype, &a.indices, &a.first);
        a.origins[0] = here.address + mine, a.origins[1] = there.address + it->second.at;
        a.bones[0] = a.origins[0] + 16, a.bones[1] = a.origins[1] + 16;
        a.nbones = k.nbones;
        a.itype = (uint32_t)k.k.itype, a.base_vertex = k.k.base_vertex;
        a.stride = k.k.stride / 4, a.pos = k.k.pos, a.sets = (uint32_t)k.k.sets;
        for (int n = 0; n < 2; n++) a.joints[n] = k.k.joints[n], a.weights[n] = k.k.weights[n];
        a.formats = k.k.formats;
        a.tolerance = tolerance;
        draws.push_back(a);
        counts.push_back((uint32_t)k.k.count);
    }
    if (!staged.empty()) {
        flush_mapped(stage.memory, at);
        vkCmdCopyBuffer(cmd, stage.buffer, here.buffer, (uint32_t)staged.size(), staged.data());
    }
    s.pose_at ^= 1;
    if (draws.empty()) return 0;
    // (the cameras: this frame's as drawn, the frame before's without its jitter, the jitter, the render size)
    State::Upload& u = s.uploads[s.upload_at];
    s.upload_at = (s.upload_at + 1) % (int)(sizeof s.uploads / sizeof s.uploads[0]);
    if (!u.buffer && !create_buffer_cached(dlss_actor::kHeadWords * 4, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT, u.buffer, u.memory, &u.map))
        return u = {}, 0;
    float* head = (float*)u.map;
    std::memcpy(head, cam.current, 64);
    std::memcpy(head + 16, before, 64);
    head[32] = cam.jitter[0], head[33] = cam.jitter[1], head[34] = (float)rw, head[35] = (float)rh;
    flush_mapped(u.memory, dlss_actor::kHeadWords * 4);
    full_barrier(cmd);   // (the poses copied)
    VkRenderingAttachmentInfo ca{VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO};
    ca.imageView = s.motion.view, ca.imageLayout = VK_IMAGE_LAYOUT_GENERAL;
    ca.loadOp = VK_ATTACHMENT_LOAD_OP_LOAD, ca.storeOp = VK_ATTACHMENT_STORE_OP_STORE;
    VkRenderingInfo ri{VK_STRUCTURE_TYPE_RENDERING_INFO};
    ri.renderArea = {{0, 0}, {rw, rh}}, ri.layerCount = 1, ri.colorAttachmentCount = 1, ri.pColorAttachments = &ca;
    vkCmdBeginRendering(cmd, &ri);
    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, s.actor);
    const VkViewport viewport{0, 0, (float)rw, (float)rh, 0.0f, 1.0f};
    const VkRect2D scissor{{0, 0}, {rw, rh}};
    vkCmdSetViewport(cmd, 0, 1, &viewport);
    vkCmdSetScissor(cmd, 0, 1, &scissor);
    const VkDescriptorBufferInfo bi{u.buffer, 0, dlss_actor::kHeadWords * 4};
    const VkDescriptorImageInfo ii{s.point, dview, VK_IMAGE_LAYOUT_GENERAL};
    VkWriteDescriptorSet w[2]{{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}, {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}};
    w[0].dstBinding = 0, w[0].descriptorCount = 1, w[0].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, w[0].pBufferInfo = &bi;
    w[1].dstBinding = 1, w[1].descriptorCount = 1, w[1].descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
    w[1].pImageInfo = &ii;
    vkCmdPushDescriptorSetKHR(cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, s.actor_layout, 0, 2, w);
    for (size_t i = 0; i < draws.size(); i++) {   // (vertex i of a draw is its i-th index)
        vkCmdPushConstants(cmd, s.actor_layout, VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof draws[i], &draws[i]);
        vkCmdDraw(cmd, counts[i], 1, 0, 0);
    }
    vkCmdEndRendering(cmd);
    s.actor_draws += draws.size(), s.actor_frames++;
    return (int)draws.size();
}

/// The bones a skinned draw's vertices use (the largest joint with a weight, plus one), read once a model; 0 when its
/// buffers cannot be read
uint32_t bones_used(const SkinnedDraw& k) {
    if (k.count <= 0 || k.count > (1 << 20) || k.itype < 0 || k.itype > 2 || !k.stride) return 0;
    std::vector<uint8_t> idx((size_t)k.count << k.itype);
    if (!memory_read_as_submitted(k.ibuf, idx.data(), idx.size())) return 0;
    uint32_t lo = UINT32_MAX, hi = 0;
    for (int i = 0; i < k.count; i++) {
        uint32_t v = 0;
        std::memcpy(&v, idx.data() + ((size_t)i << k.itype), (size_t)1 << k.itype);
        lo = std::min(lo, v), hi = std::max(hi, v);
    }
    const int64_t first = (int64_t)k.base_vertex + lo, n = (int64_t)hi - lo + 1;
    if (first < 0 || n > (1 << 20) || (uint64_t)(first + n) * k.stride > k.vsize) return 0;
    std::vector<uint8_t> v((size_t)n * k.stride);
    if (!memory_read_as_submitted(k.vbuf + (uint64_t)first * k.stride, v.data(), v.size())) return 0;
    uint32_t most = 0;
    for (int64_t i = 0; i < n; i++) {
        const uint8_t* q = v.data() + (size_t)i * k.stride;
        for (int set = 0; set < k.sets; set++)
            for (int j = 0; j < ((k.formats & (dlss_actor::kSingle << set)) ? 1 : (k.formats & (dlss_actor::kPair << set)) ? 2 : 4);
                 j++) {   // (one in a single set, two in a pair; a set without weights weighs 1)
                if (!(k.formats & (dlss_actor::kNoWeight << set)) && !q[k.weights[set] + j]) continue;
                uint32_t joint = 0;
                if (k.formats & (dlss_actor::kByteJoints << set)) joint = q[k.joints[set] + j];
                else std::memcpy(&joint, q + k.joints[set] + 2 * j, 2);
                most = std::max(most, joint + 1);
            }
    }
    return most;
}

/// The chain's images and buffers let go (the engine's own: its release)
void drop_all() {
    State& s = st();
    for (Image* im : {&s.color, &s.depth, &s.motion, &s.output}) drop_image(*im);
    for (auto& pb : s.pose_buffers)   // (the actor motion's poses and cameras)
        if (pb.buffer) {
            const State::PoseBuffer gone = pb;
            later([gone] { destroy_buffer(gone.buffer, gone.memory); });
            pb = {};
        }
    for (auto* ring : {&s.uploads, &s.pose_stages})
        for (auto& u : *ring)
            if (u.buffer) {
                const State::Upload gone = u;
                later([gone] { destroy_buffer(gone.buffer, gone.memory); });
                u = {};
            }
    s.poses.clear(), s.skins.clear(), s.model_bones.clear();
    s.pose_bytes = {}, s.poses_time = {};
    for (auto* views : {&s.depth_views, &s.color_views})   // (longshot: the scene's colour views too)
        if (!views->empty()) {
            auto old = std::move(*views);
            views->clear();
            later([old] {
                for (const auto& [image, view] : old) vkDestroyImageView(dev.device, view, nullptr);
            });
        }
}

}  // namespace

void temporal_later(std::function<void()> f) { later(std::move(f)); }

bool temporal_scene_format(VkFormat format) {
    if (format == VK_FORMAT_B10G11R11_UFLOAT_PACK32) return true;
    static const bool enabled = ur::psychov35_compatibility(env_switch("RX_VK_PSYCHOV35_DLSS"));
    return format == VK_FORMAT_R16G16B16A16_SFLOAT && scene_tonemap_on() &&
           (temporal_off() || (enabled && ur::takes_psychov35(temporal_mode())));
}

bool temporal_colour_pair(VkFormat input, VkFormat output) {
    if (input == VK_FORMAT_B10G11R11_UFLOAT_PACK32 && output == VK_FORMAT_B10G11R11_UFLOAT_PACK32) return true;
    return input == VK_FORMAT_R16G16B16A16_SFLOAT && output == VK_FORMAT_R16G16B16A16_SFLOAT &&
           temporal_scene_format(input);
}

void temporal_note_scene_draw(const Texture* color0, uint32_t width, uint32_t height, Texture* depth, uint64_t camera,
                              uint64_t camera_size) {
    // (only a size the gameplay upscale's output can come from: 1 to 3 times smaller. A smaller target with a camera (the
    // pause screen's model views, a reflection) is never the scene; one this size that is not either is left by the checks
    // below: the format, the camera's own size and perspective, the largest in the frame, and the upscale's input)
    if (!color0 || !depth || !camera || camera_size < 0x230 || !temporal_scene_size(width, height)) return;
    // (with the Upscaler Off too: its stretch takes the fixed shares' networks only with the frame's scene as their input)
    // (and with no engine, for frame generation's inputs: temporal_fg_inputs)
    if (!temporal_scene_format(color0->format) || (!temporal_wanted() && !temporal_off() && !temporal_fg_inputs())) return;
    State& s = st();
    std::lock_guard lk(s.mu);
    const uint64_t now = texture_frame_no();
    if (s.cam.valid && s.cam.frame == now && (uint64_t)width * height <= (uint64_t)s.cam.width * s.cam.height)
        return;   // (the largest one of the frame wins)
    float c[0x230 / 4];
    if (!memory_read_as_submitted(camera, c, sizeof c)) return;
    // (the target's size at 0x120; the projection at 0x70, its w row (0, 0, -1, 0) at 0xa0)
    if (c[0x120 / 4] != (float)width || c[0x124 / 4] != (float)height || c[0xa0 / 4] != 0.0f || c[0xa4 / 4] != 0.0f ||
        c[0xa8 / 4] != -1.0f || c[0xac / 4] != 0.0f)
        return;
    Camera& k = s.cam;
    std::memcpy(k.current, c + 0x30 / 4, sizeof k.current);
    std::memcpy(k.projection, c + 0x70 / 4, sizeof k.projection);   // (the block's projection, after the view-projection)
    // (the offset sead's projection gave the frustum, in its third column: 2 * offset, which moves the picture by -that)
    k.jitter[0] = -c[0x78 / 4], k.jitter[1] = -c[0x88 / 4];
    // (its planes and field of view, for an engine that wants them (FSR's depth heuristics): an OpenGL-style projection, depth
    // -1 to 1, P[2][2] = -(f + n) / (f - n) and P[2][3] = -2fn / (f - n); 0 when they do not read as one)
    const float p11 = c[0x84 / 4], p22 = c[0x98 / 4], p23 = c[0x9c / 4];
    const float n = p23 / (p22 - 1.0f), f = p23 / (p22 + 1.0f);
    const bool plain = std::isfinite(n) && n > 0.0f && p11 > 0.0f && (!std::isfinite(f) || f > n);
    k.near_z = plain ? n : 0.0f, k.far_z = plain ? (std::isfinite(f) ? f : 1e9f) : 0.0f;
    k.fov_y = plain ? 2.0f * std::atan(1.0f / p11) : 0.0f;
    k.width = width, k.height = height, k.depth = depth, k.depth_gen = texture_destroy_generation(), k.frame = now;
    k.scene_format = color0->format;
    k.color = color0;
    k.valid = true;
    // (longshot) DLAA before the bloom: the scene at the output's size (as last seen: a frame that changed it runs DLAA at the
    // network), and this frame's pass list started (temporal_pre_bloom)
    const bool pre = pre_bloom_wanted(temporal_mode()) && width == s.out_w.load(std::memory_order_relaxed) &&
                     height == s.out_h.load(std::memory_order_relaxed);
    if (s.pre_frame != now) s.pre = {}, s.pre_frame = now;
    s.pre_scene_frame.store(pre ? now : 0, std::memory_order_relaxed);
    s.pre_scene.store(pre ? color0 : nullptr, std::memory_order_relaxed);
}

bool temporal_scene_size(uint32_t width, uint32_t height) {
    const State& s = st();
    return dlss_checks::scene_size_fits(width, height, s.out_w.load(std::memory_order_relaxed),
                                        s.out_h.load(std::memory_order_relaxed));
}

MkwVkJitter temporal_jitter_sample() {
    static const bool off = env_switch("RX_VK_DLSS_JITTER") == 0;
    static const bool fsr3_off = env_switch("RX_VK_FSR_JITTER") == 0;   // (longshot: FSR 3.1's own switch, on the chain too)
    State& s = st();
    const int mode = temporal_mode();
    if (off || mode == ur::GAME || (mode == ur::FSR3 && fsr3_off)) return {};
    const uint64_t last = s.last_frame.load(std::memory_order_relaxed);
    if (s.engines[slot_of(mode)].failed.load(std::memory_order_relaxed) || !last) return {};
    return s.jitter.read(texture_frame_no());
}

uint32_t temporal_jitter_size(int axis) {
    const MkwVkJitter sample = temporal_jitter_sample();
    return axis == 2 ? sample.phases : axis ? sample.height : sample.width;
}

int temporal_status(char* b, size_t n) {
    State& s = st();
    const uint64_t last = s.last_frame.load(std::memory_order_relaxed);
    const int mode = temporal_mode();
    if (mode == ur::GAME || !last || texture_frame_no() - last > 30) return 0;
    std::lock_guard lk(s.mu);
    const Engine& k = engine_of(mode);
    if (k.failed || !k.e) return 0;
    // (the chain's own video memory: the images and buffers it made here, and what the engine says it holds, when it says)
    uint64_t own = 0;
    for (const Image* im : {&s.color, &s.depth, &s.motion, &s.output})
        if (im->image) own += allocation_size(im->memory);
    for (const auto& pb : s.pose_buffers)
        if (pb.buffer) own += allocation_size(pb.memory);
    for (const auto& u : s.uploads)
        if (u.buffer) own += allocation_size(u.memory);
    const uint64_t engine = k.e->memory();
    const uint64_t draws = s.actor_draws - s.status_draws, frames = s.actor_frames - s.status_frames;
    char feature[48] = "";
    if (engine) snprintf(feature, sizeof feature, ", its own %llu MB", (unsigned long long)(engine >> 20));
    char passed[64] = "";
    if (s.status_passed) snprintf(passed, sizeof passed, ", %llu left to the game's network", (unsigned long long)s.status_passed);
    char pre[64] = "";   // (longshot: DLAA before the game's bloom and tone map, temporal_pre_bloom)
    if (s.status_pre) snprintf(pre, sizeof pre, " (%llu before the bloom)", (unsigned long long)s.status_pre);
    snprintf(b, n, "; %s: %llu frames drawn%s%s, %llu made, jitter %+.3f %+.3f px%s, actor motion %llu draws in %llu "
             "frames (%.3f ms CPU a frame; poses %llu read at the draw, %llu copied later), its images %llu MB%s",
             name_of(mode), (unsigned long long)s.status_drawn, pre, passed, (unsigned long long)s.engines_made,
             s.status_jitter[0], s.status_jitter[1], s.status_motion ? "" : " (no motion)",
             (unsigned long long)draws, (unsigned long long)frames, frames ? s.actor_ns / 1e6 / (double)frames : 0.0,
             (unsigned long long)s.poses_read, (unsigned long long)s.poses_copied, (unsigned long long)(own >> 20), feature);
    s.status_draws = s.actor_draws, s.status_frames = s.actor_frames, s.actor_ns = 0, s.status_drawn = s.status_passed = s.status_pre = 0;
    s.poses_read = s.poses_copied = 0;
    return mode;
}

bool temporal_scene_now() {
    const uint64_t asked = st().asked_frame.load(std::memory_order_relaxed);
    return asked && texture_frame_no() - asked <= 2;
}

void temporal_reset_failure() {
    State& s = st();
    std::lock_guard lk(s.mu);
    for (auto& k : s.engines) {
        k.failed.store(false, std::memory_order_relaxed);
    }
    s.reason = nullptr;
    s.reason_repeats = 0;
    s.last_frame = 0;
    rr_failed = false;
    dlss_retry();   // (and a DLSS feature that was not made, which is held off there, not by `failed`)
}

// The image seen by 9c39b1dd1e1bad88 is linear and precedes both the HUD and
// the HDR override. At reduced resolution its depth is no longer bound here.
namespace {
struct WonderChain {
    WonderMode modes[6]{}, xess_modes[6]{};
    uint32_t ow = 0, oh = 0;
    unsigned settings = 0, generation = 0, renderer = wu::Off;
    WonderMode selected{};
    int quality = -1, model = 0;
    bool valid = false, debug = false;
    bool rr = false;         // (the row, for DLSS: bit 13 of the settings)
    bool last_rr = false;    // (the newest resolve was Ray Reconstruction's)
    wonder_rr::Frames rr_frames;
    wonder_camera::Sample previous_camera{};
    unsigned missing = 0;
    uint64_t last = 0;
    float jitter[2]{};
    Image previous, history, bias, tiles[2], pyramid[2][3], edgeAverage, edgeReference, edgeProof, edgePhases, edgeRayPhases, edgeRayProof;
    bool phaseSeen[128]{};
    bool edgeValid=false; float referenceJitter[2]{};
    VkDescriptorSetLayout set{};
    VkPipelineLayout layout{};
    VkPipeline pipeline{};
} wc;
std::atomic<bool> accept_matched_scene_camera{};
std::atomic<unsigned> requested{}, supported{}, supported3{}, supported4{}, supportedXess{}, renderSize{}, resumeSize{}, cuts{}, phases{8}, coverageJitter{};
std::atomic<int> modelOverride{-1};
std::atomic<uint64_t> rr_evaluated{0};       // (the newest frame it was evaluated in)
constexpr unsigned presets[] = {13, 11, 12, 10};
constexpr const char* qualities[] = {"Ultra Quality", "Quality", "Balanced", "Performance", "Ultra Performance", "DLAA"};

const char* wonder_name() {
    if (wc.renderer == wu::Xess) return "XeSS";
    if (wc.renderer == wu::Fsr3) return "FSR 3.1";
    if (wc.renderer == wu::Fsr4) return "FSR 4";
    return wc.quality == 5 ? "DLAA" : "DLSS";
}
const TemporalEngine* wonder_engine(unsigned r) {
    if (r == wu::Xess) return xess_engine();
    if (r == wu::Fsr3) return fsr3_engine();
    if (r == wu::Fsr4) return wonder_fsr4_engine();
    return wu::is_dlss(r) ? dlss_engine() : nullptr;
}
void wonder_use_engine(const TemporalEngine* e) {
    auto& s = st();
    if (s.drawing == e) return;
    if (s.drawing) s.drawing->release(); // retire in-flight work before changing providers
    s.drawing = e;
    s.last_frame = 0;
    wc.valid = wc.edgeValid = false;
}
void wonder_motion_drop();
void wonder_drop() {
    wonder_motion_drop();
    wc.edgeValid=false;
    for (auto& levels : wc.pyramid)
        for (auto& im : levels)
            drop_image(im);
    for (auto* image : {&wc.previous, &wc.history, &wc.bias, &wc.tiles[0], &wc.tiles[1], &wc.edgeAverage, &wc.edgeReference, &wc.edgeProof, &wc.edgePhases, &wc.edgeRayPhases, &wc.edgeRayProof})
        drop_image(*image);
    wc.valid = false;
}
void wonder_fail(const char* why) {
    wc.valid = false;
    wc.edgeValid = false;
    resumeSize = 0;
    if (renderSize.exchange(0)) logf("vk: Wonder %s fallback to game renderer: %s", wonder_name(), why);
}
void wonder_missing_scene(const char* why) {
    wc.edgeValid = wc.valid = false;
    if (++wc.missing < 8) return;
    if (!wu::is_fsr(wc.renderer) && wc.renderer != wu::Xess) return wonder_fail(why);
    // A loading screen or an unusual scene can have no usable 3D camera. Restore the
    // native guest size and stop jittering it. Observe the tone pass at native size;
    // an actual matched camera there resumes FSR, not a timer or a settings toggle.
    const auto size = renderSize.exchange(0);
    resumeSize = size;
    if (size) logf("vk: Wonder %s suspended (%s); waiting at native resolution for a gameplay camera", wonder_name(), why);
}
} // namespace

void wonder_settings() {
    menu_smaa_changed(opts.anti_aliasing);
    requested = opts.wonder_renderer | (opts.wonder_quality << 4) | (opts.wonder_model << 8) | (opts.wonder_motion << 12) |
                ((opts.wonder_rr != 0) << 13) | ((opts.wonder_rr_model & 3) << 14);
}

// ---- DLSS Ray Reconstruction: whether it runs, and each frame's one choice (wonder_rr.h) ----
RrState wonder_rr_state() {
    if (!dlss_built()) return RrState::not_built;
    static const bool env_off = env_switch("RX_VK_RR") == 0;
    if (env_off) return RrState::off_by_env;
    const DlssWhy dlss = dlss_why();
    const RrWhy why = dlssd_why();
    if (dlss == DLSS_NEEDS_RTX || why == RrWhy::needs_rtx) return RrState::needs_rtx;
    if (dlss == DLSS_NEEDS_DRIVER || why == RrWhy::needs_driver) return RrState::needs_driver;
    if (why == RrWhy::no_runtime) return RrState::no_runtime;
    if (dlss != DLSS_OK || !wu::is_dlss(opts.wonder_renderer)) return RrState::needs_dlss;
    if (!rt::supported() || !rt::mode()) return RrState::needs_rt;
    if (wonder_rr::quality_of(wu::quality(opts.wonder_renderer, opts.wonder_quality)) < 0) return RrState::bad_mode;
    return rr_failed.load() ? RrState::failed : RrState::ok;
}
bool wonder_rr_offered() {
    static const bool env_off = env_switch("RX_VK_RR") == 0;
    return dlss_built() && !env_off && dlss_why() == DLSS_OK && dlssd_why() == RrWhy::ok;
}
bool wonder_rr_running() {
    const uint64_t at = rr_evaluated.load();
    return at && texture_frame_no() - at <= 2;
}
int wonder_rr_effective_model() { return dlssd_reported_preset(); }

bool wonder_rr_choose(const Texture* depth, uint32_t w, uint32_t h) {
    if (!opts.wonder_rr) return false;
    const RrState state = wonder_rr_state();
    if (state != RrState::ok) {   // (a line for each reason, once)
        static unsigned told = 0;
        static const char* const why[] = {"", "not in this build", "RX_VK_RR=0", "needs DLSS upscaling", "needs ray tracing",
                                          "needs an RTX card", "needs a newer NVIDIA driver", "its runtime is not installed",
                                          "not for Ultra Quality", "it failed"};
        if (!(told & 1u << (int)state)) told |= 1u << (int)state, logf("vk: Wonder RR unavailable: %s", why[(int)state]);
        return false;
    }
    auto& s = st();
    std::lock_guard lock(s.mu);
    // (only for a frame the resolve will take: the size and depth it upscales, the feature already made for them, and the
    // tone mapper's pass not one of a menu's left alone)
    const bool ready = wonder_active() && wu::is_dlss(wc.renderer) && !wc.debug && depth && !wonder_menu_sdr_now() &&
                       depth->format == scene_depth_format() && (w | (h << 16)) == renderSize.load() &&
                       dlssd_ready(w, h, wc.ow, wc.oh, wonder_rr::quality_of(wc.quality), wonder_rr::preset_of((wc.settings >> 14) & 3));
    const bool held = wc.rr_frames.held(texture_frame_no());
    const bool chosen = wc.rr_frames.choose(texture_frame_no(), ready);
    if (!held && wc.rr_frames.held(texture_frame_no()))
        logf("vk: Wonder RR: noisy frames were not taken by the resolve: conventional for %llu frames",
             (unsigned long long)wonder_rr::Frames::kHold);
    return chosen;
}
void wonder_rr_withdraw() {
    auto& s = st();
    std::lock_guard lock(s.mu);
    wc.rr_frames.withdraw(texture_frame_no());
}
void wonder_camera_cut() { ++cuts, rt::camera_cut(); }
int wonder_render_size() { return (int)renderSize.load(); }
bool wonder_active() { return renderSize.load() != 0; }
bool wonder_matched_scene_camera() { return accept_matched_scene_camera.load(std::memory_order_relaxed); }
bool wonder_waiting_for_scene() { return resumeSize.load(std::memory_order_relaxed) != 0; }
bool wonder_smaa_locked() { return wonder_active(); }
bool wonder_available(int q) { return wu::quality_enabled(supported.load(), q); }
bool wonder_upscaler_available(int renderer, int q) {
    if (wu::is_dlss(renderer)) return wonder_available(q);
    if (renderer == wu::Fsr3) return wu::quality_enabled(supported3.load(), q);
    if (renderer == wu::Fsr4) return wu::quality_enabled(supported4.load(), q);
    if (renderer == wu::Xess) return wu::quality_enabled(supportedXess.load(), q);
    return renderer == wu::Off && q == -1;
}
int wonder_effective_model() { return modelOverride.load(); }

void wonder_present(uint32_t w, uint32_t h) {
    const unsigned next = requested.load();
    if (!w || !h || (w == wc.ow && h == wc.oh && next == wc.settings)) return;
    auto& s = st();
    std::lock_guard lock(s.mu);
    if (w != wc.ow || h != wc.oh) {
        unsigned mask = 0;
        for (int i = 0; i < 6; i++) {
            auto& m = wc.modes[i];
            m = {};
            if (wonder_optimal(w, h, i, m)) {
                mask |= 1u << i;
                logf("vk: Wonder NGX %s %ux%u -> %ux%u", qualities[i], m.width, m.height, w, h);
            }
        }
        supported = mask;
        unsigned xess_mask = 0;
        for (int q = 0; q < 6; ++q) {
            auto& mode = wc.xess_modes[q];
            mode = {};
            if (dev.device && wonder_xess_input(w, h, q, mode.width, mode.height)) {
                mode.quality = q;
                xess_mask |= 1u << q;
            }
        }
        supportedXess = xess_mask;
        logf("vk: Wonder XeSS controls: %s (quality mask 0x%x)", xess_mask ? "available" : "unavailable", xess_mask);
        // On the replay thread with the actual Vulkan device; never treat a compiled
        // backend or an installed loader as proof of a compatible FSR 4 provider.
        const unsigned fsr_modes = wu::fsr_mask(w, h);
        supported3 = dev.device && env_switch("RX_VK_FSR") != 0 && fsr3::supported() ? fsr_modes : 0;
        if (dev.device) fsr4_probe();
        supported4 = dev.device && fsr4_confirmed() ? fsr_modes : 0;
        logf("vk: Wonder FSR controls: FSR 3.1 %s, FSR 4 %s",
             supported3.load() ? "available" : "unavailable", supported4.load() ? "available" : "unavailable");
        logf("vk: Wonder DLSS/DLAA controls %s, SMAA %s", mask ? "available" : "hidden",
             wonder_smaa_locked()  ? "locked off"
             : menu_smaa_enabled() ? "on"
                                   : "off");
    }
    wc.missing = 0;
    resumeSize = 0;
    wc.settings = next;
    wc.ow = w;
    wc.oh = h;
    wc.valid = false;
    modelOverride = -1;
    wc.edgeValid = false;
    rr_failed = false;   // (a changed row or output may try again)
    wc.renderer = wu::renderer(next);
    wc.rr = (next & (1u << 13)) && wu::is_dlss(wc.renderer);
    accept_matched_scene_camera.store(wc.renderer == wu::Fsr3 || wc.renderer == wu::Xess, std::memory_order_relaxed);
    wc.quality = wu::quality(wc.renderer, (next >> 4) & 7u);
    wc.model = (next >> 8) & 3;
    wc.debug = (next & 4096) || wonder_motion::asked("view");
    if (wc.renderer == wu::Off || !wonder_upscaler_available(wc.renderer, wc.quality)) {
        renderSize = 0;
        if (wc.renderer != wu::Off) logf("vk: Wonder requested upscaler %u quality %d unavailable at %ux%u; using game renderer",
                                         wc.renderer, wc.quality, w, h);
        return;
    }
    if (wu::is_fsr(wc.renderer)) {
        const auto size = wu::fsr_size(w, h, wc.quality);
        wc.selected = {size.w, size.h, wc.quality, 0};
    } else if (wc.renderer == wu::Xess) wc.selected = wc.xess_modes[wc.quality];
    else wc.selected = wc.modes[wc.quality];
    auto& m = wc.selected;
    // (Ray Reconstruction's own size for the mode: DLSS's, as it answers today)
    if (WonderMode own; wc.rr && wonder_rr_optimal(w, h, wc.quality, own)) m.width = own.width, m.height = own.height;
    phases = wonder_rr::jitter_phases(dlss_jitter_phases(m.width, m.height, w, h), wc.rr);
    coverageJitter = wonder_coverage_jitter::pattern(m.width,m.height,w,h,phases.load());
    renderSize = m.width | (m.height << 16);
    if (wu::is_dlss(wc.renderer))
        logf("vk: Wonder %s requested, %s, %ux%u -> %ux%u, preset %c", wonder_name(), wc.quality == 5 ? "Native" : qualities[wc.quality],
             m.width, m.height, w, h, 'A' + presets[wc.model] - 1);
    else logf("vk: Wonder %s requested, %s, %ux%u -> %ux%u", wonder_name(),
              wc.quality == 5 ? "Native AA" : qualities[wc.quality], m.width, m.height, w, h);
}

void wonder_jitter(VkViewport& vp, uint32_t w, uint32_t h) {
    if (renderSize.load() != (w | (h << 16)) || vp.width != w || std::abs(vp.height) != h) return;
    float j[2];
    wonder_coverage_jitter::sample((unsigned)texture_frame_no(),phases.load(),coverageJitter.load(),j);
    vp.x += j[0];
    vp.y += j[1];
}

#include "wonder_motion_backend.inc"
namespace {
/// The flow shader's constants (shaders/wonder_flow.comp)
struct WonderFlowPush {
    uint32_t w, h, stride, reset;
    float dx, dy;
    uint32_t debug, camera_flags;
    float reproject[16], jitter[2];
    float fsr_near_over_span;
};
static_assert(offsetof(WonderFlowPush, fsr_near_over_span) == 104 && sizeof(WonderFlowPush) == 108);

/// Depth and motion for frame generation alone, with no upscaler and no DLAA: the same motion pass at the scene's size, with
/// no jitter; the scene is left as it is (wonder_framegen.cpp). The images are the upscaler's, which is off meanwhile: its
/// history starts again when it comes back
struct FgMotion {
    bool valid = false;
    uint64_t last = 0;
    unsigned generation = 0;
    wonder_camera::Sample camera{};
} fg_motion_state;

void wonder_fg_motion(VkCommandBuffer cmd, VkImageView color, Texture* depth, uint32_t w, uint32_t h,
                      const wonder_camera::Sample* camera, const Texture* object_scene) {
    auto& s = st();
    FgMotion& m = fg_motion_state;
    if (!color || !depth || depth->width != w || depth->height != h || depth->samples != VK_SAMPLE_COUNT_1_BIT ||
        depth->format != scene_depth_format())
        return;
    const auto now = texture_frame_no();
    end_pass(cmd);
    descriptors_disturbed();
    free_dead(false);
    s.holding = true;
    s.asked = now;
    wc.valid = wc.edgeValid = false;
    const auto dv = depth_view(depth);
    if (!dv || !make_pipelines()) return;
    constexpr auto S = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, I = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
    const VkDescriptorType types[] = {S, S, S, S, I, I, I, I, I};
    if (!wc.pipeline && !make_pipeline(BUILTIN_SPV_ARGS(WONDER_FLOW_COMP_SPV), types, 9, sizeof(WonderFlowPush), wc.set,
                                       wc.layout, wc.pipeline))
        return;
    constexpr auto rgba = VK_FORMAT_R16G16B16A16_SFLOAT, rg = VK_FORMAT_R16G16_SFLOAT;
    if (!make_wonder_target(cmd, s.color, rgba, w, h, true) || !make_image(cmd, s.depth, VK_FORMAT_R32_SFLOAT, w, h) ||
        !make_wonder_target(cmd, s.motion, rg, w, h, true, VK_IMAGE_USAGE_TRANSFER_SRC_BIT) ||
        !make_image(cmd, wc.bias, VK_FORMAT_R8_UNORM, w, h) || !make_image(cmd, wc.previous, rgba, w, h) ||
        !make_image(cmd, wc.history, rgba, w, h) || !make_image(cmd, wc.tiles[0], rg, (w + 1) / 2, (h + 1) / 2) ||
        !make_image(cmd, wc.tiles[1], rg, (w + 1) / 2, (h + 1) / 2))
        return;
    for (auto& levels : wc.pyramid) {
        unsigned scale = 2;
        for (auto& im : levels) {
            if (!make_image(cmd, im, rgba, (w + scale - 1) / scale, (h + scale - 1) / scale)) return;
            scale *= 2;
        }
    }
    const wonder_camera::Sample current = camera ? *camera : wonder_camera::Sample{};
    const unsigned generation = cuts.load();
    bool reset = !m.valid || m.last + 1 != now || generation != m.generation;
    float project[16]{};
    const bool have_cam = !reset && wonder_camera::reprojection(current, m.camera, project);
    if (!reset && (current.valid != m.camera.valid || (current.valid && !have_cam))) reset = true;
    full_barrier(cmd);
    int read = 0;
    const float none[2] = {0, 0};
    const auto dispatch = [&](unsigned stride, unsigned scale, VkImageView input, VkImageView before, VkImageView target,
                              unsigned first) {
        WonderFlowPush pc{w, h, stride, first, 0, 0, 0u, (have_cam ? 1u : 0u) | (current.minus_w ? 2u : 0u), {}, {}, 0.0f};
        std::memcpy(pc.reproject, project, sizeof project);
        const VkImageView views[] = {input, dv, before, wc.tiles[read].view, s.color.view, s.depth.view,
                                     stride == 1 ? s.motion.view : wc.tiles[1 - read].view, target, wc.bias.view};
        VkDescriptorImageInfo info[9]{};
        VkWriteDescriptorSet writes[9]{};
        for (unsigned i = 0; i < 9; i++) {
            info[i] = {i < 4 ? (i == 1 || i == 3 ? s.point : s.linear) : VK_NULL_HANDLE, views[i], VK_IMAGE_LAYOUT_GENERAL};
            writes[i] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
            writes[i].dstBinding = i;
            writes[i].descriptorType = types[i];
            writes[i].descriptorCount = 1;
            writes[i].pImageInfo = &info[i];
        }
        vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, wc.pipeline);
        vkCmdPushDescriptorSetKHR(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, wc.layout, 0, 9, writes);
        vkCmdPushConstants(cmd, wc.layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof pc, &pc);
        vkCmdDispatch(cmd, (w + 8 * scale - 1) / (8 * scale), (h + 8 * scale - 1) / (8 * scale), 1);
        full_barrier(cmd);
    };
    for (int i = 0; i < 3; ++i)
        dispatch(0, 2u << i, i ? wc.pyramid[0][i - 1].view : color, wc.previous.view, wc.pyramid[0][i].view, i == 0);
    for (int i = 2; i >= -2; --i) {
        const unsigned stride = 1u << (i + 2);
        dispatch(stride, stride, i < 0 ? color : wc.pyramid[0][i].view, i < 0 ? wc.previous.view : wc.pyramid[1][i].view,
                 wc.history.view, reset);
        read = 1 - read;
    }
    std::swap(wc.pyramid[0], wc.pyramid[1]);
    wonder_motion_overlay(cmd, depth, dv, w, h, none, have_cam && !reset, false);
    wonder_fg::scene_inputs(cmd, {VK_NULL_HANDLE, s.motion.image, dv, s.motion.view, w, h, {0, 0}, reset, current, m.camera,
                                  wonder_motion_exact()});
    std::swap(wc.previous, wc.history);
    m.valid = true, m.generation = generation, m.last = now, m.camera = current;
}
}   // namespace
VkImageView wonder_resolve(VkCommandBuffer cmd, VkImageView color, Texture* depth, uint32_t w, uint32_t h, const wonder_camera::Sample* camera, const Texture* object_scene) {
    auto& s = st();
    std::lock_guard lock(s.mu);
    const auto now = texture_frame_no();
    if (!wonder_active()) {
        const auto size = resumeSize.load();
        wonder_fsr::Depth d{};
        if (size && color && depth && depth->width == w && depth->height == h &&
            depth->format == scene_depth_format() && depth->samples == VK_SAMPLE_COUNT_1_BIT &&
            camera && wonder_fsr::from_camera(*camera, d)) {
            wc.edgeValid = wc.valid = false;
            wc.missing = 0;
            resumeSize = 0;
            renderSize = size;
            logf("vk: Wonder %s resumed on a verified scene camera", wonder_name());
        }
        if (wonder_fg::capture_active()) wonder_fg_motion(cmd, color, depth, w, h, camera, object_scene);
        return {}; // native scene is already recorded; do not feed it to a scaled engine
    }
    if (!depth || !color || depth->width != w || depth->height != h || depth->samples != VK_SAMPLE_COUNT_1_BIT ||
        depth->format != scene_depth_format() || (w | (h << 16)) != renderSize.load()) {
        if (wc.valid || !wc.last || now - wc.last > 120)
            logf("vk: Wonder %s fallback: scene %ux%u, depth %s, requested %ux%u", wonder_name(), w, h,
                 depth ? "present" : "missing", renderSize.load() & 65535, renderSize.load() >> 16);
        wc.last = now;
        wonder_missing_scene("scene inputs unavailable for eight resolves");
        return {};
    }
    const bool ngx = wu::is_dlss(wc.renderer);
    const wonder_camera::Sample current_cam = camera ? *camera : wonder_camera::Sample{};
    TemporalFrame f{};
    if (!ngx) {
        // FSR reconstructs view distances. Courses and perspective map views must use
        // the projection of the actual draw, never an assumed camera.
        if (!wonder_fsr::from_camera(current_cam, f.wonder_depth)) {
            wonder_missing_scene("scene projection unavailable for eight resolves");
            return {};
        }
        f.depth_reversed = wc.renderer == wu::Fsr3; // SDK shaders: inverted; FSR 4 context: conventional
    }
    wc.missing = 0;
    end_pass(cmd);
    descriptors_disturbed();
    free_dead(false);
    s.holding = true;
    s.asked = now;
    const auto* engine = wonder_engine(wc.renderer);
    const auto dv = depth_view(depth);
    if (!engine || !dv || !make_pipelines()) {
        wonder_fail("missing temporal resources");
        return {};
    }
    constexpr auto S = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, I = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
    const VkDescriptorType types[] = {S, S, S, S, I, I, I, I, I};
    using Push = WonderFlowPush;
    fg_motion_state.valid = false;
    if (!wc.pipeline &&
        !make_pipeline(BUILTIN_SPV_ARGS(WONDER_FLOW_COMP_SPV), types, 9, sizeof(Push), wc.set, wc.layout, wc.pipeline)) {
        wonder_fail("motion pipeline");
        return {};
    }
    wonder_use_engine(engine);
    auto m = wc.selected;
    m.preset = presets[wc.model];
    uint32_t iw = 0, ih = 0;
    const char* why = nullptr;
    auto prepare = [&] {
        if (wc.renderer == wu::Xess)
            return wonder_xess_prepare(cmd, w, h, wc.ow, wc.oh, wc.quality, &iw, &ih, &why);
        if (ngx) wonder_feature(&m);
        int result = engine->prepare(cmd, w, h, wc.ow, wc.oh, wc.quality == 5, &iw, &ih, &why);
        if (ngx) wonder_feature(nullptr);
        return result;
    };
    int ready = prepare();
    if (ngx && ready <= 0 && wc.model != 1) {
        logf("vk: Wonder DLSS preset %c refused, trying K", 'A' + m.preset - 1);
        wc.model = 1;
        m.preset = presets[1];
        ready = prepare();
        if (ready > 0) modelOverride = 11;
    }
    if (ready <= 0) {
        wonder_fail(why ? why : "feature creation");
        return {};
    }
    {   // (the first gameplay resolve: its size, and whether the feature made ahead (wonder_prewarm) took it)
        static bool first = true;
        if (first) {
            first = false;
            logf("vk: Wonder %s: the first gameplay upscale, %ux%u -> %ux%u: %s", wonder_name(), w, h, wc.ow,
                 wc.oh, ready == 1 ? "the feature made ahead took it" : "its feature made in this frame");
        }
    }
    const int actual = ngx ? wonder_reported_preset() : 0;
    if (actual)
        modelOverride = actual;
    else if (ngx && modelOverride < 0)
        modelOverride = 0;
    if (ngx && ready == 2)
        logf("vk: Wonder NGX requested preset %c, %s %c", 'A' + m.preset - 1,
             actual ? "runtime reported preset" : "no runtime report, hint", 'A' + (actual ? actual : int(m.preset)) - 1);

    constexpr auto rgba = VK_FORMAT_R16G16B16A16_SFLOAT, rg = VK_FORMAT_R16G16_SFLOAT;
    if (!make_wonder_target(cmd, s.color, rgba, w, h, true) || !make_image(cmd, s.depth, VK_FORMAT_R32_SFLOAT, w, h) ||
        !make_wonder_target(cmd, s.motion, rg, w, h, true, wonder_fg::capture_active() ? VK_IMAGE_USAGE_TRANSFER_SRC_BIT : 0) ||
        !make_wonder_target(cmd, s.output, rgba, wc.ow, wc.oh, false, VK_IMAGE_USAGE_TRANSFER_DST_BIT) ||
        !make_image(cmd, wc.bias, VK_FORMAT_R8_UNORM, w, h) || !make_image(cmd, wc.previous, rgba, w, h) ||
        !make_image(cmd, wc.history, rgba, w, h) || !make_image(cmd, wc.tiles[0], rg, (w + 1) / 2, (h + 1) / 2) ||
        !make_image(cmd, wc.tiles[1], rg, (w + 1) / 2, (h + 1) / 2)) {
        wonder_fail("image allocation");
        return {};
    }
    for (auto& levels : wc.pyramid) {
        unsigned scale = 2;
        for (auto& im : levels) {
            if (!make_image(cmd, im, rgba, (w + scale - 1) / scale, (h + scale - 1) / scale)) {
                wonder_fail("flow pyramid allocation");
                return {};
            }
            scale *= 2;
        }
    }
    f.bias = wc.bias.shown();
    f.color = s.color.shown();
    f.depth = s.depth.shown();
    f.motion = s.motion.shown();
    f.output = s.output.shown();
    f.render_w = w;
    f.render_h = h;
    unsigned generation = cuts.load();
    f.reset = !wc.valid || ready == 2 || wc.last + 1 != now || generation != wc.generation;
    if (!ngx && !wonder_fsr::same_projection(current_cam, wc.previous_camera)) f.reset = true;
    f.jitter_phases = wonder_rr::jitter_phases(dlss_jitter_phases(w, h, wc.ow, wc.oh), wc.rr);
    wonder_coverage_jitter::sample((unsigned)now,f.jitter_phases,coverageJitter.load(),f.jitter);
    // (Ray Reconstruction: a frame traced noisy goes to it in DLSS's place; else its feature is made here, for the next)
    RrFrame rr{};
    const bool noisy = ngx && !wc.debug && rt::rr_frame(depth, rr);
    if (ngx && !noisy && !wc.debug && rt::traced(depth) && opts.wonder_rr && wonder_rr_state() == RrState::ok) {
        const int quality = wonder_rr::quality_of(wc.quality), preset = wonder_rr::preset_of((wc.settings >> 14) & 3);
        const char* refused = nullptr;
        if (!dlssd_ready(w, h, wc.ow, wc.oh, quality, preset) && !dlssd_prepare(cmd, w, h, wc.ow, wc.oh, quality, preset, &refused)) {
            rr_failed = true;
            logf("vk: Wonder RR failed: %s (%ux%u -> %ux%u): DLSS as before", refused ? refused : "not now", w, h, wc.ow, wc.oh);
        }
    } else if (!opts.wonder_rr)
        dlssd_release();
    if (noisy != wc.last_rr) f.reset = true;   // (the other network's history is stale)
    float project[16]{};
    const bool consecutive = !f.reset;
    const bool have_cam = consecutive && wonder_camera::reprojection(current_cam, wc.previous_camera, project);
    if (consecutive && (current_cam.valid != wc.previous_camera.valid ||
                        (current_cam.valid && !have_cam)))
        f.reset = true;  // Unknown view, cut, or depth convention: do not borrow the old scene's history.
    full_barrier(cmd);
    int read = 0;
    auto dispatch = [&](unsigned stride, unsigned scale, VkImageView input, VkImageView before, VkImageView target,
                        unsigned reset) {
        Push pc{w, h, stride, reset, wc.jitter[0] - f.jitter[0], wc.jitter[1] - f.jitter[1],
                unsigned(wc.debug), (have_cam ? 1u : 0u) | (current_cam.minus_w ? 2u : 0u) |
                f.wonder_depth.flags(f.depth_reversed), {}, {}, f.wonder_depth.near_over_span};
        std::memcpy(pc.reproject,project,sizeof project);
        std::memcpy(pc.jitter,f.jitter,sizeof f.jitter);
        const VkImageView views[] = {input,
                                     dv,
                                     before,
                                     wc.tiles[read].view,
                                     s.color.view,
                                     s.depth.view,
                                     stride == 1 ? s.motion.view : wc.tiles[1 - read].view,
                                     target,
                                     wc.bias.view};
        VkDescriptorImageInfo info[9]{};
        VkWriteDescriptorSet writes[9]{};
        for (unsigned i = 0; i < 9; i++) {
            info[i] = {i < 4 ? (i == 1 || i == 3 ? s.point : s.linear) : VK_NULL_HANDLE, views[i], VK_IMAGE_LAYOUT_GENERAL};
            writes[i] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
            writes[i].dstBinding = i;
            writes[i].descriptorType = types[i];
            writes[i].descriptorCount = 1;
            writes[i].pImageInfo = &info[i];
        }
        vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, wc.pipeline);
        vkCmdPushDescriptorSetKHR(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, wc.layout, 0, 9, writes);
        vkCmdPushConstants(cmd, wc.layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(pc), &pc);
        vkCmdDispatch(cmd, (w + 8 * scale - 1) / (8 * scale), (h + 8 * scale - 1) / (8 * scale), 1);
        full_barrier(cmd);
    };
    for (int i = 0; i < 3; ++i)
        dispatch(0, 2u << i, i ? wc.pyramid[0][i - 1].view : color, wc.previous.view, wc.pyramid[0][i].view, i == 0);
    for (int i = 2; i >= -2; --i) {
        const unsigned stride = 1u << (i + 2);
        dispatch(stride, stride, i < 0 ? color : wc.pyramid[0][i].view, i < 0 ? wc.previous.view : wc.pyramid[1][i].view,
                 wc.history.view, f.reset);
        read = 1 - read;
    }
    std::swap(wc.pyramid[0], wc.pyramid[1]);
    // (after Ray Reconstruction too: it upscales with the same jitter as DLSS, and leaves the same shimmer on edges at rest)
    bool still = have_cam && !f.reset && !wc.debug;
    if (still) for (int x : {-1,1}) for (int y : {-1,1}) for (int z : {-1,1}) {
        const float q=project[12]*x+project[13]*y+project[14]*z+project[15];
        if (!std::isfinite(q) || !(q>.0001f) ||
            std::abs((project[0]*x+project[1]*y+project[2]*z+project[3])/q-x)*wc.ow>.035f ||
            std::abs((project[4]*x+project[5]*y+project[6]*z+project[7])/q-y)*wc.oh>.035f) still=false;
    }
    const bool rayRoom = coverageJitter.load()!=0 && w<wc.ow && h<wc.oh &&
        (uint64_t)wc.ow*wc.oh*8u<=(64ull<<20) && wc.ow*2<=dev.props.limits.maxImageDimension2D;
    bool apply = still && make_image(cmd,wc.edgeAverage,rgba,rayRoom?wc.ow*2:wc.ow,wc.oh) &&
                 make_image(cmd,wc.edgeReference,rgba,w,h) && make_image(cmd,wc.edgeProof,VK_FORMAT_R8_UNORM,w,h);
    // The color, motion, and NGX history-bias inputs above are left intact. Only stationary
    // geometrically corroborated output pixels can use same-pixel temporal history.
    const unsigned phase=(unsigned)now % f.jitter_phases;
    const unsigned tx=(w+1)/2, ty=(h+1)/2;
    const unsigned cols=(unsigned)std::ceil(std::sqrt((float)f.jitter_phases)), rows=(f.jitter_phases+cols-1)/cols;
    const unsigned maxImage=dev.props.limits.maxImageDimension2D;
    constexpr bool oldTile = true;
    bool phaseOK=apply && f.jitter_phases<=128 && (uint64_t)tx*ty*cols*rows*(oldTile?4u:8u)<=((oldTile?128ull:192ull)<<20) &&
                 tx<=maxImage/cols && ty<=maxImage/rows && make_image(cmd,wc.edgePhases,oldTile?VK_FORMAT_R32_SFLOAT:VK_FORMAT_R16G16B16A16_SFLOAT,tx*cols,ty*rows);
    const bool pointOK = !oldTile && phaseOK;
    const bool rayOK = phaseOK && rayRoom && f.jitter_phases<=32 && h+wc.oh<=maxImage &&
        (uint64_t)tx*ty*cols*rows*8u<=(128ull<<20) &&
        make_image(cmd,wc.edgeRayPhases,VK_FORMAT_R16G16B16A16_SFLOAT,tx*cols,ty*rows) &&
        make_image(cmd,wc.edgeRayProof,VK_FORMAT_R32_SFLOAT,wc.ow,h+wc.oh);
    if(!wc.edgeValid || !phaseOK)std::fill_n(wc.phaseSeen,128,false);
    const bool raw_near_one = f.wonder_depth.valid ? f.wonder_depth.raw_near_one : f.depth_reversed;
    auto edgePass=[&](uint32_t code,unsigned ew,unsigned eh,VkImageView destination){
            GprofSpan timing(cmd,"Wonder static edge stabilization");
            Push pc{w,h,code,unsigned(!wc.edgeValid),wc.referenceJitter[0]-f.jitter[0],wc.referenceJitter[1]-f.jitter[1],
                    0u,12u|((phaseOK && oldTile)?64u:0u)|(pointOK?32u:0u)|(rayOK?256u|1024u:0u)|(raw_near_one?512u:0u)|((rayOK && (int32_t)code==-17)?128u:0u)|((phaseOK && wc.phaseSeen[phase])?16u:0u),{},{},0.f};
            pc.jitter[0]=float((phase%cols)*tx);pc.jitter[1]=float((phase/cols)*ty);
            if((int32_t)code==-11){
                pc.reproject[0]=float(phase);
                pc.jitter[0]=f.jitter[0];pc.jitter[1]=f.jitter[1];
            }
            const VkImageView views[]={wc.history.view,((int32_t)code==-11)?wc.edgeProof.view:((int32_t)code==-16)?wc.edgeRayPhases.view:((int32_t)code==-13 && phaseOK)?wc.edgePhases.view:dv,wc.edgeReference.view,
                                       s.motion.view,
                                       s.output.view,((int32_t)code==-15 && oldTile)?wc.edgePhases.view:((int32_t)code==-16 || ((int32_t)code==-11 && rayOK))?wc.edgeRayProof.view:s.depth.view,wc.tiles[0].view,destination,
                                       ((int32_t)code==-13)?wc.edgeProof.view:wc.bias.view};
            VkDescriptorImageInfo info[9]{};VkWriteDescriptorSet writes[9]{};
            for(unsigned i=0;i<9;i++){
                info[i]={i<4?s.point:VK_NULL_HANDLE,views[i],VK_IMAGE_LAYOUT_GENERAL};
                writes[i]={VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};writes[i].dstBinding=i;writes[i].descriptorType=types[i];
                writes[i].descriptorCount=1;writes[i].pImageInfo=&info[i];
            }
            vkCmdBindPipeline(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,wc.pipeline);
            vkCmdPushDescriptorSetKHR(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,wc.layout,0,9,writes);
            vkCmdPushConstants(cmd,wc.layout,VK_SHADER_STAGE_COMPUTE_BIT,0,sizeof(pc),&pc);
            vkCmdDispatch(cmd,(ew+7)/8,(eh+7)/8,1);full_barrier(cmd);
        };
    if(apply){
        if(phaseOK){
            edgePass(uint32_t(-15),tx,ty,oldTile?wc.edgeAverage.view:wc.edgePhases.view);
            if(rayOK){
                edgePass(uint32_t(-17),tx,ty,wc.edgeRayPhases.view);
                edgePass(uint32_t(-16),w,h,wc.edgeAverage.view);
            }
            wc.phaseSeen[phase]=true;
        }
        edgePass(uint32_t(-13),w,h,wc.edgeAverage.view);

    }
    wonder_motion_overlay(cmd, depth, dv, w, h, f.jitter, have_cam && !f.reset, wc.debug);
    bool reconstructed = false;
    if (noisy) {
        rt::rr_motion(cmd, f.depth, f.motion, f.color);
        full_barrier(cmd);
        rr.color = f.color, rr.depth = f.depth, rr.motion = f.motion, rr.output = f.output;
        std::memcpy(rr.jitter, f.jitter, sizeof rr.jitter);
        rr.render_w = w, rr.render_h = h, rr.reset = f.reset;
        const int preset = wonder_rr::preset_of((wc.settings >> 14) & 3);
        // (a row changed since the frame was traced: its feature is not this one's. The next frame makes the new one)
        const bool made = !rr_failed.load() && dlssd_ready(w, h, wc.ow, wc.oh, wonder_rr::quality_of(wc.quality), preset);
        reconstructed = made && dlssd_evaluate(cmd, rr);
        wc.rr_frames.taken(now);
        if (reconstructed) {
            rr_evaluated = now;
            static uint64_t told[8]{};
            static unsigned n = 0;
            const uint64_t key = uint64_t(w) << 48 | uint64_t(wc.ow) << 32 | uint64_t(wc.quality) << 8 | uint64_t(preset);
            if (std::find(told, told + 8, key) == told + 8) {
                told[n++ % 8] = key;
                const int took = dlssd_reported_preset();
                logf("vk: Wonder RR %ux%u -> %ux%u, preset %c (%s), mode %s evaluated", w, h, wc.ow, wc.oh,
                     'A' + (took ? took : preset) - 1, took ? "NGX reported" : "hint only", qualities[wc.quality]);
            }
        } else {   // (never a black frame: DLSS draws this one, noisy as it is, from a new history)
            if (made) rr_failed = true, logf("vk: Wonder RR failed: DLSS from this frame on");
            f.reset = true;
        }
    }
    wc.last_rr = reconstructed;
    if (!wc.debug && !reconstructed && !engine->evaluate(cmd, f)) {
        full_barrier(cmd);
        if (!ngx && engine->retry) {
            wc.edgeValid = wc.valid = false; // transient allocation/dispatch failure; next frame resets
        } else wonder_fail("temporal evaluation");
        return {};
    }
    full_barrier(cmd);


    if(apply){
        edgePass(uint32_t(-11),wc.ow,wc.oh,wc.edgeAverage.view);
        if(!wc.edgeValid || phase==0) {
            edgePass(uint32_t(-12),w,h,wc.edgeReference.view);
            std::memcpy(wc.referenceJitter,f.jitter,sizeof f.jitter);
        }
    }
    wc.edgeValid=apply;
    if (!ngx && (f.reset || now % 300 == 0))
        logf("vk: Wonder %s %s %ux%u -> %ux%u, jitter %.3f %.3f, reset %d, %s",
             wonder_name(), wc.quality == 5 ? "Native AA" : qualities[wc.quality], w, h, wc.ow, wc.oh,
             f.jitter[0], f.jitter[1], f.reset, wc.debug ? "motion visualization" : "evaluated");
    if (ngx && (f.reset || now % 300 == 0))
        logf("vk: Wonder %s %s %ux%u -> %ux%u, preset %c (%s), jitter %.3f %.3f, reset %d, SMAA %s, %s",
             wonder_name(), wc.quality == 5 ? "Native" : qualities[wc.quality], w, h, wc.ow, wc.oh,
             'A' + (actual ? actual : int(m.preset)) - 1, actual ? "NGX reported" : "hint only", f.jitter[0], f.jitter[1],
             f.reset, menu_smaa_enabled() ? "enabled" : "off", wc.debug ? "motion visualization" : "evaluated");
    // (frame generation's copy of this frame's depth and motion, with the camera before it, before that is overwritten)
    if (wonder_fg::capture_active())
        wonder_fg::scene_inputs(cmd, {VK_NULL_HANDLE, s.motion.image, dv, s.motion.view, w, h, {f.jitter[0], f.jitter[1]},
                                      f.reset, current_cam, wc.previous_camera, wonder_motion_exact()});
    std::swap(wc.previous, wc.history);
    wc.valid = true;
    wc.generation = generation;
    wc.last = now;
    wc.previous_camera=current_cam;
    std::memcpy(wc.jitter, f.jitter, sizeof(wc.jitter));
    return wc.debug ? s.color.view : s.output.view;
}

void temporal_idle() {
    State& s = st();
    if (!s.holding.load(std::memory_order_relaxed)) return;
    std::lock_guard lk(s.mu);
    const uint64_t now = texture_frame_no();
    if (now - s.asked <= 120) return;   // (in use, or off for under 120 frames (2 s): kept, a row stepped through comes back at once)
    // (longshot, a stutter: kept too while DLSS or FSR 4 is still the Upscaler's choice. Each area change's loading screen has no
    // gameplay upscale for 2 s and more, and DLSS's feature let go then would be made again at the next area's first frame:
    // 44-78 ms of the replay thread at every area entry. Let go once the row leaves them)
    // (Wonder's DLSS/DLAA is not the Upscaler row's: kept while it is on too, or a loading screen's 2 s drop it and the next
    // area's first frame makes it again, and a feature made ahead at the title (wonder_prewarm) is gone before play)
    if (temporal_wanted()) return;
    // (Wonder: kept unless VRAM is tight, at the write-back shadows' lines (vram_pressure.h upscaler_goes); then let go while
    // nothing is upscaled, the textures of the next area before it. The next gameplay frame makes it again)
    if (wonder_active()) {
        uint64_t used = 0, allowed = 0, block_free = 0;
        if (!vram_usage(&used, &allowed, &block_free) || !vram_pressure::upscaler_goes(used, allowed, block_free)) return;
        static int told = 0;
        if (told++ < 8)
            logf("vk: Wonder DLSS: VRAM is tight (%llu MB of %llu allowed really allocated, the driver's count %llu MB): its feature "
                 "let go while nothing is upscaled (%llu frames); the next gameplay frame makes it again",
                 (unsigned long long)(vram_pressure::allocated(used, block_free) >> 20), (unsigned long long)(allowed >> 20),
                 (unsigned long long)(used >> 20), (unsigned long long)(now - s.asked));
    }
    if (s.drawing) {
        logf("vk: %s: not used for 120 frames (the last at frame %llu, now %llu): what it made and its images let go; "
             "the next upscale with it makes them again", s.drawing->name, (unsigned long long)s.asked, (unsigned long long)now);
        s.drawing->release();
        s.drawing = nullptr;
    }
    wonder_drop();
    drop_all();
    s.last_frame = 0;   // (a new history when it comes back)
    free_dead(false);
    s.holding = !s.dead.empty();
}

// ---- (longshot, smoothness) DLSS's feature made before the game's first 3D frame (vk_temporal.h temporal_prewarm_on) ----
namespace {
std::atomic<int64_t> prewarm_draws{1 << 30};   // (the last frame's draws: none known yet, not light)
std::atomic<uint64_t> prewarm_present{0};      // (the game's last picture, width << 32 | height)
}  // namespace

bool temporal_prewarm_on() {   // (on unless RX_VK_DLSS_PREWARM is 0, off, false or no: the switches' one rule)
    static const bool on = env_on_or("RX_VK_DLSS_PREWARM", 1);
    return on;
}
void temporal_note_frame(int64_t draws) { prewarm_draws.store(draws, std::memory_order_relaxed); }
void temporal_note_present(uint32_t width, uint32_t height) {
    wonder_present(width, height);
    prewarm_present.store((uint64_t)width << 32 | height, std::memory_order_relaxed);
}

// (Wonder's DLSS/DLAA, the Upscaling row's: its feature made ahead too, in a light frame before the first gameplay resolve,
// at Wonder's input size for the selected mode (DLAA: the output's), as wonder_resolve will ask for it, so the first gameplay
// frame takes it (Longshot #3599: a feature first evaluated at the full output keeps full-size buffers, and presets L and M
// cost what those hold). Made again when the mode, model or output changes before play, the row held 30 frames; four at most)
namespace {
void wonder_prewarm(VkCommandBuffer cmd) {
    static bool done = false;
    static std::array<uint32_t, 4> seen{}, warmed{};
    static uint64_t seen_since = 0;
    static int warmed_n = 0;
    if (done) return;
    if (!wu::is_dlss(wu::renderer(requested.load()))) return; // synthetic warm-up has no gameplay projection
    const unsigned size = renderSize.load();
    if (!size) return;   // (Wonder's DLSS off, or not available at this output)
    const int ngx = dlss_ngx_ready();
    if (ngx < 0) return;   // (NGX not started yet)
    if (ngx == 0) return void(done = true);
    State& s = st();
    std::lock_guard lk(s.mu);
    if (s.asked) return void(done = true);   // (a gameplay resolve ran already: it made its own)
    const uint64_t frame = texture_frame_no();
    const std::array<uint32_t, 4> key{wc.settings, wc.ow, wc.oh, size};
    if (key != seen) seen = key, seen_since = frame;
    if (prewarm_draws.load(std::memory_order_relaxed) >= 200) return;   // (not a light frame)
    if (frame - seen_since < 30 || key == warmed || wc.quality < 0 || wc.quality > 5) return;
    const auto* engine = dlss_engine();
    if (!engine) return void(done = true);
    wonder_use_engine(engine);
    warmed = key;
    if (++warmed_n >= 4) done = true;
    const auto t0 = std::chrono::steady_clock::now();
    const uint32_t w = size & 65535u, h = size >> 16;
    auto m = wc.modes[wc.quality];
    m.preset = presets[wc.model];
    struct Disturbed {
        ~Disturbed() { descriptors_disturbed(); }
    } disturbed;
    full_barrier(cmd);
    uint32_t iw = 0, ih = 0;
    const char* why = nullptr;
    wonder_feature(&m);
    const int ready = engine->prepare(cmd, w, h, wc.ow, wc.oh, wc.quality == 5, &iw, &ih, &why);
    wonder_feature(nullptr);
    const char* const kind = wc.quality == 5 ? "DLAA" : "DLSS";
    if (ready <= 0) {
        logf("vk: Wonder %s: not made ahead (%s)", kind, why ? why : "not now");
        return;
    }
    s.drawing = engine;   // (temporal_idle keeps it while Wonder's DLSS is on)
    s.holding = true;
    wc.valid = false;     // (the first gameplay resolve starts a new history)
    constexpr auto rgba = VK_FORMAT_R16G16B16A16_SFLOAT, rg = VK_FORMAT_R16G16_SFLOAT;
    constexpr VkImageUsageFlags cleared = VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    if (!make_wonder_target(cmd, s.color, rgba, w, h, true, cleared) || !make_wonder_target(cmd, s.depth, VK_FORMAT_R32_SFLOAT, w, h, false, cleared) ||
        !make_wonder_target(cmd, s.motion, rg, w, h, true, cleared) || !make_wonder_target(cmd, s.output, rgba, wc.ow, wc.oh, false, cleared) ||
        !make_wonder_target(cmd, wc.bias, VK_FORMAT_R8_UNORM, w, h, false, cleared)) {
        logf("vk: Wonder %s: made ahead, its images were not", kind);
        return;
    }
    // (one evaluation, a new history, on cleared images: NGX's first-evaluation work done here. Its picture goes nowhere)
    full_barrier(cmd);
    const VkClearColorValue zero{};
    const VkImageSubresourceRange range{VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    for (const Image* im : {&s.color, &s.depth, &s.motion, &s.output, &wc.bias})
        vkCmdClearColorImage(cmd, im->image, VK_IMAGE_LAYOUT_GENERAL, &zero, 1, &range);
    full_barrier(cmd);
    TemporalFrame warm{};
    warm.color = s.color.shown(), warm.depth = s.depth.shown(), warm.motion = s.motion.shown(), warm.output = s.output.shown();
    warm.bias = wc.bias.shown();
    warm.render_w = w, warm.render_h = h;
    warm.reset = true;
    warm.jitter_phases = (uint32_t)dlss_jitter_phases(w, h, wc.ow, wc.oh);
    const bool evaluated = engine->evaluate(cmd, warm);
    full_barrier(cmd);
    const int actual = wonder_reported_preset();
    logf("vk: Wonder %s: its feature made ahead of the first gameplay frame for %ux%u, evaluated at %ux%u (%s, preset %c%s, "
         "%.1f ms, a light frame%s; RX_VK_DLSS_PREWARM)",
         kind, wc.ow, wc.oh, w, h, qualities[wc.quality], 'A' + (actual ? actual : int(m.preset)) - 1,
         actual ? " NGX reported" : " hint", std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count(),
         evaluated ? ", one evaluation" : ", its evaluation failed");
}
}  // namespace

void temporal_prewarm(VkCommandBuffer cmd) {
    static bool probed = false;   // (the replay thread's alone)
    if (!probed) {
        probed = true;
        if (dev.offscreen && env_switch("RX_VK_PROBE_HEADLESS") != 0) {
            logf("vk: upscaler: no window: the upscalers asked in the background as the start-up screen does "
                 "(RX_VK_PROBE_HEADLESS=0: at the first upscale)");
            upscalers_probe_start();
        }
    }
    // (made again when the Upscaler row or the presented size changes before the game's first 3D frame: a player who picks
    // DLSS over DLAA at the title gets DLSS's feature, not a DLAA one made for nothing. The row held for 30 frames first, so
    // stepping through it makes none; four at the most)
    // (Wonder's own DLSS/DLAA, not the Upscaler row's: its feature, at its input size)
    if (cmd && temporal_prewarm_on() && wonder_active() && !ur::is_dlss(temporal_mode())) return wonder_prewarm(cmd);
    static bool done = false;
    static int warmed_mode = -1, seen_mode = -1, warmed_n = 0;
    static uint64_t warmed_pic = 0, seen_since = 0;
    if (done || !cmd || !temporal_prewarm_on()) return;
    State& s = st();
    // (a gameplay upscale asked for already: too late, it makes its own)
    if (s.asked_frame.load(std::memory_order_relaxed)) {
        done = true;
        return;
    }
    const int mode = temporal_mode();
    const uint64_t frame = texture_frame_no();
    if (mode != seen_mode) seen_mode = mode, seen_since = frame;
    // (a light frame: the title, the file select, a loading screen, as texture_ahead.h's kLightDraws)
    if (prewarm_draws.load(std::memory_order_relaxed) >= 200) return;
    if (!ur::is_dlss(mode) || frame - seen_since < 30) return;   // (another Upscaler now, or the row just changed)
    const uint64_t pic = prewarm_present.load(std::memory_order_relaxed);
    if (mode == warmed_mode && pic == warmed_pic) return;   // (made for this already)
    const int ngx = dlss_ngx_ready();
    if (ngx < 0) return;   // (NGX not started yet: the probe's thread starts it)
    const uint32_t ow = (uint32_t)(pic >> 32), oh = (uint32_t)pic;
    if (ngx == 0 || !ow || !oh) {
        if (ngx == 0) done = true;
        return;
    }
    std::lock_guard lk(s.mu);
    if (s.asked || (s.drawing && warmed_mode < 0)) return void(done = true);
    warmed_mode = mode, warmed_pic = pic;
    if (++warmed_n >= 4) done = true;
    const auto t0 = std::chrono::steady_clock::now();
    Engine& engine = engine_of(mode);
    if (!engine.e || engine.failed) return;
    if (!engine.started) engine.started = true, engine.ok = engine.e->start();
    if (!engine.ok) return;
    if (!make_pipelines()) return;
    (void)make_actor_pipeline();
    // (the size the scene will have: the output's for DLAA, and for DLSS the full size too, which its scaled mode's range
    // holds (vk_dlss.cpp prepare): the Render resolution's Auto starts each area at full size)
    const bool native = ur::full_scale(mode);
    const uint32_t rw = ow, rh = oh;
    struct Disturbed {
        ~Disturbed() { descriptors_disturbed(); }
    } disturbed;
    full_barrier(cmd);
    uint32_t iw = rw, ih = rh;
    const char* why = nullptr;
    const int ready = engine.e->prepare(cmd, rw, rh, ow, oh, native, &iw, &ih, &why);
    if (ready <= 0) {
        logf("vk: %s: not made ahead (%s)", name_of(mode), why ? why : "not now");
        return;
    }
    s.drawing = engine.e;   // (temporal_idle lets it go if the row leaves DLSS before the game draws)
    s.holding = true;
    s.last_frame = 0;       // (the first gameplay frame starts a new history)
    const VkImageUsageFlags copied = VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    if (!make_image(cmd, s.color, VK_FORMAT_R16G16B16A16_SFLOAT, iw, ih, VK_IMAGE_USAGE_TRANSFER_DST_BIT) ||
        !make_image(cmd, s.depth, VK_FORMAT_R32_SFLOAT, iw, ih, copied) ||
        !make_image(cmd, s.motion, VK_FORMAT_R16G16_SFLOAT, iw, ih, VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | copied) ||
        !make_image(cmd, s.output, VK_FORMAT_R16G16B16A16_SFLOAT, native ? rw : ow, native ? rh : oh,
                    VK_IMAGE_USAGE_TRANSFER_DST_BIT)) {
        logf("vk: %s: made ahead, its images were not", name_of(mode));
        return;
    }
    // (one evaluation, a new history, on cleared images: NGX's first-evaluation work and the driver's for its kernels done
    // here too. Its picture goes nowhere; the first gameplay frame's is a new history again)
    full_barrier(cmd);
    const VkClearColorValue zero{};
    const VkImageSubresourceRange range{VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    for (const Image* im : {&s.color, &s.depth, &s.motion, &s.output})
        vkCmdClearColorImage(cmd, im->image, VK_IMAGE_LAYOUT_GENERAL, &zero, 1, &range);
    full_barrier(cmd);
    // (not named f: tests/test_temporal_history.py takes the first `f.reset =` in this file as draw_engine's)
    TemporalFrame warm;
    warm.color = s.color.shown(), warm.depth = s.depth.shown(), warm.motion = s.motion.shown(), warm.output = s.output.shown();
    warm.render_w = rw, warm.render_h = rh;
    warm.reset = true;
    warm.jitter_phases = (uint32_t)dlss_jitter_phases(rw, rh, native ? rw : ow, native ? rh : oh);
    const bool evaluated = engine.e->evaluate(cmd, warm);
    full_barrier(cmd);
    logf("vk: %s: its feature made ahead of the game's first 3D frame for %ux%u (%.1f ms of the replay's, a light frame%s; "
         "RX_VK_DLSS_PREWARM)",
         name_of(mode), ow, oh, std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count(),
         evaluated ? ", one evaluation" : ", its evaluation failed");
}

// ---- (longshot) the depth draws of hidden meshes (vk_draw.cpp hidden_depth_draw has the why) ----
int temporal_hidden_mesh_mode() {
    static const int mode = [] {
        const bool rule = env_switch("RX_VK_DLSS_FADED") != 0;          // (unset: on)
        const bool detail = env_switch("RX_VK_DLSS_FADED_LOG") == 1;   // (unset: off)
        if (rule)
            logf("vk: upscaler: faded: while a temporal upscaler or frame generation draws, the depth draws of a skinned mesh "
                 "that had colour and has had none for %u frames are left out until its colour is back (RX_VK_DLSS_FADED=0 "
                 "draws them)", hidden_mesh::kHiddenAfter);
        else
            logf("vk: upscaler: faded: RX_VK_DLSS_FADED=0: hidden meshes' depth draws are drawn");
        return (rule ? 1 : 0) | (detail ? 2 : 0);
    }();
    return mode;
}

bool temporal_scene_depth_is(const Texture* depth) {
    State& s = st();
    std::lock_guard lk(s.mu);
    return depth && s.cam.valid && s.cam.depth == depth && s.cam.frame == texture_frame_no();
}

void temporal_note_skinned_draw(const SkinnedDraw& k) {
    if ((!temporal_wanted() && !temporal_fg_inputs()) || !k.depth || !k.bones || k.bones_size < 48 || !k.object ||
        k.object_size < 0x4c)
        return;
    State& s = st();
    const std::chrono::steady_clock::time_point t0 = std::chrono::steady_clock::now();
    // (the time this draw's actor motion costs, less the time it waited for the lock: another thread's work there is counted
    // by that thread, and the wait would count it twice. Added under the lock)
    int64_t waited = 0;
    const auto take = [&] {
        const std::chrono::steady_clock::time_point w = std::chrono::steady_clock::now();
        s.mu.lock();
        waited += (std::chrono::steady_clock::now() - w).count();
    };
    const auto spent = [&] { s.actor_ns += (std::chrono::steady_clock::now() - t0).count() - waited; };
    const uint64_t model = dlss_actor::key(k.vbuf, k.ibuf, k.count, k.base_vertex, k.program, 0);
    uint32_t nbones = 0;
    {
        take();
        std::lock_guard lk(s.mu, std::adopt_lock);
        // (only the bones its vertices use are taken: a palette holds up to 280, a model uses a few dozen)
        auto mb = s.model_bones.find(model);
        if (mb == s.model_bones.end()) {
            if (s.model_bones.size() > 4096) s.model_bones.clear();
            mb = s.model_bones.emplace(model, bones_used(k)).first;
        }
        nbones = (uint32_t)std::min<uint64_t>(mb->second, std::min<uint64_t>(k.bones_size / 48, 280));
        if (!nbones) return spent();
    }
    // (its pose as this draw sees it: the origin and bones at the stream's place (ub_read: the submission's memory with the
    // uniform updates before here over it). Copied from the game's memory at the upscale instead, a draw's pose could be another
    // frame's or another draw's (the place pair_by_place needs, too). RX_VK_DLSS_ACTOR_LIVE=1: as before, for an A/B.
    // Read without the lock, into this thread's own buffer (its room kept from draw to draw); the lock is taken only to add it
    // to the frame's poses. ub_read is this recording thread's view of the stream, as the draw's own reads of its uniforms.
    // A limit: this reads what the CPU wrote, the submission's memory and the stream's inline uniform updates, so it holds for
    // bone palettes and object blocks the game writes on the CPU. Nothing here checks that no palette is written on the GPU
    // (a buffer copy or a compute pass earlier in the stream): one that is would read stale and still count as read at the
    // draw, where the copy at the upscale, from the GPU's buffer, has it right. RX_VK_DLSS_ACTOR_LIVE=1 takes that copy for
    // every draw)
    static const bool live = env_switch("RX_VK_DLSS_ACTOR_LIVE") == 1;
    thread_local std::vector<uint8_t> pose;
    bool read = false;
    if (!live) {
        pose.resize(16 + (size_t)nbones * 48);
        read = ub_read(k.object + 0x40, pose.data(), 12) && ub_read(k.bones, pose.data() + 16, (uint64_t)nbones * 48);
    }
    take();
    std::lock_guard lk(s.mu, std::adopt_lock);
    if (s.skins.size() >= 512) s.skins.clear();   // (no upscale for a while: what was kept is stale)
    if (s.skins.empty()) s.pose_bytes.clear();    // (a frame's first: the poses read before are gone with their skins)
    State::Skin d;
    d.k = k;
    d.nbones = nbones;
    if (read) {
        d.pose = (uint32_t)s.pose_bytes.size();
        s.pose_bytes.insert(s.pose_bytes.end(), pose.begin(), pose.end());
    }
    int nth = 0;   // (the same model drawn twice in a frame: the n-th draw of it is the n-th the frame before)
    for (const auto& o : s.skins) nth += dlss_actor::same_model(o.key, model);
    d.key = dlss_actor::key(k.vbuf, k.ibuf, k.count, k.base_vertex, k.program, nth);
    s.skins.push_back(std::move(d));
    spent();
}

namespace {
/// The network's input (in_view: square-root encoded) into its output (out, ow x oh), squared back to linear colour and
/// stretched with a linear filter, at the same size a copy (shaders/dlss_out.comp). The Upscaler's Off (stretch), and the network
/// after DLAA ran before the bloom (temporal_upscale). With the chain's lock held; false: its shader was not made
bool stretch_record(VkCommandBuffer cmd, VkImageView in_view, const Texture* out, VkImageView out_view, uint32_t ow, uint32_t oh) {
    State& s = st();
    const bool rgba = out->format == VK_FORMAT_R16G16B16A16_SFLOAT;
    if (!make_pipelines() || (rgba && !make_rgba_stretch())) return false;
    struct Disturbed {   // (the program's descriptor pushes are gone from the bind point and are pushed again)
        ~Disturbed() { descriptors_disturbed(); }
    } disturbed;
    full_barrier(cmd);   // (the scene's colour, written before)
    const int32_t pc[2] = {(int32_t)ow, (int32_t)oh};
    const VkDescriptorImageInfo info[2] = {{s.linear, in_view, VK_IMAGE_LAYOUT_GENERAL},
                                           {VK_NULL_HANDLE, out_view, VK_IMAGE_LAYOUT_GENERAL}};
    VkWriteDescriptorSet w[2]{{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}, {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}};
    w[0].dstBinding = 0, w[0].descriptorCount = 1, w[0].descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
    w[0].pImageInfo = &info[0];
    w[1].dstBinding = 1, w[1].descriptorCount = 1, w[1].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
    w[1].pImageInfo = &info[1];
    const VkPipeline pipe = rgba ? s.stretch_rgba : s.out;
    const VkPipelineLayout layout = rgba ? s.stretch_rgba_layout : s.out_layout;
    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, pipe);
    vkCmdPushDescriptorSetKHR(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, layout, 0, 2, w);
    vkCmdPushConstants(cmd, layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof pc, pc);
    vkCmdDispatch(cmd, (ow + 7) / 8, (oh + 7) / 8, 1);
    full_barrier(cmd);
    return true;
}

/// (the FPS counter's footer, upscale_route.h) An engine or Off's stretch recorded the picture: rw x rh of the 3D into ow x oh
static void route_drawn(upscale_route::Route route, int engine, uint32_t rw, uint32_t rh, uint32_t ow, uint32_t oh) {
    if (!upscale_route::wanted()) return;
    upscale_route::Sample r;
    r.route = route, r.engine = engine, r.in_w = rw, r.in_h = rh, r.out_w = ow, r.out_h = oh;
    upscale_route::publish(r);
}

/// The Upscaler's Off: the gameplay upscale's input stretched into its output, in place of the network (temporal_upscale's
/// dispatches, found the same way). known: one of the gameplay networks by its key; else a network of that shape, taken only
/// when its input is this frame's scene (the camera temporal_note_scene_draw took) and its output the picture. true: written
bool stretch(VkCommandBuffer cmd, uint64_t key, bool known, Texture* in, VkImageView in_view, Texture* out, VkImageView out_view,
             uint32_t out_level) {
    State& s = st();
    std::lock_guard lk(s.mu);
    if (!in || !in_view || !out || !out_view || !temporal_colour_pair(in->format, out->format)) return false;
    const bool rgba = out->format == VK_FORMAT_R16G16B16A16_SFLOAT;
    const uint32_t ow = std::max(1u, out->width >> out_level), oh = std::max(1u, out->height >> out_level);
    if (ow < in->width || oh < in->height) return false;   // (never a network that makes its picture smaller)
    if (!known) {
        // (the gameplay networks' formats, a picture larger than the input, and the input this frame's scene: as above)
        if (ow <= in->width) return false;
        note_output(out, out_level);
        const Camera& c = s.cam;
        if (!c.valid || texture_frame_no() - c.frame > 1 || in->width != c.width || in->height != c.height) return false;
    } else {
        note_output(out, out_level);
    }
    s.cam.valid = false;   // (each frame's own camera)
    if (!stretch_record(cmd, in_view, out, out_view, ow, oh)) {
        static bool told = false;
        if (!told) told = true, logf("vk: upscaler: Off: its shader was not made: the game's upscale runs");
        return false;
    }
    // (the log: once, and again at another size, as the dynamic resolution or the Render resolution row moves it)
    static uint64_t told = 0;
    static VkFormat told_format = VK_FORMAT_UNDEFINED;
    const uint64_t sizes = (uint64_t)in->width << 48 | (uint64_t)in->height << 32 | (uint64_t)ow << 16 | oh;
    if (told != sizes || told_format != out->format) {
        told = sizes, told_format = out->format;
        logf("vk: upscaler: Off: network %016llx left out, its input stretched linearly (%ux%u -> %ux%u), %s output",
             (unsigned long long)key, in->width, in->height, ow, oh, rgba ? "RGBA16F" : "packed");
    }
    route_drawn(upscale_route::Route::Stretch, ur::OFF, in->width, in->height, ow, oh);
    return true;
}

/// (longshot) Frame generation's inputs with no engine drawing (temporal_fg_inputs: the game's own upscaler, or the Upscaler's
/// Off, with AMD FSR 3.1's frame interpolation asked for): the chain's motion, the camera's and the skinned draws' own
/// (actor_motion), made as an engine's would be and handed to FSR's (vk_fsr3_inputs.h take_motion), whose own is the
/// camera's alone. Nothing is upscaled: the network runs (or Off's stretch, after this), and no jitter is asked of the host
/// (s.jitter is not published), so the scene is drawn as the game draws it. The same dispatches as temporal_upscale, found
/// the same way: known, one of the gameplay networks; else one of that shape whose input is this frame's scene
void fg_inputs(VkCommandBuffer cmd, bool known, Texture* in, VkImageView in_view, Texture* out, uint32_t out_level) {
    State& s = st();
    std::lock_guard lk(s.mu);
    if (!in || !in_view || !out || !temporal_colour_pair(in->format, out->format)) return;
    if (!known && (out->width >> out_level) <= in->width) return;
    note_output(out, out_level);   // (the scene sizes the camera and the skinned draws are taken at follow from it)
    const Camera cam = s.cam;
    if (!temporal_off()) s.cam.valid = false;   // (each frame's own camera; with Off, the stretch after this takes it)
    struct SkinsDone {   // (the skinned draws, each frame's own: actor_motion takes them, or they go here)
        State& s;
        ~SkinsDone() { s.skins.clear(); }
    } skins_done{s};
    const uint64_t now = texture_frame_no();
    if (!cam.valid || now - cam.frame > 1 || in->width != cam.width || in->height != cam.height) return;
    if (cam.depth_gen != texture_destroy_generation() || !temporal_scene_format(cam.scene_format)) return;
    const uint32_t rw = in->width, rh = in->height;
    if (cam.depth->width != rw || cam.depth->height != rh || !(cam.depth->usage & VK_IMAGE_USAGE_SAMPLED_BIT) ||
        cam.depth->samples != VK_SAMPLE_COUNT_1_BIT || !(cam.depth->aspect & VK_IMAGE_ASPECT_DEPTH_BIT))
        return;
    if (!make_pipelines()) return;
    const VkImageView dview = depth_view(cam.depth);
    if (!dview) return;
    free_dead(false);
    s.asked = now, s.holding = true;   // (temporal_idle lets them go 120 frames after the last)
    struct Disturbed {   // (from here commands are recorded: the program's descriptor pushes are pushed again after)
        ~Disturbed() { descriptors_disturbed(); }
    } disturbed;
    const VkImageUsageFlags copied = VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
    if (!make_image(cmd, s.color, VK_FORMAT_R16G16B16A16_SFLOAT, rw, rh) ||
        !make_image(cmd, s.depth, VK_FORMAT_R32_SFLOAT, rw, rh, copied) ||
        !make_image(cmd, s.motion, VK_FORMAT_R16G16_SFLOAT, rw, rh, VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | copied))
        return;
    // (the motion as temporal_upscale makes it: from this frame's jittered clip space to the frame before's without its
    // jitter, the depth plain. The camera has no jitter here, none being asked of the host, but one is taken off if it has)
    float previous[16];
    std::memcpy(previous, s.fg_last_vp, sizeof previous);
    dlss_math::unjitter(previous, s.fg_last_jitter);
    struct {
        float reproject[16];
        float jitter[2];
        int32_t size[2];
        int32_t flags;
    } pc{};
    const bool history = s.fg_last_frame && now - s.fg_last_frame <= 2;
    const bool motion = history && dlss_math::reprojection(cam.current, previous, pc.reproject);
    pc.jitter[0] = cam.jitter[0], pc.jitter[1] = cam.jitter[1];
    pc.size[0] = (int32_t)rw, pc.size[1] = (int32_t)rh;
    pc.flags = motion ? 1 : 0;
    const uint64_t fg_last = s.fg_last_frame;   // (the poses actor_motion pairs with were kept at that frame)
    s.fg_last_frame = now;
    std::memcpy(s.fg_last_vp, cam.current, sizeof s.fg_last_vp);
    s.fg_last_jitter[0] = cam.jitter[0], s.fg_last_jitter[1] = cam.jitter[1];
    // (without a frame before to move from the motion is zero and not handed over, FSR's own inputs this frame; the skinned
    // draws are drawn all the same, as their poses are the next frame's frame before)
    full_barrier(cmd);   // (the scene's colour and depth, written before)
    {
        const VkDescriptorImageInfo info[5] = {{s.point, in_view, VK_IMAGE_LAYOUT_GENERAL},
                                               {s.point, dview, VK_IMAGE_LAYOUT_GENERAL},
                                               {VK_NULL_HANDLE, s.color.view, VK_IMAGE_LAYOUT_GENERAL},
                                               {VK_NULL_HANDLE, s.depth.view, VK_IMAGE_LAYOUT_GENERAL},
                                               {VK_NULL_HANDLE, s.motion.view, VK_IMAGE_LAYOUT_GENERAL}};
        VkWriteDescriptorSet w[5]{};
        for (uint32_t i = 0; i < 5; i++) {
            w[i] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
            w[i].dstBinding = i, w[i].descriptorCount = 1, w[i].pImageInfo = &info[i];
            w[i].descriptorType = i < 2 ? VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER : VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
        }
        vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, s.prep);
        vkCmdPushDescriptorSetKHR(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, s.prep_layout, 0, 5, w);
        vkCmdPushConstants(cmd, s.prep_layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof pc, &pc);
        vkCmdDispatch(cmd, (rw + 7) / 8, (rh + 7) / 8, 1);
    }
    full_barrier(cmd);
    const int actors = actor_motion(cmd, cam, previous, rw, rh, dview, motion, fg_last);
    if (actors) full_barrier(cmd);
    const bool taken = motion && fsr3_inputs::take_motion(cmd, s.motion.image, rw, rh);
    if (!s.fg_told && taken) {
        s.fg_told = true;
        logf("vk: frame generation: the chain's motion (the skinned draws' own in it: %d this frame) for AMD FSR 3.1, "
             "%ux%u, with no engine drawing", actors, rw, rh);
    }
}
/// (longshot) DLAA before the bloom did not run this frame, so it runs at the network, after the bloom and the tone map: why,
/// when it changes and every 600th time
bool pre_fail(const char* why) {
    State& s = st();
    static uint64_t repeats = 0;
    if (why != s.pre_reason || ++repeats % 600 == 0)
        logf("vk: NVIDIA DLAA: not before the bloom this frame (%s): it runs at the game's upscale", why);
    if (why != s.pre_reason) s.pre_reason = why, repeats = 0;
    return false;
}

/// (longshot) At the frame's end (its gameplay upscale): the place of the next frame's DLAA before the bloom (pre_bloom.h learn),
/// logged when it changes (the first 20 times, then every 600th)
void pre_learn(State& s) {
    const pre_bloom::Trigger t = pre_bloom::learn(s.pre);
    static uint64_t changes = 0;
    if (!(t == s.pre_trigger) && (changes++ < 20 || changes % 600 == 0)) {
        if (s.pre.late)
            logf("vk: NVIDIA DLAA: the scene was drawn into after it ran before the bloom (frame %llu): the next frame runs it "
                 "at the game's upscale", (unsigned long long)texture_frame_no());
        else if (t.valid)
            logf("vk: NVIDIA DLAA: the first pass to read the scene after its last draw is program %016llx, the scene's "
                 "reader %u of %u (in play, the bloom's first): DLAA runs before it",
                 (unsigned long long)t.key, t.place + 1, s.pre.samplers);
        else
            logf("vk: NVIDIA DLAA: no pass read the scene after its last draw this frame (%u readers): DLAA runs at the game's "
                 "upscale", s.pre.samplers);
    }
    s.pre_trigger = t;
}

/// Whether to log the engine's first picture: another engine, or (longshot) the other place, before the bloom or at the network
/// (the first 20 changes, then every 600th: a scene that moves it back and forth says so without filling the log)
bool route_told(State& s, const TemporalEngine* e, bool pre) {
    static uint64_t changes = 0;
    const bool changed = s.told_first != e || s.pre_last_told != pre;
    s.told_first = e, s.pre_last_told = pre;
    return changed && (changes++ < 20 || changes % 600 == 0);
}

/// The engine's evaluation of this frame, with the chain's lock held: at the gameplay upscale (pre false: in, the network's input
/// as it samples it, square-root encoded; out, its output), or before the game's bloom (pre true, temporal_pre_bloom: in and
/// out the scene's colour, linear light, the picture written back into it). key: the program it runs at, for the log. false:
/// not this frame, the reason logged (fail: the network runs; pre_fail: it runs at the network instead)
bool draw_engine(VkCommandBuffer cmd, State& s, int mode, const Camera& cam, uint64_t key, bool pre, const Texture* in,
                 VkImageView in_view, const Texture* out, VkImageView out_view, uint32_t out_level) {
    const auto no = [pre](const char* why) { return pre ? pre_fail(why) : fail(why); };
    Engine& engine = engine_of(mode);
    if (!engine.e || engine.failed) return no("it failed earlier");
    s.asked = texture_frame_no(), s.holding = true;   // (not after a failure: what it holds is let go, temporal_idle)
    if (!in || !in_view || !out || !out_view) return no("no input or output view");
    if (!cam.valid || texture_frame_no() - cam.frame > 1) return no("no scene camera this frame");
    if (!temporal_scene_format(cam.scene_format) || !temporal_scene_format(in->format))
        return no("unexpected scene colour format");
    // (before the bloom the scene is linear light whatever the tone mapper: PsychoV35's route is the network's)
    const bool psycho = !pre && scene_tonemap_on() && ur::takes_psychov35(mode) &&
                        temporal_scene_format(VK_FORMAT_R16G16B16A16_SFLOAT);
    if (cam.depth_gen != texture_destroy_generation()) return no("the scene depth may be gone");
    const uint32_t rw = in->width, rh = in->height;
    const uint32_t ow = std::max(1u, out->width >> out_level), oh = std::max(1u, out->height >> out_level);
    if (rw != cam.width || rh != cam.height) return no("the input is not the scene's size");
    if (cam.depth->width != rw || cam.depth->height != rh || !(cam.depth->usage & VK_IMAGE_USAGE_SAMPLED_BIT) ||
        cam.depth->samples != VK_SAMPLE_COUNT_1_BIT || !(cam.depth->aspect & VK_IMAGE_ASPECT_DEPTH_BIT))
        return no("unexpected scene depth");
    if (!temporal_colour_pair(in->format, out->format) || !dlss_checks::scene_size_fits(rw, rh, ow, oh))
        return no("unexpected output");
    if (!engine.started) engine.started = true, engine.ok = engine.e->start();
    if (!engine.ok) {
        engine.failed = true;
        return no("not available");
    }
    if (!make_pipelines()) {
        engine.failed = true;
        return no("its shaders were not made");
    }
    const VkImageView dview = depth_view(cam.depth);
    if (!dview) return no("no view of the scene depth");
    // Give queued small scenes three frames to reach the requested native size.
    // Some games keep a smaller scene even at full scale: then use native AA at that size.
    // Creating DLAA for that queued scene would replace the feature twice in successive frames.
    // (longshot) The same for FSR 4's and XeSS's native AA entered from their scaled mode: the queued frames are drawn by the
    // scaled engine. Made at a queued size, FSR 4's native context can fail at the VRAM limit, and the engine then stays off
    // until the player changes the upscaler
    const bool entering_native =
        ur::full_scale(mode) && s.drawing == engine.e && s.drawn_mode == ur::engine(mode) && ur::engine(mode) != mode;
    const bool queued_native = entering_native && (rw != ow || rh != oh);
    const uint64_t frame = texture_frame_no();
    if (queued_native && !s.dlaa_waiting) s.dlaa_waiting = true, s.dlaa_wait_frame = frame;
    const bool wait_expired = queued_native && (frame < s.dlaa_wait_frame || frame - s.dlaa_wait_frame >= 3);
    if (wait_expired)
        logf("vk: %s native scene still %ux%u after three frames; using it for output %ux%u",
             mode == ur::DLAA ? "DLAA" : mode == ur::FSR4_AA ? "AMD FSR 4 Native AA" : "Intel XeSS Native AA", rw, rh, ow, oh);
    const bool waiting_for_native = queued_native && !wait_expired;
    if (!waiting_for_native) s.dlaa_waiting = false;
    const int draw_mode = waiting_for_native ? ur::engine(mode) : mode;
    if (s.drawing != engine.e) {   // (another engine than the one before: that one's state let go, and a new history)
        if (s.drawing) {
            logf("vk: upscaler: %s in place of %s (frame %llu)", engine.e->name, s.drawing->name,
                 (unsigned long long)texture_frame_no());
            s.drawing->release();
        }
        s.drawing = engine.e;
        s.last_frame = 0;
    }
    // (DLAA, FSR's native AA: the engine at the render size, anti-aliasing alone; its picture then scaled to the output's by
    // dlss_out.comp. With them the 3D is drawn at full scale, temporal_full_scale)
    const bool native = ur::full_scale(draw_mode);
    const uint32_t dw = native ? rw : ow, dh = native ? rh : oh;
    // (from here commands are recorded, the engine's own too: whichever way this returns, the program's descriptor pushes are
    // gone from the bind point and are pushed again)
    struct Disturbed {
        ~Disturbed() { descriptors_disturbed(); }
    } disturbed;
    uint32_t iw = rw, ih = rh;
    const char* why = nullptr;
    const int ready = engine.e->prepare(cmd, rw, rh, dw, dh, native, &iw, &ih, &why);
    if (ready < 0) {
        engine.failed = true;
        return no(why ? why : "it could not be made");
    }
    if (ready == 0) return no(why ? why : "not this frame");
    if (psycho && (!engine.e->hdr || !engine.e->hdr()))
        return fail(ur::is_fsr4(mode)   ? "PsychoV35 waits for the native HDR FSR 4 context"
                    : ur::is_xess(mode) ? "PsychoV35 waits for the native HDR XeSS context"
                    : mode == ur::FSR3  ? "PsychoV35 waits for the native HDR FSR 3.1 path"
                                        : "PsychoV35 waits for the native HDR DLSS feature");
    // (longshot) the scene before its tone map goes past 1 at every highlight: only a feature made for HDR colour takes it
    // (vk_dlss.cpp prepare, temporal_hdr_input)
    if (pre && (!engine.e->hdr || !engine.e->hdr())) return no("its feature is not made for HDR colour");
    // (the pair of formats: the PsychoV35 network's RGBA16F, or the scene's own RGBA16F before the bloom (PsychoV35's too),
    // written back by the typed output pass)
    const bool rgba = pre ? in->format == VK_FORMAT_R16G16B16A16_SFLOAT
                          : psycho && in->format == VK_FORMAT_R16G16B16A16_SFLOAT &&
                                out->format == VK_FORMAT_R16G16B16A16_SFLOAT;
    if (s.psycho_last != psycho || s.history_input != in->format) {
        if (psycho || s.psycho_last || s.history_input == VK_FORMAT_R16G16B16A16_SFLOAT)
            logf("vk: PsychoV35 %s: %s route; scene format %u, network input %u, output %u",
                 ur::is_fsr4(mode) ? "FSR 4" : ur::is_xess(mode) ? "XeSS" : mode == ur::FSR3 ? "FSR 3.1" : "DLSS",
                 rgba ? "RGBA16F linear" : "packed", (unsigned)cam.scene_format, (unsigned)in->format, (unsigned)out->format);
        s.psycho_last = psycho;
        s.history_input = in->format;
        s.last_frame = 0;
    }
    // (longshot) before the bloom or at the network: the scene's linear light or the tone-mapped picture, a history of each
    // of its own. A frame that moves it from one to the other starts a new one
    if (s.pre_last != pre) s.pre_last = pre, s.last_frame = 0;
    if (ready == 2) s.engines_made++, s.last_frame = 0;   // (made just now: a new history)
    // (NVIDIA DLSS Frame Generation through NGX copies the depth and the motion each frame, vk_dlss.cpp dlss_fg_inputs: a
    // transfer's source too, always, so the Frame generation by row can turn it on at any time)
    const VkImageUsageFlags copied = VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
    if (!make_image(cmd, s.color, VK_FORMAT_R16G16B16A16_SFLOAT, iw, ih) ||
        !make_image(cmd, s.depth, VK_FORMAT_R32_SFLOAT, iw, ih, copied) ||
        !make_image(cmd, s.motion, VK_FORMAT_R16G16_SFLOAT, iw, ih, VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | copied) ||
        !make_image(cmd, s.output, VK_FORMAT_R16G16B16A16_SFLOAT, dw, dh, VK_IMAGE_USAGE_TRANSFER_DST_BIT))   // (FSR 3.1 copies in)
        return no("its images were not made");

    // (longshot) the projection without this frame's jitter, for an engine that makes its depth constants from it (FSR 3.1), and
    // its depth reversed for FSR's passes where the near plane is at 0 (fsr3_math.h): bit 3 of the prep's flags
    float projection[16];
    std::memcpy(projection, cam.projection, sizeof projection);
    dlss_math::unjitter(projection, cam.jitter);
    bool fsr_flip = false;
    if (engine.e->fsr_depth) {
        fsr3_math::Camera fc;
        if (!fsr3_math::camera_from_projection(projection, fc)) return no("the scene's projection is not one FSR takes");
        fsr_flip = fc.flip_depth;
    }
    const uint64_t now = texture_frame_no();
    const uint64_t last = s.last_frame;
    bool reset = !last || now - last > 2;
    struct {
        float reproject[16];
        float jitter[2];
        int32_t size[2];
        int32_t flags;
    } pc{};
    static const bool show_motion = getenv("RX_VK_DLSS_DEBUG") && !strcmp(getenv("RX_VK_DLSS_DEBUG"), "motion");
    // (the motion without the jitter: from this frame's jittered clip space to the frame before's without its jitter.
    // A jitter moves clip x by jitter * w: taken off the previous matrix's first two rows)
    // (the frame before's camera as the engine last drew it: the buffer's own slot for it, 0x180, holds zeros in this version)
    float previous[16];
    std::memcpy(previous, s.last_vp, sizeof previous);
    dlss_math::unjitter(previous, s.last_jitter);
    const bool motion = !reset && dlss_math::reprojection(cam.current, previous, pc.reproject);
    if (!motion) reset = true;   // (without a valid reprojection, prior history has no mapping to this camera)
    pc.jitter[0] = cam.jitter[0], pc.jitter[1] = cam.jitter[1];
    pc.size[0] = (int32_t)rw, pc.size[1] = (int32_t)rh;
    pc.flags = (motion ? 1 : 0) | (show_motion ? 2 : 0) | (fsr_flip ? 8 : 0);
    // (an engine made for HDR colour, as prepare made it this frame: the game's native HDR goes past 1, and the LDR pass's
    // clamp cut every highlight at the paper white, a flat picture. It is given linear light and gives it back: the HDR pair)
    const bool hdr = engine.e->hdr && engine.e->hdr();
    // The network receives perceptual colour after the scene pass: decode it even when its storage is RGBA16F.
    if (rgba && !make_rgba_output()) return no("the RGBA16F output shader was not made");
    // (longshot) the scene before its tone map is linear light already: taken as it is (prep_lin), and given back as it is
    const VkPipeline prep_pipe = pre ? s.prep_lin : hdr ? s.prep_hdr : s.prep;
    const VkPipeline out_pipe = rgba ? s.out_rgba : hdr ? s.out_hdr : s.out;
    const VkPipelineLayout prep_layout = pre ? s.prep_lin_layout : hdr ? s.prep_hdr_layout : s.prep_layout;
    const VkPipelineLayout out_layout = rgba ? s.out_rgba_layout : hdr ? s.out_hdr_layout : s.out_layout;

    const auto prep = [&] {
        const VkDescriptorImageInfo info[5] = {{s.point, in_view, VK_IMAGE_LAYOUT_GENERAL},
                                               {s.point, dview, VK_IMAGE_LAYOUT_GENERAL},
                                               {VK_NULL_HANDLE, s.color.view, VK_IMAGE_LAYOUT_GENERAL},
                                               {VK_NULL_HANDLE, s.depth.view, VK_IMAGE_LAYOUT_GENERAL},
                                               {VK_NULL_HANDLE, s.motion.view, VK_IMAGE_LAYOUT_GENERAL}};
        VkWriteDescriptorSet w[5]{};
        for (uint32_t i = 0; i < 5; i++) {
            w[i] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
            w[i].dstBinding = i, w[i].descriptorCount = 1, w[i].pImageInfo = &info[i];
            w[i].descriptorType = i < 2 ? VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER : VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
        }
        vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, prep_pipe);
        vkCmdPushDescriptorSetKHR(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, prep_layout, 0, 5, w);
        vkCmdPushConstants(cmd, prep_layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof pc, &pc);
        vkCmdDispatch(cmd, (rw + 7) / 8, (rh + 7) / 8, 1);
    };
    full_barrier(cmd);   // (the scene's colour and depth, written before)
    prep();
    full_barrier(cmd);
    // (what moves by itself: the skinned draws drawn again over the camera's motion, with their own)
    const int actors = actor_motion(cmd, cam, previous, rw, rh, dview, motion, s.last_frame);
    if (actors) full_barrier(cmd);
    if (show_motion && actors) {   // (RX_VK_DLSS_DEBUG=motion: the motion as it is now, the actors' in it)
        pc.flags = 4;
        prep();
        full_barrier(cmd);
    }
    TemporalFrame f;
    f.color = s.color.shown(), f.depth = s.depth.shown(), f.motion = s.motion.shown(), f.output = s.output.shown();
    f.render_w = rw, f.render_h = rh;
    // (the jitter in render pixels, x right and y down)
    dlss_math::jitter_to_pixels(cam.jitter, rw, rh, f.jitter);
    f.reset = reset;
    if (cam.near_z > 0.0f) f.near_z = cam.near_z, f.far_z = cam.far_z, f.fov_y = cam.fov_y;
    std::memcpy(f.projection, projection, sizeof f.projection);
    f.jitter_phases = (uint32_t)dlss_jitter_phases(rw, rh, dw, dh);
    f.depth_reversed = fsr_flip;   // (the prep wrote 1 - d: bit 3 of its flags)
    if (!s.told_camera && cam.near_z > 0.0f) {
        s.told_camera = true;
        logf("vk: upscaler: the scene's camera: near %.3f, far %.1f, vertical field of view %.1f degrees", cam.near_z,
             cam.far_z, cam.fov_y * 57.29578f);
    }
    if (!engine.e->evaluate(cmd, f)) {
        if (engine.e->retry) {   // (longshot: this frame only, TemporalEngine::retry; a new history next)
            s.last_frame = 0;
            return no("its evaluation failed this frame");
        }
        logf("vk: %s: its evaluation failed: the game's upscale from now on", engine.e->name);
        engine.failed = true;
        return false;   // (the network writes its output over whatever the evaluation did)
    }
    full_barrier(cmd);
    {
        const int32_t opc[2] = {(int32_t)ow, (int32_t)oh};
        const VkDescriptorImageInfo info[2] = {{native ? s.linear : s.point, s.output.view, VK_IMAGE_LAYOUT_GENERAL},
                                               {VK_NULL_HANDLE, out_view, VK_IMAGE_LAYOUT_GENERAL}};
        VkWriteDescriptorSet w[2]{{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}, {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}};
        w[0].dstBinding = 0, w[0].descriptorCount = 1, w[0].descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
        w[0].pImageInfo = &info[0];
        w[1].dstBinding = 1, w[1].descriptorCount = 1, w[1].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
        w[1].pImageInfo = &info[1];
        vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, out_pipe);
        vkCmdPushDescriptorSetKHR(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, out_layout, 0, 2, w);
        vkCmdPushConstants(cmd, out_layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof opc, opc);
        vkCmdDispatch(cmd, (ow + 7) / 8, (oh + 7) / 8, 1);
    }
    // (NVIDIA DLSS Frame Generation through NGX, vk_dlss.cpp: this frame's depth, motion and camera for the present's made
    // frames. Nothing unless the run asked for it)
    dlss_fg_inputs(cmd, f, cam.projection, cam.current, cam.jitter, motion);
    // (longshot) and AMD FSR 3.1's frame interpolation: this motion, the skinned draws' own in it, over the camera's alone that
    // its own inputs made at this dispatch (vk_fsr3_inputs.h take_motion). Nothing unless it is asked for
    if (motion && fsr3fi::frames_wanted()) (void)fsr3_inputs::take_motion(cmd, f.motion.image, rw, rh);
    s.last_frame = now;
    s.drawn_mode = draw_mode;
    s.last_jitter[0] = cam.jitter[0], s.last_jitter[1] = cam.jitter[1];
    // (for the status line, temporal_status: the jitter the engine was given, in render pixels)
    s.status_jitter[0] = f.jitter[0], s.status_jitter[1] = f.jitter[1], s.status_motion = motion;
    s.status_drawn++;

    std::memcpy(s.last_vp, cam.current, sizeof s.last_vp);
    s.jitter.publish(rw, rh, (uint32_t)dlss_jitter_phases(rw, rh, dw, dh), now);
    if (pre) {   // (longshot: the network copies its input this frame, temporal_upscale)
        s.pre_drawn = now, s.status_pre++;
        if (s.pre_reason) logf("vk: NVIDIA DLAA runs before the bloom again (frame %llu)", (unsigned long long)now);
        s.pre_reason = nullptr;
        if (route_told(s, engine.e, true))
            logf("vk: NVIDIA DLAA draws before the game's bloom and tone map: %ux%u, at program %016llx", rw, rh,
                 (unsigned long long)key);
        route_drawn(upscale_route::Route::Engine, mode, rw, rh, rw, rh);
        return true;
    }
    if (s.reason) logf("vk: %s draws the upscale again (frame %llu)", engine.e->name, (unsigned long long)now);
    s.reason = nullptr;
    // (RX_VK_DLSS_DEBUG=alternate, a test's reference: every other frame the game's own upscale over the engine's, which still
    // draws and keeps its history. A frame of it then has the game's picture of the frames either side to be measured against)
    static const bool alternate = getenv("RX_VK_DLSS_DEBUG") && !strcmp(getenv("RX_VK_DLSS_DEBUG"), "alternate");
    if (alternate && (now & 1)) return false;
    if (route_told(s, engine.e, false))
        logf("vk: %s draws OoT's upscale: %ux%u -> %ux%u%s", name_of(mode), rw, rh, ow, oh,
             show_motion ? " (its motion shown)" : "");
    route_drawn(upscale_route::Route::Engine, mode, rw, rh, ow, oh);
    return true;
}
}  // namespace

bool temporal_fg_inputs() { return temporal_mode() == ur::GAME && fsr3fi::frames_wanted() != 0; }

bool temporal_upscale(VkCommandBuffer cmd, uint64_t key, bool known, Texture* in, VkImageView in_view, Texture* out,
                      VkImageView out_view, uint32_t out_level) {
    const int mode = temporal_mode();
    // (longshot) no engine, and AMD FSR 3.1's frame interpolation asked for: the chain's motion for it all the same, the
    // network (or Off's stretch) drawing the picture as before
    if (temporal_fg_inputs()) fg_inputs(cmd, known, in, in_view, out, out_level);
    if (mode == ur::GAME) return temporal_off() && stretch(cmd, key, known, in, in_view, out, out_view, out_level);
    State& s = st();
    std::lock_guard lk(s.mu);
    if (!known) {   // (another network of the upscale's shape: only the scene into the picture, the rest untouched and unsaid)
        const Camera& c = s.cam;
        // (the gameplay networks' own formats: they sample the scene's B10G11R11 colour and write the B10G11R11 picture.
        // Other cooperative-matrix networks of the same shape (one RGBA8 into A2B10G10R10, RGB9E5 into B10G11R11) are not it)
        if (!in || !out || !temporal_colour_pair(in->format, out->format) ||
            (out->width >> out_level) <= in->width)
            return false;
        note_output(out, out_level);
        // (one in the gameplay networks' formats whose input is not this frame's scene: counted for the status line)
        if (!c.valid || texture_frame_no() - c.frame > 1 || in->width != c.width || in->height != c.height)
            return s.status_passed++, false;
        static std::atomic<uint64_t> told{0};
        if (told.exchange(key) != key) logf("vk: upscaler: network %016llx is the gameplay upscale (%ux%u -> %ux%u)",
                                            (unsigned long long)key, in->width, in->height, out->width >> out_level,
                                            out->height >> out_level);
    }
    // (the game's gameplay upscale, asked for: a 3D scene this frame, whether or not an engine then draws it)
    s.asked_frame.store(texture_frame_no(), std::memory_order_relaxed);
    free_dead(false);
    if (known && in && out && temporal_colour_pair(in->format, out->format)) note_output(out, out_level);
    const Camera cam = s.cam;
    s.cam.valid = false;   // (each frame's own camera)
    struct SkinsDone {     // (the skinned draws, each frame's own too: actor_motion takes them, or they go here)
        State& s;
        ~SkinsDone() { s.skins.clear(); }
    } skins_done{s};
    // (longshot) DLAA before the bloom (temporal_pre_bloom): this frame's passes teach the next where it runs (pre_bloom.h).
    // Where it ran in this frame, the network's input is its picture through the game's bloom, tone map and the passes after
    // them: copied in place of the network (its own anti-aliasing would go over DLAA's), as the Upscaler's Off copies it
    const uint64_t now = texture_frame_no();
    if (s.pre_frame == now && s.pre_scene_frame.load(std::memory_order_relaxed) == now) pre_learn(s);
    if (s.pre_drawn == now) {
        const uint32_t ow = out ? std::max(1u, out->width >> out_level) : 0, oh = out ? std::max(1u, out->height >> out_level) : 0;
        if (!in || !in_view || !out || !out_view || !temporal_colour_pair(in->format, out->format) || ow != in->width ||
            oh != in->height || !stretch_record(cmd, in_view, out, out_view, ow, oh))
            return fail("DLAA ran before the bloom, and the network's input could not be copied");
        static std::atomic<uint64_t> told{0};
        if (told.exchange(key) != key)
            logf("vk: NVIDIA DLAA ran before the bloom: network %016llx left out, its input copied (%ux%u)",
                 (unsigned long long)key, ow, oh);
        return true;
    }
    return draw_engine(cmd, s, mode, cam, key, false, in, in_view, out, out_view, out_level);
}

bool temporal_pre_bloom(VkCommandBuffer cmd, uint64_t key, const std::vector<const Texture*>& sampled, Texture* const* colors,
                        int n) {
    State& s = st();
    const uint64_t now = texture_frame_no();
    const Texture* scene = s.pre_scene.load(std::memory_order_relaxed);
    if (!scene || s.pre_scene_frame.load(std::memory_order_relaxed) != now) return false;
    bool writes = false;
    for (int i = 0; i < n && !writes; i++) writes = colors[i] == scene;
    if (!writes && std::find(sampled.begin(), sampled.end(), scene) == sampled.end()) return false;
    std::lock_guard lk(s.mu);
    if (s.pre_frame != now) s.pre = {}, s.pre_frame = now;
    if (writes) return s.pre.scene_draw(), false;   // (a draw into the scene, reading it too or not: the scene's own)
    if (!s.pre.sampler(key, s.pre_trigger)) return false;
    // (the learned place: DLAA on the scene as it is now, its picture written back before this draw reads it)
    const int mode = temporal_mode();
    const Camera cam = s.cam;
    const auto not_here = [&](const char* why) { return s.pre.ran = false, pre_fail(why); };
    if (!pre_bloom_wanted(mode)) return not_here("DLAA is not the upscaler now");
    if (!cam.valid || cam.frame != now || cam.color != scene) return not_here("not this frame's scene");
    if (!(scene->usage & VK_IMAGE_USAGE_STORAGE_BIT) || !(scene->usage & VK_IMAGE_USAGE_SAMPLED_BIT) ||
        scene->samples != VK_SAMPLE_COUNT_1_BIT)
        return not_here("the scene's colour target cannot be sampled and stored into");
    const VkImageView view = color_view(scene);
    if (!view) return not_here("no view of the scene's colour");
    end_pass(cmd);   // (compute from here: outside the open pass)
    // (from here commands of its own are recorded, whether DLAA then draws or not: true, and the draw binds all of its
    // own again, vk_draw.cpp. Not this frame: the skinned draws stay for the engine at the network)
    if (!draw_engine(cmd, s, mode, cam, key, true, scene, view, scene, view, 0)) return s.pre.ran = false, true;
    s.skins.clear();     // (actor_motion took them: the frame's own)
    full_barrier(cmd);   // (the draw then reads the scene as DLAA wrote it)
    return true;
}

} // namespace mkwvk
