// (longshot #4303, Wondershot) Variable-rate shading: with RX_VK_VRS=1 the game's 3D scene draws shade one fragment for each
// 2x2 pixels (VK_KHR_fragment_shading_rate's pipeline rate). Off by default. A scene draw is one the upscalers' jitter also
// takes for the scene (vk_draw.cpp wonder_jitter): depth-tested, into the HDR picture (B10G11R11) with the scene's D24S8
// depth. The HUD and the menus are drawn after the tone map, into other targets, so they stay at full rate
#pragma once

#include <cstdint>
#include <cstring>

#include <vulkan/vulkan_core.h>

namespace vrs {

/// RX_VK_VRS=1: unset, empty, 0 and anything else are off
inline bool wanted(const char* env) { return env && !strcmp(env, "1"); }

/// The fragment size of a draw: 2x2 for a scene draw, else 1x1. A target under 640x360 is no scene (a picture drawn for the
/// HUD to show)
inline VkExtent2D rate(bool depth_attached, bool depth_test, VkFormat color0, VkFormat depth, uint32_t width, uint32_t height) {
    const bool scene = depth_attached && depth_test && color0 == VK_FORMAT_B10G11R11_UFLOAT_PACK32 &&
                       depth == VK_FORMAT_D24_UNORM_S8_UINT && width >= 640 && height >= 360;
    return scene ? VkExtent2D{2, 2} : VkExtent2D{1, 1};
}

} // namespace vrs
