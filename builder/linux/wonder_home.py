"""The original HOME covers and the progress illustration for the Qt Builder."""

import math
import os
from pathlib import Path
import shutil
import subprocess
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QPushButton, QStyle, QWidget, QSizePolicy

ART = Path(__file__).resolve().parent.parent / "art"
CYAN = QColor("#69e5ff")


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
        if self.hasFocus() or self.underMouse():
            painter.setPen(QPen(CYAN if self.hasFocus() else QColor("#a2b2be"), 3))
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
        if self.hasFocus() or self.underMouse() and self.isEnabled():
            painter.setPen(QPen(CYAN, 2))
            painter.drawRoundedRect(QRectF(2, 2, 108, 70), 34, 34)
        if not self.isEnabled():
            painter.setOpacity(.55)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#454649"))
        painter.drawEllipse(QRectF(33, 5, 46, 46))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(self.color, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if self.glyph == "cache":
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
        painter.drawText(QRectF(0, 53, 112, 17), Qt.AlignCenter, self.name)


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
        self.timer = QTimer(self, interval=33)
        self.timer.timeout.connect(self.refresh)
        self.shown = self.reported = 0.0
        self.active = self.won = False
        self.start = self.started_at = self.won_at = 0.0

    def begin(self):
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
            feet = top - hop + round(8 * approach)
            painter.drawPixmap(QRectF(center - cell, feet - 2 * cell, 2 * cell, 2 * cell),
                               self.atlas, QRectF(pose * cell, row * cell, cell, cell))
        if entering:
            # Draw the far half of the arch in front of the runners.
            painter.setClipRect(QRectF(finish + self.DOOR_CENTER, 0, self.DOOR_WIDTH / 2, self.height()))
            painter.drawPixmap(castle, self.castle, QRectF(self.castle.rect()))
