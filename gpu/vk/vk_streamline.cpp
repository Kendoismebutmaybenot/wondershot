// NVIDIA DLSS Frame Generation through NVIDIA Streamline (vk_streamline.h). Manual hooking: the device is the renderer's own,
// made with what Streamline needs added (device_prepare), and only the window's calls go through Streamline's proxies, and
// only while DLSS Frame Generation is chosen. slInit and slSetVulkanInfo work after vkCreateDevice, so the runtime is loaded
// when the row first asks for it.
#ifdef _WIN32
// (NVIDIA's sl_security.h uses Windows 8's signature settings, which mingw declares only for a Windows 10 target)
#undef NTDDI_VERSION
#define NTDDI_VERSION 0x0A000000
#undef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#endif

#include "vk_streamline.h"

#if defined(_WIN32) && defined(LONGSHOT_STREAMLINE)

#include <atomic>
#include <cstring>
#include <thread>

#include <sl.h>
#include <sl_consts.h>
#include <sl_dlss_g.h>
#include <sl_helpers_vk.h>
#include <sl_pcl.h>
#include <sl_reflex.h>
#include <sl_security.h>

#include <psapi.h>

#include "vk_dlss.h"
#include "vk_menu.h"
#include "vk_paths.h"
#include "wonder_framegen_rules.h"

namespace mkwvk::slfg {
namespace {

namespace fg = wonder_fg;

constexpr const char* kProject = "7b2f5d0c-6a1e-4c39-9f84-3d5e2a1b0c96";   // (vk_dlss.cpp kProjectId)

enum class Load { none, starting, ok, failed };

struct State {
    // the device (device_prepare)
    bool asked = false, refused = false;
    fg::State why = fg::State::no_gpu;
    uint32_t graphics_family = 0, compute_family = 0, optical_family = 0;
    uint32_t graphics_index = 1, compute_index = 1;
    // the runtime
    std::atomic<Load> load{Load::none};
    std::atomic<int> state{(int)fg::State::unknown};
    std::atomic<int> most{0};        // (1 + the most made frames; 0 until it said)
    std::atomic<bool> vsync{false};
    std::atomic<bool> evaluated{false};   // (made frames once: NGX has reported an override by then, if there is one)
    HMODULE module = nullptr;
    std::thread thread;
    PFun_slShutdown* shutdown = nullptr;
    PFun_slSetTagForFrame* set_tag = nullptr;
    PFun_slSetConstants* set_constants = nullptr;
    PFun_slGetNewFrameToken* new_token = nullptr;
    PFun_slDLSSGSetOptions* set_options = nullptr;
    PFun_slDLSSGGetState* get_state = nullptr;
    PFun_slReflexSetOptions* reflex_options = nullptr;
    PFun_slReflexSleep* reflex = nullptr;
    PFun_slPCLSetMarker* pcl = nullptr;
    PFN_vkGetInstanceProcAddr gipa = nullptr;
    PFN_vkGetDeviceProcAddr gdpa = nullptr;
    // the window's calls, the driver's kept
    bool routed = false;
    PFN_vkCreateSwapchainKHR create_swapchain = nullptr;
    PFN_vkDestroySwapchainKHR destroy_swapchain = nullptr;
    PFN_vkGetSwapchainImagesKHR swapchain_images = nullptr;
    PFN_vkAcquireNextImageKHR acquire = nullptr;
    PFN_vkQueuePresentKHR present = nullptr;
    PFN_vkDeviceWaitIdle wait_idle = nullptr;
    PFN_vkCreateWin32SurfaceKHR create_surface = nullptr;
    PFN_vkDestroySurfaceKHR destroy_surface = nullptr;
    // the frames (the replay thread's)
    sl::FrameToken* token = nullptr;
    uint32_t index = 0;
    bool marked_present = false;
    sl::DLSSGOptions options{};
    bool options_set = false;
    int reflex_mode = -1;
    uint32_t status = 0;
    bool told = false;
    uint64_t rendered = 0, shown = 0;
    ~State() {   // (an exit without close(), after a lost GPU: a thread left joinable would end it in abort())
        if (thread.joinable()) thread.detach();
    }
};
State& st() {
    static State s;
    return s;
}

const sl::ViewportHandle kViewport(0);

std::filesystem::path runtime_dir() { return game_dir_path() / L"ngx" / L"streamline"; }
const wchar_t* const kFiles[] = {L"sl.interposer.dll", L"sl.common.dll",       L"sl.dlss_g.dll",  L"sl.reflex.dll",
                                 L"sl.pcl.dll",        L"NvLowLatencyVk.dll", L"nvngx_dlssg.dll"};
bool files_there() {
    std::error_code ec;
    for (const wchar_t* f : kFiles)
        if (!std::filesystem::exists(runtime_dir() / f, ec)) return false;
    return true;
}

std::atomic<bool> old_runtime{false};   // (Streamline said that NGX runs an old runtime, "FG1")

void log_message(sl::LogType type, const char* message) {
    dlss_ngx_message(message);
    if (strstr(message, "FG1 DLL has been detected")) old_runtime = true;
    if (type == sl::LogType::eInfo) return;
    static std::atomic<int> told{0};
    if (told++ < 40) logf("vk: Streamline: %s", message);
}

/// Done as asked. eWarnOutOfVRAM is said of a full card while the call still took effect: not a reason to turn off
bool worked(sl::Result r) { return r == sl::Result::eOk || r == sl::Result::eWarnOutOfVRAM; }

fg::State state_of(sl::Result r) {
    switch (r) {
    case sl::Result::eErrorOSOutOfDate: return fg::State::old_windows;
    case sl::Result::eErrorDriverOutOfDate: return fg::State::old_driver;
    case sl::Result::eErrorOSDisabledHWS: return fg::State::no_gpu_scheduling;
    case sl::Result::eErrorNoSupportedAdapterFound:
    case sl::Result::eErrorAdapterNotSupported: return fg::State::no_gpu;
    default: return fg::State::failed;
    }
}

/// The nvngx_dlssg NGX loaded, said in the log: NGX chooses among the game's, the driver's own and NVIDIA's downloaded ones
/// (models/dlssg/.../*.bin). False for one too old to run
bool runtime_ok() {
    HMODULE all[1024];
    DWORD bytes = 0;
    uint64_t newest = 0;
    if (K32EnumProcessModules(GetCurrentProcess(), all, sizeof all, &bytes))
        for (DWORD i = 0; i < std::min<DWORD>(bytes / sizeof all[0], 1024); i++) {
            wchar_t name[1024];
            const DWORD n = GetModuleFileNameW(all[i], name, 1024);
            if (!n || n >= 1024) continue;
            std::wstring lower(name, n);   // (the log hides the user's folder by its own spelling: name stays as it is)
            CharLowerBuffW(lower.data(), n);
            if (lower.find(L"dlssg") == std::wstring::npos) continue;
            const HRSRC r = FindResourceW(all[i], MAKEINTRESOURCEW(1), MAKEINTRESOURCEW(16));   // (its RT_VERSION)
            const HGLOBAL g = r ? LoadResource(all[i], r) : nullptr;
            const uint64_t v = g ? fg::file_version(LockResource(g), SizeofResource(all[i], r)) : 0;
            const std::u8string path = std::filesystem::path(name).u8string();
            logf("vk: Wonder FG DLSS: runtime %u.%u.%u.%u, %s", (unsigned)(v >> 48), (unsigned)(v >> 32 & 0xffff),
                 (unsigned)(v >> 16 & 0xffff), (unsigned)(v & 0xffff), reinterpret_cast<const char*>(path.c_str()));
            newest = std::max(newest, v);
        }
    return !old_runtime && fg::dlssg_runtime_ok(newest);
}

/// The worker: the runtime verified, loaded and told of the device
void load_runtime() {
    State& s = st();
    const auto give_up = [&](fg::State why, const char* what, int code) {
        logf("vk: Wonder FG DLSS: %s (%d): off for this run", what, code);
        s.state = (int)why;
        s.load = Load::failed;
    };
    const std::filesystem::path dir = runtime_dir(), interposer = dir / L"sl.interposer.dll";
    if (!sl::security::verifyEmbeddedSignature(interposer.c_str()))
        return give_up(fg::State::bad_runtime, "sl.interposer.dll is not signed by NVIDIA", 0);
    s.module = LoadLibraryW(interposer.c_str());
    if (!s.module) return give_up(fg::State::bad_runtime, "sl.interposer.dll did not load", (int)GetLastError());
    const auto proc = [&](const char* name) { return reinterpret_cast<void*>(GetProcAddress(s.module, name)); };
    auto init = reinterpret_cast<PFun_slInit*>(proc("slInit"));
    auto vulkan = reinterpret_cast<PFun_slSetVulkanInfo*>(proc("slSetVulkanInfo"));
    auto supported = reinterpret_cast<PFun_slIsFeatureSupported*>(proc("slIsFeatureSupported"));
    auto function = reinterpret_cast<PFun_slGetFeatureFunction*>(proc("slGetFeatureFunction"));
    s.shutdown = reinterpret_cast<PFun_slShutdown*>(proc("slShutdown"));
    s.set_tag = reinterpret_cast<PFun_slSetTagForFrame*>(proc("slSetTagForFrame"));
    s.set_constants = reinterpret_cast<PFun_slSetConstants*>(proc("slSetConstants"));
    s.new_token = reinterpret_cast<PFun_slGetNewFrameToken*>(proc("slGetNewFrameToken"));
    s.gipa = reinterpret_cast<PFN_vkGetInstanceProcAddr>(proc("vkGetInstanceProcAddr"));
    s.gdpa = reinterpret_cast<PFN_vkGetDeviceProcAddr>(proc("vkGetDeviceProcAddr"));
    if (!init || !vulkan || !supported || !function || !s.shutdown || !s.set_tag || !s.set_constants || !s.new_token ||
        !s.gipa || !s.gdpa)
        return give_up(fg::State::bad_runtime, "sl.interposer.dll lacks a function", 0);

    const std::wstring plugins = dir.wstring();
    const wchar_t* paths[] = {plugins.c_str()};
    const sl::Feature features[] = {sl::kFeatureDLSS_G, sl::kFeatureReflex, sl::kFeaturePCL};
    sl::Preferences p{};
    p.pathsToPlugins = paths, p.numPathsToPlugins = 1;
    p.logMessageCallback = log_message;
    p.logLevel = sl::LogLevel::eDefault;
    p.flags = sl::PreferenceFlags::eDisableCLStateTracking | sl::PreferenceFlags::eUseManualHooking |
              sl::PreferenceFlags::eUseFrameBasedResourceTagging;   // (no over-the-air updates: the player's files run)
    p.featuresToLoad = features, p.numFeaturesToLoad = 3;
    p.engine = sl::EngineType::eCustom, p.engineVersion = "1.0", p.projectId = kProject;
    p.renderAPI = sl::RenderAPI::eVulkan;
    if (const sl::Result r = init(p, sl::kSDKVersion); r != sl::Result::eOk) return give_up(state_of(r), "slInit", (int)r);
    sl::VulkanInfo vi{};
    vi.device = dev.device, vi.instance = dev.instance, vi.physicalDevice = dev.physical;
    vi.graphicsQueueFamily = s.graphics_family, vi.graphicsQueueIndex = s.graphics_index;
    vi.computeQueueFamily = s.compute_family, vi.computeQueueIndex = s.compute_index;
    vi.opticalFlowQueueFamily = s.optical_family, vi.opticalFlowQueueIndex = 0;
    vi.useNativeOpticalFlowMode = true;
    if (const sl::Result r = vulkan(vi); r != sl::Result::eOk) return give_up(state_of(r), "slSetVulkanInfo", (int)r);
    sl::AdapterInfo adapter{};
    adapter.vkPhysicalDevice = dev.physical;
    for (const sl::Feature f : features)
        if (const sl::Result r = supported(f, adapter); r != sl::Result::eOk)
            return give_up(state_of(r), "a Streamline feature is not supported here", (int)r);
    const auto get = [&](sl::Feature f, const char* name) {
        void* out = nullptr;
        return function(f, name, out) == sl::Result::eOk ? out : nullptr;
    };
    s.set_options = reinterpret_cast<PFun_slDLSSGSetOptions*>(get(sl::kFeatureDLSS_G, "slDLSSGSetOptions"));
    s.get_state = reinterpret_cast<PFun_slDLSSGGetState*>(get(sl::kFeatureDLSS_G, "slDLSSGGetState"));
    s.reflex_options = reinterpret_cast<PFun_slReflexSetOptions*>(get(sl::kFeatureReflex, "slReflexSetOptions"));
    s.reflex = reinterpret_cast<PFun_slReflexSleep*>(get(sl::kFeatureReflex, "slReflexSleep"));
    s.pcl = reinterpret_cast<PFun_slPCLSetMarker*>(get(sl::kFeaturePCL, "slPCLSetMarker"));
    if (!s.set_options || !s.get_state || !s.reflex_options || !s.reflex || !s.pcl)
        return give_up(fg::State::bad_runtime, "a feature function is missing", 0);
    sl::DLSSGState state{};
    if (const sl::Result r = s.get_state(kViewport, state, nullptr); !worked(r))
        return give_up(state_of(r), "slDLSSGGetState", (int)r);
    if (!runtime_ok()) return give_up(fg::State::bad_runtime, "NGX runs an nvngx_dlssg.dll too old for it", 0);
    s.most = 1 + (int)state.numFramesToGenerateMax;
    s.vsync = state.bIsVsyncSupportAvailable == sl::Boolean::eTrue;
    logf("vk: Wonder FG DLSS: Streamline ready, up to %dx, V-Sync %s", s.most.load(), s.vsync ? "paced" : "not supported");
    s.state = (int)fg::State::ok;
    s.load = Load::ok;
}

sl::float4x4 rows(const float* m) {   // (Streamline's row-vector rows: the columns of ours)
    sl::float4x4 out;
    for (int r = 0; r < 4; r++) out[r] = sl::float4(m[r], m[4 + r], m[8 + r], m[12 + r]);
    return out;
}

sl::Resource resource(VkImage image, VkImageView view, VkFormat format, uint32_t w, uint32_t h) {
    sl::Resource r{sl::ResourceType::eTex2d, image, nullptr, view, (uint32_t)VK_IMAGE_LAYOUT_GENERAL};
    r.width = w, r.height = h;
    r.nativeFormat = format;
    r.mipLevels = 1, r.arrayLayers = 1;
    r.usage = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT |
              VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    return r;
}

sl::FrameToken* token() {
    State& s = st();
    if (!s.token) {
        uint32_t i = ++s.index;
        if (!worked(s.new_token(s.token, &i))) s.token = nullptr;
    }
    return s.token;
}

void options(bool on, int multiplier, bool recompose) {
    State& s = st();
    sl::DLSSGOptions o{};
    o.mode = on ? sl::DLSSGMode::eOn : sl::DLSSGMode::eOff;
    o.numFramesToGenerate = (uint32_t)std::max(multiplier - 1, 1);
    o.enableUserInterfaceRecomposition = recompose ? sl::Boolean::eTrue : sl::Boolean::eFalse;
    // (off for a menu or a loading screen keeps what it made: on again without a hitch)
    o.flags = sl::DLSSGFlags::eRetainResourcesWhenOff;
    if (s.options_set && o.mode == s.options.mode && o.numFramesToGenerate == s.options.numFramesToGenerate &&
        o.enableUserInterfaceRecomposition == s.options.enableUserInterfaceRecomposition)
        return;
    if (const sl::Result r = s.set_options(kViewport, o); !worked(r)) {
        logf("vk: Wonder FG DLSS: slDLSSGSetOptions failed (%d): off for this run", (int)r);
        s.state = (int)fg::State::failed;
        s.load = Load::failed;
        return;
    }
    s.options = o, s.options_set = true;
    logf("vk: Wonder FG DLSS: %s, %ux, preset %c", on ? "on" : "off", o.numFramesToGenerate + 1, recompose ? 'B' : 'A');
    s.told = false;
}

}   // namespace

void device_prepare(VkPhysicalDevice physical, uint32_t graphics_family, const std::vector<VkExtensionProperties>& all,
                    std::vector<const char*>& want, const std::function<void(uint32_t, uint32_t)>& queues, void**& tail) {
    State& s = st();
    s.asked = false;
    if (s.refused) return void(s.why = fg::State::failed);
    VkPhysicalDeviceProperties props{};
    vkGetPhysicalDeviceProperties(physical, &props);
    if (props.vendorID != 0x10de) return void(s.why = fg::State::no_gpu);
    if (!files_there()) return void(s.why = fg::State::no_runtime);
    uint32_t n = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(physical, &n, nullptr);
    std::vector<VkQueueFamilyProperties> families(n);
    vkGetPhysicalDeviceQueueFamilyProperties(physical, &n, families.data());
    uint32_t compute = UINT32_MAX, optical = UINT32_MAX;
    for (uint32_t i = 0; i < n; i++) {
        const VkQueueFlags f = families[i].queueFlags;
        // (the renderer's present queue may take index 0 of the first compute family: Streamline gets 1, and 2 of its own)
        if ((f & VK_QUEUE_COMPUTE_BIT) && !(f & VK_QUEUE_GRAPHICS_BIT) && families[i].queueCount >= 3 && compute == UINT32_MAX)
            compute = i;
        if ((f & VK_QUEUE_OPTICAL_FLOW_BIT_NV) && !(f & VK_QUEUE_GRAPHICS_BIT) && optical == UINT32_MAX) optical = i;
    }
    s.why = fg::State::no_gpu;
    if (families[graphics_family].queueCount < 2 || compute == UINT32_MAX || optical == UINT32_MAX || compute == optical) {
        logf("vk: Wonder FG DLSS: this GPU lacks a queue Streamline needs");
        return;
    }
    const auto has = [&](const char* name) {
        for (const auto& e : all)
            if (!strcmp(e.extensionName, name)) return true;
        return false;
    };
    static const char* const required[] = {
        "VK_NV_optical_flow", "VK_KHR_push_descriptor", "VK_NVX_binary_import", "VK_NVX_image_view_handle",
        "VK_KHR_external_memory_win32", "VK_KHR_external_semaphore_win32", "VK_NV_low_latency2"};
    static const char* const optional[] = {
        "VK_KHR_external_semaphore", "VK_KHR_timeline_semaphore", "VK_KHR_maintenance4", "VK_KHR_external_memory",
        "VK_KHR_buffer_device_address", "VK_NV_low_latency", "VK_KHR_present_id", "VK_NV_present_metering"};
    for (const char* name : required)
        if (!has(name)) {
            logf("vk: Wonder FG DLSS: the device lacks %s", name);
            return;
        }
    const auto add = [&](const char* name) {
        for (const char* w : want)
            if (!strcmp(w, name)) return;
        want.push_back(name);
    };
    for (const char* name : required) add(name);
    for (const char* name : optional)
        if (has(name)) add(name);
    static VkPhysicalDeviceOpticalFlowFeaturesNV flow{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_OPTICAL_FLOW_FEATURES_NV};
    flow = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_OPTICAL_FLOW_FEATURES_NV};
    *tail = &flow, tail = &flow.pNext;
#ifdef VK_NV_present_metering
    static VkPhysicalDevicePresentMeteringFeaturesNV metering{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PRESENT_METERING_FEATURES_NV};
    metering = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PRESENT_METERING_FEATURES_NV};
    if (has("VK_NV_present_metering")) *tail = &metering, tail = &metering.pNext;
#endif
    s.graphics_family = graphics_family, s.compute_family = compute, s.optical_family = optical;
    queues(graphics_family, 2);
    queues(compute, 3);
    queues(optical, 1);
    s.asked = true;
    s.why = fg::State::unknown;
}

bool device_retry() {
    State& s = st();
    if (!s.asked) return false;
    s.asked = false, s.refused = true;
    return true;
}

fg::Caps caps() {
    State& s = st();
    fg::Caps c;
    if (!s.asked) c.state = s.why;
    else if (s.load == Load::starting) c.state = fg::State::starting;
    else c.state = (fg::State)s.state.load();
    if (c.state == fg::State::ok) {
        c.max_multiplier = s.most;
        c.models = 1u << fg::PresetB | 1u << fg::PresetA;   // (Streamline's options select recomposition or not: B or A)
        c.vsync = s.vsync;
    }
    return c;
}

void request() {
    State& s = st();
    if (!s.asked || s.load != Load::none || !dev.device) return;
    s.load = Load::starting;
    s.thread = std::thread([] { dlss_ngx_exclusive(load_runtime); });
}

int reported_model() {
    if (!st().evaluated) return -1;
    const int other = dlss_fg_override_model();
    return other >= 0 ? other : (int)fg::wanted_model();
}

bool wanted() { return st().load == Load::ok && opts.wonder_fg == fg::Dlss; }
bool routed() { return st().routed; }

void route(bool streamline) {
    State& s = st();
    if (streamline == s.routed || (streamline && s.load != Load::ok)) return;
    if (streamline) {
        s.create_swapchain = ::vkx::vkCreateSwapchainKHR, s.destroy_swapchain = ::vkx::vkDestroySwapchainKHR;
        s.swapchain_images = ::vkx::vkGetSwapchainImagesKHR, s.acquire = ::vkx::vkAcquireNextImageKHR;
        s.present = ::vkx::vkQueuePresentKHR, s.wait_idle = ::vkx::vkDeviceWaitIdle;
        s.create_surface = ::vkx::vkCreateWin32SurfaceKHR, s.destroy_surface = ::vkx::vkDestroySurfaceKHR;
        const auto device = [&](const char* name) { return s.gdpa(dev.device, name); };
        const auto instance = [&](const char* name) { return s.gipa(dev.instance, name); };
        auto create = (PFN_vkCreateSwapchainKHR)device("vkCreateSwapchainKHR");
        auto destroy = (PFN_vkDestroySwapchainKHR)device("vkDestroySwapchainKHR");
        auto images = (PFN_vkGetSwapchainImagesKHR)device("vkGetSwapchainImagesKHR");
        auto acquire = (PFN_vkAcquireNextImageKHR)device("vkAcquireNextImageKHR");
        auto present = (PFN_vkQueuePresentKHR)device("vkQueuePresentKHR");
        auto idle = (PFN_vkDeviceWaitIdle)device("vkDeviceWaitIdle");
        auto surface = (PFN_vkCreateWin32SurfaceKHR)instance("vkCreateWin32SurfaceKHR");
        auto unsurface = (PFN_vkDestroySurfaceKHR)instance("vkDestroySurfaceKHR");
        if (!create || !destroy || !images || !acquire || !present || !idle || !surface || !unsurface) {
            logf("vk: Wonder FG DLSS: Streamline lacks a swapchain function: off for this run");
            s.state = (int)fg::State::failed, s.load = Load::failed;
            return;
        }
        ::vkx::vkCreateSwapchainKHR = create, ::vkx::vkDestroySwapchainKHR = destroy;
        ::vkx::vkGetSwapchainImagesKHR = images, ::vkx::vkAcquireNextImageKHR = acquire;
        ::vkx::vkQueuePresentKHR = present, ::vkx::vkDeviceWaitIdle = idle;
        ::vkx::vkCreateWin32SurfaceKHR = surface, ::vkx::vkDestroySurfaceKHR = unsurface;
    } else {
        ::vkx::vkCreateSwapchainKHR = s.create_swapchain, ::vkx::vkDestroySwapchainKHR = s.destroy_swapchain;
        ::vkx::vkGetSwapchainImagesKHR = s.swapchain_images, ::vkx::vkAcquireNextImageKHR = s.acquire;
        ::vkx::vkQueuePresentKHR = s.present, ::vkx::vkDeviceWaitIdle = s.wait_idle;
        ::vkx::vkCreateWin32SurfaceKHR = s.create_surface, ::vkx::vkDestroySurfaceKHR = s.destroy_surface;
        s.reflex_mode = -1;
    }
    s.routed = streamline;
    s.options_set = false;
    s.token = nullptr;
    logf("vk: Wonder FG DLSS: the window's swapchain is %s", streamline ? "Streamline's" : "the driver's again");
}

bool reflex_routed() { return st().routed; }

void reflex_sleep(bool low_latency, bool boost) {
    State& s = st();
    if (!s.routed) return;
    // (frame generation needs low latency: forced while it runs, whatever the Reflex row says)
    const int mode = boost ? (int)sl::ReflexMode::eLowLatencyWithBoost : (int)sl::ReflexMode::eLowLatency;
    if (mode != s.reflex_mode) {
        sl::ReflexOptions o{};
        o.mode = (sl::ReflexMode)mode;
        o.useMarkersToOptimize = false;
        const sl::Result r = s.reflex_options(o);
        logf("vk: Wonder FG DLSS: Reflex %s through Streamline%s (%d)", boost ? "On + Boost" : "On",
             low_latency ? "" : ", needed by frame generation though the Reflex row is Off", (int)r);
        s.reflex_mode = mode;
    }
    s.token = nullptr;   // (a new game frame)
    if (sl::FrameToken* t = token()) {
        s.reflex(*t);
        s.pcl(sl::PCLMarker::eSimulationStart, *t);
    }
}

void marker(int nv_marker) {
    State& s = st();
    if (!s.routed || !s.token) return;
    // (VkLatencyMarkerNV: simulation start 0, end 1, render submit start 2, end 3, present start 4, end 5)
    static constexpr sl::PCLMarker of[] = {sl::PCLMarker::eSimulationStart,   sl::PCLMarker::eSimulationEnd,
                                           sl::PCLMarker::eRenderSubmitStart, sl::PCLMarker::eRenderSubmitEnd,
                                           sl::PCLMarker::ePresentStart,      sl::PCLMarker::ePresentEnd};
    if (nv_marker >= 0 && nv_marker < 6) s.pcl(of[nv_marker], *s.token);
}

void present(VkCommandBuffer cmd, const Present& p) {
    State& s = st();
    if (!s.routed || s.load != Load::ok) return;
    const fg::Frame* f = p.frame;
    const bool usable = f && f->use != fg::Use::off && p.layers && p.layers->ui && p.hudless;
    const fg::Caps c = caps();
    const int multiplier = fg::multiplier(opts.wonder_fg_multiplier, c);
    const bool recompose = fg::model(opts.wonder_fg_model, c) == fg::PresetB;
    sl::FrameToken* t = usable ? token() : nullptr;
    options(t != nullptr, multiplier, recompose);
    if (!t) return;
    const fg::Camera& cam = f->camera;
    sl::Constants k{};
    k.cameraViewToClip = rows(cam.view_to_clip);
    k.clipToCameraView = rows(cam.clip_to_view);
    static const float identity[16] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1};
    k.clipToLensClip = rows(identity);
    k.clipToPrevClip = rows(cam.to_prev);
    k.prevClipToClip = rows(cam.from_prev);
    k.jitterOffset = {f->jitter[0], f->jitter[1]};
    // (the motion is in render pixels towards the frame before, so content that moved left S pixels has +S)
    k.mvecScale = {1.0f / (float)f->render_width, 1.0f / (float)f->render_height};
    k.cameraPinholeOffset = {0.0f, 0.0f};
    k.cameraPos = {cam.pos[0], cam.pos[1], cam.pos[2]};
    k.cameraUp = {cam.up[0], cam.up[1], cam.up[2]};
    k.cameraRight = {cam.right[0], cam.right[1], cam.right[2]};
    k.cameraFwd = {cam.fwd[0], cam.fwd[1], cam.fwd[2]};
    k.cameraNear = cam.near_z, k.cameraFar = cam.far_z;
    k.cameraFOV = cam.fov_y, k.cameraAspectRatio = cam.aspect;
    k.motionVectorsInvalidValue = 3.402823466e38f;
    const auto flag = [](bool b) { return b ? sl::Boolean::eTrue : sl::Boolean::eFalse; };
    k.depthInverted = flag(cam.depth_inverted);
    k.cameraMotionIncluded = sl::Boolean::eTrue;
    k.motionVectors3D = sl::Boolean::eFalse;
    k.reset = flag(f->use == fg::Use::reset);
    k.orthographicProjection = flag(cam.ortho);
    k.motionVectorsDilated = sl::Boolean::eFalse;
    k.motionVectorsJittered = sl::Boolean::eFalse;
    if (const sl::Result r = s.set_constants(k, *t, kViewport); !worked(r)) {
        static int told;
        if (told++ < 4) logf("vk: Wonder FG DLSS: slSetConstants failed (%d)", (int)r);
        return;
    }
    sl::Resource depth = resource(f->depth, f->depth_view, VK_FORMAT_R32_SFLOAT, f->render_width, f->render_height);
    sl::Resource motion = resource(f->motion, f->motion_view, VK_FORMAT_R16G16_SFLOAT, f->render_width, f->render_height);
    sl::Resource hud = resource(p.hudless, p.hudless_view, p.hudless_format, p.width, p.height);
    sl::Resource ui = resource(p.layers->ui, p.layers->ui_view, p.layers->ui_format, p.width, p.height);
    const sl::Extent render{0, 0, f->render_width, f->render_height};
    const sl::Extent whole{0, 0, p.width, p.height};
    const sl::Extent content{(uint32_t)p.content.offset.y, (uint32_t)p.content.offset.x, p.content.extent.width,
                             p.content.extent.height};   // (top, left, width, height)
    const auto life = sl::ResourceLifecycle::eValidUntilPresent;
    const bool bars = p.content.extent.width != p.width || p.content.extent.height != p.height;
    const sl::ResourceTag tags[] = {{&depth, sl::kBufferTypeDepth, life, &render},
                                    {&motion, sl::kBufferTypeMotionVectors, life, &render},
                                    {&hud, sl::kBufferTypeHUDLessColor, life, &whole},
                                    {&ui, sl::kBufferTypeUIColorAndAlpha, life, &whole},
                                    {nullptr, sl::kBufferTypeBackbuffer, life, &content}};
    if (const sl::Result r = s.set_tag(*t, kViewport, tags, bars ? 5 : 4, cmd); !worked(r)) {
        static int told;
        if (told++ < 4) logf("vk: Wonder FG DLSS: slSetTagForFrame failed (%d)", (int)r);
    }
}

void presented() {
    State& s = st();
    if (!s.routed || s.load != Load::ok) return;
    s.token = nullptr;   // (presented: Streamline takes a frame's constants once, so the next present needs its own)
    if (!s.options_set) return;
    sl::DLSSGState state{};
    if (!worked(s.get_state(kViewport, state, nullptr))) return;
    const bool on = s.options.mode != sl::DLSSGMode::eOff;
    fg::streamline_presented((int)state.numFramesActuallyPresented);
    if ((uint32_t)state.status != s.status) {
        s.status = (uint32_t)state.status;
        if (s.status) logf("vk: Wonder FG DLSS: status %#x%s%s%s%s", s.status,
                           s.status & (uint32_t)sl::DLSSGStatus::eFailResolutionTooLow ? ", the window is too small" : "",
                           s.status & (uint32_t)sl::DLSSGStatus::eFailReflexNotDetectedAtRuntime ? ", Reflex not seen" : "",
                           s.status & (uint32_t)sl::DLSSGStatus::eFailHDRFormatNotSupported ? ", HDR format not supported" : "",
                           s.status & (uint32_t)sl::DLSSGStatus::eFailCommonConstantsInvalid ? ", constants invalid" : "");
    }
    if (on) s.rendered++, s.shown += state.numFramesActuallyPresented;
    else s.rendered = s.shown = 0;
    if (on && !s.status && state.numFramesActuallyPresented > 1) {
        fg::made(fg::Dlss, (int)state.numFramesActuallyPresented);
        if (!s.told && s.shown > s.rendered) {   // (only once it evaluated: more shown than rendered)
            s.told = true, s.evaluated = true;
            logf("vk: Wonder FG DLSS: %ux preset %c evaluated", s.options.numFramesToGenerate + 1,
                 s.options.enableUserInterfaceRecomposition == sl::Boolean::eTrue ? 'B' : 'A');
        }
    }
}

void off() {
    State& s = st();
    if (s.load == Load::ok && s.options_set && s.options.mode != sl::DLSSGMode::eOff) options(false, 2, true);
}

void close() {
    State& s = st();
    if (s.thread.joinable()) s.thread.join();
    if (s.load == Load::ok) off(), s.shutdown();
    s.load = Load::none, s.asked = false;
}

}   // namespace mkwvk::slfg

#else   // (no Streamline in this build, or not Windows)

namespace mkwvk::slfg {
void device_prepare(VkPhysicalDevice, uint32_t, const std::vector<VkExtensionProperties>&, std::vector<const char*>&,
                    const std::function<void(uint32_t, uint32_t)>&, void**&) {}
bool device_retry() { return false; }
wonder_fg::Caps caps() {
    wonder_fg::Caps c;
    c.state = wonder_fg::State::not_built;
    return c;
}
void request() {}
int reported_model() { return -1; }
bool wanted() { return false; }
bool routed() { return false; }
void route(bool) {}
bool reflex_routed() { return false; }
void reflex_sleep(bool, bool) {}
void marker(int) {}
void present(VkCommandBuffer, const Present&) {}
void presented() {}
void off() {}
void close() {}
}   // namespace mkwvk::slfg

#endif
