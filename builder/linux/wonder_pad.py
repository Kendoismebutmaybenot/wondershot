"""Qt navigation via the same bundled SDL2 GameController mapping as WPF."""
import ctypes as c
from pathlib import Path
import time

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer, QRectF
from PySide6.QtGui import QFontMetrics, QKeyEvent, QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QDialog, QLabel, QLineEdit,
                               QListWidget, QMenu, QPlainTextEdit, QVBoxLayout, QWidget)


class Picker(QDialog):
    def __init__(self, owner, files, start, suffixes=(".nup",)):
        super().__init__(owner)
        self.setObjectName("picker")
        self.suffixes = suffixes
        self.setWindowTitle("Choose " + " / ".join(suffixes) if files else "Choose folder")
        self.resize(min(680, owner.width()), min(510, owner.height()))
        self.files = files
        self.selection = None
        self.folder = None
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
            choices = [("‹  Parent folder", folder.parent)]
            if not self.files:
                choices.append(("Select this folder", folder))
            choices.extend((item.name + "  ›", item) for item in items if item.is_dir())
            if self.files:
                choices.extend((item.name, item) for item in items if item.is_file() and item.suffix.lower() in self.suffixes)
        except OSError as error:
            self.path.setText(str(error))
            return
        left, self.folder = self.folder, folder
        self.path.setText(str(folder))
        self.list.clear()
        self.choices = choices
        self.list.addItems([label for label, _ in choices])
        # Going up lands on the folder just left. Otherwise the first thing inside, so A never steps straight back out.
        # (row 0 is Parent folder: it names the folder just left when going down)
        row = next((i for i, (_, path) in enumerate(choices) if i and path == left and path != folder),
                   min(1 if self.files else 2, len(choices) - 1))
        self.list.setCurrentRow(row)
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
        for button, key in ((1, "back"), (0, "confirm"), (2, "select"), (6, "menu"),
                            (9, "lb"), (10, "rb"), (11, "up"), (12, "down"), (13, "left"), (14, "right")):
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
                not self.owns(active)):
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
        self.blocked = key in ("back", "confirm", "select", "menu", "lb", "rb")
        QTimer.singleShot(0, lambda: self.dispatch(active, key) if active is
                          (QApplication.activePopupWidget() or QApplication.activeModalWidget() or QApplication.activeWindow()) else None)

    def owns(self, widget):
        """The Builder or a dialog over it. isAncestorOf stops at the dialog, which is a window of its own."""
        while widget is not None and widget is not self.owner:
            widget = widget.parentWidget()
        return widget is self.owner

    def dispatch(self, active, key):
        from wonder_home import Cues
        Cues.show(True)
        focus = QApplication.focusWidget()
        if key in ("lb", "rb"):
            if active is self.owner and self.owner.mods.isVisible():
                self.owner.mods.switch(key == "rb")
            return
        if active is self.owner and key == "confirm" and isinstance(focus, QLineEdit) and self.owner.mods.isVisible():
            self.owner.mods.keyboard()
            return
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
        elif (key in ("up", "down") and isinstance(focus, QPlainTextEdit) and
              self.scroll(focus.verticalScrollBar(), -3 if key == "up" else 3)):
            pass   # Up and Down read a long log before they leave it.
        else:
            self.move(active, focus, key)

    @staticmethod
    def scroll(bar, lines):
        before = bar.value()
        bar.setValue(before + lines)
        return bar.value() != before

    def move(self, root, focus, key):
        """The d-pad follows what is on screen, by the same rules as the Windows Builder."""
        targets = [w for w in root.findChildren(QWidget)
                   if w.isVisible() and w.isEnabled() and w.focusPolicy() != Qt.NoFocus and
                   (isinstance(w, (QAbstractButton, QComboBox, QLineEdit, QPlainTextEdit)) or
                    isinstance(w, QLabel) and w.property("padLink"))]
        mods = root is self.owner and self.owner.mods.isVisible()
        if not targets:
            return

        def go(w):
            w.setFocus(Qt.TabFocusReason if key in ("right", "down") else Qt.BacktabFocusReason)

        if focus not in targets:
            return go(targets[0])
        home = self.owner.home_button
        entry = getattr(self.owner, "page_entry", None)
        if focus is home and key == "down" and entry is not home and entry in targets:
            return go(entry)

        def rect(w):
            return QRect(w.mapTo(root, QPoint(0, 0)), w.size())

        def column(w):
            """A control inside a card, or a row of choices, is as wide as the card or the row."""
            node = w.parentWidget()
            while node and node is not root:
                if node.objectName() == "setupPanel" or node is getattr(self.owner, "mode_group", None):
                    card = rect(node)
                    return card.left(), card.left() + card.width()
                node = node.parentWidget()
            own = rect(w)
            return own.left(), own.left() + own.width()

        def gap(start, end, other_start, other_end):
            return max(0, other_start - end, start - other_end)

        vertical = key in ("up", "down")
        at = rect(focus)

        def spans(r, horizontal):
            return (r.left(), r.left() + r.width()) if horizontal else (r.top(), r.top() + r.height())

        def across(w):
            return gap(*spans(at, vertical), *spans(rect(w), vertical))

        def along(w):
            return gap(*spans(at, not vertical), *spans(rect(w), not vertical))

        def centres(w):
            delta = rect(w).center() - at.center()
            return abs(delta.x() if vertical else delta.y())

        def is_ahead(w):
            r = rect(w)
            if key == "up":
                return r.top() + r.height() <= at.top() + 1
            if key == "down":
                return r.top() >= at.top() + at.height() - 1
            if key == "left":
                return r.left() + r.width() <= at.left() + 1
            return r.left() >= at.left() + at.width() - 1

        def nearest(found):
            return min(found, key=lambda w: (along(w) + 2 * across(w), centres(w)))

        others = [w for w in targets if w is not focus]
        ahead = [w for w in others if is_ahead(w)]
        if not vertical:
            # Left and Right stay in their row. A control alone on its line may step to one nearly level with it.
            reach = 120 if not mods and all(across(w) > 0 for w in others) else 0
            ahead = [w for w in ahead if across(w) <= reach]
            if ahead:
                go(nearest(ahead))
            return
        if not ahead:
            if not others:
                return
            # Up and Down wrap to the far end of the page.
            end = (min(others, key=lambda w: rect(w).top()) if key == "down"
                   else max(others, key=lambda w: rect(w).top() + rect(w).height()))
            row = [w for w in others if gap(*spans(rect(end), False), *spans(rect(w), False)) == 0]
            return go(min(row, key=lambda w: (across(w), centres(w))))
        if mods:
            # The Mods page is rows, not columns: the next row, and in it the control under this one.
            first = rect(min(ahead, key=along))
            row = [w for w in ahead if gap(*spans(first, False), *spans(rect(w), False)) == 0]
            return go(min(row, key=lambda w: (across(w), abs(rect(w).left() - at.left()))))
        mine = column(focus)
        same = [w for w in ahead if gap(*mine, *column(w)) == 0]
        if same:
            go(min(same, key=lambda w: (along(w), centres(w))))
        elif key == "up" and home in ahead:
            go(home)   # the top of a column: Up is Back, not the next column over
        else:
            go(nearest(ahead))
