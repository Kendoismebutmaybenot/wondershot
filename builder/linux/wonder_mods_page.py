"""Linux Builder front end for the wonder_mods JSON line protocol."""
from datetime import datetime
from functools import partial
from html import escape
import json
import os
from pathlib import Path
import sys

from PySide6.QtCore import (QEvent, QObject, QPoint, QProcess, QRunnable, QSize, Qt, QThreadPool,
                            QTimer, QUrl, Signal)
from PySide6.QtGui import QDesktopServices, QImage, QImageReader, QPixmap
from PySide6.QtWidgets import (QApplication, QFileDialog, QGridLayout, QLineEdit,
                               QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
                               QSizePolicy, QWidget)

from wonder_gui import box, button, group, label
from wonder_home import Cues
from wonder_pad import Picker


def date(value):
    try:
        return datetime.fromtimestamp(value).strftime("%d %b %Y") if value else "Unknown"
    except (ValueError, OverflowError, OSError, TypeError):
        return "Unknown"


class Pictures(QObject):
    ready = Signal(int, str, QSize, bool, QImage)


class Decode(QRunnable):
    def __init__(self, signals, generation, url, path, size, blur):
        super().__init__()
        self.args = signals, generation, url, path, size, blur

    def run(self):
        signals, generation, url, path, size, blur = self.args
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        original = reader.size()
        if original.isValid():
            reader.setScaledSize(original.scaled(QSize(12, 8) if blur else size, Qt.KeepAspectRatio))
        image = reader.read()
        if not image.isNull():
            if blur:
                image = image.scaled(12, 8, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            image = image.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        signals.ready.emit(generation, url, size, blur, image)


class ModsPage(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.script = owner.launcher.ROOT / "nx2/wonder_mods.py"
        self.cache = Path(os.getenv("XDG_CACHE_HOME") or Path.home() / ".cache") / "wondershot/mods"
        self.processes = set()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.signals = Pictures(self)
        self.signals.ready.connect(self.decoded)
        self.generation = 0
        self.grid = None
        self.categories = None
        self.category = None
        self.query = ""
        self.sort = "downloads"
        self.page = 1
        self.local = False
        self.revealed = set()
        self.restore = None
        self.held = None   # (the button that asked for the page being loaded: it keeps the focus)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setFocusPolicy(Qt.NoFocus)
        self.scroll.setStyleSheet("""
            QScrollArea, QScrollArea > QWidget > QWidget {background:black}
            QLineEdit {background:#22262e;border:1px solid #59616e;border-radius:6px;padding:8px}
            QLineEdit:focus {border:2px solid #69e5ff;padding:7px}
            QLabel#badge {background:#233e73;color:#cfe5ff;border-radius:5px;padding:4px}
            QLabel#picture {background:#1c2028;border-radius:6px;color:#bcc5d2}
        """)
        box(self).addWidget(self.scroll)
        self.watch = QTimer(self, interval=1200)
        self.watch.timeout.connect(self.check_game)

    def running(self):
        game = self.owner.pads.game
        if game and game.poll() is None:
            return True
        target = (self.owner.folder / "wonder").resolve()
        for exe in Path("/proc").glob("[0-9]*/exe"):
            try:
                if exe.readlink() == target:
                    return True
            except OSError:
                continue
        return False

    def check_game(self):
        self.update_hint()
        if self.isVisible() and not self.locked and (self.running() or not self.owner.has_install()):
            self.open()

    def open(self):
        if self.owner.busy:
            return
        self.owner.last_tile = self.owner.mods_action
        self.owner.show_page(self)
        self.watch.start()
        self.locked = self.running() or not self.owner.has_install()
        if self.locked:
            self.begin()
            label(self.body, "Mods", "title")
            if not self.owner.has_install():
                label(self.body, "Build Wondershot before adding mods.", "step")
                row = group(self.body, True)
                for text, key in (("Your Game", "game"), ("Build", "build")):
                    button(row, text, partial(self.setup, key))
            else:
                label(self.body, "Finish building or close the game to manage mods.", "step")
            self.finish(button(self.body, "Retry", self.open))
        else:
            self.refresh()

    def setup(self, key):
        self.owner.show_home()
        self.owner.show_setup(key)

    def hideEvent(self, event):
        if not event.spontaneous():   # (a minimised window's page goes on)
            self.watch.stop()
            self.stop()
        super().hideEvent(event)

    def stop(self):
        self.generation += 1
        self.pool.clear()
        for process in list(self.processes):
            if process.state() != QProcess.NotRunning:
                process.kill()
                process.waitForFinished(1000)
        self.processes.clear()

    def begin(self, back=None, tabs=False):
        self.stop()
        self.grid = None
        self.cards = []
        self.previous = back
        self.targets = {}
        self.can_switch = self.can_drop = tabs
        self.tab_hint = None
        self.content = QWidget()
        self.body = box(self.content, margin=(2, 2, 12, 12), gap=12)
        old = self.scroll.takeWidget()
        if old:
            old.hide()
            old.deleteLater()
        if tabs:
            row = group(self.body, True)
            label(row, "Mods", "title")
            row.addStretch()
            for local, name in enumerate(("Find on GameBanana", "Installed mods")):
                tab = button(row, name, partial(self.switch, bool(local)))
                tab.setCheckable(True)
                tab.setChecked(self.local == local)
            self.tab_hint = label(row, "", "dim")
            self.update_hint()

    def update_hint(self):
        if self.tab_hint is not None:
            self.tab_hint.setVisible(bool(self.owner.pads.pads))
            self.tab_hint.setText("L1 / R1" if self.owner.pads.playstation else "LB / RB")

    def finish(self, focus):
        if self.held:
            focus = next((w for w in self.content.findChildren(QPushButton)
                          if w.property("padKey") == self.held and w.isEnabled()), focus)
        self.body.addStretch()
        self.scroll.setWidget(self.content)
        self.content.show()
        self.owner.page_entry = focus
        self.owner.motion.enter(self.content, True)
        focus.setFocus(Qt.OtherFocusReason)
        self.scroll.ensureWidgetVisible(focus, 10, 20)
        for item in self.content.findChildren(QWidget):
            if item.focusPolicy() != Qt.NoFocus:
                item.installEventFilter(self)
        if self.targets:
            self.launch(["image", *self.targets], self.image_event, images=True)

    def eventFilter(self, widget, event):
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Up, Qt.Key_Down) and isinstance(widget, QLineEdit):
            self.owner.pads.move(self.owner, widget, "up" if event.key() == Qt.Key_Up else "down")
            return True
        if event.type() == QEvent.FocusIn and self.content.isAncestorOf(widget):
            # (by d-pad or keyboard, anything on the first screenful brings the page's heading back with it)
            if Cues.on and widget.mapTo(self.content, QPoint(0, widget.height())).y() <= self.scroll.viewport().height():
                self.scroll.verticalScrollBar().setValue(0)
            else:
                self.scroll.ensureWidgetVisible(widget, 10, 20)
        return False

    def back(self):
        if self.previous:
            self.previous()
            return True
        return False

    def switch(self, local):
        if self.can_switch:
            self.local = local
            self.restore = None
            self.refresh()

    def refresh(self):
        if self.local:
            self.request(["list"], self.library)
        elif self.categories is None:
            self.request(["categories"], self.got_categories)
        else:
            self.browse()

    def got_categories(self, event):
        self.categories = event["items"]
        self.browse()

    def launch(self, args, callback, images=False):
        process = QProcess(self)
        self.processes.add(process)
        generation = self.generation
        result = None

        def read():
            nonlocal result
            while generation == self.generation and process.canReadLine():
                try:
                    event = json.loads(bytes(process.readLine()))
                    if not isinstance(event, dict) or not isinstance(event.get("event"), str):
                        result = None
                    elif images:
                        callback(event)
                    elif event["event"] == "progress":
                        fraction = event.get("fraction")
                        maximum = 0 if fraction is None else 100
                        if self.bar.maximum() != maximum:
                            self.bar.setMaximum(maximum)
                        completed = int(100 * max(0, min(fraction or 0, 1)) + 1e-9)
                        self.bar.setValue(completed)
                        percent = "" if fraction is None else f" {completed}%"
                        self.message.setText(f"{event['stage'].title()}{percent} · {event['text']}")
                    else:
                        result = event
                except (ValueError, TypeError, KeyError):
                    result = None

        def done(code):
            if process not in self.processes:
                return
            self.processes.discard(process)
            process.deleteLater()
            if generation != self.generation:
                return
            read()
            if images:
                return
            if not result or code or result["event"] == "error":
                self.failure((result or {}).get("text") or "The mod manager could not complete this request.")
                return
            try:
                callback(result)
            except (KeyError, ValueError, TypeError):
                self.failure("The mod manager returned an incomplete response.")

        process.readyReadStandardOutput.connect(read)
        process.readyReadStandardError.connect(process.readAllStandardError)
        process.finished.connect(done)
        process.errorOccurred.connect(lambda error: done(1) if error == QProcess.FailedToStart else None)
        process.start(sys.executable, ["-I", "-B", "-u", "-X", "utf8", str(self.script), *map(str, args),
                                       "--install", str(self.owner.folder), "--cache", str(self.cache)])

    def request(self, args, callback, back=None):
        if self.owner.busy or self.running() or not self.owner.has_install():
            self.open()
            return
        focused = QApplication.focusWidget()
        self.held = focused and focused.property("padKey") or self.held
        self.begin(back, tabs=back is None)
        self.can_drop = False
        self.retry = partial(self.request, args, callback, back)
        self.return_to = back or self.owner.show_home
        self.message = label(self.body, "Checking for updates…" if args[0] == "updates" else "Loading…", "step", True)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 0)
        self.body.addWidget(self.bar)
        self.finish(button(self.body, "Cancel", self.return_to))
        self.launch(args, callback)

    @staticmethod
    def keyed(item, key):
        item.setProperty("padKey", key)
        return item

    def failure(self, text):
        self.held = None
        self.begin(self.return_to, tabs=self.return_to == self.owner.show_home)
        label(self.body, "Couldn’t finish", "title")
        label(self.body, text, "soft", True)
        self.finish(button(self.body, "Retry", self.retry, "primary"))

    def picture(self, layout, url, size, blur=False):
        pic = label(layout, "No preview", "picture", center=True)
        pic.setFixedHeight(size.height())
        pic.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        pic.setAttribute(Qt.WA_TransparentForMouseEvents)
        if url:
            self.targets.setdefault(url, []).append((pic, size, blur))
        return pic

    def image_event(self, event):
        url = event["url"]
        if event.get("path"):
            for size, blur in {(s, b) for _, s, b in self.targets.get(url, [])}:
                self.pool.start(Decode(self.signals, self.generation, url, event["path"], size, blur))

    def decoded(self, generation, url, size, blur, image):
        if generation == self.generation and not image.isNull():
            for pic, wanted, hidden in self.targets.get(url, []):
                if size == wanted and hidden == blur:
                    pic.setPixmap(QPixmap.fromImage(image))


    def browse(self):
        args = ["browse", "--page", self.page, "--sort", self.sort]
        if self.category is not None:
            args += ["--category", self.category]
        if self.query:
            args.append("--search=" + self.query)
        self.request(args, self.results)

    def filter(self, field, value):
        setattr(self, field, value)
        self.restore = None
        if field != "page":
            self.page = 1
        self.browse()

    def keyboard(self):
        text = self.search.text()
        self.begin(self.browse)
        edit = self.search_field(self.body)
        edit.setText(text)
        first = None
        for letters in ("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm-.'"):
            row = group(self.body, True, gap=5)
            for char in letters:
                key = button(row, char, partial(edit.insert, char))
                first = first or key
        row = group(self.body, True)
        button(row, "Space", partial(edit.insert, " "))
        button(row, "Delete", edit.backspace)
        button(row, "Clear", edit.clear)
        button(row, "Search", edit.returnPressed.emit, "primary")
        self.finish(first)

    def search_field(self, layout):
        edit = QLineEdit(self.query)
        edit.setPlaceholderText("Search GameBanana")
        edit.setMaxLength(200)
        edit.setAcceptDrops(False)
        edit.returnPressed.connect(lambda: self.filter("query", edit.text().strip()))
        layout.addWidget(edit, 1)
        self.search = edit
        return edit

    def results(self, event):
        self.begin(tabs=True)
        row = group(self.body, True)
        edit = self.search_field(row)
        button(row, "Search", edit.returnPressed.emit, "primary")
        button(row, "Keyboard", self.keyboard)
        row = group(self.body, True, gap=6)
        label(row, "Sort by", "dim")
        for key in ("downloads", "new", "updated", "likes"):
            item = self.keyed(button(row, key.title(), partial(self.filter, "sort", key)), "sort:" + key)
            item.setCheckable(True)
            item.setChecked(self.sort == key)
        row.addStretch()
        categories = [{"name": "All", "id": None}, *self.categories]
        current = next((i for i, c in enumerate(categories) if c["id"] == self.category), 0)
        start = getattr(self, "chip_start", current // 3 * 3)
        row = group(self.body, True, gap=6)
        for i in range(start, min(len(categories), start + 3)):
            cat = categories[i]
            chip = button(row, cat["name"].replace("&", "&&"), partial(self.filter, "category", cat["id"]))
            self.keyed(chip, f"category:{cat['id']}")
            chip.setCheckable(True)
            chip.setChecked(i == current)
            chip.setToolTip("<qt>" + escape(cat["name"]) + "</qt>")
            chip.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        if len(categories) > 3:
            def more():
                self.chip_start = start + 3 if start + 3 < len(categories) else 0
                self.held = "categories"
                self.results(event)
            self.keyed(button(row, "More categories", more), "categories")
        row = group(self.body, True)
        label(row, f"{event['total']:,} mods   ·   Page {event['page']} of {max(1, event['pages'])}", "soft")
        row.addStretch()
        self.keyed(button(row, "Previous", partial(self.filter, "page", self.page - 1)), "previous").setEnabled(self.page > 1)
        self.keyed(button(row, "Next", partial(self.filter, "page", self.page + 1)), "next").setEnabled(
            self.page < event["pages"])
        if not event["mods"]:
            label(self.body, "No mods found. Try another search or category.", "step")
        self.grid = grid = QGridLayout()
        grid.setSpacing(12)
        self.body.addLayout(grid)
        focus = edit
        for mod in event["mods"]:
            card = QPushButton()
            card.setAccessibleName(mod["name"])
            card.setToolTip("<qt>" + escape(mod["name"]) + "</qt>")
            card.setCursor(Qt.PointingHandCursor)
            card.clicked.connect(lambda checked=False, m=mod: self.info(m))
            card.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            card.setStyleSheet("QPushButton {min-height:206px;max-height:206px}")
            self.cards.append(card)
            if mod["id"] == self.restore:
                focus = card
            layout = box(card, margin=10, gap=5)
            hidden = mod["mature"] and mod["id"] not in self.revealed
            self.picture(layout, mod.get("thumb"), QSize(370, 124), hidden)
            badge = "Update" if mod["update"] else "Installed" if mod["installed"] else ""
            self.line(layout, mod["name"], "step")
            self.line(layout, f"{mod['author']}  ·  {mod['likes']} likes", "soft")
            self.line(layout, "  ·  ".join(filter(None, (badge, "Mature" if hidden else "", mod["category"]))),
                      "badge" if badge else "dim")
        self.reflow()
        self.finish(focus)
        self.held = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.grid is not None:
            self.reflow()

    def reflow(self):
        columns = max(2, self.width() // 258)
        for col in range(max(columns, self.grid.columnCount())):
            self.grid.setColumnStretch(col, int(col < columns))
        for i, card in enumerate(self.cards):
            self.grid.addWidget(card, i // columns, i % columns)
        self.grid.activate()
        focus = self.focusWidget()
        if focus in self.cards:
            self.scroll.ensureWidgetVisible(focus, 10, 20)

    def line(self, layout, text, style):
        item = label(layout, text, style)
        item.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        item.setAttribute(Qt.WA_TransparentForMouseEvents)
        return item

    def info(self, mod):
        self.restore = mod["id"]
        self.request(["info", "--id", mod["id"]], lambda e: self.details(e["mod"]), self.refresh)

    def link(self, mod):
        url = QUrl(mod.get("url") or "")
        if url.scheme() == "https" and url.host() in ("gamebanana.com", "www.gamebanana.com"):
            button(self.body, "Open on GameBanana", partial(QDesktopServices.openUrl, url))

    def notes(self, title, text):
        if text:
            label(self.body, title, "step")
            view = QPlainTextEdit()
            view.setReadOnly(True)
            view.setPlainText(text)
            view.setFixedHeight(min(250, 85 + len(text) // 4 + text.count("\n") * 15))
            self.body.addWidget(view)

    def files(self, mod, args, again):
        first = None
        label(self.body, "Files", "step")
        for file in mod["files"]:
            panel = group(self.body, panel=True, margin=12)
            label(panel, file["name"], "step", True)
            label(panel, f"{file['size'] / 1048576:.2f} MB  ·  {date(file['added'])}  ·  "
                  f"{file['downloads']} downloads", "dim")
            if file.get("description"):
                label(panel, file["description"], "soft", True)
            item = button(panel, "Install this file" if file["clean"] else "File hasn’t passed scanning",
                   partial(self.install, [*args, "--file", file["id"]], again))
            item.setEnabled(file["clean"])
            if file["clean"] and not first:
                first = item
        return first

    def details(self, mod):
        self.begin(self.refresh)
        again = partial(self.details, mod)
        label(self.body, mod["name"], "title", True)
        label(self.body, f"{mod['author']}   ·   {mod['category']}   ·   {mod['version'] or 'No version'}"
              f"   ·   {mod['downloads']:,} downloads", "soft", True)
        label(self.body, f"Added {date(mod['added'])}   ·   Updated {date(mod['updated'])}", "dim")
        args = ["install", "--id", mod["id"]]
        focus = None
        clean = sum(file["clean"] for file in mod["files"])
        if clean > 1:
            label(self.body, "This mod has several files. Choose the ones you want.", "step")
            focus = self.files(mod, args, again)
        elif clean:
            focus = button(self.body, "Update" if mod["update"] else "Install",
                           partial(self.install, args, again), "primary")
        else:
            label(self.body, "No scanned files available.", "step")
        hidden = mod["mature"] and mod["id"] not in self.revealed
        if hidden:
            def reveal():
                self.revealed.add(mod["id"])
                again()
            focus = button(self.body, "Show mature pictures", reveal)
        for i, image in enumerate(mod["images"]):
            if i % 3 == 0:
                row = group(self.body, True)
            tile = button(row, "", partial(self.enlarge, image["full"], again))
            tile.setAccessibleName(f"Enlarge picture {i + 1}")
            tile.setEnabled(not hidden)
            tile.setStyleSheet("QPushButton {min-height:142px;max-height:142px}")
            self.picture(box(tile, margin=8), image["thumb"], QSize(480, 140), hidden)
        if clean < 2:
            self.files(mod, args, again)
        self.notes("Description", mod["description"])
        self.notes("Credits", "\n".join(f"{c['group']} — " + ", ".join(c["names"]) for c in mod["credits"]))
        self.notes("License", mod["license"])
        self.link(mod)
        close = button(self.body, "Back to results", self.refresh)
        self.finish(focus or close)

    def enlarge(self, url, back):
        self.begin(back)
        self.picture(self.body, url, QSize(self.width() - 40, max(180, self.height() - 90)))
        self.finish(button(self.body, "Back to mod", back))

    def choose(self, folder, callback):
        suffixes = (".zip", ".rar", ".7z")
        if self.owner.pads.clicking:
            picker = Picker(self.owner, not folder, Path.home(), suffixes)
            path = picker.selection if picker.exec() else None
        elif folder:
            path = QFileDialog.getExistingDirectory(self.owner, "Choose folder")
        else:
            path = QFileDialog.getOpenFileName(self.owner, "Choose file", "", "Files (" +
                                               " ".join("*" + s for s in suffixes) + ")")[0]
        if path:
            callback(path)

    def drop(self, event):
        urls = event.mimeData().urls()
        if self.can_drop and len(urls) == 1 and urls[0].isLocalFile():
            path = Path(urls[0].toLocalFile())
            if path.is_dir() or path.suffix.lower() in (".zip", ".rar", ".7z"):
                event.acceptProposedAction()
                self.import_path(str(path))

    def import_path(self, path):
        self.install(["import", "--path", path], self.refresh)

    def install(self, args, back):
        self.request(args, partial(self.install_result, args, back), back)

    def install_result(self, args, back, event):
        kind = event["event"]
        if kind == "installed":
            self.local = True
            self.restore = event["mod"]["id"]
            self.report(event["mod"], True)
            return
        self.begin(back)
        if kind == "variants":
            label(self.body, "Choose variants", "title")
            choices = []
            for option in event["options"]:
                item = button(self.body, f"{option['name']}  ·  {option['files']} files", lambda: None)
                item.setCheckable(True)
                choices.append((item, str(option["id"])))

            def submit():
                selected = ",".join(value for item, value in choices if item.isChecked())
                if selected:
                    self.install([*args, "--variant", selected], back)

            submit_button = button(self.body, "Continue", submit, "primary")
            submit_button.setEnabled(False)
            for item, _ in choices:
                item.toggled.connect(lambda: submit_button.setEnabled(any(w.isChecked() for w, _ in choices)))
            focus = choices[0][0]
        else:
            self.failure("Unexpected response from the installer.")
            return
        button(self.body, "Not now", back)
        self.finish(focus)


    def change(self, mod, *args):
        self.restore = mod["id"]
        self.request([args[0], "--mod", mod["id"], *args[1:]], self.library, self.refresh)

    def library(self, event):
        self.begin(tabs=True)
        row = group(self.body, True, gap=6)
        focus = button(row, "Import archive", partial(self.choose, False, self.import_path))
        button(row, "Import folder", partial(self.choose, True, self.import_path))
        self.keyed(button(row, "Check for updates", partial(self.request, ["updates"], self.library, self.refresh)), "updates")
        label(self.body, "Drop a ZIP, RAR, 7z or folder here. The last enabled mod wins a shared file.", "dim", True)
        mods = sorted(event["mods"], key=lambda m: m["order"])
        by_id = {m["id"]: m for m in mods}
        if not mods:
            label(self.body, "No mods installed yet.", "step")
        for conflict in event["conflicts"]:
            panel = group(self.body, margin=12, panel=True)
            winner = by_id[conflict["winner"]]
            other = by_id[next(key for key in conflict["mods"] if key != winner["id"])]
            label(panel, f"{winner['name']} wins over {other['name']} · {conflict['files']} shared files", "step", True)
            label(panel, "\n".join(conflict["examples"]), "dim", True)
            self.keyed(button(panel, "Let the other mod win",
                              partial(self.change, other, "prefer", "--over", winner["id"])),
                       f"prefer:{'|'.join(sorted(map(str, conflict['mods'])))}")
        for i, mod in enumerate(mods):
            panel = group(self.body, margin=12, panel=True)
            row = group(panel, True)
            label(row, f"{i + 1}.  {mod['name']}", "step", True)
            row.addStretch()
            if mod["update"]:
                button(row, "Update", partial(self.update_mod, mod), "primary")
            toggle = button(row, "Enabled" if mod["enabled"] else "Disabled",
                            partial(self.change, mod, "disable" if mod["enabled"] else "enable"))
            self.keyed(toggle, f"toggle:{mod['id']}")
            toggle.setCheckable(True)
            toggle.setChecked(mod["enabled"])
            toggle.setEnabled(mod["status"] != "failed")
            label(panel, f"{self.status(mod)}   ·   {mod['author']}   ·   {mod['version']}   ·   {mod['online']}",
                  "soft", True)
            row = group(panel, True, gap=5)
            details = button(row, "Details", partial(self.report, mod))
            if self.restore == mod["id"]:
                focus = details
            self.keyed(button(row, "Move up", partial(self.change, mod, "move", "--to", i - 1)),
                       f"up:{mod['id']}").setEnabled(i > 0)
            self.keyed(button(row, "Move down", partial(self.change, mod, "move", "--to", i + 1)),
                       f"down:{mod['id']}").setEnabled(i + 1 < len(mods))
            button(row, "Remove", partial(self.confirm_remove, mod))
        self.finish(focus)
        self.held = None

    def update_mod(self, mod):
        args = ["install", "--id", mod["gb_id"], "--replace", mod["id"]]
        if mod["update"].get("file"):
            args += ["--file", mod["update"]["file"]]
        self.install(args, self.refresh)

    def confirm_remove(self, mod):
        self.begin(self.refresh)
        label(self.body, f"Remove {mod['name']}?", "title", True)
        cancel = button(self.body, "Keep mod", self.refresh)
        button(self.body, "Remove", partial(self.change, mod, "remove"))
        self.finish(cancel)

    @staticmethod
    def status(mod):
        return {"ready": "Ready", "partial": "Some parts could not be converted",
                "needs_build": "Rebuild needed for code patches", "failed": "Failed"}[mod["status"]]

    def report(self, mod, installed=False):
        self.restore = mod["id"]
        self.begin(self.refresh)
        label(self.body, mod["name"], "title", True)
        status = self.status(mod)
        if installed and mod["status"] == "partial":
            status = "Installed but switched off because some parts could not be converted."
        elif installed and mod["status"] == "ready":
            status = "Installed and ready"
        label(self.body, status, "step", True)
        report = mod["report"]
        label(self.body, report["summary"], "soft", True)
        label(self.body, f"{report['converted']} converted   ·   {report['copied']} copied   ·   "
              f"{report['skipped']} skipped", "dim")
        focus = button(self.body, "Installed mods", self.refresh, "primary")
        if mod["status"] == "needs_build":
            button(self.body, "Build", partial(self.setup, "build"))
        self.notes("Conversion report", "\n".join(
            f"{item['result'].title()} · {item['path']}  {item['note']}" for item in report["items"]))
        if mod.get("license"):
            self.notes("License", mod["license"])
        elif mod.get("gb_id"):
            button(self.body, "View license and credits", partial(self.info, {"id": mod["gb_id"]}))
        else:
            label(self.body, "No license information available.", "dim")
        self.link(mod)
        self.finish(focus)
