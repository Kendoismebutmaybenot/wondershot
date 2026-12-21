"""Qt navigation via the same bundled SDL2 GameController mapping as WPF."""
import ctypes as c
from pathlib import Path
import time

from PySide6.QtCore import QEvent, Qt, QTimer, QRectF
from PySide6.QtGui import QFontMetrics, QKeyEvent, QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QDialog, QLabel,
                               QListWidget, QMenu, QPlainTextEdit, QVBoxLayout, QWidget)


class Picker(QDialog):
    def __init__(self, owner, files, start):
        super().__init__(owner)
        self.setWindowTitle("Choose .nup" if files else "Choose folder")
        self.resize(min(680, owner.width()), min(510, owner.height()))
        self.files = files
        self.selection = None
        layout = QVBoxLayout(self)
        self.path = QLabel()
        self.path.setWordWrap(True)
        self.list = QListWidget()
        layout.addWidget(self.path)
        layout.addWidget(self.list)
        self.list.itemActivated.connect(lambda _: self.choose())
        self.browse(start if start.is_dir() else start.parent if start.parent.is_dir() else Path.home())

    def browse(self, folder):
        try:
            items = sorted(folder.iterdir(), key=lambda p: p.name.lower())
            choices = [("â€¹  Parent folder", folder.parent)]
            if not self.files:
                choices.append(("Select this folder", folder))
            choices.extend((item.name + "  â€º", item) for item in items if item.is_dir())
            if self.files:
                choices.extend((item.name, item) for item in items if item.is_file() and item.suffix.lower() == ".nup")
        except OSError as error:
            self.path.setText(str(error))
            return
        self.path.setText(str(folder))
        self.list.clear()
        self.choices = choices
        self.list.addItems([label for label, _ in choices])
        self.list.setCurrentRow(0)
        self.parentWidget().motion.enter(self.list, True)

    def choose(self):
        i = self.list.currentRow()
        if i < 0:
            return
        path = self.choices[i][1]
        if (i == 1 and not self.files) or self.files and path.is_file():
            self.selection = str(path)
            self.accept()
        else:
            self.browse(path)


def show_prompts(label, ps, building, motion):
    """Vector button faces keep the symbols independent of installed fonts."""
    actions = []
    if not building or motion:
        actions.append(("A", "Cross", "Jump" if building else "Select"))
    if building:
        actions.append(("X", "Square", "Select"))
    actions.append(("B", "Circle", "Stop" if building else "Back"))
    label.setAccessibleName(", ".join(f"{shape if ps else key} {action}" for key, shape, action in actions))
    font = label.font()
    font.setPixelSize(13)
    ratio = label.devicePixelRatioF()
    widths = [QFontMetrics(font).horizontalAdvance(action) + 42 for _, _, action in actions]
    image = QPixmap(round((sum(widths) - 15) * ratio), round(24 * ratio))
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    for (key, shape, action), width in zip(actions, widths):
        painter.setBrush(Qt.black)
        painter.setPen(Qt.white)
        painter.drawEllipse(QRectF(1, 2, 20, 20))
        painter.setPen(QPen(Qt.white, 2, Qt.SolidLine, Qt.RoundCap))
        painter.setBrush(Qt.NoBrush)
        if not ps:
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(QRectF(0, 0, 22, 24), Qt.AlignCenter, key)
        elif shape == "Cross":
            painter.drawLine(7, 8, 15, 16)
            painter.drawLine(15, 8, 7, 16)
        elif shape == "Square":
            painter.drawRect(QRectF(6.5, 7.5, 9, 9))
        else:
            painter.drawEllipse(QRectF(5.5, 6.5, 11, 11))
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor("#f6f8fb"))
        painter.drawText(QRectF(26, 0, width - 26, 24), Qt.AlignLeft | Qt.AlignVCenter, action)
        painter.translate(width, 0)
    painter.end()
    label.setPixmap(image)


class Pads:
    def __init__(self, owner, prompt):
        self.owner, self.prompt = owner, prompt
        self.pads = {}
        self.blocked = True
        self.last = self.last_hint = None
        self.playstation = False
        self.scan = 0
        self.clicking = False
        self.game = None
        self.timer = QTimer(owner, interval=16)
        self.timer.timeout.connect(self.tick)
        path = owner.launcher.APPDIR / "usr/lib/longshot/sdl2/libSDL2-2.0.so.0"
        try:
            s = self.sdl = c.CDLL(str(path) if path.is_file() else "libSDL2-2.0.so.0")
        except OSError:
            return
        s.SDL_GameControllerOpen.restype = c.c_void_p
        s.SDL_GameControllerGetAxis.restype = c.c_short
        s.SDL_GameControllerGetButton.restype = c.c_ubyte
        for name in ("GetAxis", "GetButton", "GetAttached", "Close", "GetType"):
            fn = getattr(s, "SDL_GameController" + name)
            fn.argtypes = [c.c_void_p] + ([c.c_int] if name in ("GetAxis", "GetButton") else [])
        s.SDL_SetHint(b"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", b"1")
        if s.SDL_InitSubSystem(0x2000) == 0:
            self.timer.start()

    def stop(self):
        if self.timer.isActive():
            self.timer.stop()
            for pad in self.pads.values():
                self.sdl.SDL_GameControllerClose(pad)
            self.sdl.SDL_QuitSubSystem(0x2000)
            self.pads.clear()

    def read(self, pad):
        s = self.sdl
        for button, key in ((1, "back"), (0, "confirm"), (2, "select"), (6, "menu"), (11, "up"), (12, "down"), (13, "left"), (14, "right")):
            if s.SDL_GameControllerGetButton(pad, button):
                return key
        x, y = (s.SDL_GameControllerGetAxis(pad, i) for i in range(2))
        if max(abs(x), abs(y)) < 16500:
            return None
        if abs(x) > abs(y):
            return "left" if x < 0 else "right"
        return "up" if y < 0 else "down"

    def tick(self):
        s, now = self.sdl, time.monotonic()
        s.SDL_PumpEvents()
        s.SDL_FlushEvents(0, 0xffff)
        if now >= self.scan:
            self.scan = now + .75
            for index, pad in list(self.pads.items()):
                if not s.SDL_GameControllerGetAttached(pad):
                    s.SDL_GameControllerClose(self.pads.pop(index))
            for i in range(s.SDL_NumJoysticks()):
                index = s.SDL_JoystickGetDeviceInstanceID(i)
                if index not in self.pads and (pad := s.SDL_GameControllerOpen(i)):
                    self.pads[index] = pad
                    self.blocked = True
            if len(self.pads) == 1:
                self.playstation = s.SDL_GameControllerGetType(next(iter(self.pads.values()))) in (4, 7)
        if not self.pads:
            if self.last_hint:
                self.prompt.clear()
                self.prompt.setAccessibleName("")
                self.last_hint = None
            return
        active = QApplication.activePopupWidget() or QApplication.activeModalWidget() or QApplication.activeWindow()
        if (QApplication.applicationState() != Qt.ApplicationActive or not active or not self.owner.isVisible() or self.game and self.game.poll() is None or
                not (active is self.owner or self.owner.isAncestorOf(active))):
            self.blocked = True
            return
        key = None
        for pad in self.pads.values():
            key = self.read(pad)
            if key:
                self.playstation = s.SDL_GameControllerGetType(pad) in (4, 7)
                break
        hint = (self.playstation, self.owner.busy and active is self.owner, not self.owner.bar.reduced)
        if self.last_hint != hint:
            show_prompts(self.prompt, *hint)
            self.last_hint = hint
        if not key:
            self.blocked, self.last = False, None
            return
        if self.blocked or self.last == key and now < self.repeat:
            return
        self.repeat = now + (.095 if key == self.last else .35)
        self.last = key
        self.blocked = key in ("back", "confirm", "select", "menu")
        QTimer.singleShot(0, lambda: self.dispatch(active, key) if active is
                          (QApplication.activePopupWidget() or QApplication.activeModalWidget() or QApplication.activeWindow()) else None)

    def dispatch(self, active, key):
        from wonder_home import Cues
        Cues.show(True)
        focus = QApplication.focusWidget()
        if key == "menu":
            if isinstance(focus, QPlainTextEdit):
                menu = focus.createStandardContextMenu()
                menu.setParent(focus, menu.windowFlags())
                menu.setAttribute(Qt.WA_DeleteOnClose)
                menu.popup(focus.mapToGlobal(focus.rect().center()))
                menu.setActiveAction(next((a for a in menu.actions() if a.isEnabled()), None))
            return
        if active is self.owner and self.owner.busy:
            if key == "confirm":
                self.owner.bar.jump()
                return
            if key == "back":
                self.owner.close()
                return
            if key == "select":
                key = "confirm"
        elif key == "select":
            return
        if key == "back" and active is self.owner:
            self.owner.go_back()
        elif key == "confirm" and isinstance(active, Picker):
            active.choose()
        elif active is QApplication.activePopupWidget() or isinstance(active, (Picker, QMenu)):
            code = dict(up=Qt.Key_Up, down=Qt.Key_Down, left=Qt.Key_Left, right=Qt.Key_Right,
                        confirm=Qt.Key_Return, back=Qt.Key_Escape)[key]
            receiver = active if isinstance(active, QMenu) else focus or active
            QApplication.sendEvent(receiver, QKeyEvent(QEvent.KeyPress, code, Qt.NoModifier))
        elif key == "confirm" and isinstance(focus, QAbstractButton):
            if not self.owner.bar.reduced and focus.isEnabled():
                from wonder_home import Transition
                Transition(focus, True, True)
            self.clicking = True
            try:
                focus.click()
            finally:
                self.clicking = False
        elif key == "confirm" and isinstance(focus, QLabel) and focus.property("padLink"):
            QApplication.sendEvent(focus, QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier))
        elif key == "confirm" and isinstance(focus, QComboBox):
            focus.showPopup()
        elif key in ("back", "confirm"):
            code = Qt.Key_Escape if key == "back" else Qt.Key_Return
            QApplication.sendEvent(active, QKeyEvent(QEvent.KeyPress, code, Qt.NoModifier))
        else:
            section = active is self.owner and self.owner.pages.currentWidget() is not self.owner.home
            scope = self.owner.pages.currentWidget() if section else active
            # Use one traversal in layout construction order; grouping by type strands
            # controls across columns and a pure Y search stops at the last row.
            controls = scope.findChildren(QWidget)
            if section:
                controls.append(self.owner.home_button)
            candidates = [w for w in controls if w.isVisible() and w.isEnabled() and
                          w.focusPolicy() != Qt.NoFocus and
                          (isinstance(w, (QAbstractButton, QComboBox, QPlainTextEdit)) or
                           isinstance(w, QLabel) and w.property("padLink"))]
            if not candidates:
                return
            def ordered():
                step = 1 if key in ("down", "right") else -1
                index = (candidates.index(focus) + step) if focus in candidates else (0 if step == 1 else -1)
                candidates[index % len(candidates)].setFocus(Qt.TabFocusReason if step == 1 else Qt.BacktabFocusReason)
            if section and key in ("up", "down"):
                ordered()
                return
            def center(w):
                return w.mapToGlobal(w.rect().center())
            def score(w):
                delta = center(w) - center(focus)
                along, across = (delta.x(), delta.y()) if key in ("left", "right") else (delta.y(), delta.x())
                if key in ("left", "up"):
                    along = -along
                return along + 2 * abs(across) if along > 2 else float("inf")
            if focus not in candidates:
                candidates[0].setFocus()
            elif score(best := min(candidates, key=score)) < float("inf"):
                best.setFocus(Qt.TabFocusReason if key in ("right", "down") else Qt.BacktabFocusReason)
            elif section:
                ordered()
