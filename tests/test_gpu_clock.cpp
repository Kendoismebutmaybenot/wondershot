// gpu_clock (gpu/vk/gpu_clock.h): when the renderer holds amdgpu's stable power state. tests/test_gpu_clock.py
#include "../gpu/vk/gpu_clock.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <initializer_list>

// (the numbers vk_gpu_clock.cpp writes out, as the kernel's header has them, where the system has that header)
#if defined(__linux__) && __has_include(<drm/amdgpu_drm.h>)
#include <drm/amdgpu_drm.h>
#ifndef AMDGPU_CTX_OP_SET_STABLE_PSTATE
// (the stable power states came with Linux 5.18's amdgpu_drm.h; an older header, such as Ubuntu 22.04's linux-libc-dev 5.15,
// has the context ioctl without them. Their values as the kernel's include/uapi/drm/amdgpu_drm.h gives them; the rest of
// the ioctl is still checked against this header below)
#define AMDGPU_CTX_OP_SET_STABLE_PSTATE 6
#define AMDGPU_CTX_STABLE_PSTATE_NONE 0
#define AMDGPU_CTX_STABLE_PSTATE_STANDARD 1
#define AMDGPU_CTX_STABLE_PSTATE_PEAK 4
#define AMDGPU_HEADER_WITHOUT_PSTATE 1
#endif
static_assert(gpu_clock::NONE == AMDGPU_CTX_STABLE_PSTATE_NONE && gpu_clock::STANDARD == AMDGPU_CTX_STABLE_PSTATE_STANDARD &&
                  gpu_clock::PEAK == AMDGPU_CTX_STABLE_PSTATE_PEAK,
              "gpu_clock's states are amdgpu's");
static_assert(AMDGPU_CTX_OP_ALLOC_CTX == 1 && AMDGPU_CTX_OP_SET_STABLE_PSTATE == 6, "vk_gpu_clock.cpp's ops");
static_assert(DRM_COMMAND_BASE == 0x40 && DRM_AMDGPU_CTX == 0x02 && DRM_IOCTL_BASE == 'd', "vk_gpu_clock.cpp's ioctl number");
static_assert(sizeof(union drm_amdgpu_ctx) == 16, "vk_gpu_clock.cpp's Ctx");
#define HAVE_AMDGPU_HEADER 1
#endif

static int failures = 0;
static void expect(bool ok, const char* what) {
    if (!ok) {
        std::printf("FAIL: %s\n", what);
        failures++;
    }
}

int main() {
    using namespace gpu_clock;
    const char* lcd = "AMD Custom GPU 0405 (RADV VANGOGH)";
    const char* oled = "AMD Custom GPU 0932 (RADV VANGOGH)";
    // (the lock: the Deck's own APU as the integrated GPU, on firmware that names no other computer)
    expect(measured_deck(true, false, lcd) && measured_deck(true, false, oled), "both Decks");
    expect(!measured_deck(false, false, lcd), "a Deck APU's name on a GPU that is not integrated");
    expect(!measured_deck(true, true, lcd), "a Deck APU on another computer's firmware");
    const char* others[] = {"AMD Ryzen Z1 Extreme (RADV PHOENIX)", "AMD Radeon 780M (RADV PHOENIX)",   // (ROG Ally, Legion Go)
                            "AMD Ryzen Z2 Go (RADV REMBRANDT)", "AMD Radeon RX 7900 XTX (RADV NAVI31)",
                            "NVIDIA GeForce RTX 4080", nullptr};
    for (const char* name : others) expect(!measured_deck(true, false, name), "another machine is not a Deck");

    expect(setting_word(1) == nullptr, "Balanced, the default: an unset switch");
    expect(!strcmp(setting_word(0), "0"), "System managed: the switch's 0");
    expect(!strcmp(setting_word(2), "maximum"), "Maximum");
    expect(setting_word(7) == nullptr && setting_word(-1) == nullptr, "a value the file should not hold: the default");

    Facts deck;
    deck.amd = true, deck.deck = true, deck.level = "auto";
    deck.env = setting_word(1);
    expect(looked_at(deck) && choose(deck).pstate == PEAK, "Balanced on a Deck: the peak, as before the row");
    deck.env = setting_word(0);
    expect(!looked_at(deck) && choose(deck).pstate == NONE, "System managed: nothing read, nothing asked");
    deck.env = setting_word(2);
    expect(looked_at(deck) && choose(deck).pstate == PEAK, "Maximum's fallback: the peak");
    for (int row : {1, 2})
        for (const char* level : {"manual", "high", "low", "profile_standard", "profile_peak"}) {
            deck.env = setting_word(row), deck.level = level;
            expect(choose(deck).pstate == NONE, "a level someone chose stays");
        }
    deck.env = nullptr, deck.level = nullptr;
    expect(choose(deck).pstate == NONE, "a level that cannot be read: left alone");

    // (the switch over the row, on a Deck)
    deck.level = "auto";
    for (const char* e : {"", "0", "off"}) {
        deck.env = e;
        expect(!looked_at(deck) && choose(deck).pstate == NONE, "RX_VK_GPU_CLOCK=0 or off");
    }
    deck.env = "1";
    expect(choose(deck).pstate == PEAK, "RX_VK_GPU_CLOCK=1");
    deck.env = "yes";
    expect(choose(deck).pstate == NONE, "a value it does not know");
    deck.env = "standard", deck.level = "manual";
    expect(choose(deck).pstate == STANDARD, "asked by name: whatever the level");
    deck.env = "peak";
    expect(choose(deck).pstate == PEAK, "asked by name: whatever the level");

    // (the lock: nothing anywhere else, whatever the row or the switch says)
    Facts handheld;
    handheld.amd = true, handheld.level = "auto";
    for (const char* e : {(const char*)nullptr, "0", "1", "peak", "standard", "maximum"}) {
        handheld.env = e;
        expect(!looked_at(handheld) && choose(handheld).pstate == NONE, "another AMD handheld: never");
    }
    Facts nvidia;
    nvidia.level = "auto", nvidia.env = "peak";
    expect(choose(nvidia).pstate == NONE && !looked_at(nvidia), "not AMD: nothing, even asked");

    // (the firmware's names, read from a folder of the test's own)
    const auto firmware = [](const char* vendor, const char* board, const char* product) {
        const char* names[] = {"sys_vendor", "board_vendor", "product_name"};
        const char* texts[] = {vendor, board, product};
        for (int i = 0; i < 3; ++i) {
            std::remove(names[i]);
            if (!texts[i]) continue;
            FILE* f = std::fopen(names[i], "w");
            std::fputs(texts[i], f);
            std::fclose(f);
        }
        return firmware_names_other(".");
    };
    expect(!firmware("Valve\n", "Valve\n", "Jupiter\n") && !firmware("Valve\n", "Valve\n", "Galileo\n"), "a Deck's firmware");
    expect(!firmware(nullptr, nullptr, nullptr), "no firmware names: nothing contradicts the GPU");
    expect(firmware("LENOVO\n", "LENOVO\n", "83E1\n"), "a Legion Go's firmware");
    expect(firmware("ASUSTeK COMPUTER INC.\n", nullptr, "ROG Ally RC71L\n"), "a ROG Ally's firmware");
    expect(firmware("LENOVO\n", "Valve\n", "Jupiter\n"), "one vendor that says otherwise");
    expect(firmware("Valve\n", "Valve\n", "Jupiter X300\n"), "another product");

    expect(!strcmp(name(PEAK), "peak") && !strcmp(name(STANDARD), "standard"), "the names for the log");

    if (failures) return EXIT_FAILURE;
#if defined(HAVE_AMDGPU_HEADER) && defined(AMDGPU_HEADER_WITHOUT_PSTATE)
    std::printf("gpu clock: all checks passed (the ioctl's numbers checked against <drm/amdgpu_drm.h>, which is from before "
                "Linux 5.18: the stable power states' numbers are the kernel's, written here)\n");
#elif defined(HAVE_AMDGPU_HEADER)
    std::printf("gpu clock: all checks passed (the ioctl's numbers checked against <drm/amdgpu_drm.h>)\n");
#else
    std::printf("gpu clock: all checks passed (no <drm/amdgpu_drm.h> here: the ioctl's numbers not checked)\n");
#endif
    return EXIT_SUCCESS;
}
