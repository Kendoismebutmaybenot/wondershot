# Reviewing the desktop Builder

## Entry points

The WPF page router is MainWindow.Page. The Qt equivalent is Builder.show_page. Both transfer focus immediately and replace the current transition. The full-page motion lasts 225 ms and travels 7 logical pixels. Smaller surfaces take 145 ms and travel 3 pixels. The independent press effect takes 110 ms. The desktop reduced-motion preference disables the effects.

| Entry | Destinations and return path |
| --- | --- |
| Home | Your Game, Build Tools, Build, Play, Settings and Update return to the opening control. The temporary version alert returns to the persistent Update control. |
| Your Game | Source folder, NUP and install location each have a controller picker. Mouse and keyboard retain the system picker. On short windows, Game files opens a second step. Back retraces Files and Source. |
| Setup links | Your Game → Build Tools → Build, Build → Your Game and Play → Go to Build. Back restores the link. |
| Settings | Workspace opens a dropdown, then returns to the combo box. It shares the existing workspace preference in Build Tools. |
| Update | Advanced opens the individual actions. Download, install, reopen and game progress follow an explicit click. A failed rebuild offers a separate retry. |
| Build | Progress, cancel confirmation, completion and failure. Back dismisses the topmost dialog first. The log and error text have context menus. Menu or Options opens a focused text control’s menu. |
| Other prompts | Cache absent, delete confirmation, cancel, source and relink problems, running game, launch and update failures use the modal route. Tooltips and popup surfaces use the small transition. |
| External actions | Game Settings and Play start the game. File manager, license links, native dialogs and in-game menus remain external. |

Use mouse, keyboard (Tab, arrows, Space or Enter, Escape) and controller (D-pad or left stick, A or Cross, B or Circle). During a build A or Cross jumps, X or Square selects, and B or Circle asks to stop. Verify neutral input on reconnect and activation, disabled controls, repeated changes of direction, and focus while a dialog is open. Test with motion enabled and disabled in the desktop. Repeat with a small window.

## Offline checks

Use disposable copies only. The fixtures use synthetic inputs. The restart tests execute actual Builder processes with a simulated compiler and local release data.

- On Windows run `python -I tests/builder_navigation.py` on an interactive desktop with .NET 8. The test moves the pointer over its own window. Set `BUILDER_TEST_SDL` to the bundled SDL2 DLL to check identification of a connected controller. Dispatching the simulated actions does not test physical buttons.
- Run `python -I tests/builder_restart.py <Windows-offline-zip>` to use its embedded Python. The fixture exercises both updates, single updates, no updates, retry, wrong stamp, missing NUP, managed and offline checks.
- Run `python -I tests/test_wonder_builder_delta.py` and `python -I tests/test_wonder_linux_update.py` for asset selection, corrupt and incompatible bases, fallback, package ownership, rollback and AppImage reconstruction.
- Run `<AppDir>/usr/python/bin/python3.12 -I -B tests/wonder_linux_gui.py <AppDir>` with a freshly extracted Linux build, then `python3 tests/builder_appimage_restart.py <AppImage>` on Linux. The latter requires squashfs-tools. The Qt checks use the offscreen platform.
- Run the RecompLauncher and platform checks through `python -I -B tests/run_all.py --strict`.

## Packages and timings

Use `WondershotBuilder-Windows-x64-<tag>.zip` for the Windows offline ZIP. For the v0.5.3 bridge only, also publish a byte-identical `WondershotBuilder-v0.5.3.zip` for legacy updaters; see the migration checks in AGENTS.md. The Windows packer writes builder-manifest.json. With `--delta-from <previous-release-folder>`, it also creates `BuilderPatch-<old>-to-<new>.wsdelta` when the toolchains match. Supply clean release folders with manifests, never live installs. For Linux pass the previous standalone AppImage with its matching sidecar. Keep the standalone image and Linux ZIP. Patches have no ZIP or AppImage suffix. Publish the full packages even when a patch is available.

The Windows timing log is logs/builder-update-times.log under the Builder. Base verification is counted in comparison. Replacement includes backup. Linux prints reconstruction, replacement and cleanup timings for the single image.

The Windows measurements below used the same local v0.1.4-alpha.3 → alpha.4 fixtures in both orders. Both releases had the test Builder and updater helpers overlaid to generate manifests. Packages were 393,591,364 and 1,208,999 bytes. Times exclude network, UI, restart and compilation. The benchmark timed removal of the disposable staging directory directly. The running Builder also verifies staging contents before cleanup.

| Mean seconds over two runs | Original full ZIP | Patch |
| --- | ---: | ---: |
| Unpack | 7.161 | 0.013 |
| Compare and prepare | 63.901 | 38.209 |
| Backup and replace | 0.010 | 0.013 |
| Cleanup | 1.951 | 0.049 |
| Total elapsed | 73.044 | 38.284 |
