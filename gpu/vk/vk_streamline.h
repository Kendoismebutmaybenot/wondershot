// NVIDIA DLSS Frame Generation on Windows through NVIDIA Streamline (vk_streamline.cpp), with manual hooking: Streamline's
// own swapchain paces the frames it makes. Built in with the Streamline SDK's headers (LONGSHOT_STREAMLINE,
// scripts/fetch.py); without them everything here says not built. Its runtime is looked for in <game>/ngx/streamline/ and
// loaded only when the row first asks for DLSS, on a thread of its own: Off never loads it.
#pragma once

#include <functional>

#include "wonder_framegen_run.h"

namespace mkwvk::slfg {

/// The device: before vkCreateDevice, the queues and extensions Streamline takes of it are added (NVIDIA, the runtime's
/// files there and every one of them offered), its features to the chain at tail. queues(family, count): at least count
/// queues of family. The renderer's own queues are never given to it
void device_prepare(VkPhysicalDevice physical, uint32_t graphics_family, const std::vector<VkExtensionProperties>& all,
                    std::vector<const char*>& want, const std::function<void(uint32_t, uint32_t)>& queues, void**& tail);
/// vkCreateDevice refused: true when this had added to it (make it again without)
bool device_retry();

wonder_fg::Caps caps();
/// The row asks for DLSS Frame Generation: the runtime is loaded once, on a thread (caps says starting meanwhile)
void request();

/// The preset that runs (a wonder_fg::Model): the asked one, unless NGX said another took its place. -1 until it made frames
int reported_model();

/// Whether the window's calls are to go through Streamline now: its runtime runs and the row asks for it
bool wanted();
/// Where they go (wonder_fg::SwapSide)
bool routed();
/// Sends them there. Only with no surface and no swapchain (the caller destroyed them with the side that made them)
void route(bool streamline);

/// Reflex and the latency markers through Streamline while its swapchain is in use (vk_reflex.cpp). marker: NVIDIA's
/// VkLatencyMarkerNV numbering
bool reflex_routed();
void reflex_sleep(bool low_latency, bool boost);
void marker(int nv_marker);

/// Once a present on the routed swapchain, before it, on the replay thread: DLSS-G's options, and for a frame it may
/// make frames from, its constants and tagged resources (recorded into cmd). hud and layers: the swapchain's size.
/// content: where the game's picture sits in it (x, y, w, h)
struct Present {
    const wonder_fg::Frame* frame = nullptr;
    const wonder_fg::Layers* layers = nullptr;
    VkImage hudless = VK_NULL_HANDLE;
    VkImageView hudless_view = VK_NULL_HANDLE;
    VkFormat hudless_format = VK_FORMAT_UNDEFINED;
    uint32_t width = 0, height = 0;
    VkRect2D content{};
};
void present(VkCommandBuffer cmd, const Present& p);
/// After vkQueuePresentKHR: the markers' end and DLSS-G's state (frames presented, status)
void presented();
/// DLSS-G off, before the swapchain is made again or destroyed
void off();
void close();

}   // namespace mkwvk::slfg
