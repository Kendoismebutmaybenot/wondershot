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
    cache_button = next(b for b in window.findChildren(gui.QPushButton) if b.text() == "Delete build cache…")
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
    window.process = stream
    window.buffer = b"@@stage compile Compiling\n@@files 1 2\n@@pro"
    with patch.object(stream, "readAllStandardOutput", return_value=b"gress 0.6000\n"):
        window.read(stream, False)
    assert window.bar.value() == 600 and "1 of 2 files" in window.percent.text()
    with patch.object(stream, "readAllStandardOutput", return_value=b"@@stage assemble Installing\n@@progress 0.9400\n"):
        window.read(stream, False)
    assert window.bar.value() == 940 and "files" not in window.percent.text()
    window.process = None
    print("PROGRESS_PASS", flush=True)
    (args.out / "wonder.exe").touch()
    window.build.click()
    wait(lambda: window.process is None)
    assert window.pages.currentIndex() == 3 and "separate output" in window.details.toPlainText()
    window.back()
    wait(lambda: window.process is None)
    (args.out / "wonder.exe").unlink()
    for name in ("wonder_vk.so", "libSDL2-2.0.so.0", "image.bin"):
        (args.out / name).touch()
    exe = args.out / "wonder"
    exe.write_text('#!/bin/sh\necho "$WONDER_MENU_AT_START" > started\n')
    exe.chmod(0o755)
    window.refresh()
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
