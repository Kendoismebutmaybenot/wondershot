// What the frame's captured draws left for the motion pass: filled as the game's draws are recorded (wonder_motion_draw.inc,
// vk_draw.cpp), read once by the upscaler's or frame generation's motion (wonder_motion_backend.inc, vk_temporal.cpp).
// Nothing of the game's is held: its vertex places are written by its own programs into buffers of the renderer's.
#pragma once
#include <chrono>
#include "vk_internal.h"
#include "wonder_motion.h"
#include "wonder_motion_target.h"
#include "wonder_read_guard.h"
#include <cstring>
#include <map>
#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>

namespace mkwvk::wonder_motion {
constexpr uint32_t kRoom = 8u << 20, kMesh = 1u << 20;   // (bytes of places a frame, and of one mesh: 65535 vertices)
constexpr uint32_t kSpanStep = 256, kSpans = 1024;       // (a frame's captures; the step: the largest alignment there is)
constexpr uint32_t kIndexHalf = 8u << 20;                // (the meshes' indices, kept: two halves taken in turn)
constexpr uint32_t kLinks = 1u << 16;                    // (a frame's pieces that changed their number)
constexpr uint32_t kNoRt = ~0u;

/// One frame's: taken again once the GPU is past it
struct Slot {
    VkBuffer places = VK_NULL_HANDLE, spans = VK_NULL_HANDLE, links = VK_NULL_HANDLE;
    VmaAllocation places_memory = nullptr, spans_memory = nullptr, links_memory = nullptr;
    uint8_t* spans_map = nullptr;
    uint32_t* links_map = nullptr;
    std::vector<Record> records;   // (its batches' pieces)
    VkDescriptorPool pool = VK_NULL_HANDLE;
    VkDescriptorSet set = VK_NULL_HANDLE;
    uint64_t value = 0, frame = ~uint64_t(0);
    uint32_t used = 0, spans_used = 0;
};
struct Item {
    Capture capture;
    VkViewport viewport{};
    VkRect2D scissor{};
    VkImage depth = VK_NULL_HANDLE;   // (the draw's depth target; compared with the scene's and its layers, never read)
    VkDeviceSize indices_at = 0;
    uint32_t count = 0, index_size = 2, rt_at = kNoRt;   // (rt_at: the ray tracer's own capture of this draw, copied over)
    int32_t base = 0;
    bool indexed = true, batch = false;
    Pieces pieces;          // (a batch's, and where their records are in the slot's)
    uint32_t records_at = 0;
    uint8_t topology = 0;   // (0 triangles, 1 triangle strip, 2 triangle fan)
    uint32_t target_w = 0, target_h = 0;
    uint64_t camera = 0;    // (a hash of the draw's view-projection block: scene layers share it)
};
/// The view-projection of the scene's draws into a depth target this frame (for accepting same-camera layers)
struct LayerCamera {
    VkImage depth = VK_NULL_HANDLE;
    uint64_t camera = 0, frame = ~0ull;
    uint32_t width = 0, height = 0;
    bool conflict = false;
};
struct Indices { uint32_t at, lo, vertices; uint64_t sample; };
struct Grid { Pieces pieces; uint64_t sample = 0; };
struct State {
    std::mutex lock;
    Slot slot[3];
    Tracker<Item> tracker;
    Movement movement;
    VkBuffer indices = VK_NULL_HANDLE;
    VmaAllocation indices_memory = nullptr;
    uint8_t* indices_map = nullptr;
    std::unordered_map<uint64_t, Indices> known;
    std::unordered_map<uint64_t, Grid> grids;   // (the pieces of a batch's vertices, read once)
    uint32_t half = 0, half_used = 0;
    uint64_t half_taken = 0, generation = 0;
    LayerCamera layer_cam[16]{};
    uint32_t layer_cam_next = 0;
    // (RX_VK_WONDER_MV=log)
    uint32_t captured = 0, still = 0, full = 0, pairs = 0, relinked = 0, refused[5]{}, copied = 0;
};
inline State& state() {
    static State s;
    return s;
}
/// RX_VK_WONDER_MV: a comma list of log (counts every 600 frames), view (the motion shown instead of the picture), count
/// (how many pixels of the captured meshes took their vectors)
inline bool asked(const char* what) {
    static const std::string v = [] { const char* e = getenv("RX_VK_WONDER_MV"); return std::string(e ? e : ""); }();
    return v.find(what) != std::string::npos;
}
/// RX_VK_WONDER_MV=log: the render thread's time in this file's code, added up over a report
struct CpuTime {
    static inline uint64_t ns = 0;   // (the render thread's alone)
    const bool on = asked("log");
    const std::chrono::steady_clock::time_point from = on ? std::chrono::steady_clock::now() : std::chrono::steady_clock::time_point{};
    ~CpuTime() {
        if (on) ns += (uint64_t)std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now() - from).count();
    }
};
} // namespace mkwvk::wonder_motion
