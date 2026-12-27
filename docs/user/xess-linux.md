# XeSS on native Linux

Wondershot's native x86-64 Vulkan renderer can look for a compatible **Linux XeSS-SR runtime**. Intel's [public SDK 3.0.2](https://github.com/intel/xess/releases/tag/v3.0.2) provides a Windows DLL, not a native Linux shared library. There is currently no verified Linux runtime for the Builder or Easy Setup to download. Without it, XeSS isn't offered as a working option; you can use the built-in FSR 3.1 instead. Copying or renaming the Windows DLL won't work.

If Intel supplies you with a trusted Linux runtime compatible with the published XeSS-SR 2.x Vulkan ABI, place `libxess.so` beside the **native game executable**, or set `RX_VK_XESS_DIR` to the absolute path of its directory before starting the game. The working directory is not searched. This file runs native code: don't download an unofficial blob. Restart after installing or removing a runtime; the game requests XeSS's Vulkan extensions at startup. The backend also checks its exports, version, device support and available quality modes.

Choose **Intel XeSS** in the game's upscaling settings. To confirm a genuine runtime is doing work, enter a course and check `logs/wondershot.log` for the **first gameplay upscale** line for XeSS with the expected input and output sizes, and check that no fallback follows. Merely loading a library or seeing a menu option does not prove that reconstruction ran. `RX_VK_XESS=0` disables the runtime for troubleshooting.

Intel's [proposed Wine integration](https://github.com/ValveSoftware/wine/pull/369) documents the native Vulkan interface but requires a separately provided shared object. It does not supply that object. The native Linux integration is tested with a synthetic ABI fixture, **not** with an Intel Linux runtime or real GPU output.
