# Wondershot

<a href="https://recomplauncher.com/game/wondershot"><picture><source media="(prefers-color-scheme: dark)" srcset="https://recomplauncher.com/assets/press/launcher/badge-light.svg"><img alt="Get it on RecompLauncher" src="https://recomplauncher.com/assets/press/launcher/badge-dark.svg" height="48"></picture></a>

>**Windows x64 (alpha) · Linux x86-64 (experimental)**<br>
[Download the Builder](https://github.com/Kendoismebutmaybenot/wondershot/releases) · [Get it on RecompLauncher](https://recomplauncher.com/game/wondershot)

## Features

- **[Online Campaign](#online-play) with rollback netcode**: two to four players on separate PCs play the campaign together with one shared camera. Your own character answers at once, at whatever frame rate each PC runs. Windows and Linux players can join each other, and guests' saves are never changed.
- **High FPS** with an adjustable frame-rate cap. Jumps, input windows, the camera and the game's timers keep their 60 FPS timing at higher frame rates. 240 FPS is tested; switch to 60 FPS if a level misbehaves.
- **Full resolution**: the game's own dynamic resolution is off, so the 3D never drops below the resolution you choose.
- **Hardware ray tracing** (optional, off by default): ray-traced shadows, bounced light, reflections and glow on supported graphics cards. Turn it on under **Graphics → Ray Tracing**.
- **The game's own Local Wireless, online (experimental)**, for main campaign levels and Bellabel Park activities, with optional room codes. Choose private relay or a direct connection.
- **Local multiplayer** for up to four players.
- **HDR** with in-game controls and **DualSense HD haptics** over USB.
- **Upscaling and anti-aliasing** with [NVIDIA DLSS and DLAA](#optional-nvidia-dlss), [AMD FSR](#amd-fsr-upscaling) or [Intel XeSS](#intel-xess-super-resolution-on-windows), on supported GPUs. FSR 3.1 is built in on Windows and Linux; DLSS, FSR 4 and XeSS (on Windows) are optional extras you tick before building.
- **[NVIDIA DLSS Ray Reconstruction](#optional-nvidia-dlss)** (optional, off by default) on supported GeForce RTX GPUs: NVIDIA's AI denoiser for the ray-traced lighting, shadows and reflections, with Presets F and E. Needs ray tracing on and DLSS or DLAA as the upscaler. Turn it on under **Graphics → Upscaling**.
- **Frame generation** (off by default): NVIDIA DLSS Frame Generation on GeForce RTX 40 and newer (optional, ticked before building) or AMD FSR Frame Generation, built in, on any supported GPU. It shows made frames between the game's own for smoother motion; the game itself runs no faster and input delay grows a little. Turn it on under **Graphics → Upscaling**.
- **PC Settings in the game's own Options menu**: display, graphics, performance, audio, controls, system and cheats, drawn in Wonder's style, from the world map's menu or the pause menu. Changes apply and save at once, and settings that need a restart ask for one when you leave.
- **Achievements**: 48 of Wondershot's own, for the story, collecting, Bellabel Park, challenges, coins and co-op. Open them with the Achievements button on the world map's Main Menu or the trophy in a course's pause menu. They are kept for each user, work offline, and are sent to RecompLauncher when it started the game. The unlock notice can be turned off.
- **Quit Game in the game's own pause menus**: under Exit Course in a course and under Return to Title on the world map. It asks first, then closes the game.
- **PC settings on the title screen**: a cogwheel where the Switch 2 Edition has "Launch Nintendo Switch edition". It opens the game's own Options menu on PC Settings, and B goes back to the title.
- **F1 / Insert or start and select** opens recomp settings in game.
- **Character customisation**: skins for Mario, Luigi, Peach, Daisy and Rosalina, any colour for each Toad and Yoshi, or your own custom colours. They carry over to power-ups, Wonder transformations, icons and standees.
- **[Mods](#mods)**: find Super Mario Bros. Wonder mods on GameBanana in the Builder, or import your own ZIP, RAR, 7z or folder. Mods made for the Switch 1 game are converted for the Switch 2 Edition automatically.
- **Every language of the game**, Thai included, for its texts and for Wondershot's own menus. All of Thai needs add-on content 1.2.1 in your dump; with an older one, the game's own Thai is used and the rest (such as Bellabel Park) stays English. Thai plays the English (US) voices, as on the console.
- **Offline cheats** for every local player: 99 Lives, Invincibility, Moon Jump, Super Speed (2x to 10x), Duplicate characters (each copy can have its own look) and Yoshi & Nabbit damage.

## Setup

**You need:** a Vulkan-capable PC and your own Switch 2 Edition dump (build `ec47e6f8`), either as a `.nup` or as a folder containing `exefs` and `romfs`. The Switch 1 version won't work. No game files are included.

1. **RecompLauncher:** Open Wondershot and choose **Easy Setup**. **Standalone:** Extract the Builder, then run `WondershotBuilder.exe` on Windows or the AppImage on Linux.
2. Select your dump and install folder, then start the build. Easy Setup defaults to **Read from the .nup** on Windows and Linux. Keep the original archive available for Play and updates. If you move it, select the same file again in Easy Setup to relink it. Extracted folders still use a local copy. The first build can take a while. The standalone Builder includes the tools and can build offline.
3. **Wondershot may open briefly to generate HDR shaders.** The Builder then precompiles shader programs from your own dump and prepares a cache for your GPU before you play. This reduces first-time shader stutter; new or missed effects may still compile in play. When the Builder finishes, click **Play**.

If you chose to link your game files instead of copying them, leave them where they are. Copy mode avoids storing a second physical copy of Builder-owned ROMFS and DLC in a dedicated build workspace on the same hard-link-capable volume. Existing matching copies are consolidated when you rebuild. External extracted folders, shared build workspaces and filesystems without hard links use independent copies. Managed assets share storage with their private build source: use the mod manager rather than editing base assets in place. If modified assets cannot be verified, the Builder leaves them untouched and asks you to select a clean source or install folder. With a `.nup`, the standalone Builder preselects **Read from the .nup**: nothing is unpacked, so keep the `.nup` (inside the install folder if you want to move both together: the game finds it from its own folder wherever you move it). If the `.nup` moved and the game cannot find it, choose it in the Builder: when it is the one the game was built from, the big button reads **Relink .nup** and nothing is built again. See the [Linux setup guide](builder/linux/Wondershot.md) for AppImage requirements. For bug reports, include your Wondershot version and `logs/wondershot.log`.

Built on [Longshot](https://git.magicbean.dev/MagicBeanDev/Longshot), with contributions and techniques from [SuperWonders](https://github.com/vfjoo888/SuperWonders) and [RenoDX](https://github.com/clshortfuse/renodx). DualSense haptics use [RenHDrum](https://github.com/trzz1214/RenHDrum). AI assisted development. [GPL-3.0](LICENSE). Not affiliated with Nintendo.

### Optional NVIDIA DLSS

Review the [NVIDIA RTX SDKs licence](https://github.com/NVIDIA/DLSS/blob/9981c6350dc58c0ce21f024fd65e31e851c31689/LICENSE.txt) before checking the box to accept it.

- **RecompLauncher** — Update RecompLauncher and Wondershot, then open **Easy Setup**. On Windows and Linux with a detected RTX GPU, check **NVIDIA DLSS Super Resolution and DLAA** before selecting **Set Up**. If you already built the game without DLSS, rerun setup with the box checked.
- **Standalone Builder** — Open **Build Tools**, check **NVIDIA DLSS and DLAA (RTX)** and build or rebuild Wondershot.
- **DLSS Ray Reconstruction** (optional, about 48 MB) — check it under DLSS in the same places; it turns DLSS on too. It is NVIDIA's denoiser for the ray traced light. Then turn on **Ray Reconstruction** in the game under **Graphics → Upscaling**, below DLSS Model, with ray tracing on and DLSS or DLAA chosen (not Ultra Quality). A game already built with DLSS does not need building again.
- **DLSS Frame Generation** (optional, GeForce RTX 40 and newer) — check **NVIDIA DLSS Frame Generation** under DLSS in the same places; it turns DLSS on too and downloads parts of NVIDIA Streamline (about 12 MB), under the [Streamline licence](https://github.com/NVIDIA-RTX/Streamline/blob/v2.14.16/license.txt). Adding it on Windows builds the game again. Then choose **Frame Generation** in the game under **Graphics → Upscaling**.
- **AMD ML Frame Generation** (optional, about 37 MB, Radeon RX 9000 on Windows 11) — check it under **AMD FSR 4**. AMD FSR Frame Generation itself needs no download.

The first enabled build downloads the required files from NVIDIA on GitHub and caches them for offline reuse. The standard build works offline without the SDK. Do not share the built game folder.

Linux DLSS gameplay has not been verified.

Open **Graphics → Upscaling** in **PC Settings** or the **F1 / Insert** menu. **Off** keeps the game's original rendering. **NVIDIA DLSS** lists its supported modes under **Upscaling quality**, including **DLAA** at native output size. **DLSS Model** applies only to DLSS and DLAA. The temporal upscalers use their own anti-aliasing; turning upscaling off restores your saved SMAA choice.

DLSS starts with Preset M. When NVIDIA reports an override, the model row shows the applied preset with the requested one in parentheses. A question mark means NGX did not confirm the hint. Motion vectors run automatically with DLSS and DLAA. **Debug → Show motion vectors** replaces the scene with a diagnostic view for the current session. Neutral grey represents little motion. Switch it off to resume normal rendering. The `Wonder DLSS` and `Wonder DLAA` lines in `logs/wondershot.log` record resolution, model, evaluation and fallback.

### Intel XeSS Super Resolution on Windows

In the standalone Builder, open **Build Tools** and check **Intel XeSS Super Resolution**; in RecompLauncher, check the same option in **Easy Setup**. Review the [Intel XeSS licence](https://github.com/intel/xess/blob/de0fb9c1c510661c571164e1418ceca8101dab69/LICENSE.txt) and build or rebuild. This downloads Intel's verified Windows runtime and both notices, not a frame-generation component. The option is off by default and the game can still be built offline without it. Then choose **Intel XeSS** under **Graphics → Upscaling** on a compatible GPU. The Windows DLL is not a native Linux provider. For the requirements for a separately supplied native library, see [XeSS on Linux](https://github.com/Kendoismebutmaybenot/wondershot/blob/main/docs/user/xess-linux.md).

### AMD FSR upscaling

**FSR 3.1** is built in on both Windows and Linux, with no licence prompt or download. In the game's **PC Settings** or **F1 / Insert** menu, go to **Graphics → Upscaling** and choose **AMD FSR 3.1** when your GPU supports it.

**FSR 4 on Windows** requires a supported GPU and driver as well as the optional Windows runtime. Review the [AMD FSR SDK licence](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/blob/7539ae8b6568ad29ed78a753404351daf3b5cca7/Kits/FidelityFX/docs/license.md) before checking the box:

- **Standalone Windows Builder:** In **Build Tools**, check **AMD FSR 4 Super Resolution**, then build or rebuild Wondershot.
- **RecompLauncher on Windows:** In **Easy Setup**, check **AMD FSR 4 upscaling** and run setup again if Wondershot is already installed.

The first build with the box checked downloads AMD's verified runtime and keeps it for future builds. Wondershot offers **AMD FSR 4** in its **Upscaling** menu only when the runtime supports your GPU. If it doesn't appear, try **AMD FSR 3.1** instead; that works on supported GPUs from AMD, NVIDIA and Intel.

**FSR 4 on Linux** uses the community [fsr4-vk](https://github.com/Astyyyyy/fsr4-vk) Vulkan provider rather than AMD's Windows DLLs. In the Linux Builder, check **AMD FSR 4 Super Resolution** under **Build Tools**. In RecompLauncher on Linux, check **AMD FSR 4 upscaling** in **Easy Setup**. Build or rebuild; setup verifies and installs the provider automatically. No additional download or file picker is needed with a Builder that includes the provider. The game only offers FSR 4 if the GPU and provider pass its checks. Leave the box unchecked to keep using FSR 3.1.

**Upscaling quality** offers **Quality**, **Balanced**, **Performance**, **Ultra Performance** and **Native AA** for FSR, as supported on your hardware. Start with **Quality** to upscale from a lower resolution; **Native AA** keeps the full render resolution and uses FSR for anti-aliasing. These are upscaling and anti-aliasing options, not frame generation.

### Amiibo
Choose the folder containing your own .bin or .nfc tag dumps in **Insert / F1 → NFC** or **PC Settings → System**. Select a tag, then choose **Tap tag**. Longshot Launcher isn't required. If a Linux desktop has no Zenity or KDialog folder picker, put the files in the active user profile's nfc folder (normally user/nfc), or set WONDERSHOT_NFC_DIR to the folder before launching.

## Local users

After rebuilding, open **Users** on the Builder home screen. **Play as this user** sets the user for the next launch. Select a row to see its launch ID, rename it or change its picture. Your original user is **default**. Existing saves stay in place. New users start with empty saves and their own online identity. The game files, build, settings and shader caches are shared.

In the game, open **PC Settings → System** or **Insert → Gameplay**. Choose **Add user**, or choose a **User** and then **Switch user**. Save first. Confirm twice to restart the game with that user. This also works in RecompLauncher. The game remembers the selection. You can have up to 16 users. Deleting a user requires confirmation and sets their files aside under `profiles-deleted`. You cannot delete the original user.

For Playnite, EmulationStation or a shortcut, use the ID shown in **Users**. For example, `wonder.exe --profile default` opens the original user. On Linux use `./wonder --profile default`. Run the game with `--profiles list` to list IDs without starting gameplay. RecompLauncher's launch options also accept `--profile ID`.

### Updating before play

Standalone Builders accept `--play --update --out "path to your game folder"`. You can append `--profile ID`. The progress window shows the update and any rebuild, then starts the game. To skip an update, confirm **Skip update** twice before installation starts. Without a desktop, progress goes to the terminal. RecompLauncher manages its own updates.

## Mods

Open the Builder and choose **Mods**.

- **Find on GameBanana** lists the mods for Super Mario Bros. Wonder with their pictures, authors and licences. **Install** downloads one from GameBanana, converts it if it was made for the Switch 1 game, and switches it on.
- **Installed mods** switches mods on and off, changes their order, checks for updates and removes them. **Import file** and **Import folder** (or dropping either on the window) install a mod you already have.

Most mods work the next time you start the game, without building it again. Your game files are never changed: removing a mod brings the original back. When two mods change the same file, their changes are put together where possible. Otherwise you choose which one wins.

You don't need a Switch 1 copy of the game. A mod that only works in part is installed switched off, and **Details** lists what is missing. Mods that change the Switch 1 game's program code can't be converted. See the [mods guide](docs/user/wondershot-mods.md).

## Online play

Online play is experimental. No Nintendo account or port forwarding is required. There are two ways to play:

- **Online Campaign**: two to four players play the host's campaign together, as on one couch, with one shared camera. Each PC runs and draws the game itself.
- **The game's own Local Wireless, online**: its game rooms, for main campaign levels and Bellabel Park activities. Everyone has their own camera and their own world.

Update Wondershot on every PC first. To set the name other players see, open **F1 / Insert → Online → Edit profile**.

**Online Campaign**

1. Save in the game. On the world map, open the Main Menu, choose the network button, then **Online Campaign**.
2. Choose how to connect. **Private relay** hides your IP address and is best for public rooms. **Direct connection** has less delay and is best for private rooms with friends, who can learn your IP address. You are asked each time, and **Connection** in the lobby changes it too.
3. The host creates a private or public room. Everyone else joins with the room's code or from the list of public rooms.
4. The host chooses **Start Online Campaign**. The game restarts for everyone, from the host's last save. The host then starts the game as usual: **Local Multiplayer** and the number of players are already chosen.

Everyone needs the same Wondershot version and the same mods. Mods that only change how the game looks can differ. Progress is saved to the host's save, and the host's save from before the session is kept as a backup. Guests' own saves are never changed. **Input response** in the lobby is **Standard** at first: the game waits for the other players' controls, so your character can answer a little late. **Rollback (experimental)** does not wait, which lowers the delay, but it can stutter and needs a fast PC. A PC that falls behind goes back to Standard by itself for a while. Each player can choose their own. Each player keeps their own frame rate cap, but in-between frames cost more than offline, so a busy level may run below a high cap. The picture is 16:9, and the game's speed is that of the slowest PC. Each player's Wondershot settings stay their own: open them with **F1 / Insert**. If a player's connection is lost for good, the others can play on; to bring the player back, start a new session.

To leave, choose **Quit Game** in the game's pause menu or close the window: only you leave, and Wondershot opens with your own save the next time. When a guest leaves, the others play on. When the host leaves, the session ends and the guests' games restart with their own saves. Progress stays with the host.

**The game's own Local Wireless, online**

1. Everyone needs compatible game data with the Bellabel Park add-on.
2. Choose the network button in the Main Menu, then **Game Rooms**. Choose **Private relay** or **Direct connection**, as above. The host creates a room and can set a four-digit code. Everyone else joins from the room list. Once everyone has joined, choose a story level from the world map to play it together.

You only see rooms of players whose mods change the gameplay in the same way as yours.

Skins, Toad colours and Yoshi colours are shown to everyone in both.

**Profile picture:** Open **PC Settings → Profile** or **Insert → Profile** to choose a local PNG or JPEG
(up to 8 MiB, 4096 pixels per side and 8 megapixels). Confirm the center-cropped square preview or cancel to keep the old
picture. **Reset picture** restores the game's default. Only the new 256 × 256 portrait is saved beside the local profile;
the original filename and image metadata are not saved. The picture is not sent to other players. On Linux the chooser
uses GTK 3 on the desktop, as does the window a room code is typed in.

If minigames repeatedly show connection warnings above 60 FPS, try a 60 FPS cap.

## Credits

- **[SuperWonders](https://github.com/vfjoo888/SuperWonders)** by vfjoo888: the Switch 1 high-FPS camera, keep-jump, and [Dolphin Kick counter fixes](https://github.com/vfjoo888/SuperWonders/commit/da6861d1b181f95135df37be2641d2e9539d37c1), adapted for Switch 2 Edition. SuperWonders, by vfjoo888 and BelmanteGu, is also the base for the **Moon Jump**, **Invincibility** and **99 Lives** cheats. Wondershot's HDR and [SMAA 1x](https://github.com/vfjoo888/SuperWonders/commit/9f13bc9dbd3631a3cee6dbcda0daab5ece9658ae) build on the Switch 1 implementation.
- **[True Ultrawide & FPS](https://gamebanana.com/mods/757319)** by Jbuck7: a behavioural reference for the high-FPS timing and ultrawide corrections. Wondershot's own are written separately, and none of the mod's code or patches is included.
- **[SMAA 1x Ultra](https://github.com/iryoku/smaa)** by Jorge Jimenez et al. supplies the reference blend-weight algorithm and lookup tables.
- **[Longshot](https://git.magicbean.dev/MagicBeanDev/Longshot)** by MagicBeanDev: the foundation for Wondershot's recompiler, runtime, and renderer. See the [original Longshot README](docs/LONGSHOT_README.md) and [third-party directory](third_party/) for the projects Longshot builds on.
- **[RenoDX](https://github.com/clshortfuse/renodx):** inspiration for the HDR approach.
- **[RenHDrum](https://github.com/trzz1214/RenHDrum)** by trzz1214: wired DualSense HD haptics.
- **[Recomp Achievements](https://github.com/elripalda/RecompAchievements)** by Ripalda: the achievements SDK in the game executable.
- **[Mario Kart World Recomp](https://github.com/adriadam10/mkw-recomp)** by adriadam10: the model for the mod manager's design.
- **[Wonder RSTB Upgrader](https://github.com/Vadenimo/Wonder-RSTB-Upgrader)** by Vadenimo: a reference for the game's resource size tables.
- **[7-Zip](https://www.7-zip.org/)** by Igor Pavlov: unpacks mod archives. It is under the GNU LGPL with the unRAR restriction, and its licence comes with the Builder.
- **[GameBanana](https://gamebanana.com/games/18604)** and its mod authors. Mods are downloaded from there when you choose them, and none come with Wondershot. Each mod stays under its author's licence.

## AI assistance

AI was used to assist in writing code for this project. All of it was reviewed and tested by the author.
