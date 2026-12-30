// vk_ffx_fg.h: AMD's ML frame generation through the FidelityFX API DLL. Only AMD's signed file is loaded. Only a machine-
// learning provider (4.x) is used: AMD's older analytic one does what the in-tree FSR 3.1 already does.
#include "vk_ffx_fg.h"

#ifdef MKWVK_FFX_PROBE   // (tools' headless probe: it gives the device, the log and the game folder itself)
#include "ffx_probe_host.h"
#else
#include "vk_internal.h"
#ifdef _WIN32
#include "vk_paths.h"    // (game_dir_path)
#endif
#endif

#ifndef _WIN32

namespace mkwvk::ffx_fg {
wonder_fg::Caps caps() {
    wonder_fg::Caps c;
    c.state = wonder_fg::State::not_built;
    return c;
}
void prepare() {}
bool dispatch(const Inputs&, const char** why) {
    if (why) *why = "AMD's ML frame generation is Windows only";
    return false;
}
void release() {}
}   // namespace mkwvk::ffx_fg

#else

#include <softpub.h>
#include <wincrypt.h>
#include <wintrust.h>

#include "../../third_party/fidelityfx/api/include/vk/ffx_api_vk.h"
#include "../../third_party/fidelityfx/framegeneration/include/ffx_framegeneration.h"

#include <atomic>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <memory>
#include <string>
#include <thread>
#include <utility>
#include <vector>

namespace mkwvk::ffx_fg {
namespace {

constexpr wchar_t kDll[] = L"amd_fidelityfx_framegeneration_vk.dll";
constexpr int kRetireCalls = 16;   // (dispatches after which a replaced context's frames are done: far past frames in flight)

struct Library {
    HMODULE module = nullptr;
    PfnFfxCreateContext create = nullptr;
    PfnFfxDestroyContext destroy = nullptr;
    PfnFfxConfigure configure = nullptr;
    PfnFfxQuery query = nullptr;
    PfnFfxDispatch dispatch = nullptr;
    VkDeviceContext device{};
    uint64_t version_id = 0;
};
Library g_lib;
// (the answer: the version's text is written before the state is published)
std::atomic<int> g_state{(int)wonder_fg::State::unknown};
char g_version[24];

void publish(wonder_fg::State state) { g_state.store((int)state, std::memory_order_release); }

/// Whether the file at path carries a valid signature of AMD's. file is held open by the caller, against a swap
bool signed_by_amd(const wchar_t* path, HANDLE file) {
    const HMODULE trust = LoadLibraryExW(L"wintrust.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
    const HMODULE crypt = LoadLibraryExW(L"crypt32.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!trust || !crypt) return false;
    const auto verify = (decltype(&WinVerifyTrust))GetProcAddress(trust, "WinVerifyTrust");
    const auto from_state = (decltype(&WTHelperProvDataFromStateData))GetProcAddress(trust, "WTHelperProvDataFromStateData");
    const auto signer_of = (decltype(&WTHelperGetProvSignerFromChain))GetProcAddress(trust, "WTHelperGetProvSignerFromChain");
    const auto name_of = (decltype(&CertGetNameStringW))GetProcAddress(crypt, "CertGetNameStringW");
    if (!verify || !from_state || !signer_of || !name_of) return false;
    WINTRUST_FILE_INFO info{};
    info.cbStruct = sizeof info;
    info.pcwszFilePath = path;
    info.hFile = file;
    WINTRUST_DATA data{};
    data.cbStruct = sizeof data;
    data.dwUIChoice = WTD_UI_NONE;
    data.fdwRevocationChecks = WTD_REVOKE_NONE;
    data.dwUnionChoice = WTD_CHOICE_FILE;
    data.pFile = &info;
    data.dwStateAction = WTD_STATEACTION_VERIFY;
    data.dwProvFlags = WTD_CACHE_ONLY_URL_RETRIEVAL;   // (no network: a game start must not wait on it)
    GUID action = WINTRUST_ACTION_GENERIC_VERIFY_V2;
    bool ok = verify((HWND)INVALID_HANDLE_VALUE, &action, &data) == ERROR_SUCCESS;
    if (ok) {
        ok = false;
        CRYPT_PROVIDER_DATA* prov = from_state(data.hWVTStateData);
        CRYPT_PROVIDER_SGNR* signer = prov ? signer_of(prov, 0, FALSE, 0) : nullptr;
        if (signer && signer->csCertChain && signer->pasCertChain) {
            wchar_t name[256] = {};
            name_of(signer->pasCertChain[0].pCert, CERT_NAME_SIMPLE_DISPLAY_TYPE, 0, nullptr, name, 255);
            ok = wcsstr(name, L"Advanced Micro Devices") != nullptr;
        }
    }
    data.dwStateAction = WTD_STATEACTION_CLOSE;
    verify((HWND)INVALID_HANDLE_VALUE, &action, &data);
    return ok;
}

void ffx_message(uint32_t type, const wchar_t* message) {
    char text[512] = {};
    WideCharToMultiByte(CP_UTF8, 0, message ? message : L"", -1, text, sizeof text - 1, nullptr, nullptr);
    logf("vk: AMD frame generation: %s: %s", type == FFX_API_MESSAGE_TYPE_ERROR ? "error" : "warning", text);
}

/// The library, verified and asked which ML generation this device has
wonder_fg::State load() {
    const std::filesystem::path path = game_dir_path() / "ngx" / "fsr" / kDll;
    const HANDLE file = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    if (file == INVALID_HANDLE_VALUE) return wonder_fg::State::no_runtime;
    const bool amd = signed_by_amd(path.c_str(), file);
    if (amd) g_lib.module = LoadLibraryExW(path.c_str(), nullptr, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    CloseHandle(file);
    if (!amd) {
        logf("vk: AMD frame generation: the DLL in ngx/fsr is not AMD's signed file: not loaded");
        return wonder_fg::State::bad_runtime;
    }
    if (!g_lib.module) {
        logf("vk: AMD frame generation: the DLL did not load (Windows error %lu)", (unsigned long)GetLastError());
        return wonder_fg::State::failed;
    }
    g_lib.create = (PfnFfxCreateContext)GetProcAddress(g_lib.module, "ffxCreateContext");
    g_lib.destroy = (PfnFfxDestroyContext)GetProcAddress(g_lib.module, "ffxDestroyContext");
    g_lib.configure = (PfnFfxConfigure)GetProcAddress(g_lib.module, "ffxConfigure");
    g_lib.query = (PfnFfxQuery)GetProcAddress(g_lib.module, "ffxQuery");
    g_lib.dispatch = (PfnFfxDispatch)GetProcAddress(g_lib.module, "ffxDispatch");
    if (!g_lib.create || !g_lib.destroy || !g_lib.configure || !g_lib.query || !g_lib.dispatch) {
        logf("vk: AMD frame generation: the DLL lacks the FSR API's entry points");
        return wonder_fg::State::bad_runtime;
    }
    g_lib.device = VkDeviceContext{dev.device, dev.physical, vkGetDeviceProcAddr};

    ffxConfigureDescGlobalDebug debug{};
    debug.header.type = FFX_API_CONFIGURE_DESC_TYPE_GLOBALDEBUG;
    debug.effectId = FFX_API_EFFECT_ID_FRAMEGENERATION;
    debug.fpMessage = ffx_message;
    debug.debugLevel = FFX_API_CONFIGURE_GLOBALDEBUG_LEVEL_WARNINGS;
    g_lib.configure(nullptr, &debug.header);

    ffxQueryDescGetVersions versions{};
    versions.header.type = FFX_API_QUERY_DESC_TYPE_GET_VERSIONS;
    versions.createDescType = FFX_API_CREATE_CONTEXT_DESC_TYPE_FRAMEGENERATION;
    versions.device = &g_lib.device;
    uint64_t count = 0;
    versions.outputCount = &count;
    if (g_lib.query(nullptr, &versions.header) != FFX_API_RETURN_OK || !count || count > 64) {
        logf("vk: AMD frame generation: AMD's library lists no generation for this GPU");
        return wonder_fg::State::no_gpu;
    }
    std::vector<uint64_t> ids(count);
    std::vector<const char*> names(count);
    versions.versionIds = ids.data();
    versions.versionNames = names.data();
    if (g_lib.query(nullptr, &versions.header) != FFX_API_RETURN_OK) return wonder_fg::State::failed;
    std::string listed;
    unsigned best[3] = {0, 0, 0};
    for (uint64_t i = 0; i < count && i < ids.size(); i++) {
        const char* name = names[i] ? names[i] : "";
        listed += (listed.empty() ? "" : ", ") + std::string(name);
        unsigned v[3] = {0, 0, 0};
        sscanf(name, "%u.%u.%u", &v[0], &v[1], &v[2]);
#ifdef MKWVK_FFX_PROBE
        const bool wanted = v[0] >= probe_lowest_major;   // (the probe may take the analytic one, to prove the calls)
#else
        const bool wanted = v[0] >= 4;
#endif
        if (wanted && (!g_lib.version_id || v[0] > best[0] || (v[0] == best[0] && (v[1] > best[1] || (v[1] == best[1] && v[2] > best[2]))))) {
            std::memcpy(best, v, sizeof best);
            g_lib.version_id = ids[i];
        }
    }
    if (!g_lib.version_id) {
        logf("vk: AMD frame generation: no ML generation for this GPU (AMD's library has: %s)", listed.c_str());
        return wonder_fg::State::no_gpu;
    }
    snprintf(g_version, sizeof g_version, "%u.%u.%u", best[0], best[1], best[2]);
    logf("vk: AMD frame generation: AMD's library has %s; %s is this device's", listed.c_str(), g_version);
    return wonder_fg::State::ok;
}

// ---- contexts ----

struct Key {
    uint32_t display_width = 0, display_height = 0, render_width = 0, render_height = 0, flags = 0;
    VkFormat present = VK_FORMAT_UNDEFINED, hudless = VK_FORMAT_UNDEFINED;
    bool operator==(const Key& o) const {
        return display_width == o.display_width && display_height == o.display_height && render_width <= o.render_width &&
               render_height <= o.render_height && flags == o.flags && present == o.present && hudless == o.hudless;
    }
};
struct Context {
    Key key;
    ffxContext ffx = nullptr;
    // (AMD's API keeps pointers into the descriptions until the context is destroyed)
    ffxCreateContextDescFrameGeneration create{};
    ffxCreateBackendVKDesc backend{};
    ffxCreateContextDescFrameGenerationVersion api{};
    ffxCreateContextDescFrameGenerationHudless hudless{};
    ffxOverrideVersion version{};
    std::atomic<int> ready{0};   // 0 being made, 1 made, -1 failed
    uint64_t retired_at = 0;
};
// (the recording thread's)
Context* g_current = nullptr;
std::vector<Context*> g_retired;
uint64_t g_calls = 0;

void make(Context* c) {
    const ffxReturnCode_t r = g_lib.create(&c->ffx, &c->create.header, nullptr);
    if (r != FFX_API_RETURN_OK) {
        logf("vk: AMD frame generation %s: no context for %ux%u (AMD's error %u)", g_version, c->key.display_width,
             c->key.display_height, (unsigned)r);
        publish(wonder_fg::State::failed);
    } else
        logf("vk: AMD frame generation %s: context for %ux%u made", g_version, c->key.display_width, c->key.display_height);
    c->ready.store(r == FFX_API_RETURN_OK ? 1 : -1, std::memory_order_release);
}

Context* start(const Key& key) {
    auto* c = new Context;
    c->key = key;
    c->create.header.type = FFX_API_CREATE_CONTEXT_DESC_TYPE_FRAMEGENERATION;
    c->create.flags = key.flags;
    c->create.displaySize = {key.display_width, key.display_height};
    c->create.maxRenderSize = {key.render_width, key.render_height};
    c->create.backBufferFormat = ffxApiGetSurfaceFormatVK(key.present);
    c->backend.header.type = FFX_API_CREATE_CONTEXT_DESC_TYPE_BACKEND_VK;
    c->backend.deviceContext = g_lib.device;
    c->api.header.type = FFX_API_CREATE_CONTEXT_DESC_TYPE_FRAMEGENERATION_VERSION;
    c->api.version = FFX_FRAMEGENERATION_VERSION;
    c->version.header.type = FFX_API_DESC_TYPE_OVERRIDE_VERSION;
    c->version.versionId = g_lib.version_id;
    c->create.header.pNext = &c->backend.header;
    c->backend.header.pNext = &c->api.header;
    c->api.header.pNext = &c->version.header;
    if (key.hudless != key.present) {
        c->hudless.header.type = FFX_API_CREATE_CONTEXT_DESC_TYPE_FRAMEGENERATION_HUDLESS;
        c->hudless.hudlessBackBufferFormat = ffxApiGetSurfaceFormatVK(key.hudless);
        c->version.header.pNext = &c->hudless.header;
    }
    std::thread(make, c).detach();
    return c;
}

void destroy(Context* c) {
    while (!c->ready.load(std::memory_order_acquire)) Sleep(1);
    if (c->ready.load(std::memory_order_acquire) == 1) g_lib.destroy(&c->ffx, nullptr);
    delete c;
}

bool resource_state(VkImageLayout layout, uint32_t& state) {
    switch (layout) {
    case VK_IMAGE_LAYOUT_GENERAL: state = FFX_API_RESOURCE_STATE_UNORDERED_ACCESS; return true;
    case VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL: state = FFX_API_RESOURCE_STATE_COMPUTE_READ; return true;
    case VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL: state = FFX_API_RESOURCE_STATE_COPY_SRC; return true;
    case VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL: state = FFX_API_RESOURCE_STATE_COPY_DEST; return true;
    default: return false;
    }
}
bool resource(const Image& image, FfxApiResource& out) {
    uint32_t state = 0;
    if (!image.image || !image.width || !image.height || !resource_state(image.layout, state)) return false;
    VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ci.imageType = VK_IMAGE_TYPE_2D;
    ci.format = image.format;
    ci.extent = {image.width, image.height, 1};
    ci.mipLevels = 1;
    ci.arrayLayers = 1;
    ci.usage = image.usage;
    const FfxApiResourceDescription d = ffxApiGetImageResourceDescriptionVK(image.image, ci, 0);
    if (d.format == FFX_API_SURFACE_FORMAT_UNKNOWN) return false;
    out = ffxApiGetResourceVK((void*)image.image, d, state);
    return true;
}

}   // namespace

wonder_fg::Caps caps() {
    wonder_fg::Caps c;
    c.state = (wonder_fg::State)g_state.load(std::memory_order_acquire);
    if (c.state == wonder_fg::State::ok) {
        c.max_multiplier = 2;
        c.ml = true;
        std::memcpy(c.version, g_version, sizeof c.version);
    }
    return c;
}

void prepare() {
    int expected = (int)wonder_fg::State::unknown;
    if (!g_state.compare_exchange_strong(expected, (int)wonder_fg::State::starting)) return;
    std::thread([] { publish(load()); }).detach();
}

bool dispatch(const Inputs& in, const char** why) {
    const auto no = [why](const char* reason) {
        if (why) *why = reason;
        return false;
    };
    prepare();
    switch ((wonder_fg::State)g_state.load(std::memory_order_acquire)) {
    case wonder_fg::State::ok: break;
    case wonder_fg::State::starting: return no("AMD's library is being loaded");
    case wonder_fg::State::failed: return no("AMD's frame generation failed to start");
    default: return no("AMD's ML frame generation is not available");
    }
    if (!in.cmd || !in.display_width || !in.display_height || !in.render_width || !in.render_height) return no("no command buffer or size");
    FfxApiResource hudless{}, present{}, depth{}, motion{}, output{};
    if (!resource(in.hudless, hudless) || !resource(in.present, present) || !resource(in.depth, depth) ||
        !resource(in.motion, motion) || !resource(in.output, output))
        return no("an input is missing, or in a layout or format AMD's backend does not take");

    g_calls++;
    Key key;
    key.display_width = in.display_width, key.display_height = in.display_height;
    key.render_width = std::max(in.render_width, in.display_width);
    key.render_height = std::max(in.render_height, in.display_height);
    key.flags = (in.hdr ? FFX_FRAMEGENERATION_ENABLE_HIGH_DYNAMIC_RANGE : 0) |
                (in.depth_inverted ? FFX_FRAMEGENERATION_ENABLE_DEPTH_INVERTED : 0) |
                (in.depth_infinite ? FFX_FRAMEGENERATION_ENABLE_DEPTH_INFINITE : 0) |
                (in.motion_jittered ? FFX_FRAMEGENERATION_ENABLE_MOTION_VECTORS_JITTER_CANCELLATION : 0);
    key.present = in.present.format, key.hudless = in.hudless.format;
    for (size_t i = 0; i < g_retired.size();) {
        Context* old = g_retired[i];
        if (g_calls - old->retired_at > kRetireCalls && old->ready.load(std::memory_order_acquire)) {
            destroy(old);
            g_retired.erase(g_retired.begin() + (std::ptrdiff_t)i);
        } else
            i++;
    }
    if (g_current && !(key == g_current->key)) {   // (another size or format)
        g_current->retired_at = g_calls;
        g_retired.push_back(g_current);
        g_current = nullptr;
    }
    if (!g_current) g_current = start(key);
    Context& c = *g_current;
    if (c.ready.load(std::memory_order_acquire) != 1) return no("AMD's context is being made");

    ffxConfigureDescFrameGeneration config{};
    config.header.type = FFX_API_CONFIGURE_DESC_TYPE_FRAMEGENERATION;
    config.frameGenerationEnabled = true;
    config.HUDLessColor = hudless;
    config.flags = FFX_FRAMEGENERATION_FLAG_NO_SWAPCHAIN_CONTEXT_NOTIFY;   // (the pictures are presented by the renderer)
    config.generationRect = {0, 0, (int32_t)in.display_width, (int32_t)in.display_height};
    config.frameID = in.frame_id;
    ffxReturnCode_t r = g_lib.configure(&c.ffx, &config.header);
    if (r != FFX_API_RETURN_OK) return no("AMD's configure failed");

    ffxDispatchDescFrameGenerationPrepareV2 prep{};
    prep.header.type = FFX_API_DISPATCH_DESC_TYPE_FRAMEGENERATION_PREPARE_V2;
    prep.frameID = in.frame_id;
    prep.commandList = in.cmd;
    prep.renderSize = {in.render_width, in.render_height};
    prep.jitterOffset = {in.jitter_x, in.jitter_y};
    prep.motionVectorScale = {in.motion_scale_x, in.motion_scale_y};
    prep.frameTimeDelta = in.frame_ms;
    prep.reset = in.reset;
    prep.cameraNear = in.camera_near;
    prep.cameraFar = in.camera_far;
    prep.cameraFovAngleVertical = in.fov_y;
    prep.viewSpaceToMetersFactor = 1.f;
    prep.depth = depth;
    prep.motionVectors = motion;
    std::memcpy(prep.cameraPosition, in.camera_position, sizeof prep.cameraPosition);
    std::memcpy(prep.cameraUp, in.camera_up, sizeof prep.cameraUp);
    std::memcpy(prep.cameraRight, in.camera_right, sizeof prep.cameraRight);
    std::memcpy(prep.cameraForward, in.camera_forward, sizeof prep.cameraForward);
    r = g_lib.dispatch(&c.ffx, &prep.header);
    if (r != FFX_API_RETURN_OK) return no("AMD's preparation failed");

    ffxDispatchDescFrameGeneration gen{};
    gen.header.type = FFX_API_DISPATCH_DESC_TYPE_FRAMEGENERATION;
    gen.commandList = in.cmd;
    gen.presentColor = present;
    gen.outputs[0] = output;
    gen.numGeneratedFrames = 1;
    gen.reset = in.reset;
    gen.backbufferTransferFunction = in.hdr ? FFX_API_BACKBUFFER_TRANSFER_FUNCTION_PQ : FFX_API_BACKBUFFER_TRANSFER_FUNCTION_SRGB;
    gen.minMaxLuminance[0] = in.min_nits;
    gen.minMaxLuminance[1] = in.max_nits;
    gen.generationRect = {0, 0, (int32_t)in.display_width, (int32_t)in.display_height};
    gen.frameID = in.frame_id;
    r = g_lib.dispatch(&c.ffx, &gen.header);
    if (r != FFX_API_RETURN_OK) return no("AMD's generation failed");
    if (why) *why = nullptr;
    return true;
}

void release() {
    if (g_current) g_retired.push_back(g_current);
    g_current = nullptr;
    for (Context* c : g_retired) destroy(c);
    g_retired.clear();
}

}   // namespace mkwvk::ffx_fg

#endif   // _WIN32
