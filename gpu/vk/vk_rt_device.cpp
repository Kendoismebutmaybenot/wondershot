// Ray tracing's device side (vk_rt.h): which extensions are asked for, whether the device traces, and the rows. The rules are
// Longshot's (vk_rt_scene.cpp scene_device_*, rt_offered.h, rt_fetch_rule.h). Unlike it, the game's memory pools keep their
// usage: the bottom levels are built from buffers of our own (vk_rt_scene.cpp), so a run with the rows off makes the same buffers.
#include "vk_rt.h"

#include <atomic>
#include <cstdlib>
#include <cstring>

#include "vk_menu.h"
#include "wonder_rt_menu.h"

namespace mkwvk::rt {
namespace {
bool asked = false, fetch_asked = false;
std::atomic<bool> traces{false};
std::atomic<unsigned> epoch{0}, cuts{0};
Api fn;
VkPhysicalDeviceAccelerationStructureFeaturesKHR f_as{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_FEATURES_KHR};
VkPhysicalDeviceRayQueryFeaturesKHR f_rq{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_QUERY_FEATURES_KHR};
VkPhysicalDeviceRayTracingPositionFetchFeaturesKHR f_fetch{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_POSITION_FETCH_FEATURES_KHR};

bool listed(const std::vector<VkExtensionProperties>& all, const char* name) {
    for (const auto& e : all)
        if (!strcmp(e.extensionName, name)) return true;
    return false;
}
void add(std::vector<const char*>& want, const char* name) {
    for (const char* w : want)
        if (!strcmp(w, name)) return;
    want.push_back(name);
}
/// RX_VK_RT: the parts' bits over the rows for a run, 0 none and no extension asked for; -1 unset
int env_mode() {
    static const int v = [] {
        const char* e = getenv("RX_VK_RT");
        return e && *e ? atoi(e) : -1;
    }();
    return v;
}
/// NVIDIA's driver runs ray queries in software on cards without the cores: only its RTX cards trace
bool has_cores() { return dev.props.vendorID != 0x10de || strstr(dev.props.deviceName, "RTX"); }
}   // namespace

const Api& api() { return fn; }

void device_extensions(std::vector<const char*>& want, const std::vector<VkExtensionProperties>& all) {
    asked = fetch_asked = false;   // (a device refused for XeSS's sake is asked for again: vk_main.cpp create_device)
    f_as.pNext = f_rq.pNext = f_fetch.pNext = nullptr;
    if (env_mode() == 0) return;
    if (!has_cores()) return logf("vk: rt: %s has no ray tracing cores: no ray tracing", dev.props.deviceName);
    const char* const names[] = {VK_KHR_ACCELERATION_STRUCTURE_EXTENSION_NAME, VK_KHR_RAY_QUERY_EXTENSION_NAME,
                                 VK_KHR_DEFERRED_HOST_OPERATIONS_EXTENSION_NAME};
    for (const char* name : names)
        if (!listed(all, name)) return logf("vk: rt: this device has no %s: no ray tracing", name);
    if (!dev.push_descriptor) return logf("vk: rt: this device has no push descriptors: no ray tracing");
    for (const char* name : names) add(want, name);
    asked = true;
    if (listed(all, VK_KHR_RAY_TRACING_POSITION_FETCH_EXTENSION_NAME))
        add(want, VK_KHR_RAY_TRACING_POSITION_FETCH_EXTENSION_NAME), fetch_asked = true;
}

void device_features(void**& tail) {
    if (!asked) return;
    *tail = &f_as, tail = &f_as.pNext;
    *tail = &f_rq, tail = &f_rq.pNext;
    if (fetch_asked) *tail = &f_fetch, tail = (void**)&f_fetch.pNext;
}

void device_features_checked() {
    if (!asked) return;
    f_as.accelerationStructureCaptureReplay = VK_FALSE;
    f_as.accelerationStructureIndirectBuild = VK_FALSE;
    f_as.accelerationStructureHostCommands = VK_FALSE;
    f_as.descriptorBindingAccelerationStructureUpdateAfterBind = VK_FALSE;
}

void device_made() {
    if (!asked) return;
#define RT_LOAD(var, name) fn.var = (PFN_##name)vkGetDeviceProcAddr(dev.device, #name)
    RT_LOAD(create, vkCreateAccelerationStructureKHR);
    RT_LOAD(destroy, vkDestroyAccelerationStructureKHR);
    RT_LOAD(sizes, vkGetAccelerationStructureBuildSizesKHR);
    RT_LOAD(build, vkCmdBuildAccelerationStructuresKHR);
    RT_LOAD(address, vkGetAccelerationStructureDeviceAddressKHR);
#undef RT_LOAD
    VkPhysicalDeviceAccelerationStructurePropertiesKHR ap{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_PROPERTIES_KHR};
    VkPhysicalDeviceProperties2 p2{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
    p2.pNext = &ap;
    vkGetPhysicalDeviceProperties2(dev.physical, &p2);
    fn.scratch_align = ap.minAccelerationStructureScratchOffsetAlignment > 16 ? ap.minAccelerationStructureScratchOffsetAlignment : 16;
    // (Longshot #3896: AMD's proprietary Windows driver can lose the device in shaders that fetch positions)
    fn.position_fetch = fetch_asked && f_fetch.rayTracingPositionFetch && dev.driver_id != VK_DRIVER_ID_AMD_PROPRIETARY;
    const bool ok = f_as.accelerationStructure && f_rq.rayQuery && dev.vk12.bufferDeviceAddress && dev.vk12.scalarBlockLayout &&
                    dev.vk12.runtimeDescriptorArray && dev.vk12.shaderSampledImageArrayNonUniformIndexing &&
                    dev.vk12.descriptorBindingPartiallyBound && dev.features.shaderInt64 && fn.create && fn.destroy && fn.sizes &&
                    fn.build && fn.address && dev.features.shaderStorageImageExtendedFormats &&
                    dev.features.shaderStorageImageWriteWithoutFormat;
    traces.store(ok, std::memory_order_relaxed);
    logf("vk: rt: acceleration structures %d, ray queries %d, position fetch %d, scratch aligned to %u: %s", (int)f_as.accelerationStructure,
         (int)f_rq.rayQuery, (int)fn.position_fetch, fn.scratch_align, ok ? "ray tracing available" : "no ray tracing on this device");
}

bool supported() { return traces.load(std::memory_order_relaxed); }

unsigned mode() {
    if (!supported()) return 0;
    if (env_mode() >= 0) return (unsigned)env_mode();
    if (!opts.rt_preset) return 0;
    return (opts.rt_ao ? kAO : 0u) | (opts.rt_sun ? kSun : 0u) | (opts.rt_local ? kLocal : 0u) | (opts.rt_gi ? kGI : 0u) |
           (opts.rt_reflections ? kReflections : 0u) | (opts.rt_emissive ? kEmissive : 0u);
}

unsigned settings_epoch() { return epoch.load(std::memory_order_relaxed); }
void camera_cut() { ++cuts; }
unsigned camera_cuts() { return cuts.load(std::memory_order_relaxed); }

}   // namespace mkwvk::rt

namespace mkwvk {
bool wonder_rt_available() { return rt::supported(); }
void wonder_rt_settings() { ++rt::epoch; }
}   // namespace mkwvk
