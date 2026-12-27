// (longshot) Intel XeSS Super Resolution, one of the temporal upscaler's engines (vk_temporal.h; vk_xess.cpp), through XeSS's
// Vulkan API. Only Intel's MIT API headers are built in (third_party/xess); Intel's libxess.dll is the player's (put there by
// hand, or downloaded on their PC by a build with --fetch-xess-runtime: scripts/fetch.py xess), loaded at run time from
// RX_VK_XESS_DIR, the executable's folder or the game folder, never shipped with Longshot. On Linux the native Vulkan path accepts only
// a trusted compatible libxess.so; Intel does not publish one in the current public SDK. XeSS Frame Generation and XeLL (Intel's
// latency reduction) are D3D12 only, so they are not here.
#pragma once

#include <vector>

#include "vk_internal.h"

namespace mkwvk {

struct TemporalEngine;

/// Whether the Vulkan integration is compiled in; not proof a usable runtime is installed.
bool xess_built();
/// Why Intel XeSS cannot be chosen here (the Upscaler row says it), XESS_OK when it can or is not known yet.
/// NOT_BUILT: integration not compiled in; ENV_OFF: RX_VK_XESS=0; NO_LIBRARY: no compatible platform runtime where it is looked
/// for, or one without XeSS's Vulkan entry points; NO_VULKAN: the Vulkan instance or device lacks what XeSS needs (an extension
/// or a feature it asked for: Vulkan 1.1, shaderStorageImageWriteWithoutFormat, VK_EXT_mutable_descriptor_type);
/// UNSUPPORTED: Intel's library made no context for this GPU or driver
enum XessWhy { XESS_OK, XESS_NOT_BUILT, XESS_ENV_OFF, XESS_NO_LIBRARY, XESS_NO_VULKAN, XESS_UNSUPPORTED, XESS_WHY_COUNT };
XessWhy xess_why();
/// Intel's library is there and loaded (before the device is made: the Quality preset's Auto (this PC) and the device's
/// extensions ask)
bool xess_library_loaded();
/// Makes a context once to ask Intel's library whether XeSS runs on this device, so xess_why knows before the first upscale
/// (the menu, when it opens). Nothing without the library, or before the device is made
void xess_probe();
/// The instance's extensions XeSS asks for (xessVKGetRequiredInstanceExtensions), added to `want` when the loader has them
/// (all: what it has); api: the instance's Vulkan version. Loads Intel's library first (once). One the loader lacks: XeSS
/// is out for the run (NO_VULKAN), the instance made without it
void xess_instance_extensions(std::vector<const char*>& want, const std::vector<VkExtensionProperties>& all, uint32_t api);
/// The device's extensions XeSS asks for (xessVKGetRequiredDeviceExtensions), added to `want` when the device has them (all:
/// what it has); one it lacks: XeSS out for the run
void xess_device_extensions(std::vector<const char*>& want, const std::vector<VkExtensionProperties>& all);
/// The device's features XeSS asks for (xessVKGetRequiredDeviceFeatures), set in the chain at *first (the
/// VkPhysicalDeviceFeatures2 the device is made with: its own structures are written to, the ones it lacks added by the
/// library), right before vkCreateDevice. Nothing when the extensions were not all there. A failure leaves XeSS out for the
/// run (NO_VULKAN) and the chain as it was, ending at *tail
void xess_device_features(void** first, void** tail);
/// If XeSS participated and the driver rejected an extension/feature, disable the optional provider
/// for this process so device creation can retry once with a newly constructed base feature chain.
bool xess_retry_without(VkResult result);
/// XeSS as the temporal upscaler's engine (Intel XeSS and its Native AA on the Upscaler row); nullptr where it is not built
const TemporalEngine* xess_engine();
// Wonder feeds its linear, pre-tonemap 3D scene, independent of the display's HDR setting.
// Offer only the exact SDK presets for which this device reports a valid input resolution.
bool wonder_xess_input(uint32_t ow, uint32_t oh, int quality, uint32_t& rw, uint32_t& rh);
int wonder_xess_prepare(VkCommandBuffer cmd, uint32_t rw, uint32_t rh, uint32_t ow, uint32_t oh,
                       int quality, uint32_t* in_w, uint32_t* in_h, const char** why);

}  // namespace mkwvk
