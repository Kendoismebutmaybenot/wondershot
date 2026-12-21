# Wondershot's pipeline state list

**Not a Nintendo file, and no game code or game data.** `wondershot.bin.xz` is a list of the Vulkan pipelines Super Mario
Bros. Wonder asked Wondershot's renderer for while it was played. Wondershot itself wrote it (`cache/wondershot_pipeline_states.bin`
in a game folder, `cache/longshot_pipeline_states.bin` up to v0.1.1-alpha.99). Each record holds the hashes of a pipeline's shaders and program variant, its target and vertex formats and
its draw state. A compute record holds the hash of one compute shader and nothing else. There are no shaders in it: a player's
build turns the hashes back into shaders from the player's own `wondershot_shaders.bin`, which the Builder makes from the
player's own dump. `nx2/pipeline_states.py` documents the record layout (version 2, `HKSTATE2`).

This list is Wonder's alone. The rest of `assets/pipeline_states/` (`tour.bin.xz`, `contrib/`) is Longshot's list for another
game: it is not merged into this one, and Longshot's merge (`sources()`) never reads this folder. The seed lives here, not in
a folder of its own, because every Builder's updater already copies `assets/pipeline_states/`, so an existing install gets it
on update.

## What it is for

`nx2/make_wonder.py` writes it, unpacked, into the game folder as `wondershot_pipeline_states_shipped.bin` before the
Builder's shader preparation (`--prepare-shaders`). The preparation translates the listed programs and notes the pipelines.
The game's first start then builds them into its pipeline cache before the title (the start-up warm, bounded by
`RX_VK_START_WARM_S`). A missing or unreadable seed is left out with a line in the Builder's log, and the game prepares
and plays as it did without one.

## What it holds

| | |
|---|---|
| Records | 16,301 (16,268 graphics, 33 compute) of 4,212 programs |
| Made from | eight lists from play on Windows, NVIDIA RTX 5070 Ti, driver 621.47, Wondershot v0.1.1 alpha builds, in this order: two long play sessions (11,486 and 10,584 records), a high-frame-rate test session (1,518; 227 in neither before it), two online play instances (6,870 and 7,023; 2,378 new), an online test instance (45; none new) and two runs of a new game through the intro (305 and 229; 6 new). Then, added to that list of 14,357 with its records kept as they were, a ninth: a long play list from the same PC and driver, last written by v0.1.1-alpha.100 (13,263 records; 1,776 graphics records new, of 989 programs, 517 of them new to the list; no compute record new). Alpha.8 added 128 graphics states and 53 newly represented programs. Alpha.9 adds 40 graphics states from the RenHDrum playtest. |
| Format | version 2: what the game asked for, the same on every GPU (each GPU maps the NVN formats through its own rules) |

## Making it again

```
python -I nx2/pipeline_states.py wonder <list>... [--out assets/pipeline_states/wondershot/wondershot.bin.xz]
python -I nx2/pipeline_states.py wonder --check
```

Each list must be exactly a version 2 list the game wrote (`read_sent`: size, magic, whole records, known kinds), or a zip Save
my pipeline list saved: its `wondershot_pipeline_states.bin`, or in an older Wondershot's zip its `longshot_pipeline_states.bin`
when the zip's report names a Wondershot version (Longshot's own zips, another game's lists, are refused). Records
are kept once, in the order first seen; the same lists in the same order give the same bytes. Add only lists Wondershot
wrote, and only the `.bin` list: never a saved ZIP's report, a `wondershot_pipelines.bin`, a pipeline cache, shaders or saves.
