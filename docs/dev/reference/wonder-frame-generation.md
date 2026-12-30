# Wonder frame generation

Made frames between the game's own. Gameplay, physics, input, audio and the network see only the game's frames. Off by default,
and with it Off the renderer does what it did before.

## Rows

Graphics, after DLSS Ray Reconstruction's (PC Settings shows the same ones): `gpu/vk/menu/wonder_framegen.cpp`.

| Row | Saved as | Values |
|---|---|---|
| Frame Generation | `wonder_fg` | Off, NVIDIA DLSS Frame Generation, AMD FSR Frame Generation |
| DLSS Frame Generation Multiplier | `wonder_fg_multiplier` | 2x to 6x; the runtime sets the most |
| DLSS Frame Generation Model | `wonder_fg_model` | Preset B (default, keeps the HUD apart), A, C |

A runtime's own answer decides what is offered (`gpu/vk/wonder_framegen.h`, `Caps`). Until it has answered, an engine is offered
and nothing is promised; once it said no, the row skips it and says why. Longshot's own frame generation rows stay hidden in
Wonder. The FPS counter keeps the game's rate and shows the presented one apart, as "shown N".

## Engines

| Engine | Where | Paced by | Frames |
|---|---|---|---|
| DLSS Frame Generation, Streamline 2.14.16 | Windows, RTX 40 and newer | NVIDIA's swapchain (`gpu/vk/vk_streamline.cpp`) | up to the runtime's most; presets A and B |
| DLSS Frame Generation, NGX | Linux | the renderer's display thread | presets A, B and C |
| FSR 3.1 frame generation (in the tree) | Windows and Linux, any GPU | the renderer's display thread | 2x |
| FSR ML frame generation (AMD's DLL, optional) | Radeon RX 9000 on Windows 11 | the renderer's display thread | 2x |

With DLSS Frame Generation on Windows, V-Sync cannot apply (Streamline has none on Vulkan) and Reflex is on whatever its row
says. The menu says both under those rows.

In HDR the routes with the renderer's display thread work on the picture the swapchain takes (HDR10, RGB10A2): the game's
frame and the HUD-less picture go through the HDR pass once, menus and HUD at the paper white, the engines get them as PQ,
and the made frames are presented as they are.

## What a game frame gives

- The scene's depth and motion, at render size, from the temporal chain (made for any upscaler, or none).
- A flat course's depth is linear over a range of 10,000 units, so a character is a thousandth in front of the scenery.
  DLSS takes the two for one surface (a ghost outline stays where the character was), so both engines get it as reversed
  perspective depth (`wonder_depth.comp`). The camera's own movement stays the flat one (`slide`).
- Beside a mesh with exact motion, image matching is not used: it works in tiles, and the character's motion spilled onto the
  scenery made limbs see-through. Such a pixel takes the camera's motion, or, where a mesh is all around it and not in front
  of it (eyebrows), that mesh's (`wonder_fg_motion.comp`).
- Exact motion of every moving mesh that writes depth in the scene pass, skinned or rigid: characters, enemies, items,
  moving blocks, parallax scenery. A depth-writing draw of one is made with a copy of the game's own vertex program that
  also stores where each vertex landed; the motion pass redraws it from this frame's places and the last frame's
  (`wonder_motion_draw.inc`, `wonder_motion_backend.inc`). No layout of the game's buffers is assumed, so any number of
  weights a vertex and vertex animation are covered. A fragment whose depth differs from the scene's writes nothing.
  With ray tracing on, a mesh its program moves itself (a character's face) is drawn by the ray tracer's copy, which
  stores the places for both: a copy has no code to copy again.
- A mesh seen for the first time, seen twice under one name, or moved too far between frames keeps the image motion, as do
  draws the pass does not take: particles, transparency and sprites (they write no depth), instanced and indirect draws.
  Meshes at rest take the camera's motion. It runs only while an upscaler or frame generation is on.
- The HUD-less scene: the tone mapper's picture, taken before the game's UI draws.
- A mask of what the UI draws take of it, and from it and the final picture a UI layer (`wonder_ui.comp`), put back over the
  made frames.

A frame without all of these shows only the game's own picture, and so do menus, loading and an unfocused window. A cut, a
rollback correction of the online mode, a size or setting change starts a new history.

## Files and build

| What | Where | From |
|---|---|---|
| Streamline's headers | Builder's cache; `LONGSHOT_STREAMLINE=<folder>` for the build | NVIDIA's release zip, v2.14.16 |
| Streamline's libraries and licences | `<game>/ngx/streamline/` | the same |
| DLSS Frame Generation on Linux | `<game>/ngx/libnvidia-ngx-dlssg.so.310.9.16` | NVIDIA/DLSS, the pinned commit |
| `amd_fidelityfx_framegeneration_vk.dll` | `<game>/ngx/fsr/` | AMD's FidelityFX SDK v2.4.0 |

Streamline starts the same NGX as DLSS Super Resolution, so it is loaded with NGX's lock held and after DLSS's own start
(`dlss_ngx_exclusive`, `gpu/vk/vk_dlss.cpp`): started together, DLSS was missing from the menu or the game crashed.

NGX looks for its runtimes only in the folders it was started with, and DLSS starts it before Streamline: `ngx/streamline` is
among DLSS's folders for that (`runtime_dirs`). In v0.7.3 it was not, and NGX ran the driver's own `nvngx_dlssg.dll`,
310.2.1, which Streamline calls "FG1" and which crashed (issue 88). A PC with newer copies NVIDIA downloaded
(`%ProgramData%/NVIDIA/NGX/models/dlssg`) does not show it: start the game with `ProgramData` set to an empty folder to test
without them. The log's `Wonder FG DLSS: runtime <version>, <file>` says which one runs; that old one turns the row off.

Streamline is loaded only once the first ASTC texture has been decoded (`streamline_may_start`, `gpu/vk/wonder_framegen.cpp`).
The decoder is the start's first compute shader with scratch memory, and where that dispatch met Streamline's start, NVIDIA's
driver sometimes lost the device (`SKEDCHECK05_LOCAL_MEMORY_TOTAL_SIZE` in Windows' event log): 4 of 40 starts with ray tracing
High and Ray Reconstruction at 720p, none of 40 in this order. Why the driver does so is not known; the same error was seen, more
rarely, without frame generation. Neither an idle device during Streamline's start nor an earlier first decode cured it.

Every file is pinned by SHA-256 (`scripts/fetch.py`). Of the Streamline zip (276 MB) only the members needed are asked for
(about 12 MB); a server that sends no parts gives the whole zip, checked and then removed. Before loading, the renderer checks
NVIDIA's signature on `sl.interposer.dll` and AMD's on its DLL.

`make_wonder.py --frame-generation` (with `--accept-nvidia-license`) and `--fsr-frame-generation` (with `--accept-amd-license`,
Windows). The stamp's lines are `dlssg=1` and `fsrfg=1`. Without the first, a Windows build has no Streamline code and the DLSS
row says the game was built without it. The FSR ML DLL needs no compile option. A download that fails leaves the game built
without the option, and says so.

For a developer's build: `python -I scripts/fetch.py streamline --game <game folder> <folder>`, then build with
`LONGSHOT_STREAMLINE=<folder>`; `python -I scripts/fetch.py fsr-fg --game <game folder>` for AMD's DLL.

## AMD's ML generation

`gpu/vk/vk_ffx_fg.cpp` asks AMD's library which generations it has for the device and takes only a 4.x one. It owns no
swapchain: it records one frame between two, from the HUD-less and presented pictures, depth, motion and the camera. The library
is loaded and its context made off the render thread; until then the in-tree FSR 3.1 makes the frames, as it does everywhere
AMD's ML is not offered.

It has not run on a Radeon RX 9000. What was checked, on an RTX 5070 Ti with a headless probe: the DLL lists only the older
analytic 3.1.6 there, so the module reports no GPU support; with the probe allowed to take 3.1.6, the same calls made frames
(error 0.91 of 1000 against the true in-between of a scrolling picture, the real frames 77), a changed DLL was refused and a
missing one reported. AMD's documents ask for Vulkan 1.2 and list no features; the renderer already enables every Vulkan 1.1
to 1.3 feature the device has (16 and 8 bit types among them) and cooperative matrices. Whether 4.x needs more is untested.

## Log lines

| Line | Meaning |
|---|---|
| `vk: Wonder FG DLSS: Streamline ready, up to Nx, ...` | the runtime answered |
| `vk: Wonder FG DLSS: Nx preset P evaluated` | DLSS Frame Generation made and presented frames |
| `vk: Wonder FG FSR: AMD ML <version> (WxH) evaluated` | AMD's ML generation made a frame |
| `vk: Wonder FG DLSS: ... off for this run` | why it stopped |
| `vk: AMD frame generation: ...` | what AMD's library offered |

A row, a library in the folder or a "ready" line is not proof that frames are made: look for an `evaluated` line in a moving
course.

## Measurements

Windows 11, ray tracing High, a moving course, the game capped at 60 FPS. The windows were on a hidden desktop, where Windows
shows at most about 144 pictures a second, so from 3x on the game's rate is held down there (frame generation Off stops at the
same 144; the game's rate there is the presented one over the multiplier). Spacing: mean and standard deviation of the time between presents (Intel PresentMon), one game running.

RTX 5070 Ti, DLSS Balanced, 1280x720 picture:

| Engine | Game FPS | Presented FPS | Spacing |
|---|---|---|---|
| Off | 60 | 60 | 16.66 +- 0.36 ms |
| DLSS 2x, B | 60 | 120 | 8.32 +- 0.48 ms |
| DLSS 2x, A | 60 | 120 | 8.28 +- 0.77 ms |
| DLSS 3x, B | 48 | 144 | 6.93 +- 0.33 ms |
| DLSS 4x, B | 36 | 144 | 6.93 +- 0.37 ms |
| DLSS 5x, B | 29 | 144 | 6.94 +- 0.76 ms |
| DLSS 6x, B | 24 | 144 | 6.93 +- 0.86 ms |
| FSR 3.1 | 60 | 120 | 8.30 +- 0.62 ms |

RTX 5070 Ti, 3840x2160 full screen in HDR, DLSS Balanced, Ray Reconstruction:

| Engine | Game FPS | Presented FPS | GPU use, power | The renderer's own GPU time |
|---|---|---|---|---|
| Off | 60 | 60 | 52 %, 202 W | 8.2 ms |
| FSR 3.1 | 60 | 120 | 71 %, 235 W | 11.2 ms |
| DLSS 2x, B | 60 | 120 | 71 %, 239 W | 9.1 ms, and Streamline's own work |

A Ryzen's integrated Radeon, 640x360, FSR 3.1 Ultra Performance, no ray tracing: 60 game FPS with FSR 3.1 frame generation off
and on. A Radeon has no D24S8: the scene's depth is D32FS8 there (`scene_depth_format`).

Off costs nothing: without a window, uncapped, 239 and 246 FPS against 221 and 225 of the version before it.

Not measured: a window that has the focus on a display with variable refresh, end-to-end latency, a discrete Radeon, AMD's ML
generation, Linux.
