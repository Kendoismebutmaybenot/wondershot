"""The original HOME covers and the progress illustration for the Qt Builder."""

import math
import os
from pathlib import Path
import shutil
import subprocess
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QPushButton, QStyle, QWidget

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
    LEAD = .06
    BEFORE_FINISH = .99
    COLORS = tuple(QColor(value) for value in ("#3b5a83", "#4e6c95", "#43a6e6", "#83d3f9"))

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Build progress illustration")
        self.setFixedHeight(58)
        self.atlas = QPixmap(str(ART / "runner.png"))
        self.castle = QPixmap(str(ART / "castle.png"))
        self.flag = QPixmap(str(ART / "victory-flag.png"))
        self.reduced = reduced_motion()
        self.clock = time.monotonic
        self.timer = QTimer(self, interval=33)
        self.timer.timeout.connect(self.tick)
        self.shown = self.reported = 0.0
        self.active = self.won = self.has_report = False
        self.rate = self.report_at = 0.0
        self.won_at = self.ticked = 0.0

    def begin(self):
        self.shown = self.reported = 0.0
        self.rate = .004
        self.has_report = False
        self.active, self.won = True, False
        self.refresh()

    def await_report(self):
        self.has_report = False

    def report(self, value):
        if not self.active or not math.isfinite(value):
            return
        now = self.clock()
        value = min(1.0, max(0.0, value))
        if self.has_report and value > self.reported:
            measured = (value - self.reported) / max(1, now - self.report_at)
            self.rate = min(.018, max(.004, self.rate * .7 + measured * .3))
        if not self.has_report or value != self.reported:
            self.report_at = now
        self.has_report = True
        self.reported = value
        cap = min(self.BEFORE_FINISH, self.reported + self.LEAD)
        self.shown = min(self.BEFORE_FINISH, self.reported) if self.reduced else min(self.shown, cap)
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

    def refresh(self):
        now = self.clock()
        animate = self.isVisible() and not self.reduced and (self.active or self.won and now - self.won_at < .57)
        interval = 67 if self.active and self.shown >= self.reported else 33
        if self.timer.interval() != interval:
            self.timer.setInterval(interval)
        if animate and not self.timer.isActive():
            self.ticked = now
            self.timer.start()
        elif not animate:
            self.timer.stop()
        self.update()

    def tick(self):
        now = self.clock()
        if self.active and self.has_report:
            drift = self.LEAD * (1 - math.exp(-(now - self.report_at) * self.rate / self.LEAD))
            target = min(self.BEFORE_FINISH, self.reported + drift)
            delta = max(0, target - self.shown)
            self.shown += min(delta, max(.09, delta * 5) * (now - self.ticked))
        self.ticked = now
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        if self.width() < 100:
            return
        painter = QPainter(self)
        brick, edge, filled, filled_edge = self.COLORS
        left, top, finish = 14, 44, self.width() - 64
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
            painter.save()
            painter.setClipRect(QRectF(finish + 32, 0, 32, 23))
            painter.drawPixmap(QRectF(finish + 34, 1 + round(18 * (1 - rise)), 28, 24),
                               self.flag, QRectF(self.flag.rect()))
            painter.restore()
        painter.drawPixmap(QRectF(finish + 8, top - 34, 56, 46), self.castle, QRectF(self.castle.rect()))
        pose, hop = 0, 0
        if not self.reduced:
            if self.won and elapsed < .34:
                pose, hop = 5, math.sin(elapsed / .34 * math.pi) * 13
            elif self.active:
                pose = 1 + int(now * 13) % 4
        painter.drawPixmap(QRectF(math.floor(end) - 12, top - 24 - round(hop), 24, 24),
                           self.atlas, QRectF(pose * 12, 0, 12, 12))
