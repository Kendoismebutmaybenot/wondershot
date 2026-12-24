// (longshot #4303) tests/test_vrs.py: which draws shade at 2x2 pixels (gpu/vk/vrs.h)
#include "../gpu/vk/vrs.h"

#include <cstdio>
#include <cstdlib>
#include <initializer_list>

static int failures = 0;
static void expect(bool ok, const char* what) {
    if (!ok) std::printf("FAIL: %s\n", what), failures++;
}

int main() {
    expect(vrs::wanted("1"), "RX_VK_VRS=1");
    for (const char* off : {(const char*)nullptr, "", "0", "off", "2", "yes"}) expect(!vrs::wanted(off), "off by default");
    const VkFormat hdr = VK_FORMAT_B10G11R11_UFLOAT_PACK32, d24 = VK_FORMAT_D24_UNORM_S8_UINT;
    const auto coarse = [](VkExtent2D e) { return e.width == 2 && e.height == 2; };
    const auto full = [](VkExtent2D e) { return e.width == 1 && e.height == 1; };
    expect(coarse(vrs::rate(true, true, hdr, d24, 1920, 1080)) && coarse(vrs::rate(true, true, hdr, d24, 640, 360)), "the scene");
    expect(full(vrs::rate(false, false, hdr, d24, 1920, 1080)), "no depth: a post pass or the HUD");
    expect(full(vrs::rate(true, false, hdr, d24, 1920, 1080)), "no depth test");
    expect(full(vrs::rate(true, true, VK_FORMAT_R8G8B8A8_UNORM, d24, 1920, 1080)), "a target after the tone map");
    expect(full(vrs::rate(true, true, hdr, VK_FORMAT_D32_SFLOAT, 1920, 1080)), "another depth (a shadow map)");
    expect(full(vrs::rate(true, true, hdr, d24, 256, 256)), "a small picture for the HUD");
    if (failures) return EXIT_FAILURE;
    std::printf("vrs: all checks passed\n");
}
