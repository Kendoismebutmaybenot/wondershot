"""The Users window of the Linux Builder: the game's own --profiles commands behind plain buttons."""
from functools import partial
import json
import mmap
from pathlib import Path
import subprocess

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from wonder_pad import Picker

# A game without this would take --profiles for the path of its image, so it is looked for first.
MARK = b"wondershot-local-profiles-v1"
OLD_GAME = "This Wondershot has no local users yet. Update it first (Update, then Rebuild)."


def supported(folder):
    try:
        with (Path(folder) / "wonder").open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
            return data.find(MARK) >= 0
    except (OSError, ValueError):
        return False


def run(folder, env, *words):
    """One --profiles command, and the users as they are after it. RuntimeError says what the game said."""
    try:
        done = subprocess.run([str(Path(folder) / "wonder"), "--profiles", *words], cwd=folder, env=env,
                              capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(str(error)) from None
    for line in done.stdout.decode("utf-8", "replace").splitlines():
        if line.startswith("@@error "):
            raise RuntimeError(line[8:])
        if line.startswith("@@profiles "):
            try:
                return json.loads(line[11:])["users"]
            except (ValueError, KeyError, TypeError):
                break
    raise RuntimeError("The game did not answer about its users.")


def push(layout, text, action, enabled=True, primary=False):
    item = QPushButton(text.replace("&", "&&"))
    item.setEnabled(enabled)
    item.setAutoDefault(True)
    if primary:
        item.setObjectName("primary")
    item.clicked.connect(lambda _=False: action())
    layout.addWidget(item)
    item.show()
    return item


class NameDialog(QDialog):
    """A name to type. With a controller in hand it brings its own keys."""

    def __init__(self, parent, title, start, keys):
        super().__init__(parent)
        self.setObjectName("window")
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        heading = QLabel(title)
        layout.addWidget(heading)
        self.edit = QLineEdit(start)
        self.edit.setMaxLength(32)
        layout.addWidget(self.edit)
        first = None
        if keys:
            for letters in ("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm-.'"):
                row = QHBoxLayout()
                layout.addLayout(row)
                for char in letters:
                    key = push(row, char, partial(self.type, char))
                    first = first or key
            row = QHBoxLayout()
            layout.addLayout(row)
            self.shift = push(row, "Shift", lambda: None)
            self.shift.setCheckable(True)
            push(row, "Space", partial(self.edit.insert, " "))
            push(row, "Delete", self.edit.backspace)
        row = QHBoxLayout()
        layout.addLayout(row)
        row.addStretch()
        push(row, "Cancel", self.reject)
        push(row, "Done", self.accept, primary=True).setDefault(True)
        (first or self.edit).setFocus()

    def type(self, char):
        self.edit.insert(char.upper() if self.shift.isChecked() else char)


class UsersDialog(QDialog):
    def __init__(self, owner, folder, env):
        super().__init__(owner)
        self.owner, self.folder, self.env = owner, folder, env
        self.users = []
        self.chosen = None
        self.setObjectName("window")
        self.setWindowTitle("Users")
        self.resize(min(640, owner.width()), min(520, owner.height()))
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        layout.addLayout(top, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFocusPolicy(Qt.NoFocus)
        inner = QWidget()
        self.rows = QVBoxLayout(inner)
        self.rows.setAlignment(Qt.AlignTop)
        scroll.setWidget(inner)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.viewport().setAutoFillBackground(False)
        inner.setAutoFillBackground(False)   # (setWidget turns it on)
        top.addWidget(scroll, 1)
        self.picture = QLabel()
        self.picture.setFixedSize(72, 72)
        top.addWidget(self.picture, 0, Qt.AlignTop)
        self.actions = [QHBoxLayout(), QHBoxLayout()]
        for row in self.actions:
            layout.addLayout(row)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        if supported(folder):
            self.ask("list")
        else:
            self.status.setText(OLD_GAME)
            self.fill()

    def ask(self, *words):
        self.status.clear()
        before = {user["id"] for user in self.users}
        try:
            self.users = run(self.folder, self.env, *words)
        except RuntimeError as error:
            self.status.setText(str(error))
        ids = [user["id"] for user in self.users]
        if words[0] == "create":
            self.chosen = next((i for i in ids if i not in before), self.chosen)
        if self.chosen not in ids:
            self.chosen = next((user["id"] for user in self.users if user["selected"]), None)
        self.fill()

    def fill(self):
        for layout in (self.rows, *self.actions):
            while layout.count():
                widget = layout.takeAt(0).widget()
                if widget:
                    widget.hide()
                    widget.setParent(None)
                    widget.deleteLater()
        self.picture.clear()
        focus = None
        for user in self.users:
            notes = ((" · plays next" if user["selected"] else "") + (" · playing now" if user["running"] else "") +
                     (" · cannot be read" if user["damaged"] else ""))
            row = push(self.rows, ("●  " if user["id"] == self.chosen else "○  ") + user["name"] + notes,
                       partial(self.pick, user["id"]))
            if user["id"] == self.chosen:
                focus = row
        current = next((user for user in self.users if user["id"] == self.chosen), None)
        first, second = self.actions
        if self.users:
            push(first, "New user", partial(self.name, None))
        if current:
            if not self.status.text():
                self.status.setText(f"Launch {current['name']} with  --profile {current['id']}")
            free = not current["running"]
            usable = free and not current["damaged"]
            push(first, "Play as this user", partial(self.ask, "select", current["id"]),
                 not current["selected"] and not current["damaged"])
            push(first, "Rename", partial(self.name, current), usable)
            push(second, "Change picture", partial(self.choose_picture, current), usable)
            push(second, "Remove picture", partial(self.ask, "remove-picture", current["id"]),
                 free and bool(current["picture"]))
            if current["id"] != "default":
                push(second, "Delete user", partial(self.delete, current), free)
            image = QPixmap(current["picture"]) if current["picture"] else QPixmap()
            if not image.isNull():
                self.picture.setPixmap(image.scaled(72, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        close = push(second, "Close", self.reject)
        (focus or close).setFocus()

    def pick(self, user):
        self.chosen = user
        self.status.clear()
        self.fill()

    def name(self, user):
        title = "New name" if user else "Name of the new user"
        dialog = NameDialog(self, title, user["name"] if user else "", bool(self.owner.pads.pads))
        if dialog.exec() and (typed := dialog.edit.text().strip()):
            if user:
                self.ask("rename", user["id"], typed)
            else:
                self.ask("create", typed)

    def choose_picture(self, user):
        picker = Picker(self.owner, True, Path.home(), (".png", ".jpg", ".jpeg"))
        picker.setWindowTitle("Choose a picture")
        if picker.exec() and picker.selection:
            self.ask("picture", user["id"], picker.selection)

    def delete(self, user):
        if QMessageBox.question(self, "Delete user",
                                f"Delete {user['name']}?\n\nThis user and their progress leave Wondershot. The files are kept "
                                "in the profiles-deleted folder of the user folder until you remove them yourself.",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.ask("delete", user["id"], "--confirm", user["id"])
