// Wonder's frame generation inside the renderer (wonder_framegen.cpp): what the draw, the temporal chain, the present path
// and the two engines' runtimes tell each other. The menu's interface is wonder_framegen.h; the rules without a GPU are
// wonder_framegen_rules.h.
//
// A game frame gives, in the order it is drawn: the scene's depth and motion (vk_temporal.cpp), the tone mapper's picture
// (the HUD-less scene) and a mask of what the game's UI draws then take of it (vk_draw.cpp), and the final copy drawn once
// more from the HUD-less scene (vk_draw.cpp). The present takes them as one frame's (vk_replay.cpp, vk_framegen.cpp); one
// without all of them shows only the game's own picture.
#pragma once

#include "vk_internal.h"
#include "fsr3_math.h"
#include "wonder_camera.h"
#include "wonder_framegen_rules.h"

namespace mkwvk {
struct Texture;
struct TemporalImage;
VkFormat unorm_of(VkFormat f);   // (vk_main.cpp: the format a view reads the stored values in)
}

namespace mkwvk::wonder_fg {

/// How the chosen engine shows its frames. Streamline: DLSS Frame Generation on Windows, paced by NVIDIA's own swapchain.
/// Ngx and Fsr: the renderer's display thread (vk_framegen.cpp)
enum class Path { None, Streamline, Ngx, Fsr };
Path path();
/// DLSS Frame Generation through NGX rather than Streamline: Linux, where Streamline has no build; on Windows only for a
/// headless check (RX_VK_WONDER_FG_NGX=1), never as the default
bool ngx_route();

/// Whether this game frame's inputs are to be made (replay thread; one load while Off)
bool capture_active();

/// What the frame's camera is, as the engines take it: column-vector rows (clip = M * v), no jitter
struct Camera {
    float view_to_clip[16]{}, clip_to_view[16]{}, to_prev[16]{}, from_prev[16]{};
    float pos[3]{}, right[3]{}, up[3]{}, fwd[3]{};
    float near_z = 0.1f, far_z = 1000.0f, fov_y = 1.0f, aspect = 16.0f / 9.0f;
    bool ortho = false, depth_inverted = false;
};

/// The temporal chain's frame (vk_temporal.cpp): its depth and motion are copied, so the present reads this frame's
struct Scene {
    VkImage depth = VK_NULL_HANDLE, motion = VK_NULL_HANDLE;   // (R32F and RG16F, GENERAL, width x height)
    VkImageView depth_view = VK_NULL_HANDLE, motion_view = VK_NULL_HANDLE;
    uint32_t width = 0, height = 0;
    float jitter[2]{};
    bool reset = false;
    wonder_camera::Sample camera, previous;
    VkImageView exact = VK_NULL_HANDLE;   // (R8: the pixels whose motion is a mesh's own; null: none)
};
void scene_inputs(VkCommandBuffer cmd, const Scene& scene);

/// The tone mapper has drawn into `picture` (vk_draw.cpp; its pass ended): copied as the HUD-less scene, the mask cleared
void tone_done(VkCommandBuffer cmd, Texture* picture);
/// The picture of this frame's tone mapper; null: none yet (or not capturing)
const Texture* toned_picture();
/// The second draw of a UI draw into the mask (R8, the picture's size): false when there is none this frame
bool mask_target(VkImageView& view, VkFormat& format);
/// The second draw of the game's final copy, from the HUD-less scene: between begin and end the tone mapper's picture holds
/// the scene without the UI, so the draw's own descriptors sample it. begin gives the target (the window's size and format,
/// drawn through `view_format`, holding what the window holds) and end puts the picture back. Outside a pass
bool hudless_begin(VkCommandBuffer cmd, const Texture* window, VkFormat view_format, VkImageView& target);
void hudless_end(VkCommandBuffer cmd, const Texture* window);
void mask_drawn();

/// What the present may do with this frame. Off: only the game's own frame
struct Frame {
    Use use = Use::off;
    VkImage depth = VK_NULL_HANDLE, motion = VK_NULL_HANDLE, mask = VK_NULL_HANDLE, hudless = VK_NULL_HANDLE;
    VkImageView depth_view = VK_NULL_HANDLE, motion_view = VK_NULL_HANDLE, mask_view = VK_NULL_HANDLE,
                hudless_view = VK_NULL_HANDLE;   // (hudless: the window's size and format, sampled as its encoded values)
    VkFormat hudless_format = VK_FORMAT_UNDEFINED;
    VkImageView hudless_source = VK_NULL_HANDLE;   // (the same, in the view format the final copy drew it through)
    uint32_t window_width = 0, window_height = 0, render_width = 0, render_height = 0;
    float jitter[2]{};
    float frame_ms = 16.667f;
    Camera camera;
    fsr3_math::Camera fsr{};
};
/// The UI layer of `back` (presented values, w x h, GENERAL) over `hudless`, and the HUD-less picture at that size, into the
/// module's images (made for w x h and the formats). crop: the part of the mask and (hud_crop) of the HUD-less image that
/// `back` shows, as x, y, w, h in texels of the window's picture; null: all. before_overlays: back without the renderer's
/// overlays, or null. content: where that part sits in `back` (bars around it); null: all of it
struct Layers {
    VkImage ui = VK_NULL_HANDLE, hud = VK_NULL_HANDLE;
    VkImageView ui_view = VK_NULL_HANDLE, hud_view = VK_NULL_HANDLE;
    VkFormat ui_format = VK_FORMAT_UNDEFINED, hud_format = VK_FORMAT_UNDEFINED;
};
bool make_layers(VkCommandBuffer cmd, const Frame& frame, VkImageView back, uint32_t w, uint32_t h, const int* mask_crop,
                 const int* hud_crop, VkImageView hudless, VkImageView before_overlays, Layers& out, const VkRect2D* content = nullptr,
                 VkFormat hud_format = VK_FORMAT_R8G8B8A8_UNORM);
/// The UI layer over a made frame (rgba8, GENERAL, w x h)
void composite_ui(VkCommandBuffer cmd, const Layers& layers, VkImageView made, uint32_t w, uint32_t h);

/// Images at the swapchain's size and format for the frame taken, for Streamline's present (vk_replay.cpp): the swapchain's
/// picture before and after the renderer's overlays, and the HUD-less picture as the same present path draws it
struct WindowImages {
    VkImage before = VK_NULL_HANDLE, back = VK_NULL_HANDLE, hudless = VK_NULL_HANDLE;
    VkImageView before_view = VK_NULL_HANDLE, back_view = VK_NULL_HANDLE, hudless_view = VK_NULL_HANDLE;   // (encoded values)
    VkImageView hudless_render = VK_NULL_HANDLE;   // (in the swapchain views' format, for a pass into it)
};
bool window_images(VkCommandBuffer cmd, uint32_t w, uint32_t h, VkFormat format, VkFormat view_format, WindowImages& out);

/// The present's frame, taken once a game present (replay thread) and read by the engines' paths
void present_begin(const Texture* window);
const Frame& frame();

/// Frames the display thread shows for each of the game's while its engine makes them for this row, 0 else
/// (vk_framegen.cpp framegen_now: in the place of Longshot's own row, which Wonder leaves Off)
int display_framegen();

/// An engine's answer: it made this many shown frames for one of the game's (0: none; the game's own frame)
void made(Engine e, int shown);
/// Streamline's count of frames it presented since it was last asked
void streamline_presented(int frames);
/// The host's online rollback put the game's past right: the next frame starts a new history (vk_replay.cpp option 953)
void cut();
/// An engine failed for the run (its words are logged by the caller)
void fail(Engine e, State why);
/// A row, or its DLSS preset, as the engines take it now
int wanted_multiplier();
Model wanted_model();

}   // namespace mkwvk::wonder_fg
