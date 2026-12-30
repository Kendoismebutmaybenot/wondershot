"""Exercise the Linux Builder's actual controller dispatcher and GUI on an extracted AppImage."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

os.environ["QT_QPA_PLATFORM"] = "offscreen"
image = Path(sys.argv[1]).resolve()
tools = image / "usr/share/longshot"
sys.path.insert(0, str(tools / "builder/linux"))

import wondershot as launcher  # noqa: E402
import wonder_gui as gui  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402

app = gui.QApplication([])
app.setStyle("Fusion")


def run(tmp):
    os.environ["XDG_CONFIG_HOME"] = str(tmp / "config")
    os.environ["XDG_DATA_HOME"] = str(tmp / "data")
    window = gui.Builder(launcher, SimpleNamespace(out=tmp / "test-install", jobs=1),
                         launcher.builder.installed_version(str(tools)), updates=False)
    window.show()
    app.processEvents()
    def send(key):
        active = app.activePopupWidget() or app.activeModalWidget() or window
        window.pads.dispatch(active, key)
        app.processEvents()
        return app.focusWidget()
    def assert_focus(widget, expected):
        assert widget is expected, (type(widget).__name__, getattr(widget, "text", lambda: "")(),
                                    type(expected).__name__, getattr(expected, "text", lambda: "")())
    # Open the real section with the pad. Exercise every control, including the link
    # and footer/header navigation, without manually seeding each focus destination.
    window.tiles[1].setFocus()
    send("confirm")
    assert_focus(app.focusWidget(), window.dlss)
    page = window.setup["tools"][0]
    terms = next(w for w in page.findChildren(gui.QLabel) if w.openExternalLinks())
    build = next(b for b in page.findChildren(gui.QPushButton) if "Build" in b.text())
    # Down follows the left column, then Build, then Back, and Down from Back returns to where the page starts.
    for cycle in range(3):
        for target in (terms, window.dlssd, window.dlssg, window.fsr4, build, window.home_button, window.dlss):
            assert_focus(send("down"), target)
            assert target.property("cues") is True
    assert_focus(send("up"), window.home_button)
    window.dlss.setFocus()
    assert_focus(send("right"), window.portable)
    assert_focus(send("down"), build)
    assert_focus(send("up"), window.portable)
    assert send("left") in (window.dlss, terms, window.dlssd, window.dlssg, window.fsr4)
    window.dlss.setFocus()
    assert_focus(send("down"), terms)
    # Intercept Qt's normal external link action, rather than opening a browser.
    terms.setOpenExternalLinks(False)
    links = []
    terms.linkActivated.connect(links.append)
    send("confirm")
    app.sendEvent(terms, QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier))
    assert len(links) == 2 and links[0] == links[1] and links[0].endswith("/LICENSE.txt"), links
    assert not window.dlss.isChecked()
    # Ray Reconstruction brings DLSS with it, and goes with it
    assert_focus(send("down"), window.dlssd)
    assert not window.dlssd.isChecked()
    send("confirm")
    assert window.dlssd.isChecked() and window.dlss.isChecked()
    assert window.update_plan(window.version)["dlssd"]
    window.dlss.click()
    assert not window.dlssd.isChecked() and not window.dlss.isChecked()
    # Frame Generation does the same
    window.dlssd.setFocus()
    assert_focus(send("down"), window.dlssg)
    assert not window.dlssg.isChecked()
    send("confirm")
    assert window.dlssg.isChecked() and window.dlss.isChecked()
    assert window.update_plan(window.version)["dlssg"] and not window.dlssd.isChecked()
    window.dlss.click()
    assert not window.dlssg.isChecked() and not window.dlss.isChecked()
    window.dlssg.setFocus()
    assert_focus(send("down"), window.fsr4)
    assert not window.fsr4.isChecked()
    send("confirm")
    assert window.fsr4.isChecked() and window.update_plan(window.version)["fsr4"]
    send("confirm")
    assert not window.fsr4.isChecked()
    assert_focus(send("down"), build)
    send("confirm")
    assert window.pages.currentWidget() is window.setup["build"][0]
    assert_focus(send("back"), build)
    assert_focus(send("back"), window.tiles[1])
    # Preferences shares the Build Tools page, but only the visible workspace
    # combo should be in its graph. The popup owns its own arrows and Back.
    window.preferences.setFocus()
    send("confirm")
    assert_focus(app.focusWidget(), window.workspace_choice)
    assert_focus(send("down"), build)
    assert_focus(send("up"), window.workspace_choice)
    send("confirm")
    assert app.activePopupWidget()
    send("down")
    send("back")
    assert not app.activePopupWidget()
    assert_focus(send("back"), window.preferences)
    # A page whose main button is disabled starts on the next action, never on Back, and a row's end stays put.
    window.show_setup("build")
    app.processEvents()
    assert_focus(app.focusWidget(), window.build_source)
    assert_focus(send("right"), window.build_source)
    assert_focus(send("left"), window.build_source)
    assert_focus(send("up"), window.home_button)
    assert_focus(send("down"), window.build_source)
    window.show_home()
    window.show_setup("play")
    app.processEvents()
    assert_focus(app.focusWidget(), window.go_build)
    # A long log scrolls before Up and Down leave it.
    window.details.setPlainText("\n".join(f"line {i}" for i in range(300)))
    window.show_page(window.error_page, window.details)
    app.processEvents()
    bar = window.details.verticalScrollBar()
    assert bar.value() == 0
    assert_focus(send("down"), window.details)
    assert bar.value() > 0
    bar.setValue(bar.maximum())
    assert send("down") is not window.details
    # The folder picker opens a folder on its first child and returns to it from the parent.
    for name in ("a", "b/inner"):
        (tmp / "pick" / name).mkdir(parents=True)
    picker = gui.Picker(window, False, tmp / "pick")
    assert picker.list.currentRow() == 2
    picker.list.setCurrentRow(3)
    picker.choose()
    assert picker.folder.name == "b" and picker.list.currentRow() == 2
    picker.list.setCurrentRow(0)
    picker.choose()
    assert picker.list.currentRow() == 3
    picker.close()
    window.close()
    print("LINUX_BUILDER_PAD_NAVIGATION_PASS")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
