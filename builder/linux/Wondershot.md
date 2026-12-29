# Wondershot Builder for Linux (experimental)

This x86-64 AppImage builds the game locally from your own Super Mario Bros. Wonder Nintendo Switch 2 Edition dump (main build ec47e6f8). It includes the compiler, Python and build libraries. You need a recent Linux desktop with glibc 2.35 or newer and a writable game folder with room for the build. Playing requires a Vulkan driver. The AppImage is for native x86-64 Linux only.

## Build and play without a terminal

1. Extract the Linux ZIP, then double-click **Wondershot-Builder-x86_64.AppImage**. If your file manager asks, choose **Run**. If it will not run, open **Properties → Permissions** and enable **Allow executing file as program** or **Is executable**.
2. Drop your own game folder or .nup onto the window, or open **Your Game** and choose it there.
3. In **Your Game**, choose the install location and how the Builder should use your game files. **Build Tools** shows the workspace location. For a linked build, leave your original game files and workspace in place.
4. Open **Build** and click **Build Wondershot**. When it finishes, click **Play**. Next time, open the **Play** tile on HOME. **Game Settings** in the dock starts the game with its settings menu open.

The desktop interface uses Qt and supports X11 and Wayland. Your desktop needs AppImage support, including FUSE for ordinary double-click launches. Some X11 installations also need the XCB cursor library. You can install missing desktop packages through your distribution’s software manager.

The Builder uses Segoe UI and Bahnschrift when available. It includes [Microsoft Selawik 1.01](https://github.com/microsoft/Selawik/releases/tag/1.01) and [Barlow Semi Condensed](https://github.com/google/fonts/tree/main/ofl/barlowsemicondensed) for desktops without those fonts. Their SIL Open Font License files are in `builder/linux/fonts`.

## Optional command line

In a terminal in the download folder, run

```sh
chmod +x Wondershot-Builder-x86_64.AppImage
./Wondershot-Builder-x86_64.AppImage --game "/path/to/game.nup"
./Wondershot-Builder-x86_64.AppImage --play
```

If FUSE is unavailable, use `--appimage-extract-and-run` to start the desktop interface or insert it before the other arguments.

- Use a directory containing exefs and romfs in place of the .nup if already extracted. Add `--check` to validate the input without compiling.
- The default output is `~/Games/Wondershot`. To choose another empty folder, use the same `--out "/path/to/folder"` for building and playing. Keep it separate from the dump and any Windows installation.
- The first compile can take a long time. Try `--jobs 1` on low-memory PCs. Keep the dump and build-workspace in place because the default build links to game data. Use `--game-files copy` for files independent of your original dump, or `--game-files direct` to unpack nothing (below). On hard-link-capable filesystems, copy mode shares storage between a dedicated per-install build workspace and installed ROMFS/DLC on the same volume; existing identical copies are consolidated on the next rebuild. Deleting the private extraction does not remove the installed assets, but keep it for updates. The Builder verifies managed assets and refuses unexpected modifications rather than overwriting them. Do not edit extracted base assets in place; use the mod manager. External extracted folders, shared workspaces, other filesystems or drives use ordinary copies.
- Saves live in the game's user directory. Back them up before testing. Keep the build, logs, game files and saves private.

## Upscaling

**AMD FSR 3.1** is built in. On a supported Vulkan GPU, choose it under **Graphics → Upscaling** in **PC Settings** or the **Insert / F1** menu. It does not need a download. For optional **AMD FSR 4**, check **AMD FSR 4 Super Resolution** under **Build Tools**, or **AMD FSR 4 upscaling** in **Easy Setup**, then build. A Builder packaged with the community provider verifies and installs it automatically. See [Wondershot's upscaling guide](../../README.md#amd-fsr-upscaling).

**Intel XeSS** needs a compatible native libxess.so supplied separately. The native Linux Builder and Easy Setup do not download Intel's Windows DLL. See [XeSS on Linux](https://github.com/Kendoismebutmaybenot/wondershot/blob/main/docs/user/xess-linux.md).

## Experimental online play and HDR

Open **Game settings → Online** to choose a name and connection mode. Then use **Play via Local Wireless** in the game to create or join a room. Linux uses the same room service and WebRTC data channels as Windows. It polls the service for room changes, so updates can take a couple of seconds. Online play requires the system's libcurl.so.4 and trusted HTTPS certificates. Offline play works without libcurl.

**Private relay** is the default. It requires TURN and stops if the service cannot provide a relay. **Direct preferred** can expose your IP address to other players in the room.

At the end of a build, Wondershot opens briefly to capture two shaders locally. The Builder converts them with the included Linux shader tools. If the title screen cannot render, the Builder shows a warning and keeps the game installed. Check `logs/hdr_dump.log` and press **Build again** after fixing the graphics issue. HDR output needs an HDR-enabled desktop and a Vulkan driver that exposes an HDR10 surface. Restart the game after changing its HDR setting.

The Linux preview still needs gameplay, internet multiplayer and HDR display testing on physical hardware.

## Updates

For Batocera or EmulationStation, keep your existing AppImage name and game path. This example uses a renamed AppImage.

```sh
exec ./smbw-recomp.AppImage --play --update --out "/userdata/roms/ports/Super Mario Bros. Wonder (Switch 2 Edition)/smbw-recomp"
```

The update window closes when the game starts. Confirm **Skip update** twice to skip before installation. Without a display, progress goes to the terminal. Use **Users** on HOME to select a user, or append `--profile` followed by the ID shown there. Use `default` for your original saves.

Extract the Linux ZIP first or use the standalone AppImage. Keep the AppImage in a writable folder you own. The desktop interface checks GitHub for newer releases, including alphas. Open **Update** in the HOME dock. Choose **Update Builder & Game** when both are older, or the single available action. **Advanced** lets you update either one separately. Close the game before rebuilding and keep your original game files available. Under RecompLauncher use its update controls.

The desktop Builder verifies the AppImage against the release size and SHA-256. A combined update replaces the image, reopens the Builder and resumes the incremental build only for the selected installation and version. The local ticket expires in two hours and can only be used once. If only the game build fails, use **Retry game update**. Play stays a separate action.

Use the D-pad or left stick to navigate, A or Cross to select and B or Circle to go back. During a build, A or Cross makes the lead runner jump, X or Square selects, and B or Circle asks to cancel. The Builder uses the desktop motion preference. You can also start it with `WONDERSHOT_REDUCED_MOTION=1`.

## Read from the .nup

When you choose a `.nup` in the window, **Read from the .nup** is preselected under Game files (an existing install keeps its own choice). On the command line, pass `--game-files direct`. Only the executables are extracted for the build; the game reads everything else from your `.nup`, which is never changed. It needs the `.nup`, not an extracted folder, and includes the Bellabel Park and Rosalina content when the package has it.

Keep the `.nup`. If it is missing or replaced, the game says so at start. To have a game folder you can move, put the `.nup` into the install folder before building:

```sh
mkdir -p ~/Games/Wondershot && cp "/path/to/game.nup" ~/Games/Wondershot/
./Wondershot-Builder-x86_64.AppImage --game ~/Games/Wondershot/game.nup --out ~/Games/Wondershot --game-files direct
```

After moving the folder, `--play --out "/new/place"` still works: the game finds the `.nup` from its own folder, wherever you start it from, and nothing is rebuilt.

If the `.nup` was **not** inside the folder when you built (the game then remembers where it was), or you moved the `.nup` into the folder afterwards, the game looks inside its own folder at start and takes the one `.nup` that is exactly the one it was built from (same size and same contents index, not just the same name). If there is none, or two, it says so instead of guessing. In the window, choose the `.nup`: when it is the one the install was built from, the big button reads **Relink .nup** and nothing is built. From the command line:

```sh
./Wondershot-Builder-x86_64.AppImage --relink --out "/new/place" --game "/path/to/game.nup"   # --game is optional: without it the .nup inside the folder is used
./Wondershot-Builder-x86_64.AppImage --check-relink --out "/new/place" --game "/path/to/game.nup"   # only say whether it would work
```

Saves, settings, caches and the add-on content are not touched. A different `.nup` (another game version) is refused: use **Rebuild** for that. To build again by hand, point `--game` at the `.nup` in its new place and pass `--game-files direct` again.

On the command line, use `--update` for a Builder update. As before, `--play` rebuilds an older game build from the original dump path and game-files setting before playing. Keep the original dump available. If you moved it, run with `--game` and the original `--out` to set the new path. Updates leave saves in place.

If GitHub is unavailable, the installed Builder still works. Use `--no-update` to skip the update check and the automatic rebuild for one launch. Input validation with `--check` always works offline.

## Packaging from source

Run `python scripts/linux/wonder_appimage.py DEPS Wondershot-Builder-x86_64.AppImage` from the repository with Python 3.11+, Pillow, Git and mksquashfs with zstd and tar input. Use a clean checkout. DEPS is a writable staging directory with these inputs.

Pass `--zip WondershotBuilder-Linux-x86_64-<version>.zip` to also make the Linux release ZIP with its RecompLauncher profile. Keep the standalone image and its sibling `.manifest.json` for the next build. Pass `--delta-from /path/to/previous.AppImage` to generate an optional `.wsdelta` for a matching toolchain. The Builder falls back to the standalone image if the patch fails verification.

- `runtime` from AppImage/type2-runtime x86_64, revision fedfad5, and `python.tar.gz` from the x86_64 standalone stripped CPython release pinned in scripts/linux/deps.sh. Both digests are checked.
- `pinned/` with Linux x86_64 CPython 3.12 wheels for requirements.txt including nx2/prompt_requirements.txt. Use `python3.12 -m pip download --only-binary=:all: --no-deps -r requirements.txt -d DEPS/pinned` on x86_64 Linux.
- `qt-linux/` with PySide6 Essentials and Shiboken. Run `python3.12 -m pip download --only-binary=:all: PySide6-Essentials==6.10.2 -d DEPS/qt-linux` on x86_64 Linux. The packer verifies both wheel digests.
- The linux-x64 archives in tools.lock, named emsdk.zip, ffmpeg.zip, sdl2.zip, sysroot.zip and cpm.zip. The packer verifies each digest and preserves Unix symlinks.
- `renhdrum.so`: run `python3 -I scripts/renhdrum.py build --target linux --linker gcc --out DEPS/renhdrum.so` on a Linux build host. The AppImage bundles the checked library and the Builder copies it next to the game. Users do not need Rust.
- `liba64emit.so` and `zbic.so` built from this checkout using the native helper steps in scripts/linux/appimage.sh. Copy the two shared libraries into DEPS before packaging.
- Extract the Debian 12 amd64 packages `glslang-tools` (12.0.0-2) and `spirv-cross` into `DEPS/debtools` with `dpkg-deb -x`. The packer checks both binary hashes and includes the copyright notices.
- For the online archive, verify `third_party/wonder-online/sources.zip` against its adjacent manifest and extract it to `DEPS/netdeps`. Use Clang, CMake, Ninja, libcurl development headers and the same Linux target ABI as the game. The AppImage includes the dependency sources and their license notices.

```sh
cmake -S host/wonder_online -B DEPS/netbuild -G Ninja -DCMAKE_BUILD_TYPE=Release -DWONDER_DEPS="$PWD/DEPS/netdeps"
cmake --build DEPS/netbuild --target wonder_online -j4
python scripts/linux/wonder_online_archive.py DEPS/netbuild
```

For a smoke test, extract with `--appimage-extract` and run `squashfs-root/AppRun --help`. Run `tests/wonder_linux_smoke.sh` under Linux with the extracted root as its argument to exercise offline compilation, assembly and launching with synthetic data.

### Optional Linux FSR 4 provider for releases

Build the pinned [fsr4-vk](https://github.com/Astyyyyy/fsr4-vk) revision named in
`scripts/wonder_linux_fsr4.py`, including its pinned submodules. Use the upstream
setup/build commands with the MIT-listed DLL from the official AMD SDK v2.3.0
archive. That build checks the expected input DLL hash; do not substitute another
SDK or an unverified binary. Link against the Builder’s glibc 2.35 sysroot
with static libstdc++ and libgcc; the bundle generator checks the ABI.

Generate the bundle and corresponding source archive:
```sh
python3 -I scripts/linux/wonder_fsr4_bundle.py /path/to/fsr4-vk \
  /path/to/amd_fidelityfx_upscaler_dx12.dll \
  /path/to/fsr4-vk/build/linux/amd_fidelityfx_upscaler_vk.so \
  DEPS/fsr4-linux Wondershot-FSR4-Linux-source.tar.gz
```

The Linux AppImage packer requires this directory for a release version (override
the location with `--fsr4-bundle`). Offer the
matching source archive alongside the Linux release downloads. The AppImage
carries the provider, notices and digests; only builds that opt in install it.
A development package may omit this bundle. Test both checked and unchecked
Easy Setup and standalone Builder paths before publishing.
