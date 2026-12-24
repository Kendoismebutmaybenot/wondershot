// (longshot) The GPU's clock on the Steam Deck (vk_gpu_clock.cpp; the rules: gpu_clock.h): amdgpu's stable power state, asked
// by an amdgpu context of the renderer's own and held while the game runs.
#pragma once

namespace mkwvk {

/// Once, after the device is made: on a Steam Deck, unless GPU performance is System managed or RX_VK_GPU_CLOCK=0, read the
/// device's power level and, where gpu_clock::choose says so, hold amdgpu's stable power state (or, Maximum, SteamOS's
/// 1600 MHz) until the game ends (Linux; elsewhere nothing). drm: the device has VK_EXT_physical_device_drm, which says
/// which render node is its own
void gpu_clock_device_created(bool drm);

/// The GPU performance row is shown: a Steam Deck, the Linux build (set by gpu_clock_device_created)
bool gpu_clock_row_shown();

} // namespace mkwvk
