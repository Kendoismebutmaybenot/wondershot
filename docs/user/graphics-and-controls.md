# Settings

Wondershot's main settings are in its in-game menu: graphics, sound, gameplay and controls. Pick a
starting point below, then look up any single setting in the list.

## Open the menu

| Input | Open or close the menu | Move around it |
|---|---|---|
| **Keyboard** | <kbd>F1</kbd>, <kbd>Insert</kbd> or <kbd>Esc</kbd> | <kbd>Q</kbd> and <kbd>E</kbd> (or <kbd>Tab</kbd> and <kbd>Shift</kbd>+<kbd>Tab</kbd>) switch tabs, the arrow keys choose and change, <kbd>Enter</kbd> changes too, <kbd>Esc</kbd> goes back |
| **Controller** | **Home**, or **Select** and **Start** together (or click the touchpad on a DualShock 4 or DualSense) | LB and RB (or the triggers) switch tabs, the D-pad chooses and changes, A changes and opens a page, B goes back |
| **Mouse** | | Click a tab or a row's name, click the left or right half of a value to lower or raise it, drag a slider, turn the wheel to scroll, right-click to go back |

<kbd>F1</kbd> always opens the menu. **Controls → Menu shortcut** can take <kbd>Esc</kbd> or <kbd>Insert</kbd> off the
list; without <kbd>Esc</kbd>, it only lets the mouse go. A and B are the buttons your **Layout preset** puts the Switch's
A and B on. Beside the rows, the help says what the row does and what the chosen value does.

<a href="images/guide/settings-graphics.png">

![Graphics tab with Quality preset selected, setting rows on the left, help on the right, and keyboard navigation along the bottom.](images/guide/settings-graphics.png)

</a>

*UI-only example from main f1f2dc5b (nightly 680) on Linux. The Custom values shown are illustrative, not recommended defaults.*

Your choices are saved as you go, in `wonder_options.ini`: in `%APPDATA%\Longshot` when the launcher starts the game
on Windows, so every version shares them, otherwise in the game folder ([where the files go](updates-and-saves.md#where-the-files-go)).
A setting marked **After a restart** applies the next time the game starts: when you close the menu it asks whether to
restart. **Later** keeps the change for next time; **Restart now** starts the game again, and you lose any progress
since your last save.

A row for something your PC can't use is not shown: NVIDIA Reflex and AMD Anti-Lag 2 without a GPU and driver that have
them, the DLSS rows where DLSS doesn't run, the HDR rows while HDR is off.

## Good starting points

- For upscaling, start with **Quality** under **Graphics → Upscaling**. **AMD FSR 3.1** is built in; **AMD FSR 4** requires the [optional runtime for your platform](../../README.md#amd-fsr-upscaling) and a supported GPU and driver. **NVIDIA DLSS** requires the [optional SDK](../../README.md#optional-nvidia-dlss).
- **Native AA** (FSR) and **DLAA** (NVIDIA) run at full resolution for anti-aliasing; they do not upscale or generate frames. **Off** gets you the game's original rendering and restores your saved SMAA choice.
- **Frame rate cap**: Try 60 FPS if you encounter problems with a level, boss or cutscene at higher FPS.
- **Ultrawide and 4:3**: Use your monitor's shape for a filled 3D view without stretching it. The HUD can stay at its original size.
- **HDR**: Turn on **HDR** and set **HDR peak brightness** to match your display.

## Every setting

Main settings are listed in menu order, followed by selected Debug, Cheats and Character customisation options. Some settings require a restart or only appear on supported hardware.

| Tab | Option | Choices | Default |
|---|---|---|---|
| Graphics | Aspect ratio | The shapes your screen's resolutions have, narrowest first (5:4, 4:3, 16:10, 16:9, 21:9, 32:9, ...), your monitor's own marked "(monitor's)" (after a restart) | Your monitor's |
|  | Output resolution | Sizes that match the chosen aspect ratio (some changes require a restart) | Automatic |
|  | Custom output size | A size of your own, typed as `<width>x<height>` (most changes apply after a restart) | None |
|  | Profile | Docked or Handheld (after a restart) | Docked |
|  | Anti-aliasing | Off or SMAA | Off |
|  | Fog | On, Off | On |
|  | Bloom | On, Off | On |
|  | Upscaling | Off, NVIDIA DLSS, AMD FSR 3.1 or AMD FSR 4; available choices depend on the GPU, driver and installed runtime | Off |
|  | Upscaling quality | Quality, Balanced, Performance or Ultra Performance. Native AA for AMD FSR; Ultra Quality and DLAA for NVIDIA DLSS when supported | Quality |
|  | DLSS Model | Preset M, K, L or J; when the NVIDIA driver forces another, that preset is shown with your choice beside it (with DLSS on) | Preset M |
|  | Ray Reconstruction | Off or On (needs an RTX card, DLSS or DLAA, ray tracing, and a game built with it; the row says what is missing) | Off |
|  | Ray Reconstruction Model | Preset F or E; when the NVIDIA driver forces another, that preset is shown with your choice beside it (with Ray Reconstruction on) | Preset F |
|  | Frame Generation | Off, NVIDIA DLSS Frame Generation or AMD FSR Frame Generation; what cannot run is skipped, and the row says why | Off |
|  | DLSS Frame Generation Multiplier | 2x to 6x, up to what the graphics card can make (with DLSS Frame Generation on) | 2x |
|  | DLSS Frame Generation Model | Preset B, A or C, as far as the runtime can select them (with DLSS Frame Generation on) | Preset B |
|  | Sharpness | 0% to 100%, in steps of 10 (when supported by the scaler) | 0% |
|  | Ray tracing | Off, Low, Medium, High, Custom (shown only on graphics cards with hardware ray tracing) | Off |
|  | Ambient occlusion | Off, Low, Medium, High (shown with Ray tracing on) | Off |
|  | Sunlight shadows | Off, On (shown with Ray tracing on) | Off |
|  | Local light shadows | Off, On (shown with Ray tracing on) | Off |
|  | Global illumination | Off, Low, Medium, High (shown with Ray tracing on) | Off |
|  | Reflections | Off, Low, Medium, High (shown with Ray tracing on) | Off |
|  | Emissive lighting | Off, On (shown with Ray tracing on) | Off |
|  | Effect strength | Natural, Strong, Very strong (shown with Ray tracing on) | Strong |
|  | Ray resolution | Half, Full (shown with Ray tracing on) | Half |
|  | Game frame rate cap | 30, 60 (the console's), 90, 120, 144, 165, 240, Uncapped (changes at once) | 60 |
|  | NVIDIA Reflex | Off, On, On + Boost (shown only on NVIDIA GPUs with `VK_NV_low_latency2`) | Off |
|  | AMD Anti-Lag 2 | Off, On (shown only on AMD GPUs with `VK_AMD_anti_lag`) | Off |
|  | Fullscreen | Off, On (the same as <kbd>F11</kbd>) | Off |
|  | Fullscreen monitor | Auto (current monitor), or a named connected screen. While windowed, chooses the next fullscreen destination; while fullscreen, moves the game. An unavailable choice is retained with a temporary fallback. | Auto (current monitor) |
|  | V-Sync | Auto, On, Off | Auto |
|  | Window scaling filter | Off, Catmull-Rom, Lanczos | Off |
|  | CRT filter | Off, Lottes aperture grille, Lottes consumer TV, Hyllian Fast, zfast CRT (changes at once; Native HDR bypasses it) | Off |
|  | CRT lines | 240, 480, 720 virtual lines (shown with a CRT filter on; changes at once; capped at half the destination height) | 240 |
|  | HDR | Off or On (after a restart) | Off |
|  | HDR paper white | 80 to 400 nits, in steps of 10 (while HDR is on) | 200 nits |
|  | HDR peak brightness | 400 to 4000 nits, in steps of 100 (while HDR is on) | 1000 nits |
|  | Highlights | 0% to 500%, in steps of 10 (HDR on) | 100% |
|  | Highlight start | 50% to 150%, in steps of 5 (HDR on) | 100% |
|  | SDR EOTF | None, Gamma 2.2, Gamma 2.4 (HDR on) | Gamma 2.2 |
|  | Exposure | 25% to 400%, in steps of 5 (HDR on) | 100% |
|  | Contrast | 50% to 200%, in steps of 5 (HDR on) | 100% |
|  | Shadows | 0% to 200%, in steps of 5 (HDR on) | 100% |
|  | Saturation | 0% to 200%, in steps of 5 (HDR on) | 100% |
|  | Highlight saturation | 0% to 300%, in steps of 5 (HDR on) | 100% |
|  | Colour vision correction | Off, Protan (red-green), Deutan (red-green), Tritan (blue-yellow). Changes apply immediately. | Off |
|  | Anisotropic filtering | Game's, 2x, 4x, 8x, 16x | 16x |
|  | GPU device | Auto, or each graphics card by name (after a restart) | Auto |
|  | GPU performance | Steam Deck with the Linux build only: System managed, Balanced (1300 MHz), Maximum (1600 MHz, which asks SteamOS for it and uses 1300 MHz where it cannot) (after a restart) | Balanced |
|  | Low-end mode | Off or On (reduces texture memory after a restart) | Off |
| Audio | Volume | 0 to 100%, in steps of 5 | 100% |
|  | Mute in background | Off, On | Off |
|  | Output device | Default or a named playback device; applies live | Default |
| Gameplay | FPS counter | Off, FPS, Frame time, Graph, Breakdown, Dev | Off |
|  | FPS counter position | Top right, Top left, Bottom right, Bottom left | Top right |
|  | FPS counter size | Auto, Small, Medium, Large | Auto |
|  | FPS counter details | Opens the FPS counter details page: Version and hardware at every level (Off, On; Off), then a line each of the Dev level (VRAM, Textures, Draws, Dispatches, Render passes, Draws skipped, Texture uploads, Pipelines built, GPU slot waits, Queue submits, Write-backs) and the footer's CPU and GPU lines and its render lines: the resolution the 3D is drawn at and what upscales it (Off, On; On each) | Version and hardware off, every line on |
|  | Show startup splash | Off or On (applies the next time you launch the game) | Off |
|  | Menu size | Small, Medium, Large | Medium |
|  | Game language | Game text and voice language (Polish and Thai have no voices of their own: the game plays the English (US) ones) | English (US) if no language was saved |
|  | Menu language | Separate language for the Insert menu, or follow the game language | Auto |
|  | User | Choose a local user when more than one exists | Current user |
|  | Switch user | Confirm twice to restart as the chosen user. Save first. | Requires confirmation |
|  | Add user | Confirm twice to create a user with fresh saves and restart. Save first. | Requires confirmation |
| Controls | Controller in background | Off, On | Off |
|  | Stick dead zone | Default (24%), 5%, 10%, 15%, 20%, 30% | Default (24%) |
|  | Vibration | Auto, Basic, Off | Auto |
|  | Vibration strength | 25% to 200%, in steps of 25 | 100% |
|  | Test vibration | an action: Confirm buzzes the controller used last; the value says what plays it | Motors |
|  | DualSense HD Haptics | On, Off | On |
|  | Controls | Opens the Controls page |  |
|  | Menu shortcut | Insert or F1; F1 only; Insert, F1 or Esc | Insert, F1 or Esc |
|  | Controller menu button | None, Home, Back left (GL), Back right (GR) | Home |
|  | Compact menu key | Right Shift, Right Ctrl | Right Shift |
| Controls page | Player | Player whose bindings the Controls page shows | Player 1 |
|  | Keyboard and mouse | Player assigned to keyboard and mouse | Player 1 |
|  | Controller | Auto or a connected controller, for the selected player | Auto |
|  | Layout preset | Nintendo (Def), Xbox / PC, Swap Face, Switch 2 Pro; Custom once you bind a button yourself (on the Controls page) | Nintendo (Def) |
|  | Button prompts | Auto, Switch, Xbox, PlayStation 4, PlayStation 5, Steam Deck, Keyboard (on the Controls page; changes at once where the game allows it, else after a restart) | Auto |
| NFC | Choose amiibo folder | Select a folder containing your own .bin or .nfc tag dumps |  |
|  | Use default amiibo folder | Stop using the custom folder and return to the default |  |
|  | NFC tag | The tag files of your NFC folder, by their names | The first |
|  | Tap tag | Holds the chosen tag to the game's reader |  |
|  | Remove tag | Takes it off the reader |  |
|  | Scan tag on controller | Reads a tag you own with a Switch 2 Pro Controller (USB) and saves it in your NFC folder |  |
| Debug | Show console | Off or On (console on Windows, in-game log panel on Linux) | Off |
|  | Threaded rendering | Auto, On, Off. Auto uses both threads with 6 or more cores, just the render thread with 4 or 5, and Off below that (after a restart). | Auto |
| Cheats | Yoshi & Nabbit damage | Off, 1 hit, 2 hits | Off |
|  | 99 Lives | Off or On (offline only, every local player; unavailable while playing online) | Off |
|  | Invincibility | Off or On (offline only, every local player; unavailable while playing online) | Off |
|  | Moon Jump | Off or On (offline only, every local player; unavailable while playing online) | Off |
|  | Super Speed | Off or On (offline only, every local player; unavailable while playing online) | Off |
|  | Speed | How many times the normal speed Super Speed is, 2x to 10x; shown while it is on | 2x |
|  | Duplicate characters | Off or On (offline only, every local player; unavailable while playing online) | Off |
| Character customisation | Mario skin | Default, White, Blue, Wario, Black, Green, Custom (seen by everyone online; locked during Online Campaign) | Default |
|  | Luigi skin | Default, Orange, Pink, Light blue, White, Waluigi, Custom (seen by everyone online; locked during Online Campaign) | Default |
|  | Peach skin | Default, Daisy, Red, Blue, Green, White, Custom (seen by everyone online; locked during Online Campaign) | Default |
|  | Daisy skin | Default, Green, Pink, Blue, Red, Purple, White, Black, Custom (seen by everyone online; locked during Online Campaign) | Default |
|  | Rosalina skin | Default, Pink, Yellow, Green, Red, Purple, Black, White, Custom (seen by everyone online; locked during Online Campaign) | Default |
|  | Part | Custom skin colours, shown while a skin is set to Custom: which character's hat and shirt, overalls, dress or trim, then its preset, hex colour, hue, saturation and brightness (seen by everyone online; locked during Online Campaign) | The game's colours |
|  | Different colours for duplicates | Off or On: with Duplicate characters, the second, third and fourth local player of one character each wear another skin or colour (not used online, where two players of one character share one look) | On |
|  | Blue Toad colour | Off or On, then a preset, hex colour, hue, saturation and brightness for the circles on the cap (seen by everyone online; locked during Online Campaign) | Off |
|  | Yellow Toad colour | Off or On, then a preset, hex colour, hue, saturation and brightness for the circles on the cap (seen by everyone online; locked during Online Campaign) | Off |

For a live preview while adjusting Custom HUD placement, use the compact menu. Right Shift switches to it by default.

The **Debug** tab is for testing. Its **Debug tools** (or `HOS_OOT_CHEATS=1` in `longshot_env.txt`) add flight, a free
camera, teleport, the inventory and the other tools below the row. Its **Developer** rows are workarounds to try when a
helper asks you to.

## About some settings

- **Colour vision correction:** in **Graphics → Accessibility**, choose **Off**, **Protan (red-green)**,
  **Deutan (red-green)** or **Tritan (blue-yellow)**. The setting takes effect immediately and is remembered.
  It shifts colour differences while preserving brightness. The three modes are fixed presets and their
  usefulness varies by player and scene.

- **Upscaling:** **Output resolution** is the size of the whole frame. With a temporal upscaler active, its quality mode chooses how much smaller the scene renders before it is scaled to that output size. **Off** keeps the game's original rendering. **Window scaling filter** is a separate way to scale the finished frame to the window, if the sizes differ.
- **Aspect ratio** lists the shapes of your screen's resolutions, your monitor's own marked "(monitor's)", and **Output
  resolution** that shape's sizes, your screen's own marked "(native)". A size larger than your screen is drawn at that
  size and scaled down. For a size the menu doesn't offer, type it in **Custom output size** (`<width>x<height>`, each
  side a multiple of 8, from 640x360 up to 5120x2880's pixels, between 5:4 and 48:9); the menu says why it refuses one.
  For three 16:9 monitors, use `5760x1080` or `7680x1440` with a window that spans all three.
- **Game frame rate cap** limits the frames the game renders. A cap above 60 is experimental: some cutscenes and bosses count frames and can misbehave. **Uncapped** renders as fast as the PC can; with V-Sync on, the display's refresh still holds it.
- **V-Sync:** Auto is mailbox where the driver has it (no tearing, no wait), else On, or Off on Windows. With NVIDIA's
  proprietary Linux driver Auto uses FIFO, like On, to avoid intermittent mailbox stutter. Set
  `RX_VK_VSYNC_AUTO_FIFO=0` to restore the previous Auto selection. On waits for each refresh; Off shows each frame at once and can tear.
- **HDR:** Expanded expands the game's SDR picture; Native is the game's own HDR, with the **HDR tone mapper** row.
  On Windows, if the game stays SDR, the HDR row's help says why ([HDR stays SDR](common-issues.md#windows-hdr-is-on-but-the-game-stays-sdr)).
- **CRT filter** adds scanlines and a phosphor mask to the finished SDR picture, HUD included; **CRT lines** is its
  virtual line count. Native HDR leaves it out.
- **Fog** is the haze over the background, and **Bloom** the glow around bright things. Both change at once, also during a level,
  and only for you when you play online.
- **Anisotropic filtering** keeps the ground sharp at a slant; 16x costs little on most cards, and Game's is the
  console's own. **Shadow resolution** sets the sun's shadow maps: Auto picks by the card's memory (the game's 1600 up
  to 6 GB, High at 8 GB, Highest from 12 GB). On Highest the nearest shadows shimmer less while the camera turns or
  Link walks: the map near Link stays put in the world instead of following the view. The steady fit is a little coarser
  than the game's own fit standing still, so below Highest the game's fit is kept ([developer switches](../dev/reference/switches.md)).
- **GPU device** matters on a PC with more than one graphics card: Auto prefers a dedicated one. The card you choose is
  remembered as that card, not its place in the list.
- **Threaded rendering:** On draws the picture on threads of its own (a render thread and a recorder thread) while the
  game goes on to its next frame, for a higher frame rate on a processor with cores to spare; it can still show
  flashes. Auto counts the processor's cores for the game: both threads with 6 or more, the render thread alone with 4
  or 5, Off with fewer. It applies after a restart.
- **Robust buffers** drops a read past a buffer's end instead of stopping the GPU: Auto is on, on every card.
  **ASTC as RGBA8** is the [AMD texture workaround](common-issues.md#amd-blocky-textures-solid-rectangles-in-the-sky-or-dark-courtyard-surfaces).
  **Intel shader compiles** (Intel graphics on Windows): One at a time is the safe choice; Side by side builds faster
  on many cores but can crash in Intel's driver. Auto is side by side on the Arc B-series with driver 101.9154 or newer.
- **FPS counter** has five levels: **FPS**; **Frame time** (with the 1% low, green at the cap's rate, amber under it,
  red under two thirds of it); **Graph** (the last 4 seconds, red marks over frames that took twice the cap's time);
  **Breakdown** (where each frame's time went: the game, the renderer, the waits); **Dev** (the renderer's own numbers,
  for bug reports). Its footer shows the version, CPU, GPU and driver, then the resolution the 3D was drawn at and what
  upscaled and anti-aliased it, as the last frame drew them. **FPS counter details** turns the Dev level's lines on or off
  and can show the footer at every level.
- **Game speed:** Per frame slows the game whenever it is below 60 fps; Real time keeps normal speed down to 15 fps.
- **Field of view** changes the gameplay camera's angle: 100% is the game's. Cutscenes, the HUD and movies keep theirs.
- **Skip title screen** loads your most recent save at the start, once you have saved once.
- **Game language** writes `language.txt` in the game folder, read at the next start. **Menu language** is this
  menu's: its translations are machine-made, and corrections are welcome.
- **Bug report** saves what a report needs in a new folder ([what is in it](reporting-and-contributing.md#report-a-bug)).
- **Speaker layout:** Auto is 5.1 when the output device has 5.1 speakers, else stereo. Mono puts both channels in both
  ears. **Microphone** is what the game hears when its own microphone option is on; **Test microphone**
  shows its level.
- **Mouse camera:** Native turns the camera with the mouse one to one, as in a PC game; As the stick uses the mouse in
  the right stick's place (<kbd>-</kbd> and <kbd>=</kbd> change the sensitivity in game); Off leaves the mouse out.
  **Disable camera centering** stops the game turning the camera toward your movement.
- **Camera speed** is how fast the right stick and the camera keys turn the camera, in percent of the game's own.
- **Stick dead zone:** how far a stick moves before it counts. Lower it for a precise stick, raise it for one that
  drifts.
- **Vibration:** Auto plays the best each controller can (a DualSense its voice coils, on a cable or over Bluetooth;
  an Xbox One or Series controller all four motors; a Switch Pro Controller its HD rumble; a Steam Controller (2026) its
  grips, still experimental; any other its two motors); Basic plays the two motors on every controller.
  **Test vibration** says what plays the controller you used last. **DualSense HD Haptics** (on) adds the DualSense's
  speaker and its L2/R2 to that: soft taps from the speaker, and a kick in a trigger you hold when something hits.
- **Motion** (a page on the Controls tab): the gyroscope aims where the game uses motion, with Switch Pro controllers,
  pads in Switch mode, DualSense and DualShock 4. Set the pad down for a second if the aim creeps.
- **Walk mode** and **Walk speed:** while the Walk key is held (<kbd>Caps Lock</kbd> unless you change it), the movement
  keys tilt the stick only Walk speed of the way. With Toggle, one press walks and the next runs.
- **Sprint** (Controls tab, off by default): Link runs the game's own run, the one after a roll while A stays held,
  without the roll. By default, hold <kbd>Shift</kbd> while you move, or on a controller hold the left stick pressed in; let go and
  he moves as before. With Sprint On, its **Toggle** cell on the Controls page instead starts and stops it with a press.
  He runs past people, signs and pots without talking, reading or picking up; tap A to roll or
  act as usual. Sprint is disabled while the instrument is waiting for a note. Turning the row on moves <kbd>Shift</kbd> from B
  to Sprint (B goes to <kbd>V</kbd>, when no control has V) and the left stick's press from LS to Sprint; turning it off
  puts them back. Controls you rebound yourself are left alone, and the Controls page's **Sprint** line rebinds it.

### Ray tracing

**Ray tracing** adds ray-traced lighting, shadows and reflections to the game's picture. It is **Off** by default, and its
rows under **Graphics → Ray Tracing** appear only on a graphics card that supports hardware ray tracing. Choose a preset
(**Low**, **Medium** or **High**), or **Custom** to set each effect yourself: **Ambient occlusion**, **Sunlight shadows**,
**Local light shadows**, **Global illumination**, **Reflections**, **Emissive lighting** and **Ray resolution** (**Half** or
**Full**). **Effect strength** says how far the result may move from the game's own look, whatever the preset: **Natural** stays
closest to it, **Strong** deepens the shade and the bounced colour, and **Very strong** exaggerates them. Changes apply at once.
**Ray Reconstruction**, under **Graphics → Upscaling**, lets NVIDIA's AI clean the ray-traced light instead of Wondershot's own
filters. It needs an RTX card and DLSS or DLAA, and is **Off** by default.

### Frame generation

**Frame Generation**, under **Graphics → Upscaling**, shows made frames between the game's own. Motion looks smoother, but the game runs no faster, input takes a little longer to show, and it works best when the game already holds 60 FPS or more. The FPS counter shows the game's own rate, with the presented one beside it.

**NVIDIA DLSS Frame Generation** needs an RTX 40 series card or newer, and is ticked in the Builder before building. On Windows it turns NVIDIA Reflex on and cannot use V-Sync. **AMD FSR Frame Generation** is built in and doubles the rate; with AMD's optional ML download, a Radeon RX 9000 on Windows 11 uses that instead. Frames are made only while you play: menus, loading and a window in the background show the game's own.

### Discord status

**Discord status** shows "Playing Longshot" with where Link is, his age, hearts, Gold Skulltula tokens and pieces of
heart, and the time played, while the Discord app runs on this PC. You can change what it says in
`longshot_options.ini`:

| Line | What it sets | Default |
|---|---|---|
| `discord_text=` | the status's two lines | `{location\|{location} - {age}{break}{hearts\|❤️ {hearts}/{max_hearts} · }{skulltulas\|🕷️ {skulltulas} · }{heart_pieces\|💗 {heart_pieces}}}{!location\|{version} {build}{!version\| {commit}}}` |
| `discord_image=` | the large picture: an art asset's name in the Discord application, or an `https://` link to a picture | `longshot` |
| `discord_image_text=` | the picture's text, shown on hover | `Longshot {version} {build}{!version\| {commit}}` |
| `discord_app_id=` | the Discord application: the bold name and its art | Longshot's |

The fields: `{location}`, `{age}`, `{map}` (the game's own name for it), `{hearts}`, `{max_hearts}`, `{rupees}`,
`{skulltulas}`, `{heart_pieces}`, `{version}` (v3.0.0), `{build}` (RC7, N486, nothing on a release), `{commit}` and
`{release}` (all of it, as the menu shows it). `{break}` starts the second line. `{location|...}` shows what is inside
only when there is a location, `{!location|...}` only when there is none (any field works, and they nest); an empty
field takes its brackets and spaces with it. Write a brace as `{{`. `discord_text=` with nothing after it shows only the
picture and the time.

## Controls

Use a controller, or the keyboard and mouse. On the keyboard, <kbd>W</kbd> <kbd>A</kbd> <kbd>S</kbd> <kbd>D</kbd> move
(hold <kbd>Caps Lock</kbd> to walk), the arrow keys (or <kbd>I</kbd> <kbd>J</kbd> <kbd>K</kbd> <kbd>L</kbd>) turn the
camera, and <kbd>E</kbd> is A (it selects **New Game** on the title screen).

**Toggle HUD** starts unbound. Assign a key or controller input on the **Controls** page to hide or show the gameplay HUD
during the current session. The dungeon's small-key count follows the minimap's placement and visibility. The full map
stays available with its own small-key count and the Boss Key icon when owned. While assigned, the shortcut takes priority
over any gameplay action on the same key or button.

**Change a binding** on the Controls tab's **Controls** page: choose a row and a column (Gamepad or Keyboard), press
<kbd>Enter</kbd> (or the bottom face button), then the new button or key. <kbd>Esc</kbd> cancels, <kbd>Delete</kbd>
clears it, and **Reset to defaults** puts them all back. A gamepad button taken from another Switch button swaps with
it. The **Toggle** column makes a Switch button stay held from one press to the next, and Sprint run from one press to
the next instead of while held, when the Controls tab's Sprint setting is On. The five note rows (the
instrument's notes) are unset until you bind them to inputs of your own.

**Mouse in the game's menus (Windows):** the title screen, the pause menu, the map and the save dialogs free the mouse.
Point at an entry and left-click to choose it (A), right-click to go back (B); the wheel turns the pause menu's pages,
scrolls lists and zooms the map, and dragging pans the map.

**Rumble:** a Switch Pro Controller plays the game's HD rumble as the console does (on Linux it needs Steam's
udev rules, the `steam-devices` package on most distributions). A third-party pad in Switch mode that turns it into
weak rumble or none gets the plain motor rumble with `HOS_HD_RUMBLE=0` in `longshot_env.txt`.

**DualSense haptics:** a DualSense on a USB cable plays the game's own fine vibration on its voice coils, through
RenHDrum, which the Longshot Builder puts beside the game. Without it, the pad gets its motors. With **DualSense HD
Haptics** on (the default) its speaker taps and its triggers kick back too; turn it off for the voice coils alone.

**The supported console's Pro Controller over USB (Windows):** the game reads it itself, with its motion sensor and
rumble. Choose its own Layout preset for its buttons and icons; its Home button opens this menu (**Controller menu
button**). Close Steam and any bridge program first: only one program can have the controller. Not over Bluetooth.

**NFC tags:** where the game asks for a figure's tag, the menu's **NFC** tab gives it one. The tags are dumps of tags you
own (`.bin`, or a Flipper Zero's `.nfc`) in `%LOCALAPPDATA%\Longshot\nfc` on Windows or `~/.local/share/longshot/nfc` on
Linux; the Longshot Launcher's NFC page adds and removes them. Choose one in **NFC tag** and press **Tap tag**. A real
tag held on that Pro Controller over USB is read too, and **Scan tag on controller** saves one. No tag is ever
written.

<details>
<summary>Writing the controls in longshot_options.ini yourself</summary>

```ini
pad_a=0
key_a=69,13
toggle_a=0
```

`pad_<button>` is a gamepad input by position: 0 bottom face button, 1 right, 2 left, 3 top, 4 Select or Back, 5 Home,
6 Start, 7 and 8 the stick presses, 9 and 10 the shoulder buttons, 11 to 14 the D-pad (up, down, left, right), 15 and
16 the triggers, -1 none. `key_<button>` is one or two
[Windows key codes](https://learn.microsoft.com/windows/win32/inputdev/virtual-key-codes) in decimal (69 is
<kbd>E</kbd>, 13 <kbd>Enter</kbd>), 0 none; the mouse's buttons are 1 (left), 2 (right), 4 (middle), 5 and 6 (side
buttons). The buttons are `a` `b` `x` `y` `l` `r` `zl` `zr` `plus` `minus` `ls` `rs` `left` `up` `right` `down`; for
keys only, the left stick's and the camera's directions and walking: `move_up` `move_down` `move_left` `move_right`
`cam_up` `cam_down` `cam_left` `cam_right` `walk`; and the five notes, which also take a `pad_` line:
`note_l` `note_r` `note_a` `note_y` `note_x`; and `sprint`, which takes both lines (none by default; the Sprint row
gives it Shift and the left stick's press). A button the file leaves out keeps its default. `toggle_<button>=1` turns
that button's Toggle on (not for `plus`, `minus`, the stick directions, `walk` or the notes; `toggle_sprint=1` for Sprint).

</details>

## Change one thing at a time

When something looks or runs wrong, change a single setting and compare the same place in the game. To report a
performance problem, follow [Report slow performance](performance-report.md).
