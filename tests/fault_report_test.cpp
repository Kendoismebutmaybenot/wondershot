// A lost device's VK_EXT_device_fault report (vk_draw.cpp device_fault_report, cut by tests/test_fault_report.py) against a
// stand-in driver (Longshot #3972). A driver with vendor binary data answers the second query VK_INCOMPLETE (the report asks
// for none of that data): its fault description, addresses and vendor lines are said all the same. A query that fails is said
// with its result, never dropped without a line. Only the entries the driver wrote are said, a report answered VK_INCOMPLETE
// says it is partial, and a description that fills its array is read no further.
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>
#include <algorithm>
#include <cstdarg>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>
static std::vector<std::string> logs;
static void logf(const char* format, ...) {
    char line[1024];
    va_list a;
    va_start(a, format);
    std::vsnprintf(line, sizeof line, format, a);
    va_end(a);
    logs.emplace_back(line);
}
struct { VkDevice device = reinterpret_cast<VkDevice>(uintptr_t{1}); bool device_fault = true; } dev;
static VkResult second_gives = VK_SUCCESS, first_gives = VK_SUCCESS;
static uint32_t binary_size = 0, addresses_counted = 1, addresses_written = 1, vendors_counted = 1, vendors_written = 1;
static bool full_descriptions = false;   // (all 256 bytes used, no NUL: the struct's next bytes follow it)
static bool binary_asked = false;        // (the second query was given room for vendor binary data)
static VKAPI_ATTR VkResult VKAPI_CALL fault_info(VkDevice, VkDeviceFaultCountsEXT* counts, VkDeviceFaultInfoEXT* info) {
    if (!info) {
        counts->addressInfoCount = addresses_counted, counts->vendorInfoCount = vendors_counted;
        counts->vendorBinarySize = binary_size;
        return first_gives;
    }
    binary_asked = counts->vendorBinarySize != 0 || info->pVendorBinaryData != nullptr;
    std::snprintf(info->description, sizeof info->description, "%s", "page fault in a fragment shader");
    // (a driver writes at most the counts it is given, and sets them to what it wrote)
    counts->addressInfoCount = std::min(counts->addressInfoCount, addresses_written);
    for (uint32_t i = 0; i < counts->addressInfoCount; i++)
        info->pAddressInfos[i] = {VK_DEVICE_FAULT_ADDRESS_TYPE_READ_INVALID_EXT, 0x7f3a00010000ull + i * 0x1000, 0xfff};
    counts->vendorInfoCount = std::min(counts->vendorInfoCount, vendors_written);
    for (uint32_t i = 0; i < counts->vendorInfoCount; i++) {
        std::snprintf(info->pVendorInfos[i].description, sizeof info->pVendorInfos[i].description, "%s", "MMU fault");
        info->pVendorInfos[i].vendorFaultCode = 0x1f + i, info->pVendorInfos[i].vendorFaultData = 0x2;
    }
    if (full_descriptions) {
        std::memset(info->description, 'd', sizeof info->description);
        // (the bytes after the description are pAddressInfos': the report reads its own copy of that pointer, never this one)
        static_assert(offsetof(VkDeviceFaultInfoEXT, pAddressInfos) ==
                      offsetof(VkDeviceFaultInfoEXT, description) + sizeof info->description);
        info->pAddressInfos = reinterpret_cast<VkDeviceFaultAddressInfoEXT*>(~uintptr_t{0} / 0xff * 'x');
        if (counts->vendorInfoCount) std::memset(info->pVendorInfos[0].description, 'v', sizeof info->pVendorInfos[0].description);
    }
    return second_gives;
}
static PFN_vkGetDeviceFaultInfoEXT vkGetDeviceFaultInfoEXT = fault_info;
#include "fault_report.inc"

static int failures = 0;
static void expect(bool ok, const char* what) {
    if (!ok) {
        std::printf("FAIL: %s\n", what), failures++;
        for (const auto& l : logs) std::printf("  log: %s\n", l.c_str());
    }
}
static bool said(const std::string& s) {
    for (const auto& l : logs) if (l.find(s) != std::string::npos) return true;
    return false;
}
static int lines_with(const char* s) {
    int n = 0;
    for (const auto& l : logs) n += l.find(s) != std::string::npos;
    return n;
}
static void run(VkResult first, VkResult second, uint32_t binary, uint32_t counted = 1, uint32_t written = 1,
                bool full = false, uint32_t vendors = 1, uint32_t vendors_wrote = 1) {
    logs.clear(), first_gives = first, second_gives = second, binary_size = binary, binary_asked = false;
    addresses_counted = counted, addresses_written = written, full_descriptions = full;
    vendors_counted = vendors, vendors_written = vendors_wrote;
    device_fault_report();
}

int main() {
    run(VK_SUCCESS, VK_INCOMPLETE, 4096);   // (vendor binary data: a partial report, said)
    expect(said("vk: device fault: page fault in a fragment shader (VK_INCOMPLETE: only part of it read, its vendor "
                "binary data left out)"), "VK_INCOMPLETE with binary data: the description, said as partial");
    expect(said("read invalid at 0x7f3a00010000 (precision 0xfff)"), "VK_INCOMPLETE: the address said");
    expect(said("vendor: MMU fault (code 0x1f, data 0x2)"), "VK_INCOMPLETE: the vendor line said");
    expect(!binary_asked, "the report asks for none of the binary data");

    run(VK_SUCCESS, VK_INCOMPLETE, 0);
    expect(said("vk: device fault: page fault in a fragment shader (VK_INCOMPLETE: only part of it read, entries may "
                "be missing)"), "VK_INCOMPLETE without binary data: entries may be missing");
    expect(said("read invalid at 0x7f3a00010000"), "VK_INCOMPLETE without binary data: the address said");

    run(VK_SUCCESS, VK_SUCCESS, 0);   // (as before)
    expect(said("vk: device fault: page fault in a fragment shader") && !said("VK_INCOMPLETE") && !said("left out") &&
           said("read invalid at 0x7f3a00010000"), "a whole report is said as before");

    run(VK_SUCCESS, VK_SUCCESS, 4096);
    expect(said("vk: device fault: page fault in a fragment shader (its vendor binary data left out)") && !said("VK_INCOMPLETE") &&
           !binary_asked, "a whole report from a driver with binary data says the data was left out");

    run(VK_SUCCESS, VK_ERROR_OUT_OF_HOST_MEMORY, 0);   // (a genuine failure: one line, nothing read)
    expect(said("vk: device fault: no information (-1, from the second query)") && logs.size() == 1,
           "a second query that fails is said with its result, alone");

    run(VK_ERROR_DEVICE_LOST, VK_SUCCESS, 0);
    expect(said("vk: device fault: no information (-4)") && logs.size() == 1, "a first query that fails is said with its result");

    run(VK_SUCCESS, VK_SUCCESS, 0, 3, 2);
    expect(lines_with("read invalid at") == 2 && !said("none at"), "only the addresses the driver wrote are said");

    run(VK_SUCCESS, VK_SUCCESS, 0, 1, 1, false, 3, 2);
    expect(lines_with("vendor: MMU fault") == 2 && lines_with("vendor: ") == 2, "only the vendor entries written are said");

    run(VK_SUCCESS, VK_SUCCESS, 0, 1, 1, true);
    const std::string d(VK_MAX_DESCRIPTION_SIZE, 'd'), v(VK_MAX_DESCRIPTION_SIZE, 'v');
    expect(std::find(logs.begin(), logs.end(), "vk: device fault: " + d) != logs.end(),
           "a description that fills its 256 bytes is said to its end and no further");
    expect(said("vendor: " + v + " (code 0x1f"), "a vendor description that fills its bytes is said to its end");

    if (failures) return std::printf("%d checks failed\n", failures), 1;
    std::puts("fault report: ok");
    return 0;
}
