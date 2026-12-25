"""The original HOME covers and the progress illustration for the Qt Builder."""

import math
import os
from pathlib import Path
import shutil
import subprocess
import time

from PySide6.QtCore import QRectF, Qt, QTimer, QVariantAnimation, QEvent, QObject
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QAbstractButton, QComboBox, QLabel, QPlainTextEdit, QPushButton,
                               QStyle, QWidget, QSizePolicy, QGraphicsEffect, QDialog, QMenu, QFileDialog)

ART = Path(__file__).resolve().parent.parent / "art"
CYAN = QColor("#69e5ff")


class Cues(QObject):
    """Focus cues follow the last input, as on Windows: keyboard and controller show where focus is, a mouse click hides
    them, so a control that got focus back from Back shows its ring only on hover until the keyboard or a pad is used."""
    on = False
    _filter = None

    @classmethod
    def install(cls):
        if cls._filter is None:
            cls._filter = cls()
            QApplication.instance().installEventFilter(cls._filter)

    @staticmethod
    def supported(widget):
        return (isinstance(widget, (QAbstractButton, QComboBox, QPlainTextEdit)) or
                isinstance(widget, QLabel) and widget.property("padLink"))

    @classmethod
    def show(cls, on):
        if cls.on == on:
            return
        cls.on = on
        for widget in QApplication.allWidgets():
            if cls.supported(widget):
                cls.apply(widget)

    @classmethod
    def apply(cls, button):
        if button.property("cues") is not cls.on:
            button.setProperty("cues", cls.on)
            button.style().unpolish(button)
            button.style().polish(button)
        button.update()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Show and Cues.supported(watched):
            Cues.apply(watched)
        elif event.type() == QEvent.KeyPress and event.spontaneous():
            Cues.show(True)
        elif event.type() == QEvent.MouseButtonPress:
            Cues.show(False)
        return False


class Tile(QPushButton):
    def __init__(self, name, caption, artwork):
        super().__init__()
        self.name = name
        self.caption = caption
        self.cover = QPixmap(str(ART / (artwork + ".png")))
        self.setAccessibleName(name)
        self.setCursor(Qt.PointingHandCursor)

    def set_caption(self, caption):
        if caption != self.caption:
            self.caption = caption
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = self.width()
        focused = self.hasFocus() and Cues.on
        if focused or self.underMouse():
            painter.setPen(QPen(CYAN if focused else QColor("#a2b2be"), 3))
            painter.drawRoundedRect(QRectF(2, 2, width - 4, width - 4), 19, 19)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(6, 6, width - 12, width - 12), 14, 14)
        painter.save()
        painter.setClipPath(clip)
        if self.isDown():
            painter.setOpacity(.8)
        painter.drawPixmap(QRectF(6, 6, width - 12, width - 12), self.cover, QRectF(self.cover.rect()))
        painter.restore()
        font = self.font()
        font.setPixelSize(20)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor("#f6f8fb"))
        painter.drawText(QRectF(2, width + 4, width - 4, 25), Qt.AlignCenter, self.name)
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor("#bcc5d2"))
        text = painter.fontMetrics().elidedText(self.caption, Qt.ElideRight, width - 10)
        painter.drawText(QRectF(5, width + 29, width - 10, 21), Qt.AlignCenter, text)


class DockAction(QPushButton):
    GLYPHS = {"settings": "⚙", "update": "↻", "cache": "", "logs": ""}

    def __init__(self, name, glyph, color, action):
        super().__init__()
        self.name, self.glyph, self.color = name, glyph, QColor(color)
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setFixedSize(112, 74)
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(lambda: action())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.hasFocus() and Cues.on or self.underMouse() and self.isEnabled():
            painter.setPen(QPen(CYAN, 2))
            painter.drawEllipse(QRectF(29, 1, 54, 54))
        if not self.isEnabled():
            painter.setOpacity(.55)
        painter.setPen(Qt.NoPen)
        if self.glyph == "update" and self.name != "Update":
            painter.setPen(QPen(self.color, 2))
        painter.setBrush(QColor("#454649"))
        painter.drawEllipse(QRectF(33, 5, 46, 46))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(self.color, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if self.glyph == "mods":
            for x, y in ((46, 18), (57, 18), (46, 29)):
                painter.drawRoundedRect(QRectF(x, y, 8, 8), 2, 2)
            painter.drawLine(61, 29, 61, 37)
            painter.drawLine(57, 33, 65, 33)
        elif self.glyph == "cache":
            painter.drawLine(46, 21, 66, 21)
            painter.drawRect(QRectF(53, 17, 6, 4))
            painter.drawRoundedRect(QRectF(49, 21, 14, 17), 2, 2)
            painter.drawLine(54, 25, 54, 34)
            painter.drawLine(58, 25, 58, 34)
        elif self.glyph == "logs":
            painter.drawRoundedRect(QRectF(48, 17, 16, 22), 2, 2)
            for y in (23, 27, 31):
                painter.drawLine(52, y, 60, y)
        else:
            font = self.font()
            font.setPixelSize(27)
            painter.setFont(font)
            painter.drawText(QRectF(33, 4, 46, 46), Qt.AlignCenter, self.GLYPHS[self.glyph])
        font = self.font()
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(QColor("#f6f8fb"))
        painter.drawText(QRectF(0, 57, 112, 17), Qt.AlignCenter, self.name)


def reduced_motion():
    if os.environ.get("WONDERSHOT_REDUCED_MOTION") == "1":
        return True
    style = QApplication.style()
    if not style.styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration):
        return True
    # Qt's bundled Fusion style cannot see the GNOME animation preference.
    gsettings = shutil.which("gsettings")
    if gsettings:
        try:
            setting = subprocess.run([gsettings, "get", "org.gnome.desktop.interface", "enable-animations"],
                                     capture_output=True, text=True, timeout=.25)
            return setting.stdout.strip() == "false"
        except (OSError, subprocess.TimeoutExpired):
            pass
    return False


class BuildTrack(QWidget):
    CELL = 18
    RUNNERS = 4
    CASTLE_SCALE = 5
    SPACING, DOOR_CENTER, DOOR_WIDTH = 40, 18 + 14 * CASTLE_SCALE, 6 * CASTLE_SCALE
    ENTRY_START, ENTRY_SPEED = .60, 96
    VICTORY_DURATION = ENTRY_START + ((RUNNERS - 1) * SPACING + DOOR_CENTER + DOOR_WIDTH // 2 + CELL) / ENTRY_SPEED
    STRIDE_SECONDS = .30
    MAX_LEAD = .12
    EASE_SECONDS = 40
    BEFORE_FINISH = .999
    COLORS = tuple(QColor(value) for value in ("#3b5a83", "#4e6c95", "#43a6e6", "#83d3f9"))

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Build progress illustration")
        self.setMinimumHeight(125)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.atlas = QPixmap(str(ART / "runner.png"))
        self.castle = QPixmap(str(ART / "castle.png"))
        self.flag = QPixmap(str(ART / "victory-flag.png"))
        self.reduced = reduced_motion()
        self.clock = time.monotonic
        self.jump_at = -math.inf
        self.timer = QTimer(self, interval=33)
        self.timer.timeout.connect(self.refresh)
        self.shown = self.reported = 0.0
        self.active = self.won = False
        self.start = self.started_at = self.won_at = 0.0
        self.lead = QRectF()   # (the lead runner as last drawn: a click on him jumps like A or Cross)
        self.setMouseTracking(True)

    def jump(self):
        if self.active and not self.reduced and self.clock() - self.jump_at >= .46:
            self.jump_at = self.clock()
            self.update()

    def on_lead(self, pos):
        return self.active and not self.lead.isEmpty() and self.lead.adjusted(-4, -4, 4, 4).contains(pos)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.on_lead(event.position()):
            self.jump()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.on_lead(event.position()):
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.unsetCursor()
        super().mouseMoveEvent(event)

    def begin(self):
        self.jump_at = -math.inf
        self.start = self.shown = self.reported = 0.0
        self.started_at = self.clock()
        self.active, self.won = True, False
        self.refresh()

    def await_report(self):
        self.refresh()

    def report(self, value):
        if not self.active or not math.isfinite(value):
            return
        value = min(1.0, max(0.0, value))
        if value == self.reported:
            return
        # A backward report resets the estimate, even between build stages.
        now = self.clock()
        if value < self.reported:
            self.shown = min(value, self.BEFORE_FINISH)
        else:
            self.advance(now)
        self.start = self.shown
        self.started_at = now
        self.reported = value
        self.refresh()

    def complete(self):
        self.active = False
        self.won = True
        self.shown = self.reported = 1.0
        self.won_at = self.clock()
        self.refresh()

    def stop(self):
        self.active = self.won = False
        self.refresh()

    def advance(self, now):
        if not self.active:
            return
        confirmed = min(self.reported, self.BEFORE_FINISH)
        if self.reduced:
            self.shown = confirmed
            return

        # Catch up to large jumps, then ease toward a limited lead during quiet periods.
        # Start from the last displayed position if a new report trails the estimate.
        elapsed = max(0.0, now - self.started_at)
        anchor = max(self.start, confirmed)
        limit = min(confirmed + self.MAX_LEAD, self.BEFORE_FINISH)
        catch_up = min(1.0, elapsed / self.STRIDE_SECONDS)
        self.shown = (self.start + (anchor - self.start) * catch_up
                      + (limit - anchor) * (elapsed / (self.EASE_SECONDS + elapsed)))

    def refresh(self):
        now = self.clock()
        self.advance(now)
        animate = self.isVisible() and not self.reduced and (self.active or self.won and now - self.won_at < self.VICTORY_DURATION)
        if animate and not self.timer.isActive():
            self.timer.start()
        elif not animate:
            self.timer.stop()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        self.lead = QRectF()
        if self.width() < 180:
            return
        painter = QPainter(self)
        brick, edge, filled, filled_edge = self.COLORS
        left, top = 14, self.height() - 14
        finish = self.width() - self.DOOR_CENTER - 14 * self.CASTLE_SCALE
        track = finish - left
        end = left + track * self.shown
        blocks = max(1, track // 15)
        for index in range(blocks):
            start = round(left + track * index / blocks)
            width = round(left + track * (index + 1) / blocks) - start - 2
            painter.fillRect(QRectF(start, top, width, 8), brick)
            painter.fillRect(QRectF(start, top, width, 2), edge)
            fill = min(width, end - start)
            if fill > 0:
                painter.fillRect(QRectF(start, top, fill, 8), filled)
                painter.fillRect(QRectF(start, top, fill, 2), filled_edge)
        now = self.clock()
        elapsed = now - self.won_at
        if self.won and (self.reduced or elapsed >= .30):
            rise = 1 if self.reduced else min(1, (elapsed - .30) / .24)
            roof = top + 8 - 21 * self.CASTLE_SCALE
            flag_x = finish + self.DOOR_CENTER + self.CASTLE_SCALE // 2 - self.flag.width() // 2
            painter.save()
            painter.setClipRect(QRectF(flag_x, 0, self.flag.width(), roof))
            painter.drawPixmap(flag_x, roof - round(self.flag.height() * rise), self.flag)
            painter.restore()
        castle = QRectF(finish + 18, top + 8 - self.castle.height() * self.CASTLE_SCALE,
                        self.castle.width() * self.CASTLE_SCALE, self.castle.height() * self.CASTLE_SCALE)
        painter.drawPixmap(castle, self.castle, QRectF(self.castle.rect()))
        hopping = self.won and not self.reduced and elapsed < .34
        hop = round(math.sin(elapsed / .34 * math.pi) * 7) if hopping else 0
        if self.won and (self.reduced or elapsed >= self.VICTORY_DURATION):
            return
        entering = self.won and elapsed >= self.ENTRY_START
        travel = math.floor((elapsed - self.ENTRY_START) * self.ENTRY_SPEED) if entering else 0
        # The right jamb hides each runner as they cross the threshold.
        if entering:
            painter.setClipRect(QRectF(0, 0, finish + self.DOOR_CENTER + self.DOOR_WIDTH / 2, self.height()))
        cell = self.CELL
        for row in range(self.RUNNERS):
            center = math.floor(end) - row * self.SPACING + travel
            if center < left:
                break
            pose = 5 if hopping else 0
            if (self.active or entering) and not self.reduced:
                pose = 1 + (int(now * 13) + row) % 4
            # Descend to the sill without rescaling the pixel grid.
            approach = min(1, max(0, (center - finish) / self.DOOR_CENTER))
            t = (now - self.jump_at) / .46
            jumping = row == 0 and self.active and not self.reduced and 0 <= t < 1
            if jumping:
                pose = 5
            feet = top - hop + round(8 * approach) - (round(4 * 23 * t * (1 - t)) if jumping else 0)
            sprite = QRectF(center - cell, feet - 2 * cell, 2 * cell, 2 * cell)
            if row == 0 and self.active:
                self.lead = sprite
            painter.drawPixmap(sprite, self.atlas, QRectF(pose * cell, row * cell, cell, cell))
            # Keep the extended wrist connected on the two long strides.
            if row == 3 and pose in (1, 3):
                lime = QColor("#9df249")
                painter.fillRect(QRectF(center + 4, feet - 14, 6, 4), lime)
                painter.fillRect(QRectF(center + 6, feet - 16, 4, 2), lime)
        if entering:
            # Draw the far half of the arch in front of the runners.
            painter.setClipRect(QRectF(finish + self.DOOR_CENTER, 0, self.DOOR_WIDTH / 2, self.height()))
            painter.drawPixmap(castle, self.castle, QRectF(self.castle.rect()))


class Transition(QGraphicsEffect):
    """Translate and fade the incoming content without moving its layout or changing focus."""

    def __init__(self, widget, small, press=False):
        # Qt cannot paint two graphics effects into the same backing store.
        # An overlapping press/page change finishes the previous visual only.
        if not widget.isWindow():
            parent = widget.parentWidget()
            while parent:
                if isinstance(effect := parent.graphicsEffect(), Transition):
                    effect.setEnabled(False)
                if parent.isWindow():
                    break
                parent = parent.parentWidget()
        if not press:
            for button in widget.findChildren(QPushButton):
                if isinstance(effect := button.graphicsEffect(), Transition):
                    effect.setEnabled(False)
        super().__init__(widget)
        self.press = press
        self.distance = 3 if small else 7
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(110 if press else 145 if small else 225)
        self.animation.setStartValue(0.)
        self.animation.setEndValue(1.)
        self.animation.valueChanged.connect(lambda _: self.update())
        self.animation.finished.connect(lambda: self.setEnabled(False))
        widget.setGraphicsEffect(self)
        self.animation.start()

    def draw(self, painter):
        t = self.animation.currentValue()
        painter.save()
        if self.press:
            center = self.sourceBoundingRect().center()
            scale = 1 - .03 * math.sin(t * math.pi)
            painter.translate(center)
            painter.scale(scale, scale)
            painter.translate(-center)
        else:
            painter.setOpacity(t)
            painter.translate(0, self.distance * (1 - t) ** 2)
        self.drawSource(painter)
        painter.restore()


class MenuMotion(QObject):
    def __init__(self, owner, reduced):
        super().__init__(owner)
        self.owner = owner
        self.reduced = reduced
        if not reduced:
            QApplication.instance().installEventFilter(self)

    def enter(self, widget, small=False):
        if not self.reduced:
            Transition(widget, small)

    def eventFilter(self, widget, event):
        if event.type() == QEvent.Show and (isinstance(widget, (QDialog, QMenu)) or isinstance(widget, QWidget) and widget.windowType() == Qt.Popup) and not isinstance(widget, QFileDialog):
            if self.owner.isAncestorOf(widget):
                self.enter(widget, True)
        elif event.type() in (QEvent.MouseButtonPress, QEvent.KeyPress) and isinstance(widget, QPushButton):
            if self.owner.isAncestorOf(widget) and (event.type() == QEvent.MouseButtonPress or
                    event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter)):
                Transition(widget, True, True)
        return False
