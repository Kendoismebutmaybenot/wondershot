# Ray tracing in Wonder

Optional hardware ray tracing (Graphics → Ray Tracing, off by default), adapted from
[Longshot](https://git.magicbean.dev/MagicBeanDev/Longshot)'s by MagicBeanDev (GPL-3.0: #2966 and its fixes, #3544, #4138). The
device rules, the order of the builds and refits, and the shape of the passes come from there. What is read of the game's frame,
and how the light goes back into it, is Wonder's.

It needs Vulkan ray queries and acceleration structures (on NVIDIA an RTX card), buffer addresses, descriptor indexing and
push descriptors. Without them the rows are hidden and nothing here runs. DLSS is not needed.

## A frame

1. **The scene** (`wonder_rt_draw.inc`, `vk_rt_scene.cpp`). The game draws its opaque things into depth first. Each of those draws
   is a mesh: rigid (a matrix), skinned (one to four bones a vertex) or a batch (small pieces, a record each), then its layer's
   scale and place. A rigid mesh is copied and built once; the others are copied by `wrt_geometry.comp` and refitted when their
   pose changed. What the shadow map draws and the prepass leaves out joins as a caster nobody sees. The game's own buffers get
   no new usage.
2. **The rays** (`vk_rt_passes.cpp`), at the first lit draw: `wrt_surface` finds the surface at each pixel by a ray near the depth
   the game drew (a wider look, past holes, where the first finds nothing: far scenery and foliage), `wrt_trace` casts the effects' rays, `wrt_accumulate` gathers them over frames, `wrt_filter` smooths them.
3. **The light** (`rt_lit_patch.h`, `vk_rt_lit.cpp`). The game lights in its materials' own fragment programs. A copy of each reads
   three pictures at its pixel and puts them where the equation has the term: the sun's colour (or the shadow map's answer), its
   ambient occlusion, its local lights' colour, its irradiance and its reflections. So normal maps, fresnel, fog, transparency,
   tone mapping and the upscalers work on the traced light as on the game's. The game's own program draws until the copy's pipeline is
   built, on a worker.

Materials (albedo, normal map, roughness, glow, holes) are read at the lit draws and used from the next frame.

The passes' own pipelines are compiled on a worker the first time ray tracing is on, with no stall; until they are there the game's
own light is drawn. Bone numbers and records that a mesh's data asks for past what was captured are held to it, and a place that
is not finite is dropped, so a bad mesh cannot take the GPU down.

A frame may have a second depth prepass after its own (the world map's and Bellabel Park's small view): the scene is kept by depth
picture, and only the one the lit draws use is traced. `RX_VK_RT_LOG=1` says why a frame is not traced.

The history starts again on a camera cut, a new size, a changed row or a missed frame.
A map's cut is judged at 50 near planes' distance (`cut_depths` in `wonder_camera.h`), not at the lens, where every step of a
walk looks like one: that blurred the maps in motion, with Ray Reconstruction most.
A pixel keeps its history while its surface is as deep as it was: both depths are of the surface's real place (`kept_depth`), not
of where the draw order pushed it. What is kept is held against the last six frames of the neighbourhood, not against one: rare
light (a lamp one ray in fifty meets) is missing from most single frames. `pair` spreads the rays evenly over neighbours and frames.

What must hold for the GPU's sake, whatever the game draws:

- An instance names a structure that is built already or is built in the same frame (`Held::built`, `Held::asked`). A mesh is not
  made again in a frame that has placed it: its first draw would name a structure let go unbuilt.
- No instance has a matrix without an inverse, or a place past 1e7: an object growing out of nothing starts at no size.
- No ray has an end that is not a number (`a_ray`), and a query looks at 256 cut-out candidates at most (`PROCEED`).
- What is let go is freed over four frames later, once the GPU is past the value it was let go at.

## DLSS Ray Reconstruction

Optional (Graphics → Upscaling → Ray Reconstruction, off by default): NVIDIA's network denoises the traced light and upscales
in one step, in place of steps 2's gathering and smoothing and of DLSS Super Resolution. It needs an RTX card, DLSS or DLAA as
the upscaler (not Ultra Quality, which it has no mode for), ray tracing on, and its own runtime beside DLSS's in the game's
`ngx` folder. The Builder's Ray Reconstruction box downloads that from NVIDIA (`make_wonder.py --ray-reconstruction`); in a
game built with DLSS it is added or removed without building again (`--ray-reconstruction-only`). Without it the menu row
says why, and everything else is as before.

- **One choice a frame**, made when the light is traced (`wonder_rr::Frames`), and only once the feature exists for the size. A
  frame for Ray Reconstruction is traced at one ray set a pixel with independent noise, with no gathering and no smoothing;
  `wrt_rr_light.comp` turns the raw answers into the pictures the lit programs read. The occlusion's power is taken from
  different rays' values, which keeps its mean right without a smoothed picture to raise (`wonder_rr::occlusion`).
- **Guides**: diffuse and specular albedo come from the game's own lit programs. Another copy of each (`rt_lit_patch.h`,
  guides) runs its `main` with nothing in shade, once without and once with a white mirrored colour, writes what that says of
  the surface, then draws with the real light. Pixels no such
  copy drew take the scene's colour as diffuse albedo (`wrt_rr_motion.comp`). World normals with roughness and the surfaces'
  motion are `wrt_guides.comp`'s; with them go the mirror ray's hit distance, the view and projection matrices and the colour
  before anything transparent was drawn. `wrt_rr_motion.comp` puts the surfaces' own motion into the motion picture where the
  depth is still the one seen.
- **The resolve** evaluates it where DLSS would run, on the linear picture before tone mapping and the HUD, with at least 32
  jitter positions. Frames not traced for it (menus, ray tracing off) are ordinary DLSS. The pass that steadies edges in
  front of a still camera runs after it as after every upscaler: it is no denoiser. If noisy frames are twice not taken,
  none are made for a while; if NVIDIA refuses, the frames are DLSS's until a setting or the output changes.

`Wonder RR ... evaluated` in the log says it ran, with its preset. `RX_VK_RR=0` turns it off for a run, and `RX_VK_RT_VIEW`
5 to 10 show the guides. `tests/test_wonder_rr.py` holds the plain arithmetic,
`tests/test_wonder_scene_steady.py` the camera and the steadied edges every upscaler gets.

## What Wonder does differently

- **Draw order is depth.** The game adds a number of its own to a mesh's depth (often hundreds of units) to put it before or
  behind another one. The scene keeps every mesh where it is (ray mask 1), and once more as drawn (mask 2) for the rays that
  find the picture's surfaces.
- **Things stand inside each other** and are only drawn over one another: a creature in a pipe, a rim in its lip. A surface the
  game draws on one side is there for the rays on that side alone, so the inside of a shape never blocks or colours anything.
- **Bent meshes.** Plants, cloth and some batches are moved by their vertex programs. Such a program (`rt_patch::bends`: it
  samples a texture, takes a sine, or reads one of the words the game widens or pushes a mesh by) gets a copy that also writes
  where each vertex came to; the rays use that.
- **The sun is a painter's.** It often runs along the playfield or comes from behind it, and the scenery is flat layers, each
  lit for itself. The sun's rays keep its way across with a least slant in depth, and a shadow fades out with the way to what
  casts it. The game's own shadow map (a light nearly along the view, for backdrops far behind) stays, and the two multiply.
- **Light in groups.** Terrain, characters, objects and backdrops each have an irradiance cube and a sun's colour of their own. What
  a ray hits is lit by its own group's (`around` in `wrt_hit.glsl`, `wonder_rt_light.h`). One cube for all, the last one drawn,
  made the bounced light jump as soon as something scrolled out of view and another group was drawn last. What has no known
  material takes the frame's first.
- **Terrain is culled by its indices.** As the camera pans, a piece is drawn with another range of one index buffer all its pieces
  share. A range not lit yet takes the material of the piece it lies over (`rt_light::Pieces`).
- **Reflections and occlusion reach a few blocks.** Beyond that the game's own cubes and picture hold.
- **Occlusion everywhere.** About half of the lit programs have no occlusion of their own. In those the patch puts it on the light
  from the sky and the ground, the irradiance and the glossy cube (`Found.around`).
- **Side-on or from above.** The layers' shade, the raised bounce and the turned sun stand in for a course's flatness. The maps are
  whole places seen from above: they fade out as the camera turns from the playfield (`side_on` in `wonder_camera.h`).
  A course is faced squarely (1.00), the park's camera looks down by 22 degrees and the maps' by
  14 to 25, tilting on the way: nothing may switch between those, or the light jumps in mid-walk (it did, at 15). There the sun's rays
  also reach further and stop at a wall's back (`whole`): the pieces are hollow, and a line of light came through a bridge.
- **Effect strength** (`looks` in `vk_rt_passes.cpp`). *Natural* is the light as the rays measure it, which a course of flat layers
  shows little of: a castle's wall is 50 to 100 blocks behind the playfield. *Strong*, the default, and *Very strong* deepen
  the shade, let it reach the direct light, bounce more light and let rougher surfaces mirror. They also shade the layers by
  each other: `between_layers` in `wrt_trace.comp` squeezes the depth towards the eye, so the playfield stands a few blocks before
  whatever is behind it. That is an artist's choice, not a measurement.
- **Glow.** What a material glows with is told from its program (`rt_patch::glow_of`): a plain colour, one from its middle to its
  edge, or a picture, by the material's and the frame's gains.

Particles are left out. A mesh no pass draws is not in the scene.

The copies need a program's SPIR-V. It is read from the program cache; what the cache cannot give back (another copy of the game
holds it, or it is off) is kept in memory (`rt::code_keep`, `vk_rt_lit.cpp`), on a GPU that traces only.

## Switches

`RX_VK_RT` (the parts as bits; 0 also leaves the extensions out), `RX_VK_RT_QUALITY`, `RX_VK_RT_FULL`, `RX_VK_RT_STRENGTH` (0 to 2), `RX_VK_RT_LOG`, `RX_VK_RT_VIEW` (the traced light's own pictures in place of the scene): see
`gpu/vk/switches.def`.

## Tests

`tests/test_wonder_rt_patch.py` (the light in small lit programs of our own, checked by spirv-val), `test_wonder_rt_shapes.py` (bending
vertex programs and glows, the same way), `test_wonder_rt_options.py`,
`test_wonder_rt_menu.py`, `test_wonder_rt_history.py` (the depth history is kept by, and how evenly rays spread), `test_wonder_rt_light.py` (each group of the scene keeps its own light); `python -I scripts/shaders.py wonder --check` holds the compiled passes to their sources.
Never put a game shader, or anything made from one, into a test.
