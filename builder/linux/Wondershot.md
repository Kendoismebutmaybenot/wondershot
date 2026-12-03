# Wondershot Builder for Linux (experimental)

This x86-64 AppImage builds the game locally from your own Super Mario Bros. Wonder Nintendo Switch 2 Edition dump (main build ec47e6f8). It includes the compiler, Python and build libraries. You need a recent Linux desktop with glibc 2.35 or newer and a writable game folder with room for the build. Playing requires a Vulkan driver. The AppImage is for native x86-64 Linux only.

## Playing

In a terminal in the download folder, run

```sh
chmod +x Wondershot-Builder-x86_64.AppImage
./Wondershot-Builder-x86_64.AppImage --game "/path/to/game.nup"
./Wondershot-Builder-x86_64.AppImage --play
```

On desktops with Zenity, opening the executable AppImage also offers a .nup picker on first use and starts the default game on later launches. The terminal works without Zenity. If FUSE is unavailable, insert `--appimage-extract-and-run` before the Builder arguments.

- Use a directory containing exefs and romfs in place of the .nup if already extracted. Add `--check` to validate the input without compiling.
- The default output is `~/Games/Wondershot`. To choose another empty folder, use the same `--out "/path/to/folder"` for building and playing. Keep it separate from the dump and any Windows installation.
- The first compile can take a long time. Try `--jobs 1` on low-memory PCs. Keep the dump and build-workspace in place because the default build links to game data. Use `--game-files copy` for independent copies.
- Saves live in the game's user directory. Back them up before testing. Keep the build, logs, game files and saves private.
- This preview skips Windows HDR shader generation and the Windows online service. Native gameplay still needs validation on a Vulkan PC.

## Automatic updates

Extract the Linux ZIP first or use the standalone AppImage. Keep the AppImage in a writable folder you own and launch it to build or play. It checks GitHub for newer releases, including alphas, downloads the standalone Linux AppImage, verifies the size and SHA-256 against GitHub's release metadata, and replaces itself. Launching the compiled game directly skips this check.

When your game build is older, the updated Builder uses the original dump path and link or copy setting to rebuild before playing. Keep the original dump available. If you moved it, run with `--game` and the original `--out` to set the new path. Updates leave saves in place.

If GitHub is unavailable, the installed Builder still works. Use `--no-update` to skip both the network check and automatic rebuild for one launch. Input validation with `--check` always works offline.

## Packaging from source

Run `python scripts/linux/wonder_appimage.py DEPS Wondershot-Builder-x86_64.AppImage` from the repository with Python 3.11+, Pillow, Git and mksquashfs with zstd and tar input. Use a clean checkout. DEPS is a writable staging directory with these inputs.

- `runtime` from AppImage/type2-runtime x86_64, revision fedfad5, and `python.tar.gz` from the x86_64 standalone stripped CPython release pinned in scripts/linux/deps.sh. Both digests are checked.
- `pinned/` with Linux x86_64 CPython 3.12 wheels for requirements.txt including nx2/prompt_requirements.txt. Use `python3.12 -m pip download --only-binary=:all: --no-deps -r requirements.txt -d DEPS/pinned` on x86_64 Linux.
- The linux-x64 archives in tools.lock, named emsdk.zip, ffmpeg.zip, sdl2.zip, sysroot.zip and cpm.zip. The packer verifies each digest and preserves Unix symlinks.
- `liba64emit.so` and `zbic.so` built from this checkout using the native helper steps in scripts/linux/appimage.sh. Copy the two shared libraries into DEPS before packaging.

For a smoke test, extract with `--appimage-extract` and run `squashfs-root/AppRun --help`. Run `tests/wonder_linux_smoke.sh` under Linux with the extracted root as its argument to exercise offline compilation, assembly and launching with synthetic data.
