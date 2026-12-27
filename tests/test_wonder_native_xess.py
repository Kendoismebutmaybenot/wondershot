"""Exercise the shipping native XeSS loader with synthetic ABI fixtures, not Intel inference."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CXX = shutil.which("clang++") or shutil.which("g++")
VK = Path(os.getenv("LONGSHOT_VULKAN_HEADERS", "/usr/include"))
if not (VK / "vulkan/vulkan.h").is_file() and (VK / "include/vulkan/vulkan.h").is_file():
    VK = VK / "include"
HEADERS = ROOT / "third_party/xess/inc"
PROBE = r"""
#include "vk_xess.h"
#include <cstdio>
namespace mkwvk { Device dev; void logf(const char*, ...) {} }
int main(int argc, char** argv) {
    std::vector<const char*> want;
    std::vector<VkExtensionProperties> all(1);
    std::strcpy(all[0].extensionName, "VK_fixture_proof");
    mkwvk::xess_instance_extensions(want, all, VK_API_VERSION_1_3);
    if (argc == 2) {
        using namespace mkwvk;
        const VkResult error = !std::strcmp(argv[1], "feature") ? VK_ERROR_FEATURE_NOT_PRESENT : VK_ERROR_EXTENSION_NOT_PRESENT;
        // No eligible SDK request yet. Handles below are fixture-only and never passed to a Vulkan driver.
        if (xess_retry_without(error)) return 2;
        char instance, physical;
        dev.instance = reinterpret_cast<VkInstance>(&instance);
        dev.physical = reinterpret_cast<VkPhysicalDevice>(&physical);
        want.clear();
        std::strcpy(all[0].extensionName, "VK_device_fixture");
        xess_device_extensions(want, all);
        if (want.size() != 1 || std::strcmp(want[0], "VK_device_fixture")) return 3;
        for (VkResult other : {VK_SUCCESS, VK_ERROR_DEVICE_LOST, VK_ERROR_OUT_OF_DEVICE_MEMORY,
                               VK_ERROR_INITIALIZATION_FAILED}) {
            if (xess_retry_without(other) || xess_why() != XESS_OK) return 4;
        }
        if (!xess_retry_without(error) || xess_why() != XESS_NO_VULKAN || xess_retry_without(error)) return 5;
        want.clear();
        xess_device_extensions(want, all);
        return want.empty() ? 0 : 6;
    }
    std::printf("%d %d %d\n", mkwvk::xess_built(), mkwvk::xess_library_loaded(),
                want.size() == 1 && std::strcmp(want[0], "VK_fixture_proof") == 0);
}
"""
FIXTURE = r"""
#include "xess/xess_vk.h"
extern "C" {
xess_result_t xessGetVersion(xess_version_t* v) {
    *v = {}; v->major = ABI_MAJOR; return XESS_RESULT_SUCCESS;
}
xess_result_t xessVKGetRequiredInstanceExtensions(uint32_t* n, const char* const** names, uint32_t* api) {
    static const char* required[] = {"VK_fixture_proof"};
    *n = 1; *names = required; *api = VK_API_VERSION_1_1; return XESS_RESULT_SUCCESS;
}
xess_result_t xessVKGetRequiredDeviceExtensions(VkInstance, VkPhysicalDevice, uint32_t* n, const char* const** names) {
    static const char* required[] = {"VK_device_fixture"};
    *n = 1; *names = required; return XESS_RESULT_SUCCESS;
}
}
// Other exports are only looked up by the loader and never called in this discovery fixture.
"""
EXPORTS = ("xessVKGetRequiredDeviceFeatures", "xessVKCreateContext",
           "xessVKInit", "xessVKExecute", "xessDestroyContext", "xessGetOptimalInputResolution",
           "xessGetProperties", "xessSetVelocityScale", "xessSetJitterScale")


@unittest.skipUnless(sys.platform.startswith("linux"), "native ELF loader requires Linux")
@unittest.skipUnless(CXX and (VK / "vulkan/vulkan.h").is_file(), "requires a C++ compiler and Vulkan headers")
class NativeXeSSLoaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.space = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.space.cleanup)
        cls.tmp = Path(cls.space.name)
        cls.probe = cls.tmp / "host" / "probe"
        cls.probe.parent.mkdir()
        cls.cwd = cls.tmp / "untrusted working directory"
        cls.cwd.mkdir()
        (cls.tmp / "probe.cpp").write_text(PROBE)
        flags = ["-std=c++20", "-ffunction-sections", "-fdata-sections", "-DVK_NO_PROTOTYPES",
                 "-DLONGSHOT_XESS", "-DMKWVK_BUILDING", "-include", "algorithm", "-include", "cstdio",
                 "-include", "cstdlib", "-include", "cstring", "-include", "functional", "-include", "vector",
                 "-include", "string", "-I"+str(ROOT / "host/posix"), "-I"+str(ROOT / "gpu/vk"),
                 "-I"+str(ROOT / "gpu/vk/compat"), "-I"+str(ROOT / "gpu/compat"), "-I"+str(HEADERS), "-I"+str(VK)]
        subprocess.run([CXX, *flags, str(cls.tmp / "probe.cpp"), str(ROOT / "gpu/vk/vk_xess.cpp"),
                        "-Wl,--gc-sections", "-ldl", "-o", str(cls.probe)], check=True)
        (cls.tmp / "provided.cpp").write_text(FIXTURE)
        for name, major, exports in [("complete", 2, EXPORTS), ("wrong", 3, EXPORTS), ("missing", 2, EXPORTS[1:])]:
            d = cls.tmp / name
            d.mkdir()
            # Separate translation unit: address-only exports are not accidentally given real ABI prototypes.
            symbols = d / "unused.cpp"
            symbols.write_text("\n".join('extern "C" void '+sym+'() {}' for sym in exports))
            subprocess.run([CXX, "-shared", "-fPIC", "-I"+str(VK), "-I"+str(HEADERS), "-DABI_MAJOR="+str(major),
                            str(cls.tmp / "provided.cpp"), str(symbols), "-o", str(d / "libxess.so")], check=True)
        (cls.tmp / "bad").mkdir()
        (cls.tmp / "bad/libxess.so").write_bytes(b"MZ"+bytes(128))
        # A valid library in the working directory or LD_LIBRARY_PATH is not trusted.
        shutil.copyfile(cls.tmp / "complete/libxess.so", cls.cwd / "libxess.so")

    def query(self, override=None, disabled=False, args=()):
        env = dict(os.environ, LD_LIBRARY_PATH=str(self.cwd), RX_VK_XESS="0" if disabled else "1")
        env.pop("RX_VK_XESS_DIR", None)
        if override is not None:
            env["RX_VK_XESS_DIR"] = str(override)
        return subprocess.check_output([self.probe, *args], cwd=self.cwd, env=env, text=True).strip()

    def test_explicit_native_fixture_calls_vulkan_export(self):
        self.assertEqual(self.query(self.tmp / "complete"), "1 1 1")

    def test_absent_rejected_relative_and_untrusted_search_paths(self):
        for candidate in (None, ".", self.tmp / "absent"):
            with self.subTest(candidate=str(candidate)):
                self.assertEqual(self.query(candidate), "1 0 0")

    def test_invalid_native_provider_does_not_enable_xess(self):
        for folder in ("wrong", "missing", "bad"):
            with self.subTest(folder=folder):
                self.assertEqual(self.query(self.tmp / folder), "1 0 0")

    def test_device_reject_falls_back_once_only_for_optional_xess(self):
        for error in ("feature", "extension"):
            with self.subTest(error=error):
                self.assertEqual(self.query(self.tmp / "complete", args=[error]), "")

    def test_disable_override(self):
        self.assertEqual(self.query(self.tmp / "complete", disabled=True), "1 0 0")

    def test_explicit_install_beside_the_real_executable(self):
        beside = self.probe.parent / "libxess.so"
        shutil.copyfile(self.tmp / "complete/libxess.so", beside)
        try:
            self.assertEqual(self.query(), "1 1 1")
        finally:
            beside.unlink()


if __name__ == "__main__":
    unittest.main()
