# AMD FSR API headers

AMD FidelityFX SDK v2.4.0's MIT-licensed FSR API headers, unmodified: `api/` from `Kits/FidelityFX/api/include` and
`upscalers/` from `Kits/FidelityFX/upscalers/include` of tag `v2.4.0` of
<https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK>. Licence: `LICENSE.md` (MIT). `README.md` says what they
are for (only the headers are compiled in, `gpu/vk/vk_fsr4.cpp`; AMD's signed DLLs are not vendored). It is Hookshot's
text, kept as it was.

Wondershot added `framegeneration/include/` (`ffx_framegeneration.h`, `ffx_framegeneration_api_types.h`), unmodified, from
`Kits/FidelityFX/framegeneration/include` of the same tag (commit 7539ae8b6568ad29ed78a753404351daf3b5cca7), for
`gpu/vk/vk_ffx_fg.cpp`. AMD's signed `amd_fidelityfx_framegeneration_vk.dll` is not vendored either: the Builder downloads it
if asked, and it is loaded at run time from the game's `ngx/fsr/`.

tree-sha256: fdb74411448c5fda2ded7810bc7706cc4a5d34ca72e50930e33414d5c59e532a
