"""Run offscreen with the Builder's Python. Optional argument is the screenshot directory."""
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace

os.environ.update(QT_QPA_PLATFORM="offscreen", WONDERSHOT_REDUCED_MOTION="1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "builder/linux"))
import wondershot as launcher  # noqa: E402
import wonder_gui as gui  # noqa: E402
from PySide6.QtCore import QMimeData, QPointF, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QDropEvent, QImage, QPainter  # noqa: E402

app = gui.QApplication([])
app.setStyle("Fusion")


def wait(test):
    end = time.monotonic() + 5
    while True:
        app.processEvents()
        if test():
            return
        assert time.monotonic() < end, "GUI timeout"
        time.sleep(.01)


def run(root):
    os.environ.update(XDG_CONFIG_HOME=str(root), XDG_DATA_HOME=str(root))
    window = gui.Builder(launcher, SimpleNamespace(out=root, jobs=1), "Test build", False)
    page = window.mods
    page.script = Path(__file__).with_name("wonder_linux_mods_fake.py").resolve()

    def settle():
        wait(lambda: not page.processes and not page.pool.activeThreadCount())
        for _ in range(4):
            app.processEvents()
        assert app.focusWidget() is not None

    def click(name):
        item = next(b for b in page.content.findChildren(gui.QPushButton) if b.text() == name and b.isEnabled())
        item.setFocus()   # (a real click or a controller's A has it focused)
        item.click()
        settle()

    def send(key):
        window.pads.dispatch(window, key)
        settle()
        return app.focusWidget()

    def shot(name):
        if len(sys.argv) > 1:
            dest = Path(sys.argv[1])
            dest.mkdir(exist_ok=True)
            assert window.grab().save(str(dest / (name + ".png")))

    window.show()
    settle()
    window.mods_action.setFocus()
    send("confirm")
    assert page.locked
    for name in ("wonder", "image.bin", "wonder_vk.so", "libSDL2-2.0.so.0"):
        (root / name).touch()
    for i in range(10):
        image = QImage(640, 360, QImage.Format_RGB32)
        image.fill(QColor.fromHsv(i * 35, 150, 120))
        painter = QPainter(image)
        painter.setPen(gui.Qt.NoPen)
        for j in range(6):
            painter.setBrush(QColor.fromHsv((i * 35 + j * 10) % 360, 140, 220 - j * 20))
            painter.drawEllipse(240 - j * 75, 30 + 52 * j, 260 + j * 160, 260)
        painter.end()
        assert image.save(str(root / f"{i}.png"))
    for w, h in ((1440, 900), (1280, 800), (800, 600)):
        window.resize(w, h)
        settle()
        if w == 1440:
            window.pads.game = SimpleNamespace(poll=lambda: None)
            page.open()
            settle()
            assert page.locked
            window.pads.game = None
            page.open()
            settle()
        assert page.grid.itemAtPosition(1, 0).widget() is page.cards[{1440: 5, 1280: 4, 800: 2}[w]]
        assert window.width() == w and window.height() == h
        assert page.scroll.horizontalScrollBar().maximum() == 0
        assert not page.targets["0"][0][0].pixmap().isNull()
        shot(f"browse-{w}")
        send("rb")
        assert page.local and page.scroll.horizontalScrollBar().maximum() == 0
        shot(f"installed-{w}")
        send("lb")
        assert not page.local
    click("Next")
    assert page.page == 2
    click("Previous")
    click("Characters")
    assert page.category == 1
    click("Likes")
    assert page.sort == "likes"
    assert app.focusWidget().text() == "Likes"   # the button that asked for the new list keeps the focus
    page.search.setText("empty")
    click("Search")
    assert not page.cards
    page.search.clear()
    assert send("confirm").text() == "1"
    send("confirm")
    assert page.search.text() == "1"
    send("back")
    page.search.setText("offline")
    click("Search")
    assert app.focusWidget().text() == "Retry"
    send("back")
    page.query = ""
    page.open()
    settle()
    card = next(b for b in page.content.findChildren(gui.QPushButton) if b.accessibleName() == "Moonlit Peaks")
    card.setFocus()
    assert send("right").accessibleName() == "Neon Tracks"
    assert send("down").accessibleName() == "Retro Badges"
    send("left")
    send("confirm")
    shot("details")
    click("Show mature pictures")
    next(b for b in page.content.findChildren(gui.QPushButton) if b.accessibleName() == "Enlarge picture 1").click()
    settle()
    assert not page.targets["0"][0][0].pixmap().isNull()
    send("back")
    click("Install this file")
    click("Blue  ·  2 files")
    click("Green  ·  2 files")
    click("Continue")
    assert "--variant Blue,Green" in (root / "commands").read_text()
    shot("partial")
    click("Installed mods")
    click("Check for updates")
    assert app.focusWidget().text() == "Check for updates"
    for name in ("Move down", "Enabled", "Let the other mod win", "Check for updates", "Remove", "Remove"):
        click(name)
    for status, message in (("ready", "Installed and ready"), ("needs_build", "Rebuild needed for code patches")):
        page.import_path(str(root / (status + ".zip")))
        settle()
        assert any(label.text() == message for label in page.content.findChildren(gui.QLabel))
        click("Installed mods")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(root / "slow.zip"))])
    drop = QDropEvent(QPointF(), gui.Qt.CopyAction, mime, gui.Qt.LeftButton, gui.Qt.NoModifier)
    window.dropEvent(drop)
    assert drop.isAccepted()
    wait(lambda: page.bar.value() == 50)
    click("Cancel")
    assert not page.processes
    commands = (root / "commands").read_text()
    for expected in ("move --mod mod0 --to 1", "disable --mod mod0", "prefer --mod mod0 --over mod1",
                     "updates --install", "remove --mod mod0", "import --path"):
        assert expected in commands
    assert send("back") is window.mods_action
    window.close()
    print("LINUX_MODS_PASS")


with tempfile.TemporaryDirectory() as tmp:
    run(Path(tmp))
