"""Desktop front end for the Linux Builder. All compilation runs in a child process."""
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import signal
import sys
import threading
import tempfile
import contextlib

from PySide6.QtCore import Qt, QProcess, QSize, QThread, QTimer, Signal, QUrl
from PySide6.QtGui import QColor, QFontDatabase, QIcon, QDesktopServices, QPalette
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QFrame, QVBoxLayout, QHBoxLayout,
                               QPushButton, QCheckBox, QFileDialog, QStackedWidget,
                               QProgressBar, QPlainTextEdit, QMessageBox, QSizePolicy, QButtonGroup,
                               QDialog, QComboBox)

from wonder_pad import Pads, Picker
from wonder_users import UsersDialog
from wonder_home import BuildTrack, Cues, DockAction, Tile, MenuMotion

STYLE = """
QWidget { color:#f6f8fb; font-size:14px; font-family:"Segoe UI Variable Text","Segoe UI","Selawik","Noto Sans",sans-serif; }
QLabel#brand, QLabel#title, QLabel#step, QLabel#section, QLabel#drop, QPushButton#primary {
 font-family:"Bahnschrift SemiBold SemiConden","Bahnschrift SemiCondensed","Barlow Semi Condensed","Selawik",sans-serif;
 font-weight:600;
}
QWidget#window, QDialog#window { background:#000000;
 border:1px solid #404349; border-radius:10px }
QWidget#builder {background:#000000}
QLabel {background:transparent;border:none}
QLabel#wordmark {font-size:17px;font-weight:600}
QLabel#mark {background:#2c3e62;border-radius:9px}
QFrame#dock {background:#323234;border-radius:43px}
QFrame#setupPanel {background:#2d2d30;border:1px solid #46464b;border-radius:12px}
QWidget#builder QPushButton[cues="true"]:focus {border:2px solid #69e5ff;padding:7px 14px}
QLabel#dim { color:#bcc5d2;font-size:12px }
QLabel#soft {color:#e2e7ee;font-size:13px}
QLabel#section {color:#bcc5d2;font-size:12px;font-weight:600}
QLabel#title {font-size:24px;font-weight:600}
QLabel#brand {font-size:30px;color:white}
QLabel#step {font-size:16px;font-weight:600}
QFrame#panel, QPushButton {background:rgba(255,255,255,46);border:1px solid rgba(255,255,255,56);border-radius:6px}
QPushButton {font-weight:600;padding:8px 15px;min-height:20px}
QPushButton:hover {background:rgba(255,255,255,66)}
QPushButton[cues="true"]:focus {border:1px solid #85b1ff}
QPushButton:checked {background:rgba(31,88,210,65);border:1px solid #4e86ec}
QPushButton#primary {font-size:17px;background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #3d78e6,stop:1 #1f58d2);border:1px solid #769beb}
QPushButton#primary:hover {background:#477ee3}
QPushButton:disabled, QPushButton#primary:disabled {color:#a2a6af;background:#393b40;border:1px solid #4d5056}
QPushButton#chrome {background:transparent;border:none;padding:0;font-size:19px}
QPushButton#chrome:hover {background:#34373e}
QCheckBox {spacing:7px}
QCheckBox[cues="true"]:focus::indicator {border:2px solid #69e5ff}
QLabel[padLink="true"][cues="true"]:focus, QComboBox[cues="true"]:focus,
QPlainTextEdit[cues="true"]:focus {border:2px solid #69e5ff}
QCheckBox::indicator {width:14px;height:14px}
QCheckBox::indicator:unchecked {border:1px solid #a5adbb;border-radius:3px;background:#20242c}
QCheckBox::indicator:unchecked:hover {border:1px solid #85b1ff}
QProgressBar {border:0;background:#262932;border-radius:5px;height:10px}
QProgressBar::chunk {background:#3570e2;border-radius:5px}
QPlainTextEdit {background:#1d2026;border:1px solid #42454b;border-radius:6px;padding:10px;color:#e6ebf2;font:12px monospace}
QScrollBar:vertical {width:9px;background:transparent}
QScrollBar::handle:vertical {background:#616469;border-radius:4px;min-height:25px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
QDialog#picker {background:#000000}
QListWidget {background:#2d2d30;color:#f6f8fb;border:1px solid #46464b;border-radius:10px;padding:6px;outline:0}
QListWidget::item {padding:8px 12px;border:1px solid transparent;border-radius:6px}
QListWidget::item:hover {background:rgba(255,255,255,46)}
QListWidget::item:selected {background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #3d78e6,stop:1 #1f58d2);color:white;border:1px solid #769beb}
QToolTip {background:#181b21;color:white;border:1px solid #666;padding:6px}
"""


def box(parent, horizontal=False, margin=0, gap=10):
    layout = (QHBoxLayout if horizontal else QVBoxLayout)(parent)
    layout.setContentsMargins(*((margin,) * 4 if isinstance(margin, int) else margin))
    layout.setSpacing(gap)
    return layout


def group(layout, horizontal=False, margin=0, gap=10, panel=False):
    frame = QFrame()
    if panel:
        frame.setObjectName("panel")
    layout.addWidget(frame)
    return box(frame, horizontal, margin, gap)


class LicenceLabel(QLabel):
    """Keep Qt's inline mouse link, but activate that same URL on Enter from pad focus."""
    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not event.isAutoRepeat():
            if self.openExternalLinks():
                QDesktopServices.openUrl(QUrl(self.url))
            else:
                self.linkActivated.emit(self.url)
            event.accept()
            return
        super().keyPressEvent(event)


def label(layout, text="", style="", wrap=False, center=False, cls=QLabel):
    item = cls()
    item.setTextFormat(Qt.PlainText)
    item.setText(text)
    item.setObjectName(style)
    item.setWordWrap(wrap)
    if center:
        item.setAlignment(Qt.AlignCenter)
    layout.addWidget(item)
    return item


def button(layout, text, action, style=""):
    item = QPushButton(text)
    item.setObjectName(style)
    item.clicked.connect(lambda: action())
    item.setCursor(Qt.PointingHandCursor)
    layout.addWidget(item)
    return item


def short(item, text, width):
    item.setToolTip(text)
    item.setText(item.fontMetrics().elidedText(text, Qt.ElideMiddle, max(0, width)))


class Cancelled(Exception):
    pass


class Update(QThread):
    progress = Signal(int)

    def __init__(self, parent, image, update):
        super().__init__(parent)
        self.launcher, self.image, self.update = parent.launcher, image, update
        self.cancelled = self.installed = False
        self.error = ""

    def report(self, percent):
        if self.cancelled:
            raise Cancelled
        self.progress.emit(percent)

    def run(self):
        try:
            self.launcher.install(self.image, self.update, self.report)
            self.installed = True
        except Cancelled:
            pass
        except Exception as exc:   # (whatever stopped it, the old AppImage is still there: say why)
            self.error = str(exc) or type(exc).__name__


class UpdateWindow(QDialog):
    """The Windows Builder's update dialog (UpdateWindow.xaml). Closing it cancels the download."""

    def __init__(self, parent, worker):
        super().__init__(parent)
        self.worker = worker
        self.setWindowTitle("Updating Wondershot Builder")
        self.setObjectName("window")
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setFixedWidth(440)
        layout = box(self, margin=(28, 14, 28, 24), gap=0)
        top = group(layout, True, gap=4)
        brand = group(top, margin=(0, 8, 0, 0), gap=0)
        label(brand, "WONDERSHOT", "brand")
        label(brand, "Super Mario Bros. Wonder – Builder", "soft")
        top.addStretch()
        for text, fn in [("−", self.showMinimized), ("×", self.reject)]:
            control = button(top, text, fn, "chrome")
            control.setFixedSize(36, 32)
            control.setAutoDefault(False)
            top.setAlignment(control, Qt.AlignTop)
        control.setToolTip("Cancel the update")
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background:#46484d")
        layout.addSpacing(14)
        layout.addWidget(line)
        layout.addSpacing(16)
        self.status = label(layout, "Preparing…", "dim", True)
        layout.addSpacing(12)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(10)
        layout.addWidget(self.bar)
        layout.addSpacing(8)
        self.percent = label(layout, "0%")
        keep = self.percent.sizePolicy()
        keep.setRetainSizeWhenHidden(True)   # (the window keeps its size when the first percentage arrives)
        self.percent.setSizePolicy(keep)
        self.percent.hide()
        worker.progress.connect(self.report)
        worker.finished.connect(self.accept)

    def report(self, percent):
        if not 0 <= percent <= 100:
            return
        self.status.setText("Downloading the Builder update…" if percent < 100 else "Checking and installing the update…")
        self.bar.setValue(percent)
        self.percent.setText(f"{percent}%")
        self.percent.show()

    def reject(self):
        # The dialog stays until the download thread has stopped and removed its partial file.
        self.worker.cancelled = True
        self.status.setText("Cancelling…")

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.windowHandle().startSystemMove()


def load_fonts():
    if getattr(load_fonts, "loaded", False):
        return
    folder = Path(__file__).with_name("fonts")
    for name in ("selawk.ttf", "selawksb.ttf", "BarlowSemiCondensed-SemiBold.ttf"):
        if QFontDatabase.addApplicationFont(str(folder / name)) < 0:
            print(f"Cannot load Builder font {name}", file=sys.stderr)
    load_fonts.loaded = True


class Builder(QWidget):
    update_found = Signal(object)

    def __init__(self, launcher, args, version, updates):
        super().__init__()
        load_fonts()
        self.launcher, self.args, self.version = launcher, args, version
        self.config = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "wondershot"
        self.settings = self.config / "builder.json"
        try:
            saved = json.loads(self.settings.read_text(encoding="utf-8"))
            if not isinstance(saved, dict):
                saved = {}
        except (OSError, ValueError):
            saved = {}
        self.resume = launcher.take_ticket(self.config)
        # A desktop selection can supersede the original command-line folder.
        self.folder = Path(saved.get("out") or args.out) if self.resume or args.out == launcher.DEFAULT else args.out
        self.folder = self.folder.expanduser().resolve()
        self.game = saved.get("game") or ""
        self.busy = self.valid = self.cancelled = self.current = False
        self.relink_ready = self.relink_offered = False   # (see check_relink)
        self.rr_only = False   # (only Ray Reconstruction differs from the install: added or removed, no build)
        self.relink_tried = None   # (the install folder whose own .nup was looked for inside it already: once each)
        self.process = None
        self.setWindowTitle("Wondershot Builder")
        icon = launcher.APPDIR / "wondershot.png"
        if not icon.is_file():
            icon = Path(__file__).resolve().parent.parent / "setup" / "wonder.ico"
        self.setWindowIcon(QIcon(str(icon)))
        self.setObjectName("builder")
        self.setStyleSheet(STYLE)
        Cues.install()
        screen = QApplication.primaryScreen().availableGeometry()
        self.setMinimumSize(min(620, screen.width() - 16), min(440, screen.height() - 44))
        self.resize(min(1440, screen.width() - 16), min(900, screen.height() - 44))
        self.move(screen.center() - self.rect().center())
        self.setAcceptDrops(True)
        outer = box(self, margin=(28, 0, 28, 0), gap=0)
        banner = group(outer, True, gap=11)
        banner.parentWidget().setFixedHeight(58)
        mark = label(banner, "", "mark", center=True)
        mark.setFixedSize(34, 34)
        mark.setPixmap(self.windowIcon().pixmap(QSize(25, 25), self.devicePixelRatioF()))
        mark.setAccessibleName("Wondershot Builder")
        banner.addStretch()
        self.alert = button(banner, "", lambda: self.show_setup("update"))
        self.alert.hide()
        self.users_button = button(banner, "Users", self.show_users)
        self.users_button.hide()
        self.preferences = button(banner, "Settings", lambda: self.show_setup("settings"))
        self.home_button = button(banner, "‹  Back", self.go_back)
        self.history = []
        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)
        self.layout_timer = QTimer(self, singleShot=True)
        self.layout_timer.timeout.connect(self.resize_contents)
        footer = group(outer, True)
        footer.parentWidget().setFixedHeight(39)
        footer.parentWidget().setStyleSheet("border-top:1px solid #424245")
        label(footer, version, "dim").setStyleSheet("border:0")
        footer.addStretch()
        self.pad_hint = label(footer, "", "dim")
        self.pad_hint.setStyleSheet("border:0")
        footer.addStretch()
        ownership = label(footer, "Built locally from your own game", "dim")
        ownership.setStyleSheet("border:0")
        ownership.setToolTip("Not affiliated with or endorsed by Nintendo. Your own copy is used locally on your PC.")
        self.found = self.retry_plan = self.game_image = None
        self.updating = False
        self.managed = os.getenv("RECOMPLAUNCHER") == "1"
        self.build_home()
        self.build_setup(saved)
        self.build_pages()
        self.motion = MenuMotion(self, self.bar.reduced)
        self.pads = Pads(self, self.pad_hint)
        self.verdict("Waiting for your game")
        self.refresh()
        self.show_home()
        self.update_found.connect(self.offer_update)
        if self.game:
            self.check(self.game)
        if self.resume:
            self.show_setup("update")
            self.update_summary.setText(f"Builder {self.version} reopened. Checking your game…")
            self.pages.setEnabled(False)
            self.home_button.setEnabled(False)
            self.setAcceptDrops(False)
            if not self.game:
                QTimer.singleShot(0, self.continue_update)
        elif updates and not self.managed:
            # Only asks. A daemon thread, so a slow network never holds the window open.
            threading.Thread(target=self.look_for_update, daemon=True).start()

    def page(self, centered=False):
        page = QWidget()
        self.pages.addWidget(page)
        layout = box(page, gap=9)
        if centered:
            layout.addStretch()
            content = QWidget()
            content.setMaximumWidth(910)
            layout.addWidget(content)
            layout.addStretch()
            layout = box(content, gap=10)
        return page, layout

    def build_home(self):
        self.home, layout = self.page()
        # The tiles are sized from both viewport axes. Their row must not set the window's minimum.
        self.home.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        layout.addStretch()
        self.tile_row = group(layout, True, gap=0)
        layout.setAlignment(self.tile_row.parentWidget(), Qt.AlignHCenter)
        self.tiles = []
        for name, caption, art, action in (
            ("Your Game", "Choose your copy", "game", lambda: self.show_setup("game")),
            ("Build Tools", "Compiler and libraries", "tools", lambda: self.show_setup("tools")),
            ("Build", "Recompile the game", "build", lambda: self.show_setup("build")),
            ("Play", "Build first", "play", lambda: self.show_setup("play")),
        ):
            tile = Tile(name, caption, art)
            tile.clicked.connect(action)
            self.tile_row.addWidget(tile)
            self.tiles.append(tile)
        layout.addSpacing(13)
        dock = group(layout, True, margin=(9, 6, 9, 6), gap=0)
        self.dock = dock.parentWidget()
        self.dock.setObjectName("dock")
        self.dock.setFixedSize(578, 86)
        layout.setAlignment(self.dock, Qt.AlignHCenter)
        self.settings_action = DockAction("Game Settings", "settings", "#dce7f6", lambda: self.play(True))
        dock.addWidget(self.settings_action)
        from wonder_mods_page import ModsPage
        self.mods = ModsPage(self)
        self.pages.addWidget(self.mods)
        self.mods_action = DockAction("Mods", "mods", "#c8a5ff", self.mods.open)
        dock.addWidget(self.mods_action)
        self.update_action = DockAction("Update", "update", "#82e5ab", lambda: self.show_setup("update"))
        dock.addWidget(self.update_action)
        dock.addWidget(DockAction("Delete Build Cache", "cache", "#ffb0b8", self.clear_cache))
        dock.addWidget(DockAction("Build Logs", "logs", "#86c8ff", lambda: self.open(self.config)))
        layout.addStretch()

    def build_setup(self, saved):
        self.setup = {}
        for key, title in (("game", "Your Game"), ("tools", "Build Tools"), ("build", "Build"),
                           ("play", "Play"), ("update", "Update"), ("advanced", "Advanced updates")):
            page, content = self.page(centered=True)
            self.setup[key] = (page, content)
            label(content, title, "title")
        game = self.setup["game"][1]
        columns = group(game, True, gap=10)
        drop = group(columns, margin=(14, 10, 14, 10), gap=4)
        drop.parentWidget().setObjectName("setupPanel")
        label(drop, "GAME SOURCE", "section")
        self.drop = label(drop, "Drop your game here", "drop")
        self.drop.setStyleSheet("font-size:17px;font-weight:600")
        self.source = label(drop, "A folder with exefs and romfs, or a .nup.", "dim")
        self.source.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        choose = group(drop, True, gap=6)
        self.folder_button = button(choose, "Choose folder…", lambda: self.choose(False))
        button(choose, "Choose .nup…", lambda: self.choose(True))
        choose.addStretch()

        dest = group(columns, margin=(14, 10, 14, 10), gap=6)
        dest.parentWidget().setObjectName("setupPanel")
        label(dest, "INSTALL DESTINATION", "section")
        self.path = label(dest, "", "soft")
        self.path.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        change = button(dest, "Change folder…", self.change)
        dest.setAlignment(change, Qt.AlignLeft)
        dest.addStretch()
        columns.setStretch(0, 1)
        columns.setStretch(1, 1)

        status = group(game, True, (12, 7, 12, 7))
        status.parentWidget().setObjectName("setupPanel")
        self.dot = label(status, "−", center=True)
        self.dot.setFixedSize(20, 20)
        self.status = label(status, "Waiting for your game", "soft", True)
        status.setStretch(1, 1)
        self.source_group = columns.parentWidget()
        self.status_group = status.parentWidget()
        self.mode_title = label(game, "GAME FILES", "section")
        self.files_page = False
        choices = group(game, True, gap=8)
        self.modes = QButtonGroup(self)
        for i, (title, subtitle) in enumerate([("Link to your files", "Keep the dump in place."),
                                                ("Copy the files", "Keep files in the install."),
                                                ("Read from the .nup", "Nothing unpacked.")]):
            card = button(choices, "", lambda i=i: self.pick(i))
            card.setCheckable(True)
            card.setAccessibleName(title)
            card.setToolTip(("The game folder reads your dump through a link. Keep the dump in place.",
                             "ROMFS and DLC stay in the install. Builder-owned extractions share storage when supported; external folders are copied independently.", "")[i])
            card.setFixedHeight(56)
            card.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            content = box(card, margin=(10, 5, 8, 5), gap=0)
            title_label = label(content, title)
            title_label.setStyleSheet("font-weight:600;font-size:13px")
            title_label.setAttribute(Qt.WA_TransparentForMouseEvents)
            label(content, subtitle, "dim", True).setAttribute(Qt.WA_TransparentForMouseEvents)
            self.modes.addButton(card, i)
        self.picked = saved.get("files") or ("copy" if saved.get("copy") else None)
        self.modes.button(0).setChecked(True)
        self.choose_files()
        self.mode_group = choices.parentWidget()
        links = group(game, True)
        links.addStretch()
        self.source_back = button(links, "‹  Game source", self.go_back)
        self.files_next = button(links, "Game files  ›", self.show_files)
        self.tools_next = button(links, "Build Tools  ›", lambda: self.show_setup("tools"))
        self.layout_game()

        tools = self.setup["tools"][1]
        columns = group(tools, True)
        compiler = group(columns, margin=(14, 12, 14, 12), gap=5)
        compiler.parentWidget().setObjectName("setupPanel")
        label(compiler, "COMPILER AND LIBRARIES", "section")
        label(compiler, "The Builder checks the compiler and libraries when you start a build.", "soft", True)
        self.dlss = QCheckBox("NVIDIA DLSS and DLAA (RTX)")
        self.dlss.setChecked(saved.get("dlss310916") is True)
        self.dlss.clicked.connect(self.clicked_dlss)
        compiler.addWidget(self.dlss)
        terms = label(compiler, "", "soft", True, cls=LicenceLabel)
        terms.url = ("https://github.com/NVIDIA/DLSS/blob/"
                     "9981c6350dc58c0ce21f024fd65e31e851c31689/LICENSE.txt")
        terms.setTextFormat(Qt.RichText)
        terms.setTextInteractionFlags(Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
        terms.setProperty("padLink", True)
        terms.setOpenExternalLinks(True)
        terms.setText('Checking this accepts the <a style="color:#98c8ff" '
                      f'href="{terms.url}">'
                      'NVIDIA RTX SDKs licence</a> and downloads the required files on the first build.')
        self.dlssd = QCheckBox("DLSS Ray Reconstruction (RTX, about 48 MB)")
        self.dlssd.setChecked(saved.get("dlssd310916") is True and self.dlss.isChecked())
        self.dlssd.clicked.connect(self.set_dlssd)
        compiler.addWidget(self.dlssd)
        label(compiler, "NVIDIA's denoiser for the ray traced light. Needs DLSS: checking it checks DLSS too.", "soft", True)
        self.dlssg = QCheckBox("NVIDIA DLSS Frame Generation (optional)")
        self.dlssg.setChecked(saved.get("dlssg310916") is True and self.dlss.isChecked())
        self.dlssg.clicked.connect(self.set_dlssg)
        compiler.addWidget(self.dlssg)
        label(compiler, "For GeForce RTX 40 or newer. Needs DLSS: checking it checks DLSS too.", "soft", True)
        self.fsr4 = QCheckBox("AMD FSR 4 Super Resolution")
        self.fsr4.setChecked(saved.get("fsr4") is True)
        self.fsr4.clicked.connect(self.set_dlss)
        compiler.addWidget(self.fsr4)
        label(compiler, "Installs the included community Vulkan provider. Requires a compatible GPU.", "soft", True)
        label(compiler, "Intel XeSS requires a compatible native libxess.so. No Intel runtime download "
              "is available here; the Windows DLL does not work in the native Linux build.", "soft", True)
        workspace = group(columns, margin=(14, 12, 14, 12), gap=5)
        workspace.parentWidget().setObjectName("setupPanel")
        label(workspace, "BUILD WORKSPACE", "section")
        self.workspace_choice = QComboBox()
        self.workspace_choice.addItems(["In the game install", "In the Builder data folder"])
        self.workspace_choice.setStyleSheet("QComboBox {background:#454649;padding:8px;border-radius:6px}"
                                          'QComboBox[cues="true"]:focus {border:2px solid #69e5ff;padding:6px}')
        workspace.addWidget(self.workspace_choice)
        self.portable = QCheckBox("Keep the workspace in the install folder")
        self.portable.setToolTip("Store the build workspace in the install folder")
        self.portable.setChecked(bool(saved.get("portable", True)))
        self.workspace_choice.setCurrentIndex(0 if self.portable.isChecked() else 1)
        self.portable.toggled.connect(lambda enabled: self.workspace_choice.setCurrentIndex(0 if enabled else 1))
        self.workspace_choice.currentIndexChanged.connect(lambda index: self.portable.setChecked(index == 0))
        self.portable.toggled.connect(self.save)
        workspace.addWidget(self.portable)
        self.workspace = label(workspace, "", "dim")
        self.workspace.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        columns.setStretch(0, 1)
        columns.setStretch(1, 1)
        next_button = button(tools, "Build  ›", lambda: self.show_setup("build"))
        tools.setAlignment(next_button, Qt.AlignRight)

        build = self.setup["build"][1]
        summary = group(build, margin=(14, 12, 14, 12), gap=5)
        summary.parentWidget().setObjectName("setupPanel")
        self.hint = label(summary, "", "soft", True)
        self.requirements = label(summary, "", "dim", True)
        actions = group(build, True)
        actions.addStretch()
        self.build_source = button(actions, "Your Game", lambda: self.show_setup("game"))
        self.build = button(actions, "Build Wondershot", self.primary, "primary")

        play = self.setup["play"][1]
        install = group(play, margin=(14, 12, 14, 12), gap=6)
        self.installed = install.parentWidget()
        self.installed.setObjectName("setupPanel")
        label(install, "Wondershot is installed here", "wordmark")
        self.installed_version = label(install, "", "dim", True)
        self.installed_path = label(install, "", "dim")
        self.installed_path.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        actions = group(install, True)
        self.installed_play = button(actions, "Play", self.play, "primary")
        button(actions, "Game Settings", lambda: self.play(True))
        button(actions, "Open folder", lambda: self.open(self.folder))
        self.strip = button(actions, "Rebuild", self.start)
        actions.addStretch()
        missing = group(play, margin=(14, 12, 14, 12), gap=6)
        self.missing = missing.parentWidget()
        self.missing.setObjectName("setupPanel")
        label(missing, "Build Wondershot before playing.", "soft", True)
        self.go_build = button(missing, "Go to Build", lambda: self.show_setup("build"))
        missing.setAlignment(self.go_build, Qt.AlignLeft)

        page = self.setup["update"][1]
        summary = group(page, margin=(16, 14, 16, 14), gap=6)
        summary.parentWidget().setObjectName("setupPanel")
        self.update_summary = label(summary, "", "wordmark", True)
        self.update_location = label(summary, "", "dim", True)
        actions = group(page, True)
        actions.addStretch()
        self.advanced = button(actions, "Advanced", lambda: self.show_setup("advanced"))
        self.advanced.setVisible(not self.managed)
        self.primary_update = button(actions, "", self.primary_update_clicked, "primary")
        updates = group(self.setup["advanced"][1], True)
        game_update = group(updates, margin=(14, 12, 14, 12), gap=6)
        game_update.parentWidget().setObjectName("setupPanel")
        label(game_update, "Wondershot game", "wordmark")
        self.game_update_status = label(game_update, "", "soft", True)
        self.game_update = button(game_update, "Update Wondershot", self.update_game)
        game_update.setAlignment(self.game_update, Qt.AlignLeft)
        game_update.addStretch()
        app_update = group(updates, margin=(14, 12, 14, 12), gap=6)
        app_update.parentWidget().setObjectName("setupPanel")
        label(app_update, "Builder app", "wordmark")
        self.update_text = label(app_update, "No Builder update is available.", "soft", True)
        self.update_button = button(app_update, "Update Builder app", self.update_builder)
        app_update.setAlignment(self.update_button, Qt.AlignLeft)
        app_update.addStretch()
        updates.setStretch(0, 1)
        updates.setStretch(1, 1)
        self.update_button.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "layout_timer"):
            self.layout_timer.start()

    def layout_game(self):
        compact = self.height() < 535
        for widget in (self.source_group, self.status_group):
            widget.setVisible(not self.files_page)
        for widget in (self.mode_title, self.mode_group, self.tools_next):
            widget.setVisible(self.files_page or not compact)
        self.files_next.setVisible(compact and not self.files_page)
        self.source_back.setVisible(self.files_page)
        self.setup["game"][1].itemAt(0).widget().setText("Your Game · Files" if self.files_page else "Your Game")

    def show_files(self):
        page = self.setup["game"][0]
        self.history.append((page, self.files_next))
        self.files_page = True
        self.layout_game()
        self.show_page(page, self.modes.checkedButton())

    def resize_contents(self):
        self.layout_game()
        width = max(0, min(286, self.pages.width() // 4, self.pages.height() - 159))
        for tile in self.tiles:
            tile.setFixedSize(width, width + 50)
        short(self.path, str(self.folder), self.path.width())
        short(self.installed_path, str(self.folder), self.installed_path.width())
        short(self.workspace, str(self.work()), self.workspace.width())
        if self.game:
            short(self.source, self.game, self.source.width())

    def show_page(self, page, focus=None, returning=False):
        # Where the page starts: controller Down from Back goes there.
        self.page_entry = None if returning else focus
        self.pages.setCurrentWidget(page)
        self.preferences.setVisible(page is self.home)
        self.users_button.setVisible(page is self.home and self.has_install())
        self.pads.blocked = True
        self.motion.enter(page)
        if page is not self.home:
            self.alert.hide()
        self.home_button.setVisible(page is not self.home and not self.busy)
        self.layout_timer.start()
        if page is self.home:
            self.notify_update()
        if focus:
            focus.setFocus(Qt.OtherFocusReason)

    def go_back(self):
        if self.busy or not self.pages.isEnabled():
            return
        if self.pages.currentWidget() is self.home:
            return
        if self.pages.currentWidget() is self.mods and self.mods.back():
            return
        if self.pages.currentWidget() is self.error_page:
            self.retry_plan = None
            self.clear_game_image()
        if self.history:
            page, opener = self.history.pop()
            if page is self.setup["game"][0]:
                self.files_page = opener == self.tools_next and self.source_back.isVisibleTo(page)
                self.layout_game()
                if opener and opener.isHidden():
                    opener = self.folder_button
            self.show_page(page, opener if opener and opener.isEnabled() else self.home_button, returning=True)
        else:
            self.show_home()

    def show_home(self):
        if not self.busy and self.pages.isEnabled():
            self.history.clear()
            self.show_page(self.home, getattr(self, "last_tile", self.tiles[0]))

    def show_setup(self, key):
        if self.busy or not self.pages.isEnabled():
            return
        if key == "game":
            self.files_page = False
            self.layout_game()
        settings = key == "settings"
        page, content = self.setup["tools" if settings else key]
        if key in ("tools", "settings"):
            content.itemAt(0).widget().setText("Settings" if settings else "Build Tools")
            self.portable.setVisible(not settings)
            self.workspace_choice.setVisible(settings)
        tile = {"game": 0, "tools": 1, "build": 2, "play": 3}.get(key)
        if self.pages.currentWidget() is self.home:
            self.last_tile = self.preferences if settings else self.tiles[tile] if tile is not None else self.update_action
        current = self.pages.currentWidget()
        if current is not page and current not in (self.error_page, self.progress_page):
            self.history.append((current, self.last_tile if current is self.home else self.focusWidget()))
        focus = {"game": self.folder_button, "settings": self.workspace_choice, "tools": self.dlss}.get(key)
        if key == "update":
            focus = self.advanced if self.primary_update.isHidden() else self.primary_update
        if key == "advanced":
            focus = self.update_button if self.game_update.isHidden() else self.game_update
        # Never open on Back when the page has something to do.
        if key == "build":
            focus = self.build if self.build.isEnabled() else self.build_source
        if key == "play":
            focus = self.installed_play if not self.installed.isHidden() else self.go_build
        self.show_page(page, focus if focus and not focus.isHidden() else self.home_button)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and not self.busy:
            self.go_back()
            return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            focus = self.focusWidget()
            if isinstance(focus, QComboBox):
                focus.showPopup()
                return
            if isinstance(focus, QPushButton):
                if not event.isAutoRepeat():
                    focus.click()
                return
        if self.pages.currentWidget() is self.home:
            focus = self.focusWidget()
            if focus in self.tiles and event.key() in (Qt.Key_Left, Qt.Key_Right):
                offset = -1 if event.key() == Qt.Key_Left else 1
                self.tiles[(self.tiles.index(focus) + offset) % 4].setFocus(Qt.OtherFocusReason)
                return
        super().keyPressEvent(event)

    def primary(self):
        if self.choose_missing_nup:
            self.show_setup('game')
        elif self.relink_offered:
            self.relink_now()
        elif self.current:
            self.play()
        else:
            self.start()

    def read_stamp(self):
        try:
            lines = (self.folder / "wondershot_version.txt").read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            return {}
        return dict(line.split("=", 1) for line in lines if "=" in line)

    def lost_nup(self, stamp):
        """A direct-read install whose .nup is not where it says (the folder or the .nup moved, and the index names a path from
        before): that .nup's place, else None"""
        source = self.stamp_game(stamp)
        return source if stamp.get("files") == "direct" and source and not source.is_file() else None

    def check_relink(self):
        """The .nup chosen is the very one a direct-read install was built from, though the install lost track of its own: the
        big button is then Relink (nothing is built), not Rebuild. A different .nup stays a Rebuild"""
        self.relink_ready = False
        if self.valid and self.game.lower().endswith(".nup") and self.lost_nup(self.read_stamp()):
            self.relink_ready = self.launcher.relink(self.folder, self.game, True)[0]
        self.refresh_buttons()

    def find_own_nup(self):
        """The one .nup inside the install that is the very one it was built from is linked again, without a build. None, two or
        too many files: nothing is chosen for the player"""
        if self.relink_tried == self.folder or self.busy:
            return
        self.relink_tried = self.folder
        found, said = self.launcher.relink(self.folder)
        if found:
            self.refresh()   # (the stamp names the .nup now: it becomes the chosen game when none is)
        elif not self.game:
            self.verdict(said.splitlines()[0] if said else "The .nup this install was built from was not found.", 2)

    def relink_now(self):
        found, said = self.launcher.relink(self.folder, self.game)
        if not found:
            QMessageBox.warning(self, "Wondershot Builder", said)
            return
        self.relink_ready = False
        self.refresh()
        self.verdict("Linked. Wondershot reads its files from your .nup again; nothing was built.", 1)

    def build_pages(self):
        self.progress_page, progress = self.page()
        self.bar = BuildTrack()
        progress.addWidget(self.bar)
        # Share the space above the track with the castle at the right.
        heading = box(self.bar, margin=(0, 0, 158, 67), gap=9)
        self.stage = label(heading, "Starting…", "title", True)
        self.build_note = label(heading, "", "soft", True)
        self.percent = label(progress, "")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setAccessibleName("Build log")
        self.log.setMaximumBlockCount(4000)
        progress.addWidget(self.log, 1)
        bottom = group(progress, True)
        button(bottom, "Open log folder", lambda: self.open(self.config))
        bottom.addStretch()
        self.cancel_button = button(bottom, "Cancel", self.cancel)
        self.ready_buttons = (button(bottom, "Build again", self.back),
                              button(bottom, "Open folder", lambda: self.open(self.folder)),
                              button(bottom, "Play", self.play, "primary"))
        self.error_page, error = self.page()
        label(error, "Build stopped", "title")
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        error.addWidget(self.details, 1)
        row = group(error, True)
        button(row, "Open log folder", lambda: self.open(self.config))
        button(row, "Copy details", lambda: QApplication.clipboard().setText(self.details.toPlainText()))
        row.addStretch()
        self.retry = button(row, "Retry game update", self.retry_update)
        self.retry.hide()
        self.back_to_build = button(row, "Back to Build", self.back, "primary")

    def look_for_update(self):
        found = self.launcher.find_update(self.version)
        if found:
            try:
                self.update_found.emit(found)
            except RuntimeError:   # (the window is already gone)
                pass

    def offer_update(self, found):
        if self.managed or not self.launcher.builder.newer(found[1][0], self.version):
            return
        self.found = found
        tag = found[1][0]
        self.update_action.name = "Update available"
        self.update_action.update()
        self.update_action.setToolTip("Builder update available")
        self.update_text.setText(f"Builder {tag} is available.")
        self.update_button.setToolTip(f"Update Wondershot Builder to {tag} and reopen it.")
        self.update_button.show()
        self.refresh_buttons()

    def notify_update(self):
        if self.managed or not self.found or self.pages.currentWidget() is not self.home:
            return
        tag = self.found[1][0]
        seen = self.config / "last-update-alert.txt"
        try:
            if self.pages.currentWidget() is self.home and (not seen.exists() or seen.read_text() != tag):
                self.alert.setText(f"Update available · {tag}")
                self.alert.show()
                self.motion.enter(self.alert, True)
                self.config.mkdir(exist_ok=True, parents=True)
                seen.write_text(tag)
        except OSError:
            pass

    def update_plan(self, target):
        return dict(version=target, old=self.read_stamp().get("version"), out=str(self.folder), game=self.game,
                    mode=self.files_choice(), work=str(self.work()), dlss=self.dlss.isChecked(), fsr4=self.fsr4.isChecked(), jobs=self.args.jobs,
                    dlssd=self.dlssd.isChecked(), dlssg=self.dlssg.isChecked())

    def refresh_updates(self, installed, version):
        target = self.found[1][0] if self.found else self.version
        self.behind = bool(installed and self.launcher.builder.BUILDER_TAG.fullmatch(version)
                           and self.launcher.builder.newer(target, version))
        both = self.found and self.behind
        self.primary_update.setVisible(not self.managed and bool(self.found or self.behind))
        self.primary_update.setText("Update Builder && Game" if both else "Update Builder" if self.found else "Update Game")
        self.update_location.setText(str(self.folder) if installed else "No game installed here.")
        self.update_summary.setText("RecompLauncher manages updates." if self.managed else
                                    f"Builder {target} will reopen and update this game to {target}." if both else
                                    f"Builder {target} is available." if self.found else
                                    f"Update this game from {version} to {target}." if self.behind else "No updates available.")
        if self.behind:
            self.game_update.show()
            self.game_update_status.setText(f"{target} is available.")

    def ready_for_update(self):
        if self.busy or self.updating or self.managed or self.resume:
            return False
        if not self.valid or not self.game or not Path(self.game).exists():
            self.show_setup("game")
            self.verdict("Choose your original .nup or game folder to update this install.", 2)
            return False
        if self.launcher.game_running(self.folder):
            QMessageBox.warning(self, "Wondershot Builder", "Close Wondershot, then try again.")
            return False
        return True

    def primary_update_clicked(self):
        if self.found and self.behind:
            if self.ready_for_update():
                self.update_builder(self.update_plan(self.found[1][0]))
        elif self.found:
            self.update_builder()
        else:
            self.update_game()

    def continue_update(self):
        plan, self.resume = self.resume, None
        self.pages.setEnabled(True)
        self.home_button.setEnabled(True)
        self.setAcceptDrops(True)
        if plan is not None:
            plan.setdefault("fsr4", False)  # Tickets from older Builders did not carry this opt-in.
        if plan != self.update_plan(self.version) or not self.valid:
            self.show_setup("game")
            self.verdict("Check the original game, install folder and build options before updating.", 2)
            return
        self.refresh_buttons()
        self.update_game()

    def retry_update(self):
        if self.retry_plan and self.retry_plan == self.update_plan(self.retry_plan["version"]):
            self.update_game()
        else:
            self.show_setup("game")

    def update_game(self):
        if not self.ready_for_update():
            return
        target = self.found[1][0] if self.found else self.version
        self.retry_plan = self.update_plan(target)
        if self.found and self.launcher.builder.newer(target, self.version):
            # The mounted image is immutable. Advanced > Game runs a verified
            # temporary target AppImage, leaving the installed Builder alone.
            if self.game_image is None:
                try:
                    self.game_image = tempfile.TemporaryDirectory(prefix=".game-tools-", dir=self.found[0].parent)
                    image = Path(self.game_image.name) / self.launcher.ASSET
                    image.touch(mode=0o700)
                except OSError as error:
                    self.clear_game_image()
                    QMessageBox.warning(self, "Wondershot Builder", str(error))
                    return
                if not self.download(image, self.found[1][:4]):
                    self.clear_game_image()
                    self.retry_plan = None
                    return
        self.start()

    def clear_game_image(self):
        if self.game_image:
            self.game_image.cleanup()
            self.game_image = None

    def download(self, image, update):
        self.updating = True
        self.save()
        worker = Update(self, image, update)
        dialog = UpdateWindow(self, worker)
        self.pages.setEnabled(False)
        self.home_button.setEnabled(False)
        worker.start()
        dialog.exec()
        worker.wait()
        self.pages.setEnabled(True)
        self.home_button.setEnabled(True)
        self.updating = False
        if worker.error:
            QMessageBox.warning(self, "Wondershot Builder", f"The Builder update could not be completed.\n\n{worker.error}")
        return worker.installed

    def update_builder(self, plan=None):
        if self.busy or self.updating or not self.found or self.managed:
            return
        image, update = self.found
        token = None
        try:
            # Keep the original inode alive until exec succeeds. A successful
            # exec closes this descriptor automatically, leaving no backup file.
            with image.open("rb") as previous:
                if not self.download(image, update):
                    return
                replaced = image.stat()
                try:
                    if plan:
                        token = self.launcher.save_ticket(self.config, plan)
                        self.launcher.restart(image, token)
                    else:
                        self.launcher.restart(image)
                except OSError:
                    if os.path.samestat(replaced, image.stat()):
                        with tempfile.TemporaryDirectory(dir=image.parent) as tmp:
                            restore = Path(tmp) / "previous"
                            with restore.open("xb") as output:
                                shutil.copyfileobj(previous, output)
                            restore.chmod(os.fstat(previous.fileno()).st_mode & 0o777)
                            os.replace(restore, image)
                    raise
        except OSError as error:
            if token:
                with contextlib.suppress(OSError):
                    (self.config / (".resume-" + token)).unlink()
            QMessageBox.warning(self, "Wondershot Builder", f"Could not reopen the Builder.\n\n{error}")

    def work(self):
        if self.portable.isChecked():
            return self.folder / "build-workspace"
        key = hashlib.sha256(os.fsencode(self.folder)).hexdigest()[:20]
        return Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share") / "wondershot" / key / "build-workspace"

    def set_dlssd(self):
        # (Ray Reconstruction needs DLSS: its box ticks DLSS, whose text beside it is the licence accepted)
        if self.dlssd.isChecked():
            self.dlss.setChecked(True)
        self.set_dlss()

    def set_dlssg(self):
        if self.dlssg.isChecked():
            self.dlss.setChecked(True)
        self.set_dlss()

    def clicked_dlss(self):
        if not self.dlss.isChecked():
            self.dlssd.setChecked(False)
            self.dlssg.setChecked(False)
        self.set_dlss()

    def set_dlss(self):
        self.save()
        self.refresh_buttons()

    def save(self):
        short(self.workspace, str(self.work()), self.workspace.width())
        try:
            self.config.mkdir(mode=0o700, parents=True, exist_ok=True)
            data = dict(game=self.game, out=str(self.folder), copy=self.modes.checkedId() == 1,
                        files=self.picked, portable=self.portable.isChecked(), dlss310916=self.dlss.isChecked(),
                        fsr4=self.fsr4.isChecked(), dlssd310916=self.dlssd.isChecked(),
                        dlssg310916=self.dlssg.isChecked())
            temp = self.settings.with_suffix(".tmp")
            temp.write_text(json.dumps(data), encoding="utf-8")
            temp.replace(self.settings)
        except OSError as exc:
            self.update_text.setText(f"Settings could not be saved. {exc}")

    def has_install(self):
        return all((self.folder / p).is_file() for p in ("wonder", "image.bin", "wonder_vk.so", "libSDL2-2.0.so.0"))

    def refresh(self):
        installed = self.has_install()
        self.installed.setVisible(installed)
        self.missing.setVisible(not installed)
        self.users_button.setVisible(installed and self.pages.currentWidget() is self.home)
        self.settings_action.setEnabled(installed)
        self.tiles[3].set_caption("Installed" if installed else "Build first")
        if installed:
            try:
                lines = (self.folder / "wondershot_version.txt").read_text(encoding="utf-8").splitlines()
                stamp = dict(line.split("=", 1) for line in lines if "=" in line)
            except (OSError, UnicodeError):
                stamp = {}
            version = stamp.get("version", "")
            built = stamp.get("built", "")
            self.installed_version.setText(" · ".join(filter(None, [version, "Built " + built if built else ""])))
            source = self.stamp_game(stamp)
            if not self.game and source and source.exists():
                self.game = str(source)
                self.choose_files()
            elif self.lost_nup(stamp):
                self.find_own_nup()
        self.refresh_buttons()
        self.resize_contents()

    def stamp_game(self, stamp):
        """The game an install was built from: a direct-read one names a .nup inside it relative to its own folder"""
        source = stamp.get("game")
        return self.folder / source if source else None   # (an absolute path stays itself)

    def files_choice(self):
        return ("link", "copy", "direct")[max(0, self.modes.checkedId())]

    def pick(self, mode):
        self.picked = ("link", "copy", "direct")[mode]
        self.save()
        self.refresh_buttons()

    def choose_files(self):
        """A .nup is read in place unless the player or the install in this folder chose otherwise. Reading it needs a
        .nup: with an extracted folder the choice is linking, as before"""
        card = self.modes.button(2)
        card.setEnabled(self.game.lower().endswith(".nup") and not Path(self.game).is_dir())
        card.setToolTip("Needs your game as a .nup file. Nothing is unpacked: the game reads its files from the .nup, so "
                        "keep it. Put the .nup inside the game folder to be able to move both together.")
        try:
            lines = (self.folder / "wondershot_version.txt").read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            lines = []
        installed = dict(line.split("=", 1) for line in lines if "=" in line).get("files")
        choice = self.picked or installed or "direct"
        if choice == "direct" and not card.isEnabled():
            choice = "link"
        self.modes.button({"copy": 1, "direct": 2}.get(choice, 0)).setChecked(True)

    def refresh_buttons(self):
        """Update when this Builder is a newer release than the install, Rebuild when the choices differ, else Play."""
        installed = self.has_install()
        try:
            lines = (self.folder / "wondershot_version.txt").read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            lines = []
        stamp = dict(line.split("=", 1) for line in lines if "=" in line)
        version, files = (stamp.get(k, "") for k in ("version", "files"))
        source = self.stamp_game(stamp)
        tagged = self.launcher.builder.BUILDER_TAG.fullmatch
        # (a build from source has no release to compare: it can always be built again)
        outdated = not (tagged(version) and tagged(self.version)) or self.launcher.builder.newer(self.version, version)
        changed = bool((stamp.get("dlss") == "1") != self.dlss.isChecked()
                       or (stamp.get("fsr4") == "1") != self.fsr4.isChecked()
                       or self.fsr4.isChecked() and not (self.folder / "amd_fidelityfx_upscaler_vk.so").is_file()
                       or (stamp.get("dlssg") == "1") != self.dlssg.isChecked()
                       or self.dlssg.isChecked() and not (self.folder / "ngx/libnvidia-ngx-dlssg.so.310.9.16").is_file()
                       or files and files != self.files_choice()
                       or self.valid and source and source.resolve() != Path(self.game).resolve())
        rr_differs = ((stamp.get("dlssd") == "1") != self.dlssd.isChecked()
                      or self.dlssd.isChecked() and not (self.folder / "ngx/libnvidia-ngx-dlssd.so.310.9.16").is_file())
        self.rr_only = bool(installed and not outdated and not changed and rr_differs and stamp.get("dlss") == "1")
        changed = changed or rr_differs
        self.current = installed and not outdated and not changed
        # (the install lost track of its .nup, and the chosen one is the very one it was built from: link it, build nothing)
        self.relink_offered = bool(self.relink_ready and installed and not outdated and self.valid)
        # (a direct-read install whose .nup is not where it says, and no game chosen: say what to do instead of offering a rebuild)
        lost = bool(installed and not outdated and not self.game and self.lost_nup(stamp))
        self.choose_missing_nup = lost
        self.build.setText("BUILD WONDERSHOT" if not installed else "UPDATE WONDERSHOT" if outdated else
                           "RELINK .NUP" if self.relink_offered else "CHOOSE YOUR .NUP" if lost else
                           "APPLY CHANGE" if self.rr_only else "REBUILD WONDERSHOT" if changed else "PLAY")
        self.hint.setText("The first build takes a while (your PC recompiles the whole game). After that, just press Play." if not installed else
                          "Update recompiles only what changed." if outdated else
                          "This is the .nup Wondershot was built from, but it is not where the install looks. Relink it: nothing is built."
                          if self.relink_offered else
                          "Wondershot cannot find the .nup it was built from. Choose it above: when it is the same game, it is linked "
                          "again and nothing is built." if lost else
                          "Ray Reconstruction is added or removed without building the game again." if self.rr_only else
                          "Your choices differ from this install: rebuild to apply them." if changed else
                          "Wondershot is up to date.")
        self.build.setEnabled(self.current or self.relink_offered or self.rr_only or self.valid)
        self.strip.setVisible(self.current and not lost)
        self.strip.setEnabled(self.valid)
        self.requirements.setText("Choose a supported game dump in Your Game." if not self.valid and not self.current and not self.rr_only else "")
        self.requirements.setVisible(bool(self.requirements.text()))
        self.tiles[2].set_caption("Update available" if installed and outdated else "Relink your .nup" if self.relink_offered
                                  else "Up to date" if self.current else "Rebuild" if installed and changed else "Recompile the game")
        self.game_update.setVisible(installed and outdated)
        self.game_update_status.setText(
            "Build Wondershot to create a game install." if not installed else
            f"Update this install with the current Builder ({self.version})." if outdated else
            "This game install is up to date for this Builder.")
        if installed and outdated and not self.valid:
            self.game_update_status.setText(self.game_update_status.text() + " Choose your game to continue.")
        self.refresh_updates(installed, version)
        pending = (self.found or installed and outdated and tagged(version) and tagged(self.version))
        self.update_action.name = "Update available" if pending and os.getenv("RECOMPLAUNCHER") != "1" else "Update"
        self.notify_update()
        self.update_action.setAccessibleName(self.update_action.name)
        self.update_action.setToolTip(self.update_action.name)
        self.update_action.update()

    def verdict(self, text, state=0):
        self.valid = state == 1
        self.dot.setText(["−", "✓", "!"][state])
        color = ["#7c8aa0", "#268552", "#b54151"][state]
        self.dot.setStyleSheet(f"background:{color};border-radius:10px;color:white;font-weight:bold")
        self.status.setText(text)
        self.tiles[0].set_caption("Found" if self.valid else "Check your game" if state == 2 else "Choose your copy")
        self.refresh_buttons()

    def choose(self, file):
        if self.pads.clicking:
            picker = Picker(self, file, Path(self.game) if self.game else Path.home())
            if picker.exec():
                self.check(picker.selection)
            return
        path = (QFileDialog.getOpenFileName(self, "Choose your game", "", "Game dump (*.nup *.NUP)")[0]
                if file else QFileDialog.getExistingDirectory(self, "Choose the folder with exefs and romfs"))
        if path:
            self.check(path)

    def change(self):
        if self.pads.clicking:
            picker = Picker(self, False, self.folder)
            path = picker.selection if picker.exec() else None
        else:
            path = QFileDialog.getExistingDirectory(self, "Choose where Wondershot goes", str(self.folder.parent))
        if path:
            before, self.folder = self.folder, Path(path).resolve()
            # (the game's own .nup, put into the folder first so that both can be moved together)
            own = Path(self.game).resolve() if self.game.lower().endswith(".nup") else None
            if not (self.folder / "wonder").is_file() and any(
                    (p.name != "build-workspace" or not p.is_dir()) and not (own and (p == own or p in own.parents))
                    # (a .nup alone is no clutter: putting it in a folder is how a player says the install goes there)
                    and not (p.is_file() and p.suffix.lower() == ".nup")
                    for p in self.folder.iterdir()):
                self.folder /= "Wondershot"
            previous = self.game
            self.follow_install(before)
            self.choose_files()
            self.refresh()
            self.save()
            if not previous and self.game:
                self.check(self.game)

    def follow_install(self, before):
        """A direct-read install keeps its choice, and one holding its own .nup (moved, or copied) builds from that .nup"""
        try:
            lines = (self.folder / "wondershot_version.txt").read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            return
        stamp = dict(line.split("=", 1) for line in lines if "=" in line)
        if stamp.get("files") != "direct":
            return
        source = self.stamp_game(stamp)
        moved = not self.game or not Path(self.game).is_file() or before in Path(self.game).parents
        self.picked = None
        if source and source.is_file() and moved and str(source) != self.game:
            self.check(str(source))

    def clear_cache(self):
        work = self.work()
        cache = work / "sa"
        if not cache.is_dir() or work.is_symlink() or cache.is_symlink() or not (cache / "build").is_dir():
            QMessageBox.information(self, "Wondershot Builder", "No regular build cache found in this workspace.")
            return
        if QMessageBox.question(self, "Delete build cache", f"Delete compiled files in {cache}?\n\nYour saves and extracted game files will stay in place.",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            try:
                shutil.rmtree(cache)
            except OSError as exc:
                QMessageBox.warning(self, "Could not delete build cache", str(exc))

    def check(self, path):
        if self.busy:
            return
        self.game = str(path)
        self.relink_ready = False
        self.choose_files()
        self.drop.setText("Your game")
        short(self.source, self.game, self.source.width())
        self.verdict("Checking your game…")
        self.save()
        self.execute(["--check", "--game", self.game], True)

    def start(self):
        if self.busy or not (self.game or self.rr_only):
            return
        if self.launcher.game_running(self.folder):
            QMessageBox.warning(self, "Wondershot Builder", "Close Wondershot, then try again.")
            return
        self.save()
        self.eta = ""
        self.warning = ""
        self.busy = True
        self.cancelled = False
        self.total_files = self.completed_files = 0
        self.tiles[1].set_caption("Checking…")
        self.stage.setText(f"Updating game to {self.retry_plan['version']}…" if self.retry_plan else "Starting…")
        self.build_note.clear()
        self.bar.begin()
        self.percent.clear()
        self.cancel_button.setEnabled(True)
        self.cancel_button.show()
        for control in self.ready_buttons:
            control.hide()
        if self.pages.currentWidget() in [item[0] for item in self.setup.values()]:
            self.history.append((self.pages.currentWidget(), self.focusWidget()))
        self.show_page(self.progress_page, self.cancel_button)
        self.log.clear()
        self.file = None
        try:
            self.file = (self.config / "build.log").open("w", encoding="utf-8")
        except OSError:
            pass
        rr = ["--ray-reconstruction"] if self.dlssd.isChecked() else []
        if self.rr_only:
            self.execute(["--ray-reconstruction-only", "--out", str(self.folder), "--accept-nvidia-license"] + rr, False)
            return
        self.execute(["--game", self.game, "--out", str(self.folder), "--work", str(self.work()),
                      "--jobs", str(self.args.jobs), "--game-files", self.files_choice()] +
                     (["--accept-nvidia-license"] + rr if self.dlss.isChecked() else []) +
                     (["--frame-generation"] if self.dlss.isChecked() and self.dlssg.isChecked() else []) +
                     (["--enable-linux-fsr4"] if self.fsr4.isChecked() else []), False)

    def execute(self, args, checking):
        if self.process:
            self.process.kill()
        p = self.process = QProcess(self)
        p.setProcessChannelMode(QProcess.MergedChannels)
        if sys.platform == "linux":
            p.setUnixProcessParameters(QProcess.UnixProcessFlag.CreateNewSession)
        self.buffer = b""
        self.verdict_line = ""
        p.readyReadStandardOutput.connect(lambda: self.read(p, checking))
        p.finished.connect(lambda code, status: self.finished(p, checking, code))
        p.errorOccurred.connect(lambda error: self.finished(p, checking, 1) if error == QProcess.FailedToStart else None)
        if self.game_image and not checking:
            from PySide6.QtCore import QProcessEnvironment
            env = QProcessEnvironment.systemEnvironment()
            for name in ("APPIMAGE", "APPDIR", "ARGV0", "OWD", "LONGSHOT_TOOLS", "WONDERSHOT_TOOLS"):
                env.remove(name)
            env.insert("APPIMAGE_EXTRACT_AND_RUN", "1")
            p.setProcessEnvironment(env)
            p.start(str(Path(self.game_image.name) / self.launcher.ASSET), ["--no-update", *args])
        else:
            p.start(sys.executable, ["-I", "-B", "-u", str(Path(__file__).with_name("wondershot.py")), "--no-update", *args])

    def read(self, p, checking, flush=False):
        if self.process is not p:
            return
        self.buffer += bytes(p.readAllStandardOutput())
        if flush:
            self.buffer += b"\n"
        while b"\n" in self.buffer:
            line, self.buffer = self.buffer.split(b"\n", 1)
            text = line.decode("utf-8", "replace").strip()
            if not text:
                continue
            if checking:
                self.verdict_line = text
                continue
            if text.startswith("@@progress "):
                try:
                    value = float(text.split()[1])
                    if not math.isfinite(value):
                        continue
                    value = min(1.0, max(0.0, value))
                    self.bar.report(value)
                    detail = f"    {self.completed_files} of {self.total_files} files" if self.total_files else self.eta
                    self.percent.setText(f"{math.floor(value * 100 + 1e-9)}%" + detail)
                except (ValueError, IndexError, OverflowError):
                    pass
            elif text.startswith("@@files "):
                try:
                    self.completed_files, self.total_files = map(int, text.split()[1:])
                except ValueError:
                    self.completed_files = self.total_files = 0
            elif text.startswith("@@eta "):
                try:
                    seconds = max(0, int(float(text.split()[1])))
                    self.eta = f"    About {seconds // 60}:{seconds % 60:02d} remaining" if seconds else ""
                except (ValueError, IndexError, OverflowError):
                    self.eta = ""
            elif text.startswith("@@stage "):
                _, _, rest = text.partition(" ")
                key, _, title = rest.partition(" ")
                self.eta = ""
                self.completed_files = self.total_files = 0
                self.percent.clear()
                self.bar.await_report()
                self.stage.setText(title or key)
                if key not in ("tools", "update"):
                    self.tiles[1].set_caption("Ready")
            elif text.startswith("@@warn "):
                self.warning = text[7:]
                self.log.appendPlainText(self.warning)
                if self.file:
                    self.file.write(self.warning + "\n")
            elif not text.startswith("@@") or text.startswith("@@error"):
                self.log.appendPlainText(text)
                if self.file:
                    self.file.write(text + "\n")

    def finished(self, p, checking, code):
        p.deleteLater()
        if p is not self.process:
            return
        self.read(p, checking, True)
        self.process = None
        if checking:
            line = self.verdict_line
            ok = not code and line.startswith("@@check ok ")
            self.verdict(line.removeprefix("@@check ok ").removeprefix("@@check bad ") or "Unable to check the game.", 1 if ok else 2)
            if ok:
                self.check_relink()
            if self.resume:
                self.continue_update()
            return
        if self.file:
            self.file.close()
        self.busy = False
        if self.retry_plan and not code and not self.cancelled:
            if self.read_stamp().get("version") != self.retry_plan["version"] or not (self.folder / "wonder").is_file():
                self.log.appendPlainText("The installed game version could not be verified.")
                code = 1
        if not code or self.cancelled:
            self.clear_game_image()
            self.retry_plan = None
        self.retry.setVisible(self.retry_plan is not None)
        if self.cancelled:
            self.bar.stop()
            self.back()
        elif code:
            self.bar.stop()
            self.details.setPlainText(self.log.toPlainText()[-6000:] or p.errorString())
            self.tiles[2].set_caption("Stopped")
            self.show_page(self.error_page, self.retry if self.retry_plan else self.back_to_build)
        else:
            self.refresh()
            self.tiles[2].set_caption("Built")
            self.tiles[3].set_caption("Ready")
            self.stage.setText("Ready to play")
            self.build_note.setText(f"Wondershot is in {self.folder}." + (f"\n{self.warning}" if self.warning else ""))
            self.percent.setText("100%")
            self.bar.complete()
            self.cancel_button.hide()
            for control in self.ready_buttons:
                control.show()
            self.show_page(self.progress_page, self.ready_buttons[-1])

    def cancel(self):
        if self.busy and self.process:
            self.cancelled = True
            p = self.process
            self.stage.setText("Stopping…")
            self.cancel_button.setEnabled(False)
            self.bar.stop()
            if sys.platform == "linux" and p.processId():
                try:
                    os.killpg(p.processId(), signal.SIGTERM)
                except ProcessLookupError:
                    p.terminate()
            else:
                p.terminate()

    def back(self):
        self.retry_plan = None
        self.clear_game_image()
        self.refresh()
        self.show_setup("build")
        if self.game:
            self.check(self.game)

    @staticmethod
    def game_env():
        env = {k: v for k, v in os.environ.items() if k not in ("APPDIR", "APPIMAGE", "ARGV0", "OWD", "LONGSHOT_TOOLS", "WONDERSHOT_TOOLS")}
        env["LONGSHOT_NO_UPDATE_CHECK"] = "1"
        return env

    def show_users(self):
        if self.busy or not self.has_install():
            return
        dialog = UsersDialog(self, self.folder, self.game_env())
        dialog.exec()
        dialog.deleteLater()

    def play(self, settings=False):
        import subprocess
        if not self.launcher.recover(self.folder):
            QMessageBox.warning(self, "Could not start Wondershot", "The interrupted update could not be restored.")
            return
        env = self.game_env()
        if settings:
            env["WONDER_MENU_AT_START"] = "1"
        try:
            self.pads.game = subprocess.Popen([str(self.folder / "wonder")], cwd=self.folder, env=env, start_new_session=True)
        except OSError as exc:
            QMessageBox.warning(self, "Could not start Wondershot", str(exc))

    def open(self, path):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def dragEnterEvent(self, event):
        if self.pages.isEnabled() and not self.busy and any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self.busy or not self.pages.isEnabled():
            return
        if self.pages.currentWidget() is self.mods:
            self.mods.drop(event)
            return
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.check(url.toLocalFile())
                self.show_setup("game")
                event.acceptProposedAction()
                return

    def closeEvent(self, event):
        if self.busy:
            event.ignore()
            if QMessageBox.question(self, "Building Wondershot", "Cancel the current build?") == QMessageBox.Yes:
                self.cancel()
            return
        if self.process:
            self.process.kill()
            self.process.waitForFinished(2000)
        self.mods.stop()
        self.pads.stop()
        self.clear_game_image()
        event.accept()


def run(launcher, args, version, updates):
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    palette = app.palette()
    for role, color in [(QPalette.Window, "#000000"), (QPalette.Base, "#101216"),
                        (QPalette.AlternateBase, "#22252b"), (QPalette.Button, "#373a41"),
                        (QPalette.Text, "#f6f8fb"), (QPalette.WindowText, "#f6f8fb"),
                        (QPalette.ButtonText, "#f6f8fb"), (QPalette.Highlight, "#285ed2")]:
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    window = Builder(launcher, args, version, updates)
    window.show()
    return app.exec()
