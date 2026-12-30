// AMD's machine-learning frame generation through AMD's FidelityFX API: amd_fidelityfx_framegeneration_vk.dll (FSR SDK
// 2.4.0, AMD's signed file) from <game>/ngx/fsr/. Windows only. It makes a frame between two of the game's and nothing more:
// it owns no swapchain and presents nothing. AMD offers its ML generation for Radeon RX 9000 on Windows 11; elsewhere the
// state is no_gpu and the caller runs the in-tree FSR 3.1 (vk_fsr3fi.cpp). docs/dev/reference/wonder-frame-generation.md
//
// Threads: dispatch and release are the recording thread's. caps and prepare are any thread's. The library is loaded and the
// context made on threads of their own, never on the caller's: until then dispatch gives false and why says so.
#pragma once

#include <cstdint>

#include "wonder_framegen.h"

#ifdef MKWVK_FFX_PROBE
#include <vulkan/vulkan.h>
#else
#include "vk_loader.h"   // (Vulkan with the window system's types, which the renderer's headers after this one need)
#endif

namespace mkwvk::ffx_fg {

/// An input or the output. The layout it is in when the command buffer runs: GENERAL, SHADER_READ_ONLY_OPTIMAL,
/// TRANSFER_SRC_OPTIMAL or TRANSFER_DST_OPTIMAL (AMD's backend leaves it as it found it)
struct Image {
    VkImage image = VK_NULL_HANDLE;
    VkImageView view = VK_NULL_HANDLE;   // (not used: AMD's backend makes its own)
    VkImageLayout layout = VK_IMAGE_LAYOUT_GENERAL;
    VkFormat format = VK_FORMAT_UNDEFINED;
    uint32_t width = 0, height = 0;
    VkImageUsageFlags usage = 0;         // as the image was made
};

struct Inputs {
    VkCommandBuffer cmd = VK_NULL_HANDLE;
    Image hudless;      // the finished scene before the HUD, display size
    Image present;      // the picture to be shown, HUD included, display size
    Image depth;        // the scene's, render size (a colour copy, R32_SFLOAT)
    Image motion;       // the scene's, render size (RG, scaled by motion_scale to pixels)
    Image output;       // the made frame, display size, made with STORAGE usage
    uint32_t render_width = 0, render_height = 0, display_width = 0, display_height = 0;
    float jitter_x = 0, jitter_y = 0;
    float motion_scale_x = 1, motion_scale_y = 1;
    bool motion_jittered = false;   // the motion vectors still carry the jitter
    bool depth_inverted = false, depth_infinite = false;
    float camera_near = 0.1f, camera_far = 1000.f, fov_y = 1.f;   // (radians)
    float camera_position[3] = {0, 0, 0}, camera_up[3] = {0, 1, 0}, camera_right[3] = {1, 0, 0},
          camera_forward[3] = {0, 0, -1};   // (world space: the ML generation needs them)
    float frame_ms = 16.7f;
    uint64_t frame_id = 0;   // one more for each call; another step and AMD's history starts again
    bool reset = false;      // a cut: no history
    bool hdr = false;        // the pictures are HDR10 (PQ)
    float min_nits = 0.f, max_nits = 1000.f;
};

/// What AMD's API answered: ok and ml with its version, or why not. unknown before prepare
wonder_fg::Caps caps();
/// Loads AMD's library and asks which generations it has for this device, once, on a thread of its own
void prepare();
/// Records the frame between the last call's picture and this one's into in.output. False, with why (for the log), when
/// nothing was recorded. The first calls of a size give false while the context is made. A context replaced by another size
/// is destroyed once the frames that used it are long done
bool dispatch(const Inputs& in, const char** why);
/// Everything freed. The GPU must be idle
void release();

}   // namespace mkwvk::ffx_fg
