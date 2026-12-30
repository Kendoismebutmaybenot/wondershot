"""Run with the extracted AppImage's Python and the AppDir as the first argument."""
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
root = Path(sys.argv[1]).resolve() / "usr/share/longshot"
sys.path.insert(0, str(root / "builder/linux"))
import wondershot as launcher
import wonder_gui as gui
from wonder_pad import show_prompts

app = gui.QApplication([])
app.setStyle("Fusion")


def wait(predicate):
    end = time.monotonic() + 30
    while not predicate():
        app.processEvents()
        time.sleep(0.01)
        assert time.monotonic() < end, "GUI did not respond"


with tempfile.TemporaryDirectory() as tmp:
    temp = Path(tmp)
    os.environ["XDG_CONFIG_HOME"] = str(temp / "config")
    os.environ["XDG_DATA_HOME"] = str(temp / "data")
    args = SimpleNamespace(out=temp / "My Build", jobs=1)
    window = gui.Builder(launcher, args, launcher.builder.installed_version(str(root)), False)
    window.show()
    app.processEvents()
    print("GUI ready", window.size(), flush=True)
    assert not window.build.isEnabled()
    for key, opener in zip(("game", "tools", "build", "play", "tools", "update"),
                           [*window.tiles, window.preferences, window.update_action]):
        opener.setFocus()
        window.pads.dispatch(window, "confirm")
        assert window.pages.currentWidget() is window.setup[key][0], key
        if opener is window.update_action:
            window.advanced.setFocus()
            window.pads.dispatch(window, "confirm")
            window.pads.dispatch(window, "back")
            assert window.advanced.hasFocus()
        if opener is window.preferences:
            window.pads.dispatch(window, "confirm")
            app.processEvents()
            assert app.activePopupWidget()
            window.pads.dispatch(app.activePopupWidget(), "back")
            app.processEvents()
            assert not app.activePopupWidget()
        window.pads.dispatch(window, "back")
        assert window.pages.currentWidget() is window.home and opener.hasFocus(), key
    # Ray Reconstruction's box sits under DLSS's and needs it, saved with the other choices.
    assert not window.dlss.isChecked() and not window.dlssd.isChecked()
    window.dlssd.click()
    assert window.dlssd.isChecked() and window.dlss.isChecked()
    assert gui.json.loads(window.settings.read_text())["dlssd310916"] is True
    window.dlss.click()
    assert not window.dlss.isChecked() and not window.dlssd.isChecked()
    assert gui.json.loads(window.settings.read_text())["dlssd310916"] is False
    # DLSS Frame Generation's box needs DLSS too, is saved, and clears with it.
    window.dlssg.click()
    assert window.dlssg.isChecked() and window.dlss.isChecked()
    assert gui.json.loads(window.settings.read_text())["dlssg310916"] is True
    window.dlss.click()
    assert not window.dlss.isChecked() and not window.dlssg.isChecked()
    assert gui.json.loads(window.settings.read_text())["dlssg310916"] is False
    # An install built with DLSS that differs only by Ray Reconstruction is changed without a build.
    window.folder.mkdir()
    for name in ("wonder", "image.bin", "wonder_vk.so", "libSDL2-2.0.so.0"):
        (window.folder / name).touch()
    (window.folder / "wondershot_version.txt").write_text(
        f"version={window.version}\nfiles={window.files_choice()}\ndlss=1\n")
    window.dlssd.click()
    assert window.rr_only and window.build.text() == "APPLY CHANGE" and window.build.isEnabled()
    window.dlss.click()
    assert not window.rr_only and window.build.text() == "REBUILD WONDERSHOT"
    gui.shutil.rmtree(window.folder)
    window.refresh_buttons()
    for ps in (False, True):
        show_prompts(window.pad_hint, ps, True, True)
        assert not window.pad_hint.text() and not window.pad_hint.pixmap().isNull()
        assert ("Square" if ps else "X Select") in window.pad_hint.accessibleName()
        show_prompts(window.pad_hint, ps, True, False)
        assert "Jump" not in window.pad_hint.accessibleName()
    window.pad_hint.clear()
    print("PAD_NAVIGATION_PASS", flush=True)
    window.check(tmp)
    wait(lambda: window.process is None)
    assert not window.build.isEnabled()
    game = temp / "My Game"
    (game / "exefs").mkdir(parents=True)
    (game / "exefs/main").write_bytes(b"NSO0" + bytes(60) + bytes.fromhex(launcher.builder.SUPPORTED_BUILD) + bytes(28))
    heap = game / "romfs/System/HeapSize"
    heap.mkdir(parents=True)
    (heap / launcher.builder.HEAP_DEFS[0]).touch()
    window.check(game)
    wait(lambda: window.process is None)
    assert window.build.isEnabled(), window.status.text()
    portable = window.work()
    assert portable == args.out / "build-workspace"
    window.modes.button(1).click()
    window.portable.click()
    assert window.work().is_relative_to(temp / "data")
    cache_button = next(b for b in window.findChildren(gui.QPushButton) if b.accessibleName() == "Delete Build Cache")
    external = window.work()
    for work in (portable, external):
        (work / "sa/build").mkdir(parents=True)
        (work / "sa/build/object.o").write_bytes(b"object")
        (work / "dump-extracted").mkdir()
        (work / "dump-extracted/keep").write_bytes(b"original")
    save = args.out / "user/save"
    save.mkdir(parents=True)
    (save / "keep").write_bytes(b"progress")
    with patch.object(gui.QMessageBox, "question", return_value=gui.QMessageBox.No) as ask:
        cache_button.click()
        ask.assert_called_once()
        assert (external / "sa/build/object.o").is_file()
    with patch.object(gui.QMessageBox, "question", return_value=gui.QMessageBox.Yes):
        cache_button.click()
        assert not (external / "sa").exists() and (portable / "sa/build/object.o").is_file()
        window.portable.click()
        cache_button.click()
        assert not (portable / "sa").exists()
        window.portable.click()
    assert all((work / "dump-extracted/keep").read_bytes() == b"original" for work in (portable, external))
    assert (save / "keep").read_bytes() == b"progress"
    (external / "sa").symlink_to(save, target_is_directory=True)
    with patch.object(gui.QMessageBox, "information") as info:
        cache_button.click()
        info.assert_called_once()
    assert (save / "keep").read_bytes() == b"progress"
    print("WORKSPACE_CACHE_PASS", flush=True)
    # A process can deliver partial lines, or several messages in one read.
    stream = gui.QProcess(window)
    window.bar.begin()
    window.process = stream
    window.buffer = b"@@stage compile Compiling\n@@files 1 2\n@@pro"
    with patch.object(stream, "readAllStandardOutput", return_value=b"gress 0.6000\n"):
        window.read(stream, False)
    assert window.bar.reported == .6 and "1 of 2 files" in window.percent.text()
    with patch.object(stream, "readAllStandardOutput", return_value=b"@@stage assemble Installing\n@@progress 0.9400\n"):
        window.read(stream, False)
    assert window.bar.reported == .94 and "files" not in window.percent.text()
    window.bar.stop()
    window.process = None
    # A click on the lead runner jumps like A or Cross; a click beside him does nothing.
    track = gui.BuildTrack()
    track.resize(700, 125)
    track.reduced = False
    track.begin()
    track.report(.75)
    track.grab()
    assert not track.lead.isEmpty()

    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    def press(point):
        gui.QApplication.sendEvent(track, QMouseEvent(QEvent.MouseButtonPress, point, track.mapToGlobal(point),
                                                      Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    press(track.lead.center() - QPointF(40, 0))
    assert track.jump_at == float("-inf")
    press(track.lead.center())
    assert track.jump_at > float("-inf")
    track.stop()
    print("PROGRESS_PASS", flush=True)
    (args.out / "wonder.exe").touch()
    window.build.click()
    wait(lambda: window.process is None)
    assert window.pages.currentWidget() is window.error_page and "separate output" in window.details.toPlainText()
    window.back()
    wait(lambda: window.process is None)
    (args.out / "wonder.exe").unlink()
    for name in ("wonder_vk.so", "libSDL2-2.0.so.0", "image.bin"):
        (args.out / name).touch()
    exe = args.out / "wonder"
    exe.write_text('#!/bin/sh\necho "$WONDER_MENU_AT_START" > started\n')
    exe.chmod(0o755)
    window.refresh()
    window.show_setup("play")
    assert window.installed.isVisible()
    window.play(True)
    wait(lambda: (args.out / "started").is_file())
    assert (args.out / "started").read_text().strip() == "1"
    window.close()
    other = gui.Builder(launcher, args, "dev", False)
    wait(lambda: other.process is None)
    assert other.game == str(game) and other.modes.checkedId() == 1 and not other.portable.isChecked()
    other.close()
    print("GUI_FLOW_PASS", flush=True)

    # Reading from the .nup: offered for a .nup only, built with --game-files direct, and a .nup put into the install folder
    # keeps that folder. The packaged make_wonder.py writes the indexes and extracts the executables, nothing of the romfs.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import test_wonder_nup_index as made
    portable_folder = temp / "Direct build"
    (portable_folder / "dump").mkdir(parents=True)
    package = portable_folder / "dump/game.nup"
    made.standard(package)
    os.environ["XDG_CONFIG_HOME"] = str(temp / "config for a new player")
    window = gui.Builder(launcher, SimpleNamespace(out=temp / "Elsewhere", jobs=1), "dev", False)
    wait(lambda: window.process is None)
    window.check(game)
    wait(lambda: window.process is None)
    assert not window.modes.button(2).isEnabled()
    window.check(package)
    wait(lambda: window.process is None)
    assert window.build.isEnabled(), window.status.text()
    assert window.modes.button(2).isEnabled() and window.modes.checkedId() == 2, "preselected for a .nup"
    window.modes.button(1).click()
    window.check(game)
    wait(lambda: window.process is None)
    window.check(package)
    wait(lambda: window.process is None)
    assert window.modes.checkedId() == 1, "the player's own choice stays"
    window.modes.button(2).click()
    with patch.object(gui.QFileDialog, "getExistingDirectory", return_value=str(portable_folder)):
        window.change()
    assert window.folder == portable_folder.resolve(), window.folder
    with patch.object(window, "execute") as run:
        window.start()
        command = run.call_args.args[0]
        assert command[command.index("--game-files") + 1] == "direct"
    window.busy = False
    window.check(game)
    wait(lambda: window.process is None)
    assert window.modes.checkedId() == 0 and not window.modes.button(2).isEnabled()
    window.close()
    # An install built by copying keeps that choice: the Builder offers Play, not a rebuild into another mode.
    old_install = temp / "Copied build"
    old_install.mkdir()
    (old_install / "wondershot_version.txt").write_text(f"version=dev\ngame={package}\nfiles=copy\n", encoding="utf-8")
    os.environ["XDG_CONFIG_HOME"] = str(temp / "config for an existing install")
    window = gui.Builder(launcher, SimpleNamespace(out=old_install, jobs=1), "dev", False)
    window.check(package)
    wait(lambda: window.process is None)
    assert window.modes.checkedId() == 1
    window.close()
    source = launcher.builder.DirectSource(str(package), str(portable_folder))
    source.exefs(str(portable_folder / "build-workspace"))
    source.write(str(portable_folder))
    source.nup.f.close()
    unpacked = sorted(p.name for p in portable_folder.rglob("*") if p.is_file())
    assert unpacked == ["game.nup", "main", "main.npdm", "wondershot_dlc.idx", "wondershot_romfs.idx"], unpacked
    print("DIRECT_NUP_PASS", flush=True)

    # A direct-read install whose .nup moved (issue 52): the one .nup inside the folder that is the very one it was built from is
    # linked again by itself; one chosen in the window is linked without a build when it is that one, and never another .nup.
    def direct_install(folder, nup_file):
        folder.mkdir(parents=True, exist_ok=True)
        for name in ("wonder", "image.bin", "wonder_vk.so", "libSDL2-2.0.so.0"):
            (folder / name).write_bytes(b"x")
        made_from = launcher.builder.DirectSource(str(nup_file), str(folder))
        made_from.write(str(folder))
        made_from.nup.f.close()
        (folder / "wondershot_version.txt").write_text(f"version=v0.1.1-alpha.70\ngame={made_from.stored_path(str(folder))}\nfiles=direct\n",
                                                       encoding="utf-8")
        return folder

    def stamped(folder):
        lines = (folder / "wondershot_version.txt").read_text(encoding="utf-8").splitlines()
        return dict(line.split("=", 1) for line in lines if "=" in line)["game"]

    roms = temp / "roms é"
    roms.mkdir()
    made.standard(roms / "game.nup")
    found_folder = direct_install(temp / "Found install", roms / "game.nup")
    (found_folder / "games").mkdir()
    (roms / "game.nup").replace(found_folder / "games" / "game.nup")
    os.environ["XDG_CONFIG_HOME"] = str(temp / "config relink 1")
    class RelinkBuilder(gui.Builder):
        def execute(self, args, checking):
            # Exercise relink on startup without launching the later dump check.
            pass

    window = RelinkBuilder(launcher, SimpleNamespace(out=found_folder, jobs=1), "dev", False)
    assert stamped(found_folder) == "games/game.nup", stamped(found_folder)
    assert Path(window.game) == found_folder / "games" / "game.nup", window.game
    window.close()

    made.standard(roms / "again.nup")
    chosen_folder = direct_install(temp / "Chosen install", roms / "again.nup")
    new_place = temp / "new roms" / "Super Mario Wonder.nup"
    new_place.parent.mkdir()
    (roms / "again.nup").replace(new_place)
    other_game = temp / "another version.nup"
    made.standard(other_game, seed=4)
    os.environ["XDG_CONFIG_HOME"] = str(temp / "config relink 2")
    window = gui.Builder(launcher, SimpleNamespace(out=chosen_folder, jobs=1), "v0.1.1-alpha.70", False)
    assert not window.game and not window.valid and "not inside" in window.status.text(), window.status.text()
    window.check(other_game)
    wait(lambda: window.process is None)
    assert not window.relink_offered and window.build.text() == "REBUILD WONDERSHOT", window.build.text()
    window.check(new_place)
    wait(lambda: window.process is None)
    assert window.relink_offered and window.build.text() == "RELINK .NUP" and window.build.isEnabled(), window.build.text()
    before = {p.name: p.read_bytes() for p in chosen_folder.iterdir() if p.is_file() and not p.name.endswith((".idx", ".txt"))}
    with patch.object(window, "execute") as build:
        window.primary()
        build.assert_not_called()   # (nothing is built)
    assert Path(stamped(chosen_folder)) == new_place, stamped(chosen_folder)
    assert before == {p.name: p.read_bytes() for p in chosen_folder.iterdir() if p.is_file() and not p.name.endswith((".idx", ".txt"))}
    assert window.build.text() == "PLAY", window.build.text()
    window.close()

    only_nup = temp / "Only a nup"
    only_nup.mkdir()
    made.standard(only_nup / "game.nup")
    os.environ["XDG_CONFIG_HOME"] = str(temp / "config relink 3")
    window = gui.Builder(launcher, SimpleNamespace(out=temp / "Elsewhere 2", jobs=1), "dev", False)
    with patch.object(gui.QFileDialog, "getExistingDirectory", return_value=str(only_nup)):
        window.change()
    assert window.folder == only_nup.resolve(), window.folder   # (a .nup alone is no reason for a Wondershot subfolder)
    window.close()
    print("RELINK_PASS", flush=True)

    # The Builder only offers its update. An older game build is not rebuilt without a click either.
    old, new = "v0.1.1-alpha.52", "v0.1.1-alpha.53"
    (args.out / "wondershot_version.txt").write_text(f"version=v0.1.1-alpha.51\ngame={game}\nfiles=copy\n", encoding="utf-8")
    found = (temp / "Builder.AppImage", (new, "url", 1, "digest"))
    with patch.object(launcher, "find_update", return_value=found), patch.object(launcher, "install") as install, \
         patch.object(launcher, "restart") as restart:
        window = gui.Builder(launcher, args, old, True)
        window.show()
        wait(lambda: window.found is not None and window.process is None)
        assert window.pages.currentWidget() is window.home and not window.busy and window.build.text() == "UPDATE WONDERSHOT"
        install.assert_not_called()

        def ring(widget):   # (the dock ring's top, where it is drawn over the empty area above the icon)
            pixel = widget.grab().toImage().pixelColor(56, 1)
            return pixel.alpha() > 100 and pixel.blue() > 200 and pixel.green() > 150
        gui.Cues.show(False)   # (after a mouse click, a focused dock button shows its ring only on hover)
        window.settings_action.setFocus()
        assert window.settings_action.hasFocus() and not window.settings_action.underMouse()
        assert not ring(window.settings_action) and window.settings_action.property("cues") is False
        window.pads.dispatch(window, "left")
        assert gui.Cues.on
        window.settings_action.setFocus()
        assert ring(window.settings_action) and window.preferences.property("cues") is True
        found[0].write_bytes(b"previous")
        window.update_action.click()
        assert window.primary_update.isVisible() and window.primary_update.text().replace("&&", "&") == "Update Builder & Game"
        window.advanced.click()
        assert window.update_button.isVisible()
        assert window.game_update.isVisible()
        with patch.object(window, "download", return_value=True) as stage, patch.object(window, "start") as start:
            window.game_update.click()
            stage.assert_called_once()
            start.assert_called_once()
            window.clear_game_image()
        install.assert_not_called()

        with patch.object(window, "download", return_value=True):
            window.go_back()
            window.primary_update.click()
            image, token = restart.call_args.args
            assert image == found[0]
            with patch.dict(os.environ, WONDER_UPDATE_TICKET=token):
                plan = launcher.take_ticket(window.config)
                assert plan == window.update_plan(new)
                assert launcher.take_ticket(window.config) is None
            restart.reset_mock()
            window.advanced.click()

        def replace_image(image, update, progress):
            staged = image.with_suffix(".tmp")
            staged.write_bytes(b"replacement")
            os.replace(staged, image)

        install.side_effect = replace_image
        restart.side_effect = OSError("exec failed")
        with patch.object(gui.QMessageBox, "warning") as warning, patch.object(window, "start") as start:
            window.update_builder(window.update_plan(new))
            assert "exec failed" in warning.call_args.args[2]
            assert found[0].read_bytes() == b"previous" and not list(window.config.glob(".resume-*"))
            start.assert_not_called()
        restart.side_effect = None
        restart.reset_mock()

        # The dialog: empty until the first percentage, then one number for the bar and the label.
        dialog = gui.UpdateWindow(window, gui.Update(window, *found))
        dialog.show()
        for bad in (None, -5, 101):
            if bad is not None:
                dialog.report(bad)
            assert dialog.status.text() == "Preparing…" and dialog.bar.value() == 0 and not dialog.percent.isVisible()
        for percent in (0, 21, 50, 99, 100):
            dialog.report(percent)
            assert dialog.bar.value() == percent and dialog.percent.text() == f"{percent}%"
        dialog.hide()

        def downloading(image, update, progress):
            progress(21)

        install.side_effect = downloading
        window.update_button.click()
        restart.assert_called_once_with(found[0])

        def broken(image, update, progress):
            raise ValueError("Linux download failed verification")

        restart.reset_mock()
        install.side_effect = broken
        with patch.object(gui.QMessageBox, "warning") as warning:
            window.update_button.click()
            assert "failed verification" in warning.call_args.args[2]
        restart.assert_not_called()
        assert window.pages.isEnabled() and window.update_button.isEnabled()

        # Closing the dialog flags the download thread and keeps the dialog up until that thread has stopped.
        worker = gui.Update(window, *found)
        dialog = gui.UpdateWindow(window, worker)
        dialog.show()
        dialog.close()
        assert worker.cancelled and dialog.isVisible()
        dialog.hide()

        def cancelled(image, update, progress):
            progress.__self__.cancelled = True
            progress(40)
            raise AssertionError("not cancelled")

        install.side_effect = cancelled
        with patch.object(gui.QMessageBox, "warning") as warning:
            window.update_button.click()
            warning.assert_not_called()
        restart.assert_not_called()
        assert window.pages.isEnabled()
        window.close()
    print("BUILDER_UPDATE_PASS", flush=True)
